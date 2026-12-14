"""Linux probes: /proc/net/route, Core's ICMP socket or `ping`, `traceroute`, /etc/resolv.conf and sysfs."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess
from typing import Literal

from ..icmp import build_echo_request, is_reply_to
from ..timed_exchange import Reply, enable_kernel_stamps, exchange
from ..timing import PING_PROCESS_GRACE_S, TRACE_HOP_GRACE_S, TRACE_PROBE_TIMEOUT_S
from .base import ConnectionType, HostEnvironment, Ping, PingMethod, is_ip

_LOGGER = logging.getLogger(__name__)

RESOLV_CONF_PATH = "/etc/resolv.conf"
# The main routing table (R32)
ROUTE_PATH = "/proc/net/route"
_RTF_UP = 0x1  # the route's Flags bit for a route in use (R32)
# ping is needed only where no ICMP socket opens (ADR-023). traceroute is
# optional: without it only hops go missing.
OPTIONAL_TOOLS = ("traceroute",)

# Core's ICMP sockets, in the order ADR-023 tries them (R38)
IcmpSocket = Literal["dgram", "raw"]
_SOCKET_TYPES: dict[IcmpSocket, int] = {"dgram": socket.SOCK_DGRAM, "raw": socket.SOCK_RAW}
_PING_METHODS: dict[IcmpSocket | None, PingMethod] = {
    "dgram": "unprivileged_socket",
    "raw": "raw_socket",
    None: "ping_command",
}

# ping's summary line: iputils "rtt min/avg/max/mdev = a/b/c/d ms",
# BusyBox "round-trip min/avg/max = a/b/c ms". Same shapes as HA core's
# ping matchers (docs/REFERENCES.md § R10).
_PING_SUMMARY_RE = re.compile(r"min/avg/max\S* = (\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)")

SYSFS_ROOT = "/sys"
# A device with no parent lives under devices/virtual; type 1 is ARPHRD_ETHER (R33)
_VIRTUAL_DEVICES = "/sys/devices/virtual/"
_ARPHRD_ETHER = "1"


def parse_ping_rtt_ms(output: str) -> float | None:
    """Return the average round-trip time ping reported, or None if absent."""
    match = _PING_SUMMARY_RE.search(output)
    return float(match.group(2)) if match else None


def parse_traceroute_hops(output: str, max_hops: int) -> dict[int, str]:
    """Return {hop number: IP} for hops 1 to max_hops in `traceroute -n` output."""
    # Lines look like " 1  192.168.1.1  1.234 ms", or " 2  *" on a timeout.
    hops: dict[int, str] = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        hop_num = int(parts[0])
        if hop_num > max_hops:
            break
        ip = parts[1]
        if ip == "*":
            _LOGGER.debug("Hop %d timed out", hop_num)
        elif is_ip(ip):
            hops[hop_num] = ip
            _LOGGER.debug("Detected hop %d: %s", hop_num, ip)
    return hops


def parse_proc_route(content: str) -> tuple[str | None, str | None]:
    """Return (gateway, interface) of the default route Linux uses: up, lowest metric (R32)."""
    # "eth0  00000000  0101A8C0  0003  0  0  100  00000000": Iface Destination Gateway Flags
    # RefCnt Use Metric Mask, addresses in hex in the host's byte order (R32)
    best: tuple[int, str | None, str] | None = None
    for line in content.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 8 or parts[1] != "00000000" or parts[7] != "00000000":
            continue
        try:
            flags, metric = int(parts[3], 16), int(parts[6])
            gateway = socket.inet_ntoa(struct.pack("=I", int(parts[2], 16)))
        except (ValueError, struct.error):  # not a number or a 32-bit hex field: keep only addresses
            continue
        if flags & _RTF_UP and (best is None or metric < best[0]):
            best = (metric, None if gateway == "0.0.0.0" else gateway, parts[0])
    return (best[1], best[2]) if best else (None, None)


async def _default_route() -> tuple[str | None, str | None]:
    """Return (gateway, interface) of the default route, read off the event loop."""
    content = await asyncio.get_running_loop().run_in_executor(None, _read_text, ROUTE_PATH)
    return parse_proc_route(content) if content else (None, None)


def parse_resolv_conf(content: str) -> str | None:
    """Return the first nameserver address in resolv.conf content."""
    for line in content.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "nameserver" and is_ip(parts[1]):
            return parts[1]
    return None


def connection_type(
    uevent: str, wireless: bool, path: str | None, net_type: str | None, chassis: str | None
) -> ConnectionType:
    """Classify an interface by what Linux reports for it, first match wins (ADR-022, R33)."""
    devtype = next((line[8:].strip() for line in uevent.splitlines() if line.startswith("DEVTYPE=")), None)
    if devtype == "wlan" or wireless:
        return "wifi"
    if devtype == "bridge":
        return "bridge"
    if path is None:
        return "unknown"
    if path.startswith(_VIRTUAL_DEVICES) or chassis == "vm":
        return "virtual"
    if (net_type or "").strip() == _ARPHRD_ETHER:
        return "ethernet"
    return "unknown"


def read_connection_type(interface: str | None, chassis: str | None, root: str = SYSFS_ROOT) -> ConnectionType:
    """Read the interface's own sysfs files and resolved path; links to other devices are never followed (R33)."""
    if not interface or "/" in interface or interface in (".", ".."):
        return "unknown"
    real = os.path.realpath(os.path.join(root, "class", "net", interface))
    if not os.path.isdir(real):
        return "unknown"
    return connection_type(
        _read_text(os.path.join(real, "uevent")) or "",
        os.path.isdir(os.path.join(real, "wireless")),
        os.path.join(SYSFS_ROOT, os.path.relpath(real, root)),
        _read_text(os.path.join(real, "type")),
        chassis,
    )


