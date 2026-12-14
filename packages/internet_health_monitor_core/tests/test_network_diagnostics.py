"""Tests for network diagnostics module."""

from __future__ import annotations

import logging
import socket
from unittest.mock import AsyncMock, Mock, patch

import pytest

from solentlabs.internet_health_monitor_core.bufferbloat import Targets
from solentlabs.internet_health_monitor_core.network_diagnostics import (
    HopInfo,
    NetworkDiagnostics,
    NetworkDiagnosticsConfig,
    NetworkDiagnosticsResult,
    consecutive_jitter,
    format_ms,
)
from solentlabs.internet_health_monitor_core.platforms.base import HostEnvironment, Ping
from solentlabs.internet_health_monitor_core.timed_exchange import Reply, Timing

# Round-trip times in sending order -> jitter: mean |difference| of consecutive
# samples (RFC 3550 consecutive form, Cloudflare's speed test; ADR-009).
# fmt: off

# DNS server -> trace target. IHM traces the IPv4 path (ADR-014), toward the DNS
# server only when it is a public IPv4 address, else the default target.
# fmt: off
TRACE_TARGET_CASES: list[tuple[str, str, str]] = [
    ("public IPv4 resolver",         "1.1.1.1",              "1.1.1.1"),
    ("private resolver",             "192.168.1.1",          "8.8.8.8"),
    ("shared ISP space (CGNAT)",     "100.64.0.53",          "8.8.8.8"),
    ("loopback (Docker's resolver)", "127.0.0.11",           "8.8.8.8"),
    ("IPv6 resolver",                "2606:4700:4700::1111", "8.8.8.8"),
]
# fmt: on

# Re-detection without a reset (a router or modem that came up after the host, a new router).
# First poll on one platform, then the platform changes and a later poll runs. A poll traces with
# or without a gateway (a tunnel's route has none); a changed gateway traces again at once.
# fmt: off
ALL_HOPS = {1: "192.168.1.1", 2: "10.0.0.1", 3: "198.51.100.1"}
REDETECT_CASES: list[tuple[str, dict, dict, float, int, str | None]] = [
    # (description,               first poll,                  then,                         s later, traces, gateway)
    ("gateway appears later",     {"gateway": None},           {"gateway": "192.168.1.1"},   60,   2, "192.168.1.1"),
    ("gateway changes",           {},                          {"gateway": "192.168.0.1"},   60,   2, "192.168.0.1"),
    ("gateway gone",              {},                          {"gateway": None},            60,   2, None),
    ("hops incomplete, too soon", {"hops": {1: "192.168.1.1"}}, {"hops": ALL_HOPS},          60,   1, "192.168.1.1"),
    ("hops incomplete, retried",  {"hops": {1: "192.168.1.1"}}, {"hops": ALL_HOPS},          600,  2, "192.168.1.1"),
    ("no hops, retried",          {"hops": {}},                {"hops": ALL_HOPS},           600,  2, "192.168.1.1"),
    ("complete hops, too soon",   {},                          {},                           3599, 1, "192.168.1.1"),
    ("complete hops, rechecked",  {},                          {},                           3600, 2, "192.168.1.1"),
]
# fmt: on

# Known hops, whether they answered the last poll, then what a later trace returns -> the
# hops IHM pings. Each trace sets a position to the router that answered there, whether or not
# the old one still answers pings (ADR-021). A position with no answer, or a failed trace,
# keeps its router.
# fmt: off
NEW_HOPS = {1: "192.168.1.1", 2: "10.0.0.2", 3: "198.51.100.2"}
GATEWAY_ONLY = {"192.168.1.1": 1.0}
HOP_2_NEW = {1: "192.168.1.1", 2: "10.0.0.2", 3: "198.51.100.1"}
HOP_UPDATE_CASES: list[tuple[str, dict[int, str], dict[str, float] | None, dict[int, str], dict[int, str]]] = [
    # (description,              known,              answering,    trace returns,                          hops after)
    ("rerouted, old silent",     ALL_HOPS,           GATEWAY_ONLY, NEW_HOPS,                               NEW_HOPS),
    ("rerouted, old answers",    ALL_HOPS,           None,         NEW_HOPS,                               NEW_HOPS),
    ("trace failed",             ALL_HOPS,           GATEWAY_ONLY, {},                                     ALL_HOPS),
    ("partial, same",            ALL_HOPS,           GATEWAY_ONLY, {1: "192.168.1.1", 3: "198.51.100.1"},  ALL_HOPS),
    ("partial, hop 2 changed",   ALL_HOPS,           None,         {1: "192.168.1.1", 2: "10.0.0.2"},      HOP_2_NEW),
    ("missing hop found",        {1: "192.168.1.1"}, None,         ALL_HOPS,                               ALL_HOPS),
]
# fmt: on

# What three traces return, 10 minutes or an hour apart -> the INFO and WARNING lines
# about hops. A line is logged when the hops change, not per trace (ARCHITECTURE.md § Logs).
# fmt: off
SILENT_2 = {1: "192.168.1.1", 3: "198.51.100.1"}
HOP_LOG_CASES: list[tuple[str, list[dict[int, str]], list[str]]] = [
    ("found once",         [ALL_HOPS, ALL_HOPS, ALL_HOPS],
     ["Detected 3 hops to 8.8.8.8: hop1=192.168.1.1, hop2=10.0.0.1, hop3=198.51.100.1"]),
    ("silent hop retried", [SILENT_2, SILENT_2, SILENT_2],
     ["Detected 2 hops to 8.8.8.8: hop1=192.168.1.1, hop3=198.51.100.1"]),
    ("never found",        [{}, {}, {}],
     ["No hops detected toward 8.8.8.8; retrying every 600 s"]),
    ("found after none",   [{}, {}, ALL_HOPS],
     ["No hops detected toward 8.8.8.8; retrying every 600 s",
      "Detected 3 hops to 8.8.8.8: hop1=192.168.1.1, hop2=10.0.0.1, hop3=198.51.100.1"]),
    ("path changed",       [ALL_HOPS, NEW_HOPS, NEW_HOPS],
     ["Detected 3 hops to 8.8.8.8: hop1=192.168.1.1, hop2=10.0.0.1, hop3=198.51.100.1",
      "Hops changed toward 8.8.8.8: hop2=10.0.0.2 (was 10.0.0.1), hop3=198.51.100.2 (was 198.51.100.1)"]),
    ("recheck failed",     [ALL_HOPS, {}, {}],
     ["Detected 3 hops to 8.8.8.8: hop1=192.168.1.1, hop2=10.0.0.1, hop3=198.51.100.1"]),
]
# fmt: on

