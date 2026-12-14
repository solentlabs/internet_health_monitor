"""Network Diagnostics Module.

Provides lightweight network performance monitoring including:
- Gateway latency and reachability (local network)
- Multi-hop latency (network path visibility)
- Jitter (latency variance)
- Packet loss percentage
- DNS resolution timing (internet connectivity)

Network path visualization:
    [HA Host] --Gateway--> [Hop 1] --Hop 2--> [Hop 3] --...--> [DNS Server]
              (local)      (ISP)     (next hop)  (internet)
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Literal, get_args

from . import dns_probe
from .bufferbloat import Targets
from .hop_owner import HopOwner, lookup_owner, origin_query_name
from .platforms import HostEnvironment, Platform, get_platform
from .platforms.base import is_ip
from .timed_exchange import Reply, Timing
from .timing import (
    DEFAULT_DNS_TIMEOUT,
    DEFAULT_PING_COUNT,
    DEFAULT_PING_TIMEOUT,
    PATH_RECHECK_S,
    REVERSE_DNS_TIMEOUT_S,
    TRACE_RETRY_S,
)

_LOGGER = logging.getLogger(__name__)

# Targets. Intervals, timeouts and limits are in timing.py.
DEFAULT_DNS_SERVER = "auto"  # Auto-detect from system
FALLBACK_DNS_SERVER = "1.1.1.1"  # Fallback if detection fails
DEFAULT_TRACE_TARGET = "8.8.8.8"  # Default traceroute target
# Pinged every poll as a reading past the ISP; Cloudflare's terms (ADR-015, REFERENCES.md § R27)
DEFAULT_INTERNET_REFERENCE = "1.1.1.1"
NUM_HOPS = 3  # Fixed: always trace 3 hops (gateway, ISP, the next hop)

# Where the timed DNS server came from: the user's choice, the host's own settings as the
# caller found them (the Supervisor's network info in HA), /etc/resolv.conf, or the fallback.
DnsSource = Literal["chosen", "host", "system", "fallback"]

# What a hop's address says about where it is (REFERENCES.md § R24): a private block
# (RFC 1918), ISP shared space for carrier-grade NAT (RFC 6598), or globally reachable.
AddressType = Literal["private", "shared", "public"]
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
SHARED_NETWORK = ipaddress.ip_network("100.64.0.0/10")

# IHM measures the IPv4 path (ADR-014): the family of every traced and pinged address.
PATH_IP_VERSION = 4

# Reported precision: finer than any display, coarse enough that float noise never shows.
MS_DECIMALS = 3  # latency and jitter, 0.001 ms
PERCENT_DECIMALS = 1  # packet loss, 0.1 %


def consecutive_jitter(rtts: list[float]) -> float | None:
    """Mean absolute difference between consecutive round-trip times; None under two.

    The consecutive-sample form of RFC 3550 interarrival jitter, as Cloudflare's
    speed test computes it (docs/REFERENCES.md § R18, ADR-009).
    """
    if len(rtts) < 2:
        return None
    return sum(abs(b - a) for a, b in zip(rtts, rtts[1:], strict=False)) / (len(rtts) - 1)


def round_or_none(value: float | None, decimals: int) -> float | None:
    """Round a measurement to the reported precision; a missing one stays None."""
    return None if value is None else round(value, decimals)


def loss_percent(sent: int, received: int) -> float | None:
    """Packet loss to 0.1 %; None when nothing was sent."""
    return round((sent - received) / sent * 100, PERCENT_DECIMALS) if sent > 0 else None


def address_type(ip: str | None) -> AddressType | None:
    """The kind of address *ip* is; None for none, or a special range (loopback, documentation)."""
    try:
        address = ipaddress.ip_address(ip) if ip else None
    except ValueError:
        return None
    if address is None:
        return None
    if any(address in net for net in PRIVATE_NETWORKS):
        return "private"
    if address in SHARED_NETWORK:
        return "shared"
    return "public" if address.is_global else None


def format_ms(value: float | None) -> str:
    """Format a latency for logs; a missing measurement reads n/a, not 0.0ms."""
    return "n/a" if value is None else f"{value:.1f}ms"


def is_traceable(ip: str) -> bool:
    """Whether hops can be traced toward *ip*: a public address of the measured family (ADR-014)."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return address.version == PATH_IP_VERSION and address.is_global