async def _run(*args: str, timeout: float) -> tuple[int | None, str, str]:
    """Run a command; return (exit code, stdout, stderr). Raises FileNotFoundError if missing."""
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()  # reap it, so nothing of it outlives this call
        raise
    return proc.returncode, stdout.decode(errors="replace"), stderr.decode(errors="replace")


def _read_text(path: str) -> str | None:
    """Return a file's text, or None if it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _detect_container() -> str | None:
    """Return the container type, or None when running natively."""
    if os.path.exists("/.dockerenv"):
        return "docker"
    cgroup = _read_text("/proc/1/cgroup") or ""
    if "docker" in cgroup:
        return "docker"
    if "podman" in cgroup or os.path.exists("/run/.containerenv"):
        return "podman"
    if "container=lxc" in (_read_text("/proc/1/environ") or ""):
        return "lxc"
    return None


def choose_icmp_socket() -> IcmpSocket | None:
    """The first ICMP socket the kernel lets this process open: unprivileged, then raw (R38); else None."""
    for kind, sock_type in _SOCKET_TYPES.items():
        try:
            socket.socket(socket.AF_INET, sock_type, socket.IPPROTO_ICMP).close()
        except OSError:
            continue
        return kind
    return None


def _echo_blocking(host: str, kind: IcmpSocket, timeout_s: float) -> Reply | None:
    """One echo through Core's ICMP socket and the timed exchange, on this thread (ADR-019, ADR-023)."""
    with socket.socket(socket.AF_INET, _SOCKET_TYPES[kind], socket.IPPROTO_ICMP) as sock:
        stamped = enable_kernel_stamps(sock)
        seq = secrets.randbelow(0x10000)
        if kind == "dgram":  # the kernel sets the identifier to the socket's port (R39)
            sock.connect((host, 0))
            ident, address = sock.getsockname()[1], None
        else:  # a raw socket sees every program's replies, so the identifier must be ours (R39)
            ident, address = secrets.randbelow(0x10000), (host, 0)
        return exchange(
            sock,
            build_echo_request(ident, seq),
            address,
            lambda data: is_reply_to(data, ident, seq, ip_header=kind == "raw"),
            timeout_s,
            stamped,
        )