# Auto DNS: the host's server is read again when the gateway changes or an hour on, so a
# new router or a DHCP change is followed; a failed re-read keeps the server; a chosen
# server is never re-read. (description, chosen, first read, later read, gateway then,
# seconds later, server timed, INFO line about the change or None)
# fmt: off
DNS_RECHECK_CASES: list[tuple[str, str, str | None, str | None, str, float, str, str | None]] = [
    ("DHCP change, hour on",  "auto",    "192.168.1.1", "192.168.86.1", "192.168.1.1",  3600, "192.168.86.1",
     "DNS server is now 192.168.86.1 (was 192.168.1.1)"),
    ("DHCP change, too soon", "auto",    "192.168.1.1", "192.168.86.1", "192.168.1.1",  60,   "192.168.1.1", None),
    ("new router",            "auto",    "192.168.1.1", "192.168.86.1", "192.168.86.1", 60,   "192.168.86.1",
     "DNS server is now 192.168.86.1 (was 192.168.1.1)"),
    ("re-read fails",         "auto",    "192.168.1.1", None,           "192.168.1.1",  3600, "192.168.1.1", None),
    ("unchanged",             "auto",    "192.168.1.1", "192.168.1.1",  "192.168.1.1",  3600, "192.168.1.1", None),
    ("chosen server",         "9.9.9.9", "192.168.1.1", "192.168.86.1", "192.168.86.1", 3600, "9.9.9.9", None),
]
# fmt: on

# Gateway on the first poll, then on the next -> the INFO line logged for the change (None: no line).
# fmt: off
GATEWAY_LOG_CASES: list[tuple[str, str | None, str | None, str | None]] = [
    ("found at start",  "192.168.1.1", "192.168.1.1", "Gateway found: 192.168.1.1"),
    ("found later",     None,          "192.168.1.1", "Gateway found: 192.168.1.1"),
    ("changed",         "192.168.1.1", "192.168.0.1", "Gateway is now 192.168.0.1 (was 192.168.1.1)"),
    ("lost",            "192.168.1.1", None,          "Gateway lost (was 192.168.1.1)"),
    ("none at start",   None,          None,          None),
]
# fmt: on


# Internet reference setting -> what one poll sends (ping_count 2 here). Gateway, hops and
# DNS always run (ADR-016); the reference alone can be turned off (ADR-015).
# fmt: off
SENT_CASES: list[tuple[str, str | None, tuple[int, int, int]]] = [
    # (description,   internet reference, (pings, traceroutes, DNS queries) in one poll)
    ("reference on",  "1.1.1.1",          (10, 1, 4)),  # 3 hop hostname lookups + 1 latency query
    ("reference off", None,               (8, 1, 4)),
]
# fmt: on

JITTER_CASES = [
    ("steady", [5.0, 5.0, 5.0], 0.0),
    ("one swing", [1.0, 3.0, 2.0], 1.5),
    ("order matters", [1.0, 2.0, 3.0], 1.0),  # same values, spread smaller than the swing above
    ("two samples", [10.0, 14.0], 4.0),
    ("one sample", [10.0], None),
    ("no replies", [], None),
]
# fmt: on


@pytest.mark.parametrize(("description", "rtts", "expected"), JITTER_CASES, ids=[c[0] for c in JITTER_CASES])
def test_consecutive_jitter(description: str, rtts: list[float], expected: float | None) -> None:
    """Jitter is the mean absolute change between consecutive round-trip times."""
    assert consecutive_jitter(rtts) == expected


# Log value -> text. A missing measurement shows as "n/a", never 0.0ms.
# fmt: off
FORMAT_MS_CASES = [
    ("value",   1.234, "1.2ms"),
    ("zero",    0.0,   "0.0ms"),
    ("missing", None,  "n/a"),
]

# gethostbyaddr result (or exception) -> hostname IHM keeps
REVERSE_DNS_CASES = [
    ("name found",           ("router.example.com", [], ["192.0.2.1"]), "router.example.com"),
    ("resolver echoes IP",   ("192.0.2.1", [], ["192.0.2.1"]),          None),
    ("no PTR record",        socket.herror(1, "Unknown host"),          None),
]
# fmt: on

# Reverse DNS result per hop -> cached hostnames. Lookups that find no name
# or raise are left out.
# fmt: off
HOSTNAME_CASES = [
    # (description, lookup results by IP, expected hostnames)
    ("names found", {"192.168.1.1": "router.lan", "198.51.100.1": "isp.example.net"},
     {1: "router.lan", 2: "isp.example.net"}),
    ("no PTR record", {"192.168.1.1": None, "198.51.100.1": "isp.example.net"},
     {2: "isp.example.net"}),
    ("lookup raises", {"192.168.1.1": OSError("boom"), "198.51.100.1": None}, {}),
]
# fmt: on


class TestNetworkDiagnosticsConfig:
    """Tests for NetworkDiagnosticsConfig."""

    def test_default_config(self):
        """Test default configuration values."""
        config = NetworkDiagnosticsConfig()
        assert config.ping_count == 3
        assert config.ping_timeout == 2
        assert config.dns_server == "auto"
        assert config.dns_timeout == 5

    def test_custom_config(self):
        """Test custom configuration values."""
        config = NetworkDiagnosticsConfig(
            ping_count=5,
            dns_server="8.8.8.8",
        )
        assert config.ping_count == 5
        assert config.dns_server == "8.8.8.8"


class TestNetworkDiagnostics:
    """Tests for NetworkDiagnostics class."""

    def test_init_default(self):
        """Test default initialization."""
        diag = NetworkDiagnostics()
        assert diag.config.ping_count == 3
        assert diag.config.dns_server == "auto"

    def test_init_with_overrides(self):
        """Test initialization with parameter overrides."""
        diag = NetworkDiagnostics(dns_server="8.8.8.8", ping_count=5)
        assert diag.config.dns_server == "8.8.8.8"
        assert diag.config.ping_count == 5

    def test_reset_gateway(self):
        """Test resetting cached gateway."""
        diag = NetworkDiagnostics()
        diag._gateway_ip = "192.168.1.1"

        diag.reset_gateway()
        assert diag._gateway_ip is None

    def test_reset_all(self):
        """Test resetting all cached data."""
        diag = NetworkDiagnostics()
        diag._gateway_ip = "192.168.1.1"
        diag._hop_ips = {1: "192.168.1.1", 2: "10.0.0.1"}
        diag._hostnames_collected = True

        diag.reset_all()
        assert diag._gateway_ip is None
        assert diag._hop_ips == {}
        assert diag._hostnames_collected is False