@dataclass
class ProbeCounts:
    """What this instance has sent since it was created: the network cost of monitoring."""

    pings: int = 0
    traceroutes: int = 0
    dns_queries: int = 0  # latency probes, reverse lookups and hop ownership queries

    def to_dict(self) -> dict[str, int]:
        """Plain data for JSON output and diagnostics."""
        return {"pings": self.pings, "traceroutes": self.traceroutes, "dns_queries": self.dns_queries}


@dataclass
class HopInfo:
    """Information about a single network hop."""

    hop_number: int
    ip: str | None
    latency_ms: float | None
    reachable: bool
    jitter_ms: float | None = None
    packet_loss_percent: float | None = None
    packets_sent: int = 0
    packets_received: int = 0
    hostname: str | None = None  # Reverse DNS name, if the hop has one
    # Who announces the hop's address; only with hop_ownership on (hop_owner.py)
    asn: int | None = None
    as_name: str | None = None

    @property
    def address_type(self) -> AddressType | None:
        """What the hop's address says about where it is, whatever its position."""
        return address_type(self.ip)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        result: dict[str, Any] = {
            "hop_number": self.hop_number,
            "ip": self.ip,
            "latency_ms": self.latency_ms,
            "jitter_ms": self.jitter_ms,
            "packet_loss_percent": self.packet_loss_percent,
            "packets_sent": self.packets_sent,
            "packets_received": self.packets_received,
            "reachable": self.reachable,
            "hostname": self.hostname,
            "asn": self.asn,
            "as_name": self.as_name,
            "address_type": self.address_type,
        }
        return result


@dataclass
class ReferenceInfo:
    """The internet reference's readings in one poll: pinged like a hop (ADR-015)."""

    ip: str
    latency_ms: float | None
    jitter_ms: float | None
    packet_loss_percent: float | None
    packets_sent: int
    packets_received: int

    @property
    def reachable(self) -> bool:
        """Whether any ping was answered."""
        return self.packets_received > 0

    def to_dict(self) -> dict[str, Any]:
        """Plain data for JSON output and diagnostics."""
        return {
            "ip": self.ip,
            "latency_ms": self.latency_ms,
            "jitter_ms": self.jitter_ms,
            "packet_loss_percent": self.packet_loss_percent,
            "packets_sent": self.packets_sent,
            "packets_received": self.packets_received,
            "reachable": self.reachable,
            "address_type": address_type(self.ip),
        }