def _ping_command(host: str, timeout_s: int) -> Ping:
    """Run `ping -c 1`; latency is ping's own round-trip time (R10), not process wall-clock."""
    try:
        done = subprocess.run(  # an argument list, never a shell; host is a checked IP address
            ["ping", "-c", "1", "-W", str(timeout_s), host],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout_s + PING_PROCESS_GRACE_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        _LOGGER.debug("Ping error for %s: %s", host, e)
        return Ping(False, None, None)
    if done.returncode != 0:
        return Ping(False, None, None)
    rtt = parse_ping_rtt_ms(done.stdout)
    if rtt is None:
        _LOGGER.debug("Ping reply from %s had no round-trip time in its output", host)
    return Ping(True, rtt, None)


class LinuxPlatform:
    """Probes for Linux, including HA OS and containers (iputils or BusyBox)."""

    name = "linux"

    def __init__(self) -> None:
        """The ICMP socket is chosen on first use, once per run."""
        self._icmp: IcmpSocket | None = None
        self._icmp_chosen = False

    def _icmp_socket(self) -> IcmpSocket | None:
        """The ICMP socket this run uses, or None for the ping command."""
        if not self._icmp_chosen:
            self._icmp, self._icmp_chosen = choose_icmp_socket(), True
            _LOGGER.debug("Pings use %s", _PING_METHODS[self._icmp])
        return self._icmp

    @property
    def ping_method(self) -> PingMethod:
        """Core's unprivileged or raw ICMP socket, else the ping command (ADR-023)."""
        return _PING_METHODS[self._icmp_socket()]

    def missing_tools(self) -> list[str]:
        """Return the required commands not found on PATH: ping, where no ICMP socket opens."""
        required = [] if self._icmp_socket() else ["ping"]
        return [tool for tool in required if shutil.which(tool) is None]

    def missing_optional_tools(self) -> list[str]:
        """Return the optional commands not found on PATH (traceroute: hops 2 and 3)."""
        return [tool for tool in OPTIONAL_TOOLS if shutil.which(tool) is None]

    async def default_gateway(self) -> str | None:
        """Return the default route's gateway from /proc/net/route."""
        gateway, interface = await _default_route()
        _LOGGER.debug("Default route: gateway %s, interface %s", gateway, interface)
        return gateway

    async def system_dns(self) -> str | None:
        """Return the first nameserver in /etc/resolv.conf."""
        content = await asyncio.get_running_loop().run_in_executor(None, _read_text, RESOLV_CONF_PATH)
        server = parse_resolv_conf(content) if content else None
        _LOGGER.debug("Detected system DNS: %s", server)
        return server

    async def ping(self, host: str, timeout_s: int) -> Ping:
        """Send one echo request off the event loop."""
        return await asyncio.to_thread(self.echo, host, timeout_s)

    def echo(self, host: str, timeout_s: int) -> Ping:
        """One echo, blocking: Core's ICMP socket, timed by the kernel where it can be, else the ping command."""
        if not is_ip(host):  # never let text become a ping option or a socket's destination
            _LOGGER.warning("Not pinging %r: not an IP address", host)
            return Ping(False, None, None)
        kind = self._icmp_socket()
        if kind is None:
            return _ping_command(host, timeout_s)
        try:
            reply = _echo_blocking(host, kind, timeout_s)
        except OSError as e:
            _LOGGER.debug("ICMP socket error for %s: %s", host, e)
            return Ping(False, None, None)
        return Ping(True, reply.ms, reply.timing) if reply else Ping(False, None, None)

    async def trace(self, target: str, max_hops: int) -> dict[int, str]:
        """Run `traceroute -n -q 1 -w <probe timeout> -m <max_hops>`."""
        if not is_ip(target):  # never let text become a traceroute option
            _LOGGER.warning("Not tracing %r: not an IP address", target)
            return {}
        try:
            _, out, _ = await _run(
                "traceroute",
                "-n",
                "-q",
                "1",
                "-w",
                str(TRACE_PROBE_TIMEOUT_S),
                "-m",
                str(max_hops),
                target,
                timeout=max_hops * (TRACE_PROBE_TIMEOUT_S + TRACE_HOP_GRACE_S) + PING_PROCESS_GRACE_S,
            )
        except FileNotFoundError:
            _LOGGER.debug("traceroute command not found")
            return {}
        except (OSError, TimeoutError) as e:
            _LOGGER.debug("Traceroute error: %s", e)
            return {}
        _LOGGER.debug("Traceroute to %s: %s", target, " | ".join(line.strip() for line in out.splitlines()))
        return parse_traceroute_hops(out, max_hops)

    async def host_environment(self, chassis: str | None = None) -> HostEnvironment:
        """Detect connection type, from sysfs and HA's chassis, and container."""
        loop = asyncio.get_running_loop()
        _, interface = await _default_route()
        return HostEnvironment(
            connection_type=await loop.run_in_executor(None, read_connection_type, interface, chassis),
            interface_name=interface,
            container_type=await loop.run_in_executor(None, _detect_container),
        )