class TestNetworkDiagnosticsResult:
    """Tests for NetworkDiagnosticsResult."""

    def test_to_dict(self):
        """Test conversion to dictionary."""
        result = NetworkDiagnosticsResult(
            timestamp=1234567890.0,
            gateway_ip="192.168.1.1",
            gateway_reachable=True,
            gateway_latency_ms=5.5,
            gateway_jitter_ms=1.2,
            packet_loss_percent=0.0,
            packets_sent=3,
            packets_received=3,
            hops=[
                HopInfo(
                    hop_number=1,
                    ip="192.168.1.1",
                    latency_ms=1.0,
                    jitter_ms=0.2,
                    packet_loss_percent=0.0,
                    packets_sent=3,
                    packets_received=3,
                    reachable=True,
                ),
                HopInfo(
                    hop_number=2,
                    ip="10.0.0.1",
                    latency_ms=15.0,
                    jitter_ms=2.0,
                    packet_loss_percent=0.0,
                    packets_sent=3,
                    packets_received=3,
                    reachable=True,
                ),
                HopInfo(
                    hop_number=3,
                    ip="8.8.8.1",
                    latency_ms=20.0,
                    jitter_ms=1.5,
                    packet_loss_percent=0.0,
                    packets_sent=3,
                    packets_received=3,
                    reachable=True,
                ),
            ],
            dns_server="1.1.1.1",
            dns_success=True,
            dns_latency_ms=25.0,
            host_environment=HostEnvironment(connection_type="ethernet", interface_name="eth0"),
            trace_target="8.8.8.8",
        )

        data = result.to_dict()
        assert data["gateway_ip"] == "192.168.1.1"
        assert data["gateway_reachable"] is True
        assert data["gateway_latency_ms"] == 5.5
        assert data["dns_server"] == "1.1.1.1"
        assert len(data["hops"]) == 3
        assert data["trace_target"] == "8.8.8.8"


@pytest.mark.parametrize(
    ("description", "lookups", "expected"),
    HOSTNAME_CASES,
    ids=[c[0] for c in HOSTNAME_CASES],
)
@pytest.mark.asyncio
async def test_collect_hostnames(
    description: str, lookups: dict[str, str | None | Exception], expected: dict[int, str]
) -> None:
    """Hop hostnames come only from reverse DNS; failures leave no entry."""
    diag = NetworkDiagnostics()
    diag._hop_ips = {1: "192.168.1.1", 2: "198.51.100.1"}

    async def fake_lookup(ip: str) -> str | None:
        result = lookups[ip]
        if isinstance(result, Exception):
            raise result
        return result

    with patch.object(diag, "_reverse_dns_lookup", side_effect=fake_lookup):
        await diag._collect_hostnames()

    assert diag._hop_hostnames == expected


@pytest.mark.parametrize(("description", "value", "expected"), FORMAT_MS_CASES, ids=[c[0] for c in FORMAT_MS_CASES])
def test_format_ms(description: str, value: float | None, expected: str) -> None:
    """Summary log shows missing values as n/a."""
    assert format_ms(value) == expected