@dataclass
class NetworkDiagnosticsResult:
    """Result of network diagnostics check."""

    timestamp: float

    # Gateway metrics (local network - modem/router)
    gateway_ip: str | None
    gateway_reachable: bool
    gateway_latency_ms: float | None
    gateway_jitter_ms: float | None
    packet_loss_percent: float | None
    packets_sent: int
    packets_received: int

    # Multi-hop metrics (network path visibility) - always 3 hops
    hops: list[HopInfo] = field(default_factory=list)

    # DNS metrics (internet connectivity)
    dns_server: str = "unknown"
    dns_source: DnsSource | None = None
    dns_success: bool = False
    dns_latency_ms: float | None = None

    # Host environment info
    host_environment: HostEnvironment | None = None

    # Internet reference (ADR-015); None when off
    internet: ReferenceInfo | None = None

    # Trace target used
    trace_target: str = DEFAULT_TRACE_TARGET

    def get_hop(self, hop_number: int) -> HopInfo | None:
        """Get hop by number (1-indexed)."""
        for hop in self.hops:
            if hop.hop_number == hop_number:
                return hop
        return None

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for coordinator data."""
        return {
            "gateway_ip": self.gateway_ip,
            "gateway_reachable": self.gateway_reachable,
            "gateway_latency_ms": self.gateway_latency_ms,
            "gateway_jitter_ms": self.gateway_jitter_ms,
            "packet_loss_percent": self.packet_loss_percent,
            "packets_sent": self.packets_sent,
            "packets_received": self.packets_received,
            "hops": [hop.to_dict() for hop in self.hops],
            "dns_server": self.dns_server,
            "dns_source": self.dns_source,
            "dns_success": self.dns_success,
            "dns_latency_ms": self.dns_latency_ms,
            "trace_target": self.trace_target,
            "host_environment": self.host_environment.to_dict() if self.host_environment else None,
            "internet": self.internet.to_dict() if self.internet else None,
        }


@dataclass
class NetworkDiagnosticsConfig:
    """Configuration for network diagnostics."""

    ping_count: int = DEFAULT_PING_COUNT
    ping_timeout: int = DEFAULT_PING_TIMEOUT
    dns_server: str = DEFAULT_DNS_SERVER
    # Set by a caller that resolved dns_server itself from the host's settings ("host")
    dns_source: DnsSource | None = None
    # A host's own way to read its DNS server (HA's Supervisor); auto asks it before the system resolver
    host_dns: Callable[[], Awaitable[str | None]] | None = None
    dns_timeout: int = DEFAULT_DNS_TIMEOUT
    # Opt-in: send public hop IPs to Team Cymru to learn their owner (ADR-006)
    hop_ownership: bool = False
    # A public IPv4 address pinged every poll as a reading past the ISP; None is off (ADR-015)
    internet_reference: str | None = DEFAULT_INTERNET_REFERENCE
    # The host's chassis as HA's Supervisor reports it ("vm" reads Virtual, ADR-022); None elsewhere
    chassis: str | None = None


class NetworkDiagnostics:
    """Network diagnostics for monitoring connection quality.

    Performs lightweight network checks including:
    - Gateway ping (auto-detected or configured)
    - 3-hop latency monitoring (gateway, ISP, the next hop)
    - Per-hop jitter from consecutive ping round-trip times (ADR-009)
    - Packet loss tracking
    - DNS resolution timing
    - Reverse DNS names for detected hops

    Designed to run on its own polling interval, independent of other polling.
    """

    def __init__(
        self,
        config: NetworkDiagnosticsConfig | None = None,
        dns_server: str | None = None,
        ping_count: int | None = None,
        platform: Platform | None = None,
    ):
        """Initialize network diagnostics.

        Args:
            config: Configuration options. Uses defaults if not provided.
            dns_server: Override DNS server (alternative to config).
            ping_count: Override ping count (alternative to config).
            platform: OS probes; defaults to the running OS (platforms.get_platform).
        """
        self.config = config or NetworkDiagnosticsConfig()
        self._platform = platform or get_platform()

        # Allow simple overrides without full config
        if dns_server is not None:
            self.config.dns_server = dns_server
        if ping_count is not None:
            self.config.ping_count = ping_count

        # Gateway: read every poll, so a router that comes up late or changes is noticed
        self._gateway_ip: str | None = None

        # Hop info (hop_number -> ip); traced again every TRACE_RETRY_S while incomplete,
        # every PATH_RECHECK_S once complete
        self._hop_ips: dict[int, str] = {}
        self._last_trace: float | None = None  # monotonic time of the last traceroute
        self._no_hops_logged = False  # "No hops detected" is a warning once, not per retry

        # Cached reverse DNS names (hop_number -> hostname)
        self._hop_hostnames: dict[int, str] = {}
        self._hostnames_collected = False
        self._hop_owners: dict[int, HopOwner] = {}

        # Host environment info
        self._host_environment: HostEnvironment | None = None

        # DNS server - resolved lazily on first run_diagnostics() to avoid blocking I/O in __init__
        self._dns_server: str | None = None
        self._dns_source: DnsSource | None = None
        self._dns_server_resolved = False
        self._last_dns_read: float | None = None  # monotonic time auto last read the host's server

        # Trace target - resolved lazily based on DNS server
        self._trace_target: str | None = None

        # Everything sent since this instance was created (hosts keep their own running totals)
        self.counts = ProbeCounts()
        # Latency readings Core timed itself, by how they were timed (ADR-019)
        self._readings_timed: dict[Timing, int] = dict.fromkeys(get_args(Timing), 0)

    @property
    def platform(self) -> Platform:
        """The OS probes in use."""
        return self._platform

    async def _resolve_dns_server(self) -> tuple[str, DnsSource]:
        """Return the DNS server to time and where it came from; auto asks the host, then the system resolver."""
        if self.config.dns_server == "auto":
            if self.config.host_dns:
                host = await self.config.host_dns()
                if host and is_ip(host):
                    return host, "host"
            detected = await self._platform.system_dns()
            if detected:
                return detected, "system"
            return FALLBACK_DNS_SERVER, "fallback"
        if not is_ip(self.config.dns_server):  # it also becomes a traceroute target
            _LOGGER.warning("DNS server %r is not an IP address; using %s", self.config.dns_server, FALLBACK_DNS_SERVER)
            return FALLBACK_DNS_SERVER, "fallback"
        return self.config.dns_server, self.config.dns_source or "chosen"

    def _resolve_trace_target(self) -> str:
        """Determine the traceroute target.

        Uses the DNS server if it is a public IPv4 address, otherwise falls back to 8.8.8.8.
        This ensures we always trace to an external host to see the full path.

        Returns:
            IP address to use as traceroute target.
        """
        if self._reference:
            return self._reference
        if self._dns_server and is_traceable(self._dns_server):
            _LOGGER.debug("Using DNS server as trace target: %s", self._dns_server)
            return self._dns_server

        _LOGGER.debug(
            "DNS server %s is not a public IPv4 address, using default trace target: %s",
            self._dns_server,
            DEFAULT_TRACE_TARGET,
        )
        return DEFAULT_TRACE_TARGET

    @property
    def _reference(self) -> str | None:
        """The internet reference to ping: a public IPv4 address, else none (ADR-014, ADR-015)."""
        reference = self.config.internet_reference
        return reference if reference and is_traceable(reference) else None

    async def _check_reference(self) -> ReferenceInfo | None:
        """Ping the internet reference like a hop; None when it is off or not a public IPv4 address."""
        reference = self._reference
        if reference is None:
            if self.config.internet_reference:
                _LOGGER.warning(
                    "Internet reference %r is not a public IPv4 address; not pinged", self.config.internet_reference
                )
            return None
        received, latency, jitter = await self._ping_target(reference)
        sent = self.config.ping_count
        return ReferenceInfo(reference, latency, jitter, loss_percent(sent, received), sent, received)

    async def run_diagnostics(self) -> NetworkDiagnosticsResult:
        """Run all network diagnostics.

        Returns:
            NetworkDiagnosticsResult with all metrics.
        """
        # The DNS server is read on the first poll, not in __init__ (no blocking I/O there)
        gateway_changed = await self._refresh_gateway()
        if self._dns_read_due(gateway_changed):
            await self._read_dns_server()
        await self._refresh_hops()

        # Look up hop hostnames on first run (or after a cache reset)
        if self._hop_ips and not self._hostnames_collected:
            await self._collect_hostnames()
            self._hostnames_collected = True

        # Detect host environment on first run
        if not self._host_environment:
            self._host_environment = await self._detect_host_environment()

        # Run checks in parallel
        gateway_task = self._check_gateway()
        known = any(self._hop_target(hop) for hop in range(1, NUM_HOPS + 1))
        hops_task = self._check_all_hops() if known else self._empty_hops()
        self.counts.dns_queries += 1
        dns_task = self._check_dns()

        results = await asyncio.gather(
            gateway_task, hops_task, dns_task, self._check_reference(), return_exceptions=True
        )

        # Handle gateway result
        if isinstance(results[0], BaseException):
            _LOGGER.debug("Gateway check failed: %s", results[0])
            gateway_result: dict[str, Any] = {
                "reachable": False,
                "latency_ms": None,
                "jitter_ms": None,
                "packets_sent": self.config.ping_count,
                "packets_received": 0,
            }
        else:
            gateway_result = results[0]

        # Handle hops result
        if isinstance(results[1], BaseException):
            _LOGGER.debug("Hops check failed: %s", results[1])
            hops_result: list[HopInfo] = []
        else:
            hops_result = results[1]

        # Handle DNS result
        if isinstance(results[2], BaseException):
            _LOGGER.debug("DNS check failed: %s", results[2])
            dns_result: dict[str, Any] = {"success": False, "latency_ms": None}
        else:
            dns_result = results[2]

        if isinstance(results[3], BaseException):
            _LOGGER.debug("Internet reference check failed: %s", results[3])
            reference_result: ReferenceInfo | None = None
        else:
            reference_result = results[3]

        gateway_jitter = gateway_result["jitter_ms"]

        packet_loss = loss_percent(gateway_result["packets_sent"], gateway_result["packets_received"])

        result = NetworkDiagnosticsResult(
            timestamp=time.time(),
            gateway_ip=self._gateway_ip,
            gateway_reachable=gateway_result["reachable"],
            gateway_latency_ms=gateway_result["latency_ms"],
            gateway_jitter_ms=gateway_jitter,
            packet_loss_percent=packet_loss,
            packets_sent=gateway_result["packets_sent"],
            packets_received=gateway_result["packets_received"],
            hops=hops_result,
            dns_server=self._dns_server or "unknown",
            dns_source=self._dns_source,
            dns_success=dns_result["success"],
            dns_latency_ms=dns_result["latency_ms"],
            host_environment=self._host_environment,
            trace_target=self._trace_target or DEFAULT_TRACE_TARGET,
            internet=reference_result,
        )

        # Log summary
        hop_summary = (
            ", ".join(
                f"hop{h.hop_number}={'up' if h.reachable else 'down'}({format_ms(h.latency_ms)})" for h in hops_result
            )
            if hops_result
            else "no hops detected"
        )

        _LOGGER.debug(
            "Network diagnostics: gateway=%s (%s), %s, jitter=%s, loss=%s, dns=%s",
            "up" if result.gateway_reachable else "down",
            format_ms(result.gateway_latency_ms),
            hop_summary,
            format_ms(result.gateway_jitter_ms),
            "n/a" if result.packet_loss_percent is None else f"{result.packet_loss_percent:.1f}%",
            format_ms(result.dns_latency_ms),
        )

        return result

    async def _empty_hops(self) -> list[HopInfo]:
        """Return empty hops list."""
        return []

    async def _refresh_gateway(self) -> bool:
        """Read the gateway (local and cheap) every poll; a new one means a new path, traced again."""
        gateway = await self._platform.default_gateway()
        if gateway == self._gateway_ip:
            return False
        if self._gateway_ip is None:
            _LOGGER.info("Gateway found: %s", gateway)
        elif gateway is None:
            _LOGGER.info("Gateway lost (was %s)", self._gateway_ip)
        else:
            _LOGGER.info("Gateway is now %s (was %s)", gateway, self._gateway_ip)
        self._gateway_ip = gateway
        self.reset_hops()
        return True

    def _dns_read_due(self, gateway_changed: bool) -> bool:
        """First poll; then, for auto only, a new gateway or PATH_RECHECK_S since the last read."""
        if not self._dns_server_resolved:
            return True
        if self.config.dns_server != DEFAULT_DNS_SERVER:
            return False
        return gateway_changed or self._last_dns_read is None or monotonic() - self._last_dns_read >= PATH_RECHECK_S

    async def _read_dns_server(self) -> None:
        """Read the DNS server to time; after the first read, only a server found changes it."""
        server, source = await self._resolve_dns_server()
        self._last_dns_read = monotonic()
        if not self._dns_server_resolved:
            if source == "fallback":
                _LOGGER.warning("Could not detect system DNS, falling back to %s", server)
            elif source == "host":
                _LOGGER.info("Using the host's DNS server %s", server)
            elif source == "system":
                _LOGGER.info("Using system DNS server: %s", server)
            self._dns_server_resolved = True
        elif source == "fallback" or server == self._dns_server:
            _LOGGER.debug("DNS server re-read: keeping %s", self._dns_server)
            return
        else:
            _LOGGER.info("DNS server is now %s (was %s)", server, self._dns_server)
        self._dns_server, self._dns_source = server, source
        self._trace_target = self._resolve_trace_target()

    async def _refresh_hops(self) -> None:
        """Trace while hops are missing (after a power cut the host often boots before the modem
        is ready), and once complete, again every PATH_RECHECK_S in case the ISP side changed.
        """
        if self._trace_due():  # a tunnel's default route can have no gateway, so trace without one
            self._update_hops(await self._detect_hops())

    def _trace_due(self) -> bool:
        """No trace yet for this gateway, or the retry or recheck interval since the last one."""
        interval = TRACE_RETRY_S if len(self._hop_ips) < NUM_HOPS else PATH_RECHECK_S
        return self._last_trace is None or monotonic() - self._last_trace >= interval

    async def _detect_hops(self) -> dict[int, str]:
        """Trace hops 1 to NUM_HOPS toward the trace target."""
        self.counts.traceroutes += 1
        self._last_trace = monotonic()
        return await self._platform.trace(self._trace_target or DEFAULT_TRACE_TARGET, NUM_HOPS)

    def _update_hops(self, hops: dict[int, str]) -> None:
        """Set each position to the router that answered there (ADR-021); log a change, not a trace.

        A position with no answer, or a failed trace, keeps its router.
        """
        target = self._trace_target or DEFAULT_TRACE_TARGET
        if not hops:
            if not self._hop_ips and not self._no_hops_logged:
                _LOGGER.warning("No hops detected toward %s; retrying every %d s", target, TRACE_RETRY_S)
                self._no_hops_logged = True
            else:
                _LOGGER.debug("No hops detected toward %s; keeping the known hops", target)
            return
        changed = {k: v for k, v in sorted(hops.items()) if self._hop_ips.get(k) != v}
        if not changed:
            _LOGGER.debug("Hops toward %s unchanged", target)
            return
        if self._hop_ips:
            _LOGGER.info(
                "Hops changed toward %s: %s",
                target,
                ", ".join(f"hop{k}={v} (was {self._hop_ips.get(k, 'none')})" for k, v in changed.items()),
            )
        else:
            _LOGGER.info(
                "Detected %d hops to %s: %s",
                len(hops),
                target,
                ", ".join(f"hop{k}={v}" for k, v in sorted(hops.items())),
            )
        self._hop_ips = {**self._hop_ips, **changed}
        self._hop_hostnames, self._hop_owners, self._hostnames_collected = {}, {}, False

    async def _check_all_hops(self) -> list[HopInfo]:
        """Ping all detected hops and collect latency info.

        Returns:
            List of HopInfo for each hop (always 3, with None for missing hops).
        """
        # Ping all detected hops in parallel
        tasks = []
        for hop_num in range(1, NUM_HOPS + 1):
            ip = self._hop_target(hop_num)
            if ip:
                tasks.append(self._check_single_hop(hop_num, ip))
            else:
                tasks.append(self._create_missing_hop(hop_num))

        results = await asyncio.gather(*tasks, return_exceptions=True)

        hops = []
        for i, result in enumerate(results):
            hop_num = i + 1
            if isinstance(result, BaseException):
                _LOGGER.debug("Hop %d check failed: %s", hop_num, result)
                hops.append(
                    HopInfo(
                        hop_number=hop_num,
                        ip=self._hop_target(hop_num),
                        latency_ms=None,
                        jitter_ms=None,
                        reachable=False,
                        hostname=self._hop_hostnames.get(hop_num),
                        **self._owner_fields(hop_num),
                    )
                )
            else:
                hops.append(result)

        return hops

    async def _create_missing_hop(self, hop_number: int) -> HopInfo:
        """Create a HopInfo for a hop that wasn't detected."""
        return HopInfo(
            hop_number=hop_number,
            ip=None,
            latency_ms=None,
            jitter_ms=None,
            packet_loss_percent=None,
            packets_sent=0,
            packets_received=0,
            reachable=False,
        )

    async def _check_single_hop(self, hop_number: int, ip: str) -> HopInfo:
        """Ping a single hop multiple times and return HopInfo.

        Args:
            hop_number: The hop number (1, 2, 3)
            ip: The IP address to ping.

        Returns:
            HopInfo with latency, jitter, packet loss, and reachability.
        """
        packets_sent = self.config.ping_count
        packets_received, avg_latency, jitter = await self._ping_target(ip)

        packet_loss = loss_percent(packets_sent, packets_received)

        return HopInfo(
            hop_number=hop_number,
            ip=ip,
            latency_ms=avg_latency,
            jitter_ms=jitter,
            packet_loss_percent=packet_loss,
            packets_sent=packets_sent,
            packets_received=packets_received,
            reachable=packets_received > 0,
            hostname=self._hop_hostnames.get(hop_number),
            **self._owner_fields(hop_number),
        )

    async def _check_gateway(self) -> dict[str, Any]:
        """Ping the gateway multiple times and collect metrics.

        Returns:
            Dict with reachable, latency_ms, packets_sent, packets_received.
        """
        gateway = self._gateway_target()
        if not gateway:
            return {
                "reachable": False,
                "latency_ms": None,
                "jitter_ms": None,
                "packets_sent": 0,
                "packets_received": 0,
            }

        packets_received, avg_latency, jitter = await self._ping_target(gateway)

        return {
            "reachable": packets_received > 0,
            "latency_ms": avg_latency,
            "jitter_ms": jitter,
            "packets_sent": self.config.ping_count,
            "packets_received": packets_received,
        }

    async def _ping_target(self, host: str) -> tuple[int, float | None, float | None]:
        """Send ping_count pings one after another; return (replies, mean RTT, jitter).

        Jitter is the mean absolute difference between consecutive round-trip
        times in this poll (ADR-009).
        """
        replies = 0
        rtts: list[float] = []
        for _ in range(self.config.ping_count):
            replied, rtt = await self._single_ping(host)
            if replied:
                replies += 1
                if rtt is not None:
                    rtts.append(rtt)
        mean = sum(rtts) / len(rtts) if rtts else None
        return replies, round_or_none(mean, MS_DECIMALS), round_or_none(consecutive_jitter(rtts), MS_DECIMALS)

    def _hop_target(self, hop: int) -> str | None:
        """A hop's address: the trace's, and for hop 1 without one the default route's gateway."""
        return self._hop_ips.get(hop) or (self._gateway_ip if hop == 1 else None)

    def _gateway_target(self) -> str | None:
        """What Gateway reachable pings: the default route's gateway, else the trace's first hop."""
        return self._gateway_ip or self._hop_ips.get(1)

    def speed_test_targets(self) -> Targets:
        """What a speed test pings: hops 1 to 3 as last detected, and the internet reference (ADR-017)."""
        return Targets(tuple(self._hop_target(hop) for hop in range(1, NUM_HOPS + 1)), self._reference)

    async def check_gateway(self) -> bool:
        """One ping to the gateway, between polls (ADR-012); False if there is none."""
        gateway = self._gateway_target()
        if not gateway:
            return False
        ok, _ = await self._single_ping(gateway)
        return ok

    async def check_internet(self) -> bool:
        """One ping to the internet reference, between polls (ADR-012, ADR-015); False when there is none."""
        if not self._reference:
            return False
        ok, _ = await self._single_ping(self._reference)
        return ok

    async def check_dns(self) -> bool:
        """One DNS query to the server under test, between polls (ADR-012)."""
        self.counts.dns_queries += 1
        return bool((await self._check_dns())["success"])

    async def _single_ping(self, host: str) -> tuple[bool, float | None]:
        """Ping once; return (reply received, round-trip ms or None if not reported)."""
        self.counts.pings += 1
        ping = await self._platform.ping(host, self.config.ping_timeout)
        if ping.timing is not None:  # timed by Core, so counted (ADR-019)
            self._readings_timed[ping.timing] += 1
        return ping.reached, ping.ms

    async def _check_dns(self) -> dict[str, Any]:
        """Time one query to the DNS server under test (dns_probe, R14)."""
        server = self._dns_server or FALLBACK_DNS_SERVER
        try:
            reply = await dns_probe.timed_query(server, self.config.dns_timeout)
        except (OSError, ValueError) as e:
            _LOGGER.debug("DNS probe to %s failed: %s", server, e)
            reply = None
        latency_ms = self._timed(reply)
        return {"success": latency_ms is not None, "latency_ms": round_or_none(latency_ms, MS_DECIMALS)}

    def _timed(self, reply: Reply | None) -> float | None:
        """A timed reading's round trip in ms, counting how it was timed; None without a reply."""
        if reply is None:
            return None
        self._readings_timed[reply.timing] += 1
        return reply.ms

    def reset_gateway(self) -> None:
        """Reset cached gateway to force re-detection.

        Call this if you suspect the network configuration has changed.
        """
        self._gateway_ip = None

    def reset_hops(self) -> None:
        """Reset cached hop information to force re-detection.

        Call this if you suspect the network configuration has changed.
        """
        self._hop_ips = {}
        self._last_trace = None
        self._no_hops_logged = False

    def detection_state(self) -> dict[str, Any]:
        """What has been detected and cached, for troubleshooting output."""
        return {
            "platform": self._platform.name,
            "gateway_detected": self._gateway_ip is not None,
            "hops_detected": len(self._hop_ips),
            "hostnames_collected": self._hostnames_collected,
            "trace_target": self._trace_target,
            "ping_method": self._platform.ping_method,
            "readings_timed": dict(self._readings_timed),
        }

    def reset_hostnames(self) -> None:
        """Clear cached hop hostnames, owners and host environment so all are re-detected."""
        self._hop_hostnames = {}
        self._hop_owners = {}
        self._hostnames_collected = False
        self._host_environment = None

    def reset_all(self) -> None:
        """Forget the gateway, hops, hostnames and DNS server, so the next poll detects all of them."""
        self.reset_gateway()
        self.reset_hops()
        self.reset_hostnames()
        self._dns_server_resolved = False

    # =========================================================================
    # Hop Hostnames
    # =========================================================================

    async def _collect_hostnames(self) -> None:
        """Look up reverse DNS names for all detected hops, in parallel."""
        hop_nums = list(self._hop_ips)
        self.counts.dns_queries += len(hop_nums)
        results = await asyncio.gather(
            *(self._reverse_dns_lookup(self._hop_ips[n]) for n in hop_nums),
            return_exceptions=True,
        )
        for hop_num, result in zip(hop_nums, results, strict=True):
            if isinstance(result, BaseException):
                _LOGGER.debug("Reverse DNS failed for hop %d: %s", hop_num, result)
            elif result:
                self._hop_hostnames[hop_num] = result
        if self.config.hop_ownership:
            await self._collect_owners()

    async def _collect_owners(self) -> None:
        """Look up who announces each public hop, through the DNS server under test."""
        server = self._dns_server or FALLBACK_DNS_SERVER
        hop_nums = list(self._hop_ips)
        results = await asyncio.gather(
            *(lookup_owner(self._hop_ips[n], server, self.config.dns_timeout) for n in hop_nums),
            return_exceptions=True,
        )
        for hop_num, result in zip(hop_nums, results, strict=True):
            # A public address costs one query, plus one for the AS name once an owner is found.
            if origin_query_name(self._hop_ips[hop_num]) is not None:
                self.counts.dns_queries += 1 + isinstance(result, HopOwner)
            if isinstance(result, BaseException):
                _LOGGER.debug("Owner lookup failed for hop %d: %s", hop_num, result)
            elif result:
                self._hop_owners[hop_num] = result

    def _owner_fields(self, hop_number: int) -> dict[str, Any]:
        """HopInfo fields for a hop's owner, empty when unknown."""
        owner = self._hop_owners.get(hop_number)
        return {"asn": owner.asn, "as_name": owner.name} if owner else {}

    async def _reverse_dns_lookup(self, ip: str) -> str | None:
        """Perform reverse DNS lookup for an IP address.

        Args:
            ip: The IP address to look up.

        Returns:
            Hostname if found, None otherwise.
        """
        try:
            loop = asyncio.get_event_loop()
            result = await asyncio.wait_for(
                loop.run_in_executor(None, socket.gethostbyaddr, ip),
                timeout=REVERSE_DNS_TIMEOUT_S,
            )
            hostname = result[0]
            if hostname == ip:
                # Some resolvers (Docker's among them) echo the address back
                return None
            _LOGGER.debug("Reverse DNS found a name for %s", ip)  # not the name: it can place the user
            return hostname
        except (socket.herror, socket.gaierror):
            # No reverse DNS entry
            return None
        except TimeoutError:
            _LOGGER.debug("Reverse DNS timeout for %s", ip)
            return None

    async def _detect_host_environment(self) -> HostEnvironment:
        """Detect the host environment (connection type, container)."""
        env = await self._platform.host_environment(self.config.chassis)
        _LOGGER.info(
            "Host environment: connection=%s, interface=%s, container=%s",
            env.connection_type,
            env.interface_name,
            env.container_type or "native",
        )
        return env