@pytest.mark.parametrize(
    ("description", "lookup", "expected"), REVERSE_DNS_CASES, ids=[c[0] for c in REVERSE_DNS_CASES]
)
async def test_reverse_dns_lookup(
    description: str,
    lookup: tuple[str, list[str], list[str]] | Exception,
    expected: str | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Only a real name counts; an echoed IP or a failed lookup gives None. The name is never logged."""
    target = "solentlabs.internet_health_monitor_core.network_diagnostics.socket.gethostbyaddr"
    mock = Mock(side_effect=lookup) if isinstance(lookup, Exception) else Mock(return_value=lookup)
    caplog.set_level(logging.DEBUG)
    with patch(target, mock):
        assert await NetworkDiagnostics()._reverse_dns_lookup("192.0.2.1") == expected
    assert "example.com" not in caplog.text  # a hop's name can place the user; logs reach diagnostics


class TestNetworkDiagnosticsAsync:
    """Async tests for NetworkDiagnostics."""

    @pytest.mark.asyncio
    async def test_check_gateway_counts_reply_without_rtt(self):
        """Packet loss counts replies even when their RTT can't be parsed."""
        diag = NetworkDiagnostics(ping_count=2)
        diag._gateway_ip = "192.168.1.1"

        with patch.object(diag, "_single_ping", AsyncMock(side_effect=[(True, None), (True, 4.0)])):
            result = await diag._check_gateway()
        assert result["packets_received"] == 2
        assert result["latency_ms"] == 4.0

    @pytest.mark.asyncio
    async def test_check_single_hop_counts_reply_without_rtt(self):
        """Hop packet loss counts replies even when their RTT can't be parsed."""
        diag = NetworkDiagnostics(ping_count=2)

        with patch.object(diag, "_single_ping", AsyncMock(side_effect=[(True, None), (True, 6.0)])):
            hop = await diag._check_single_hop(2, "203.0.113.1")
        assert hop.packets_received == 2
        assert hop.packet_loss_percent == 0
        assert hop.latency_ms == 6.0

    @pytest.mark.asyncio
    async def test_check_gateway_no_ip(self):
        """Test gateway check when no gateway detected."""
        diag = NetworkDiagnostics()
        diag._gateway_ip = None

        result = await diag._check_gateway()
        assert result["reachable"] is False
        assert result["packets_sent"] == 0


@pytest.mark.parametrize(("description", "dns", "expected"), TRACE_TARGET_CASES, ids=[c[0] for c in TRACE_TARGET_CASES])
def test_trace_target(description: str, dns: str, expected: str) -> None:
    """With no internet reference, hops are traced toward an external IPv4 host, so the whole IPv4 path is seen."""
    diag = NetworkDiagnostics(dns_server=dns)
    diag.config.internet_reference = None
    diag._dns_server = dns
    assert diag._resolve_trace_target() == expected


# Hop address -> address_type: what the address itself says about where the hop
# is (REFERENCES.md § R24), not a guess from the hop's position.
# fmt: off
ADDRESS_TYPE_CASES: list[tuple[str, str | None, str | None]] = [
    ("home router",           "192.168.1.1",   "private"),
    ("10/8",                  "10.0.0.1",      "private"),
    ("172.16/12",             "172.16.0.1",    "private"),
    ("ISP shared (CGNAT)",    "100.64.0.1",    "shared"),
    ("top of shared range",   "100.127.255.1", "shared"),
    ("public",                "198.51.100.1",  None),  # documentation range: not global
    ("public, global",        "8.8.8.8",       "public"),
    ("no address",            None,            None),
]
# fmt: on


@pytest.mark.parametrize(("description", "ip", "expected"), ADDRESS_TYPE_CASES, ids=[c[0] for c in ADDRESS_TYPE_CASES])
def test_address_type(description: str, ip: str | None, expected: str | None) -> None:
    """Each hop reports the kind of address it has, in every position."""
    for position in (1, 2, 3):
        hop = HopInfo(hop_number=position, ip=ip, latency_ms=None, reachable=False)
        assert hop.address_type == expected
        assert hop.to_dict()["address_type"] == expected


class TestHopInfo:
    """Tests for HopInfo dataclass."""

    def test_to_dict(self):
        """Test HopInfo to_dict method."""
        hop = HopInfo(hop_number=2, ip="10.0.0.1", latency_ms=15.0, jitter_ms=2.0, reachable=True)
        data = hop.to_dict()
        assert data["hop_number"] == 2
        assert data["ip"] == "10.0.0.1"
        assert data["latency_ms"] == 15.0
        assert data["jitter_ms"] == 2.0
        assert data["reachable"] is True
        assert "typical_location" not in data


class TestHostEnvironment:
    """Tests for HostEnvironment dataclass."""

    def test_default_values(self):
        """Test default values."""
        env = HostEnvironment()
        assert env.connection_type == "unknown"
        assert env.interface_name is None
        assert env.container_type is None

    def test_custom_values(self):
        """Test custom values."""
        env = HostEnvironment(
            connection_type="ethernet",
            interface_name="eth0",
            container_type="docker",
        )
        assert env.connection_type == "ethernet"
        assert env.interface_name == "eth0"
        assert env.container_type == "docker"

    def test_to_dict(self):
        """Test to_dict method."""
        env = HostEnvironment(connection_type="wifi", interface_name="wlan0")
        data = env.to_dict()
        assert data["connection_type"] == "wifi"
        assert data["interface_name"] == "wlan0"


class FakePlatform:
    """Scripted OS probes for whole-poll tests."""

    name = "fake"
    ping_method = "unprivileged_socket"

    def __init__(
        self,
        gateway: str | None = "192.168.1.1",
        hops: dict[int, str] | None = None,
        rtt: dict[str, float | None] | None = None,
        dns: str | None = "192.168.1.1",
    ) -> None:
        """Script the answers; hosts missing from rtt do not reply."""
        self.gateway = gateway
        self.hops = {1: "192.168.1.1", 2: "10.0.0.1", 3: "198.51.100.1"} if hops is None else hops
        self.rtt = {"192.168.1.1": 1.0, "10.0.0.1": 8.0, "198.51.100.1": 12.0} if rtt is None else rtt
        self.dns = dns
        self.trace_calls = 0
        self.ping_calls = 0

    async def default_gateway(self) -> str | None:
        """Return the scripted gateway."""
        return self.gateway

    async def system_dns(self) -> str | None:
        """Return the scripted DNS server."""
        return self.dns

    async def ping(self, host: str, timeout_s: int) -> Ping:
        """Reply with the scripted RTT, kernel-timed, or not at all."""
        self.ping_calls += 1
        return Ping(True, self.rtt[host], "driver") if host in self.rtt else Ping(False, None, None)

    async def trace(self, target: str, max_hops: int) -> dict[int, str]:
        """Return the scripted hops."""
        self.trace_calls += 1
        return self.hops

    async def host_environment(self, chassis: str | None = None) -> HostEnvironment:
        """Return a fixed environment."""
        return HostEnvironment(connection_type="ethernet", interface_name="eth0")

    def missing_tools(self) -> list[str]:
        """Nothing missing."""
        return []

    def missing_optional_tools(self) -> list[str]:
        """Nothing missing."""
        return []


# Scripted platform -> what one poll reports
# fmt: off
POLL_CASES = [
    # (description, platform kwargs, gateway reachable, hop latencies, gateway loss %)
    ("all answer",        {},                                        True,  [1.0, 8.0, 12.0], 0.0),
    ("hop 3 silent",      {"rtt": {"192.168.1.1": 1.0, "10.0.0.1": 8.0}},
                                                                     True,  [1.0, 8.0, None], 0.0),
    ("gateway down",      {"rtt": {}},                               False, [None, None, None], 100.0),
    ("only hop 1 traced", {"hops": {1: "192.168.1.1"}},              True,  [1.0, None, None], 0.0),
    ("no gateway in route", {"gateway": None},                       True,  [1.0, 8.0, 12.0], 0.0),
    ("nothing detected",  {"gateway": None, "hops": {}},             False, [], None),
]
# fmt: on

# The default route's gateway and what the trace found -> hop 1 and what Gateway reachable pings.
# Hop 1 is the trace's first hop, else the gateway; the gateway check pings the gateway, else the
# trace's first hop. Policy routing (wg-quick, a Tailscale exit node) sends traffic past the main
# table's gateway, so the trace's hop 1 can differ from it; a tunnel's route can have no gateway.
# fmt: off
TUNNEL = {1: "10.8.0.1", 2: "10.0.0.1", 3: "198.51.100.1"}
TUNNEL_RTT = {"192.168.1.1": 1.0, "10.8.0.1": 5.0, "10.0.0.1": 8.0, "198.51.100.1": 12.0}
TUNNEL_PATH = {"hops": TUNNEL, "rtt": TUNNEL_RTT}
# A tunnel endpoint that answers no trace: hops 2 and 3 are known, hop 1 is not.
SILENT_HOP_1 = {"gateway": None, "hops": {2: "10.0.0.1", 3: "198.51.100.1"}, "rtt": TUNNEL_RTT}
HOP_ONE_CASES: list[tuple[str, dict, str | None, float | None, bool, float | None, float | None]] = [
    # (description,          platform kwargs,                  hop 1,         hop 1 ms, reachable, gateway ms, hop 2 ms)
    ("traced, same router",  {},                               "192.168.1.1", 1.0,      True,      1.0,        8.0),
    ("no trace",             {"hops": {}},                     "192.168.1.1", 1.0,      True,      1.0,        None),
    ("policy routing",       TUNNEL_PATH,                      "10.8.0.1",    5.0,      True,      1.0,        8.0),
    ("tunnel, no gateway",   {"gateway": None, **TUNNEL_PATH}, "10.8.0.1",    5.0,      True,      5.0,        8.0),
    ("tunnel, hop 1 silent", SILENT_HOP_1,                     None,          None,     False,     None,       8.0),
    ("nothing detected",     {"gateway": None, "hops": {}},    None,          None,     False,     None,       None),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "kwargs", "hop_1", "hop_1_ms", "reachable", "gateway_ms", "hop_2_ms"),
    HOP_ONE_CASES,
    ids=[c[0] for c in HOP_ONE_CASES],
)
async def test_hop_one_and_gateway_fall_back(
    description: str,
    kwargs: dict,
    hop_1: str | None,
    hop_1_ms: float | None,
    reachable: bool,
    gateway_ms: float | None,
    hop_2_ms: float | None,
) -> None:
    """Hop 1 and the gateway check fall back to each other's address; every known hop is pinged."""
    diag = _diag(**kwargs)
    result = await diag.run_diagnostics()
    first = result.get_hop(1)
    assert (first.ip if first else None, first.latency_ms if first else None) == (hop_1, hop_1_ms)
    assert (result.gateway_reachable, result.gateway_latency_ms) == (reachable, gateway_ms)
    second = result.get_hop(2)
    assert (second.latency_ms if second else None) == hop_2_ms
    assert diag.speed_test_targets().hops[0] == hop_1
    assert await diag.check_gateway() is reachable


def _diag(**kwargs: object) -> NetworkDiagnostics:
    """NetworkDiagnostics on a fake platform, with DNS timing stubbed out."""
    diag = NetworkDiagnostics(ping_count=2, platform=FakePlatform(**kwargs))  # type: ignore[arg-type]
    diag._check_dns = AsyncMock(return_value={"success": True, "latency_ms": 20.0})  # type: ignore[method-assign]
    diag._reverse_dns_lookup = AsyncMock(return_value=None)  # type: ignore[method-assign]
    return diag


@pytest.mark.parametrize(
    ("description", "kwargs", "reachable", "hop_latencies", "loss"), POLL_CASES, ids=[c[0] for c in POLL_CASES]
)
async def test_poll(
    description: str, kwargs: dict, reachable: bool, hop_latencies: list[float | None], loss: float | None
) -> None:
    """One poll reports each target's own measurement; missing ones are None."""
    result = await _diag(**kwargs).run_diagnostics()

    assert result.gateway_reachable is reachable
    assert [h.latency_ms for h in result.hops] == hop_latencies
    assert result.packet_loss_percent == loss
    assert result.dns_latency_ms == 20.0
    assert result.host_environment is not None
    assert result.host_environment.interface_name == "eth0"


async def test_detection_is_cached_until_reset() -> None:
    """Hops are traced once, then again only after a cache reset."""
    diag = _diag()
    platform = diag._platform
    await diag.run_diagnostics()
    await diag.run_diagnostics()
    assert platform.trace_calls == 1  # type: ignore[attr-defined]

    diag.reset_all()
    await diag.run_diagnostics()
    assert platform.trace_calls == 2  # type: ignore[attr-defined]


async def test_jitter_from_one_poll() -> None:
    """Jitter comes from the poll's own consecutive pings; no history is needed."""
    diag = _diag()
    diag._gateway_ip = "192.168.1.1"
    diag.config.ping_count = 3
    rtts = iter([1.0, 3.0, 2.0])
    diag._single_ping = AsyncMock(side_effect=lambda host: (True, next(rtts)))  # type: ignore[method-assign]
    result = await diag._check_gateway()
    assert result["jitter_ms"] == 1.5  # (|3-1| + |2-3|) / 2


# Round-trip times -> (mean, jitter, loss %) as reported: latency and jitter to
# 0.001 ms, loss to 0.1 %, so float noise never reaches entities or diagnostics.
# fmt: off
PRECISION_CASES: list[tuple[str, list[float | None], tuple[float | None, float | None, float]]] = [
    # (description,          RTTs (None: no reply),     (mean,    jitter, loss))
    ("float noise trimmed",   [0.733, 0.8291, 0.733],    (0.765,   0.096,  0.0)),
    ("thirds",                [1.0, 2.0, 2.0],           (1.667,   0.5,    0.0)),
    ("one of three lost",     [7.4973, None, 8.1873],    (7.842,   0.69,   33.3)),
]
# fmt: on


@pytest.mark.parametrize(("description", "rtts", "expected"), PRECISION_CASES, ids=[c[0] for c in PRECISION_CASES])
async def test_reported_precision(
    description: str, rtts: list[float | None], expected: tuple[float | None, float | None, float]
) -> None:
    """Hop latency, jitter and loss are rounded where Core produces them."""
    diag = _diag()
    diag.config.ping_count = len(rtts)
    replies = iter(rtts)

    def ping(host: str) -> tuple[bool, float | None]:
        rtt = next(replies)
        return rtt is not None, rtt

    diag._single_ping = AsyncMock(side_effect=ping)  # type: ignore[method-assign]
    hop = await diag._check_single_hop(2, "10.0.0.1")
    assert (hop.latency_ms, hop.jitter_ms, hop.packet_loss_percent) == expected


async def test_gateway_loss_precision() -> None:
    """Gateway loss is rounded to 0.1 % like each hop's."""
    diag = _diag(gateway="192.168.0.1")
    diag.config.ping_count = 3
    replies = iter([True, False, False])

    def ping(host: str) -> tuple[bool, float | None]:
        return (next(replies), 1.0) if host == "192.168.0.1" else (True, 1.0)

    diag._single_ping = AsyncMock(side_effect=ping)  # type: ignore[method-assign]
    result = await diag.run_diagnostics()
    assert result.packet_loss_percent == 66.7


# Internet reference setting -> what the poll reports for it (ADR-015). Hosts the
# fake platform knows answer; 1.1.1.1 is scripted to answer here.
# fmt: off
REFERENCE_CASES: list[tuple[str, dict[str, object], dict[str, object] | None]] = [
    # (description,          config,                              reported reference)
    ("default, Cloudflare",  {},                                  {"ip": "1.1.1.1", "latency_ms": 15.0,
                                                                   "packet_loss_percent": 0.0, "reachable": True}),
    ("chosen provider",      {"internet_reference": "9.9.9.9"},   {"ip": "9.9.9.9", "latency_ms": None,
                                                                   "packet_loss_percent": 100.0, "reachable": False}),
    ("off",                  {"internet_reference": None},        None),
    ("private address",      {"internet_reference": "192.168.1.1"}, None),
    ("not an address",       {"internet_reference": "--help"},    None),
]
# fmt: on


@pytest.mark.parametrize(("description", "config", "expected"), REFERENCE_CASES, ids=[c[0] for c in REFERENCE_CASES])
async def test_internet_reference(description: str, config: dict[str, object], expected: dict | None) -> None:
    """The reference is pinged like a hop; only a public IPv4 address is used."""
    diag = _diag(rtt={"192.168.1.1": 1.0, "10.0.0.1": 8.0, "198.51.100.1": 12.0, "1.1.1.1": 15.0})
    for key, value in config.items():
        setattr(diag.config, key, value)
    result = await diag.run_diagnostics()
    if expected is None:
        assert result.internet is None
        assert result.to_dict()["internet"] is None
        return
    assert result.internet is not None
    reported = result.internet.to_dict()
    assert {k: reported[k] for k in expected} == expected
    assert (reported["packets_sent"], reported["address_type"]) == (2, "public")


# Internet reference and DNS server -> trace target: the reference when set (ADR-015).
# fmt: off
REFERENCE_TRACE_CASES: list[tuple[str, str | None, str, str]] = [
    ("reference set",           "1.1.1.1", "9.9.9.9",     "1.1.1.1"),
    ("off, public DNS",         None,      "9.9.9.9",     "9.9.9.9"),
    ("off, private DNS",        None,      "192.168.1.1", "8.8.8.8"),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "reference", "dns", "expected"), REFERENCE_TRACE_CASES, ids=[c[0] for c in REFERENCE_TRACE_CASES]
)
def test_trace_target_prefers_reference(description: str, reference: str | None, dns: str, expected: str) -> None:
    """Hops are traced toward the internet reference when there is one."""
    diag = NetworkDiagnostics(dns_server=dns)
    diag.config.internet_reference = reference
    diag._dns_server = dns
    assert diag._resolve_trace_target() == expected


# DNS setting -> server timed and where it came from, reported beside it so a
# local relay (127.0.0.53, Docker's 127.0.0.11) can be recognized and replaced.
# fmt: off
DNS_SOURCE_CASES: list[tuple[str, str, str | None, str | None, tuple[str, str]]] = [
    # (description,           dns_server,  dns_source, system DNS,    (server,        source))
    ("auto, system resolver", "auto",      None,       "127.0.0.53",  ("127.0.0.53",  "system")),
    ("auto, none detected",   "auto",      None,       None,          ("1.1.1.1",     "fallback")),
    ("chosen server",         "9.9.9.9",   None,       "127.0.0.53",  ("9.9.9.9",     "chosen")),
    ("host's, from caller",   "192.168.1.1", "host",   "127.0.0.53",  ("192.168.1.1", "host")),
    ("not an address",        "dns.example.com", None, "127.0.0.53",  ("1.1.1.1",     "fallback")),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "server", "source", "system", "expected"), DNS_SOURCE_CASES, ids=[c[0] for c in DNS_SOURCE_CASES]
)
async def test_dns_source_reported(
    description: str, server: str, source: str | None, system: str | None, expected: tuple[str, str]
) -> None:
    """Each poll reports the server timed and where it came from."""
    diag = _diag(dns=system)
    diag.config.dns_server = server
    diag.config.dns_source = source  # type: ignore[assignment]
    result = await diag.run_diagnostics()
    assert (result.dns_server, result.dns_source) == expected
    assert result.to_dict()["dns_source"] == expected[1]


async def test_auto_dns_falls_back_when_undetected() -> None:
    """With no system DNS found, the fallback server is used and traced toward."""
    diag = _diag(dns=None)
    result = await diag.run_diagnostics()
    assert result.dns_server == "1.1.1.1"
    assert result.trace_target == "1.1.1.1"


def _answered(ms: float, timing: Timing) -> dict[str, Reply]:
    """The probe returns a reply ms long, timed this way."""
    return {"return_value": Reply(b"", ms, timing)}


OK = {"success": True, "latency_ms": 23.5}
ROUNDED = {"success": True, "latency_ms": 44.387}
FAILED = {"success": False, "latency_ms": None}

# DNS probe outcome -> DNS check result, and the reading counted by how it was timed (ADR-019)
# fmt: off
DNS_CHECK_CASES = [
    ("driver stamps",       _answered(23.5, "driver"),                OK,      "driver"),
    ("scheduler stamp",     _answered(23.5, "scheduler"),             OK,      "scheduler"),
    ("thread clock",        _answered(23.5, "clock"),                 OK,      "clock"),
    ("rounded to 0.001 ms", _answered(44.38658998697065, "driver"),   ROUNDED, "driver"),
    ("no answer",           {"return_value": None},                   FAILED,  None),
    ("socket error",        {"side_effect": OSError("unreachable")},  FAILED,  None),
    ("bad server",          {"side_effect": ValueError("not an IP")}, FAILED,  None),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "probe", "expected", "timed"), DNS_CHECK_CASES, ids=[c[0] for c in DNS_CHECK_CASES]
)
async def test_check_dns(description: str, probe: dict, expected: dict, timed: str | None) -> None:
    """DNS latency is one timed query to the server under test, on every OS; its timing is counted."""
    diag = NetworkDiagnostics(dns_server="1.1.1.1", platform=FakePlatform())  # type: ignore[arg-type]
    diag._dns_server = "1.1.1.1"
    with patch(
        "solentlabs.internet_health_monitor_core.network_diagnostics.dns_probe.timed_query", AsyncMock(**probe)
    ) as query:
        assert await diag._check_dns() == expected
    assert query.await_args is not None
    assert query.await_args.args[0] == "1.1.1.1"
    counted = {"driver": 0, "scheduler": 0, "clock": 0} | ({timed: 1} if timed else {})
    assert diag.detection_state()["readings_timed"] == counted


# hop_ownership setting -> lookups made and owner fields on hop 3
# fmt: off
OWNERSHIP_CASES = [
    ("off by default", False, 0, (None, None)),
    ("on",             True,  3, (64500, "EXAMPLE-NET")),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "enabled", "lookups", "hop3_owner"), OWNERSHIP_CASES, ids=[c[0] for c in OWNERSHIP_CASES]
)
async def test_hop_ownership_opt_in(
    description: str, enabled: bool, lookups: int, hop3_owner: tuple[int | None, str | None]
) -> None:
    """Owners are looked up only when enabled, once per detection, via the DNS server under test."""
    from solentlabs.internet_health_monitor_core.hop_owner import HopOwner

    async def fake_lookup(ip: str, server: str, timeout_s: float) -> HopOwner | None:
        assert server == "192.168.1.1"
        return HopOwner(64500, "EXAMPLE-NET") if ip == "198.51.100.1" else None

    diag = _diag()
    diag.config.hop_ownership = enabled
    with patch(
        "solentlabs.internet_health_monitor_core.network_diagnostics.lookup_owner", side_effect=fake_lookup
    ) as lookup:
        await diag.run_diagnostics()
        result = await diag.run_diagnostics()

    assert lookup.call_count == lookups
    hop3 = result.get_hop(3)
    assert hop3 is not None
    assert (hop3.asn, hop3.as_name) == hop3_owner
    assert hop3.to_dict()["asn"] == hop3_owner[0]


async def test_owner_lookup_error_leaves_hop_unowned() -> None:
    """A failing lookup never breaks the poll."""
    diag = _diag()
    diag.config.hop_ownership = True
    with patch("solentlabs.internet_health_monitor_core.network_diagnostics.lookup_owner", side_effect=OSError("down")):
        result = await diag.run_diagnostics()
    assert all(h.asn is None for h in result.hops)


async def test_detection_state_reports_cache() -> None:
    """detection_state shows what a poll detected, for the diagnostics download."""
    diag = _diag()
    await diag.run_diagnostics()
    state = diag.detection_state()
    assert state["platform"] == "fake"
    assert (state["gateway_detected"], state["hops_detected"]) == (True, 3)
    assert state["trace_target"] == "1.1.1.1"  # the default internet reference (ADR-015)
    assert state["ping_method"] == "unprivileged_socket"


async def test_counts_pings_by_timing() -> None:
    """Each ping Core timed is counted by how; one the ping command or Windows timed is not (ADR-019)."""
    diag = _diag()
    platform = diag.platform
    assert isinstance(platform, FakePlatform)
    await diag.run_diagnostics()
    answered = platform.ping_calls - diag.config.ping_count  # every host answers but the reference
    assert diag.detection_state()["readings_timed"]["driver"] == answered
    by_command = AsyncMock(return_value=Ping(True, 2.0, None))
    with patch.object(platform, "ping", by_command):
        assert await diag._single_ping("192.168.1.1") == (True, 2.0)
    assert diag.detection_state()["readings_timed"]["driver"] == answered


async def test_counts_what_was_sent() -> None:
    """counts records every ping, traceroute and DNS query actually sent, across polls (usage totals)."""
    from solentlabs.internet_health_monitor_core.hop_owner import HopOwner

    async def fake_lookup(ip: str, server: str, timeout_s: float) -> HopOwner | None:
        return HopOwner(64500, "EXAMPLE-NET") if ip == "198.51.100.1" else None

    diag = _diag()
    diag.config.hop_ownership = True
    platform = diag._platform
    # Documentation addresses are not public, so treat hop 3 as public here (REFERENCES.md § R12).
    public = {"198.51.100.1": "1.100.51.198.origin.asn.cymru.com"}
    with (
        patch("solentlabs.internet_health_monitor_core.network_diagnostics.lookup_owner", side_effect=fake_lookup),
        patch("solentlabs.internet_health_monitor_core.network_diagnostics.origin_query_name", public.get),
    ):
        await diag.run_diagnostics()
        await diag.run_diagnostics()
    counts = diag.counts
    assert counts.pings == platform.ping_calls > 0  # type: ignore[attr-defined]
    assert counts.traceroutes == platform.trace_calls == 1  # type: ignore[attr-defined]
    # 2 latency probes, 3 reverse lookups (once, at detection), ownership: hop 3 is public
    # and owned (origin + AS name = 2 queries); hops 1 and 2 are private (none sent).
    assert counts.dns_queries == 2 + 3 + 2
    assert counts.to_dict() == {"pings": counts.pings, "traceroutes": 1, "dns_queries": 7}


# ┌──────────────────────────────────────┬──────────────────┬────────────┬────────────────────────────────────┐
# │ platform                             │ gateway check    │ pings sent │ description                        │
# ├──────────────────────────────────────┼──────────────────┼────────────┼────────────────────────────────────┤
# │ gateway answers                      │ True             │ 1          │ one ping, not ping_count           │
# │ gateway silent                       │ False            │ 1          │                                    │
# │ no gateway, trace's hop 1 answers    │ True             │ 1          │ a tunnel's route has no gateway    │
# │ nothing detected                     │ False            │ 0          │ nothing to ping                    │
# └──────────────────────────────────────┴──────────────────┴────────────┴────────────────────────────────────┘
# fmt: off
QUICK_GATEWAY_CASES: list[tuple[dict, bool, int, str]] = [
    ({},                  True,  1, "answers"),
    ({"rtt": {}},         False, 1, "silent"),
    ({"gateway": None},   True,  1, "no gateway, trace's hop 1"),
    ({"gateway": None, "hops": {}}, False, 0, "nothing detected"),
]
# fmt: on


@pytest.mark.parametrize("kwargs,expected,pings,desc", QUICK_GATEWAY_CASES, ids=[c[3] for c in QUICK_GATEWAY_CASES])
async def test_quick_gateway_check(kwargs: dict, expected: bool, pings: int, desc: str) -> None:
    """The between-poll gateway check is one ping to the detected gateway (ADR-012)."""
    diag = _diag(**kwargs)
    await diag.run_diagnostics()
    before = diag.counts.pings
    assert await diag.check_gateway() is expected
    assert diag.counts.pings - before == pings


# Internet reference -> the between-poll internet check (ADR-012, ADR-015)
# fmt: off
QUICK_INTERNET_CASES: list[tuple[str, str | None, dict[str, float], bool, int]] = [
    # (description,   reference,  answering hosts,     result, pings)
    ("answers",       "1.1.1.1",  {"1.1.1.1": 15.0},   True,   1),
    ("silent",        "1.1.1.1",  {},                  False,  1),
    ("off",           None,       {"1.1.1.1": 15.0},   False,  0),
    ("not public",    "10.0.0.1", {"10.0.0.1": 8.0},   False,  0),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "reference", "rtt", "expected", "pings"),
    QUICK_INTERNET_CASES,
    ids=[c[0] for c in QUICK_INTERNET_CASES],
)
async def test_quick_internet_check(
    description: str, reference: str | None, rtt: dict[str, float], expected: bool, pings: int
) -> None:
    """The between-poll internet check is one ping to the internet reference; none when it is off."""
    diag = _diag(rtt=rtt)
    diag.config.internet_reference = reference
    assert await diag.check_internet() is expected
    assert diag.counts.pings == pings
    assert diag.counts.dns_queries == 0


# Detected hops and the reference setting -> what a speed test pings (ADR-017)
# fmt: off
SPEED_TARGET_CASES: list[tuple[str, dict[int, str] | None, str | None, Targets]] = [
    ("three hops",     None,               "1.1.1.1", Targets(("192.168.1.1", "10.0.0.1", "198.51.100.1"), "1.1.1.1")),
    ("one hop",        {1: "192.168.1.1"}, "1.1.1.1", Targets(("192.168.1.1", None, None), "1.1.1.1")),
    ("reference off",  None,               None,      Targets(("192.168.1.1", "10.0.0.1", "198.51.100.1"), None)),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "hops", "reference", "expected"), SPEED_TARGET_CASES, ids=[c[0] for c in SPEED_TARGET_CASES]
)
async def test_speed_test_targets(
    description: str, hops: dict[int, str] | None, reference: str | None, expected: Targets
) -> None:
    """A speed test pings hops 1 to 3 as the last poll found them, and the internet reference when set."""
    diag = _diag(hops=hops)
    diag.config.internet_reference = reference
    await diag.run_diagnostics()
    assert diag.speed_test_targets() == expected


async def test_quick_dns_check() -> None:
    """The between-poll DNS check is one DNS query, counted."""
    diag = _diag()
    assert await diag.check_dns() is True
    diag._check_dns = AsyncMock(return_value={"success": False, "latency_ms": None})  # type: ignore[method-assign]
    assert await diag.check_dns() is False
    assert (diag.counts.dns_queries, diag.counts.pings) == (2, 0)


@pytest.mark.parametrize(
    ("description", "first", "then", "later", "traces", "gateway"), REDETECT_CASES, ids=[c[0] for c in REDETECT_CASES]
)
async def test_redetects_without_reset(
    description: str, first: dict, then: dict, later: float, traces: int, gateway: str | None
) -> None:
    """The gateway is read every poll and a changed one re-traces; missing hops are re-traced every TRACE_RETRY_S."""
    diag = _diag(**first)
    platform = diag._platform
    clock = "solentlabs.internet_health_monitor_core.network_diagnostics.monotonic"
    with patch(clock, return_value=1000.0):
        await diag.run_diagnostics()
    for key, value in then.items():
        setattr(platform, key, value)
    with patch(clock, return_value=1000.0 + later):
        result = await diag.run_diagnostics()
    assert platform.trace_calls == traces  # type: ignore[attr-defined]
    assert result.gateway_ip == gateway


@pytest.mark.parametrize(
    ("description", "first", "then", "expected"), GATEWAY_LOG_CASES, ids=[c[0] for c in GATEWAY_LOG_CASES]
)
async def test_gateway_log_line(
    description: str, first: str | None, then: str | None, expected: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    """The first gateway reads as found, a different one as a change, none after one as lost."""
    diag = _diag(gateway=first)
    caplog.set_level(logging.INFO)
    await diag.run_diagnostics()
    diag._platform.gateway = then  # type: ignore[attr-defined]
    await diag.run_diagnostics()
    lines = [m for m in caplog.messages if m.startswith("Gateway")]
    assert lines[-1:] == ([expected] if expected else [])


@pytest.mark.parametrize(("description", "reference", "sent"), SENT_CASES, ids=[c[0] for c in SENT_CASES])
async def test_what_one_poll_sends(description: str, reference: str | None, sent: tuple[int, int, int]) -> None:
    """One poll pings the gateway, the hops and the reference when set, traces once and queries DNS."""
    diag = _diag()
    diag.config.internet_reference = reference
    platform = diag._platform
    await diag.run_diagnostics()
    assert (platform.ping_calls, platform.trace_calls, diag.counts.dns_queries) == sent  # type: ignore[attr-defined]


def _hops(result: NetworkDiagnosticsResult) -> dict[int, str]:
    """The hop addresses one poll pinged."""
    return {h.hop_number: h.ip for h in result.hops if h.ip}


@pytest.mark.parametrize(
    ("description", "known", "answering", "traced", "expected"),
    HOP_UPDATE_CASES,
    ids=[c[0] for c in HOP_UPDATE_CASES],
)
async def test_hops_follow_a_changed_path(
    description: str,
    known: dict[int, str],
    answering: dict[str, float] | None,
    traced: dict[int, str],
    expected: dict[int, str],
) -> None:
    """Known hops are traced again later; each position takes the router that answered there (ADR-021)."""
    diag = _diag(hops=known, rtt=answering)
    clock = "solentlabs.internet_health_monitor_core.network_diagnostics.monotonic"
    with patch(clock, return_value=1000.0):
        await diag.run_diagnostics()
    diag._platform.hops = traced  # type: ignore[attr-defined]
    with patch(clock, return_value=1000.0 + 3600):
        result = await diag.run_diagnostics()
    assert _hops(result) == expected


@pytest.mark.parametrize(("description", "traces", "expected"), HOP_LOG_CASES, ids=[c[0] for c in HOP_LOG_CASES])
async def test_hop_lines_logged_on_change(
    description: str, traces: list[dict[int, str]], expected: list[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Retries and hourly re-traces log only when the hops change, and a failure once."""
    diag = _diag(dns="192.168.1.1", rtt=GATEWAY_ONLY)  # hops past the gateway silent, so a change is taken
    diag.config.internet_reference = None  # trace toward the default target
    caplog.set_level(logging.INFO)
    clock = "solentlabs.internet_health_monitor_core.network_diagnostics.monotonic"
    for poll, traced in enumerate(traces):
        diag._platform.hops = traced  # type: ignore[attr-defined]
        with patch(clock, return_value=1000.0 + poll * 3600):
            await diag.run_diagnostics()
    assert diag._platform.trace_calls == len(traces)  # type: ignore[attr-defined]
    hop_lines = ("Detected", "Hops changed", "No hops")
    assert [r.getMessage() for r in caplog.records if r.getMessage().startswith(hop_lines)] == expected


@pytest.mark.parametrize(
    ("description", "chosen", "first", "then", "gateway", "later", "expected", "line"),
    DNS_RECHECK_CASES,
    ids=[c[0] for c in DNS_RECHECK_CASES],
)
async def test_dns_server_follows_the_host(
    description: str,
    chosen: str,
    first: str | None,
    then: str | None,
    gateway: str,
    later: float,
    expected: str,
    line: str | None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Auto re-reads the host's DNS server on a new gateway or an hour on, and logs a change once."""
    diag = _diag(dns=first)
    diag.config.dns_server = chosen
    caplog.set_level(logging.INFO)
    clock = "solentlabs.internet_health_monitor_core.network_diagnostics.monotonic"
    with patch(clock, return_value=1000.0):
        await diag.run_diagnostics()
    diag._platform.dns = then  # type: ignore[attr-defined]
    diag._platform.gateway = gateway  # type: ignore[attr-defined]
    with patch(clock, return_value=1000.0 + later):
        result = await diag.run_diagnostics()
    assert result.dns_server == expected
    lines = [m for m in caplog.messages if m.startswith("DNS server is now")]
    assert lines == ([line] if line else [])


async def test_host_dns_reader_used_and_read_again() -> None:
    """A host's own reader (HA's Supervisor) is asked first, and asked again an hour on."""
    answers = ["192.168.1.1", "192.168.86.1"]

    async def host_dns() -> str | None:
        return answers.pop(0)

    diag = _diag(dns="10.0.0.53")
    diag.config.host_dns = host_dns
    clock = "solentlabs.internet_health_monitor_core.network_diagnostics.monotonic"
    with patch(clock, return_value=1000.0):
        first = await diag.run_diagnostics()
    with patch(clock, return_value=1000.0 + 3600):
        then = await diag.run_diagnostics()
    assert (first.dns_server, first.dns_source) == ("192.168.1.1", "host")
    assert (then.dns_server, then.dns_source) == ("192.168.86.1", "host")


async def test_host_dns_reader_without_answer_uses_system() -> None:
    """A host reader with no answer leaves auto to the system resolver."""

    async def host_dns() -> str | None:
        return None

    diag = _diag(dns="192.168.1.1")
    diag.config.host_dns = host_dns
    result = await diag.run_diagnostics()
    assert (result.dns_server, result.dns_source) == ("192.168.1.1", "system")


async def test_trace_target_follows_dns_change() -> None:
    """With the reference off, a new public DNS server becomes the trace target."""
    diag = _diag(dns="1.1.1.1")
    diag.config.internet_reference = None
    clock = "solentlabs.internet_health_monitor_core.network_diagnostics.monotonic"
    with patch(clock, return_value=1000.0):
        await diag.run_diagnostics()
    diag._platform.dns = "9.9.9.9"  # type: ignore[attr-defined]
    with patch(clock, return_value=1000.0 + 3600):
        result = await diag.run_diagnostics()
    assert result.trace_target == "9.9.9.9"
