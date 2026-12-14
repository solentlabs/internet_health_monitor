"""Tests for the Linux probes: parsers on captured output, commands mocked."""

from __future__ import annotations

import os
import shutil
import socket
import struct
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from solentlabs.internet_health_monitor_core.icmp import checksum
from solentlabs.internet_health_monitor_core.platforms import linux
from solentlabs.internet_health_monitor_core.platforms.linux import (
    LinuxPlatform,
    parse_ping_rtt_ms,
    parse_proc_route,
    parse_resolv_conf,
    parse_traceroute_hops,
)
from solentlabs.internet_health_monitor_core.timed_exchange import Reply
from solentlabs.internet_health_monitor_core.timing import PING_PROCESS_GRACE_S

# Ping output -> round-trip time (ms) reported by ping itself.
# Summary formats follow HA core's ping matchers (REFERENCES.md § R10).
# fmt: off
PING_RTT_CASES = [
    # (description, output, expected_ms)
    (
        "iputils summary",
        "PING 192.168.1.1 (192.168.1.1) 56(84) bytes of data.\n"
        "64 bytes from 192.168.1.1: icmp_seq=1 ttl=64 time=0.512 ms\n\n"
        "--- 192.168.1.1 ping statistics ---\n"
        "1 packets transmitted, 1 received, 0% packet loss, time 0ms\n"
        "rtt min/avg/max/mdev = 0.512/0.512/0.512/0.000 ms\n",
        0.512,
    ),
    (
        "busybox summary",
        "PING 192.168.1.1 (192.168.1.1): 56 data bytes\n"
        "64 bytes from 192.168.1.1: seq=0 ttl=64 time=12.345 ms\n\n"
        "--- 192.168.1.1 ping statistics ---\n"
        "1 packets transmitted, 1 packets received, 0% packet loss\n"
        "round-trip min/avg/max = 12.345/12.345/12.345 ms\n",
        12.345,
    ),
    (
        "avg is used, not min or max",
        "rtt min/avg/max/mdev = 1.000/2.500/4.000/1.000 ms\n",
        2.5,
    ),
    (
        "no reply, no summary",
        "1 packets transmitted, 0 received, 100% packet loss, time 0ms\n",
        None,
    ),
    ("empty output", "", None),
]
# fmt: on


# traceroute -n output -> {hop number: IP}, hops 1-3 only.
# fmt: off
TRACEROUTE_CASES = [
    # (description, output, expected)
    (
        "three hops",
        "traceroute to 8.8.8.8 (8.8.8.8), 3 hops max, 46 byte packets\n"
        " 1  192.168.1.1  0.512 ms\n 2  10.0.0.1  8.1 ms\n 3  198.51.100.1  12.0 ms\n",
        {1: "192.168.1.1", 2: "10.0.0.1", 3: "198.51.100.1"},
    ),
    (
        "timeouts skipped",
        " 1  172.19.0.1  0.007 ms\n 2  *\n 3  *\n",
        {1: "172.19.0.1"},
    ),
    (
        "hops past 3 ignored",
        " 1  192.168.1.1  1 ms\n 4  203.0.113.4  20 ms\n",
        {1: "192.168.1.1"},
    ),
    ("IPv6 hop", " 1  fe80::1  0.5 ms\n", {1: "fe80::1"}),
    ("non-IP token skipped", " 1  gateway.lan  0.5 ms\n", {}),
    ("empty output", "", {}),
]
# fmt: on


def _route(iface: str, destination: str, gateway: str, flags: int, mask: str, metric: int = 100) -> str:
    """A /proc/net/route line, addresses in hex in the host's byte order as the kernel writes them (R32)."""
    hexed = [f"{struct.unpack('=I', socket.inet_aton(a))[0]:08X}" for a in (destination, gateway, mask)]
    return f"{iface}\t{hexed[0]}\t{hexed[1]}\t{flags:04X}\t0\t0\t{metric}\t{hexed[2]}\t0\t0\t0"


ROUTE_HEADER = "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT"
DEFAULT_VIA = _route("eth0", "0.0.0.0", "192.168.1.1", 0x3, "0.0.0.0")  # up, via a gateway
LOCAL_NET = _route("eth0", "192.168.1.0", "0.0.0.0", 0x1, "255.255.255.0")
WG_DEFAULT = _route("wg0", "0.0.0.0", "0.0.0.0", 0x1, "0.0.0.0")  # up, no gateway
WLAN_DEFAULT = _route("wlan0", "0.0.0.0", "10.0.0.1", 0x3, "0.0.0.0")
DOWN_DEFAULT = _route("eth1", "0.0.0.0", "10.0.0.1", 0x2, "0.0.0.0")  # via a gateway, not up
WLAN_PREFERRED = _route("wlan0", "0.0.0.0", "10.0.0.1", 0x3, "0.0.0.0", metric=50)  # lower metric: Linux uses it

# /proc/net/route lines after the header -> (gateway, interface). A default route has destination
# and mask 0; of several, Linux uses the lowest metric. One with no gateway (a tunnel such as
# WireGuard's) still names its interface.
# fmt: off
ROUTE_CASES = [
    ("gateway and device",  [LOCAL_NET, DEFAULT_VIA],      ("192.168.1.1", "eth0")),
    ("device only",         [WG_DEFAULT],                  (None, "wg0")),
    ("equal metric, first", [DEFAULT_VIA, WLAN_DEFAULT],   ("192.168.1.1", "eth0")),
    ("lowest metric wins",  [DEFAULT_VIA, WLAN_PREFERRED], ("10.0.0.1", "wlan0")),
    ("route down skipped",  [DOWN_DEFAULT, DEFAULT_VIA],   ("192.168.1.1", "eth0")),
    ("no default route",    [LOCAL_NET],                   (None, None)),
    ("short line skipped",  ["eth0\t00000000"],            (None, None)),
    ("empty file",          [],                            (None, None)),
]

# resolv.conf content -> first nameserver
RESOLV_CASES = [
    ("first of two",     "nameserver 8.8.8.8\nnameserver 8.8.4.4\n",       "8.8.8.8"),
    ("comments skipped", "# nameserver 9.9.9.9\nsearch lan\nnameserver 1.1.1.1\n", "1.1.1.1"),
    ("IPv6",             "nameserver fd00::1\n",                             "fd00::1"),
    ("none",             "search lan\n",                                     None),
]

# What Linux says about the interface -> connection type, first match wins (ADR-022, R33).
# (uevent, own wireless dir, resolved sysfs path, type file, HA's chassis)
PCI = "/sys/devices/pci0000:00/0000:00:1f.6/net/end0"
VIRTUAL = "/sys/devices/virtual/net/x0"
USB = "/sys/devices/pci0000:00/usb1/1-1/1-1:1.0/net/enx0"
CONNECTION_CASES = [
    ("wifi by devtype",      "INTERFACE=wlp2s0\nDEVTYPE=wlan\n", False, PCI,     "1",     None,      "wifi"),
    ("wifi by wireless dir", "INTERFACE=wlan0\n",                True,  PCI,     "1",     None,      "wifi"),
    ("bridge",               "DEVTYPE=bridge\nINTERFACE=br0\n",  False, VIRTUAL, "1",     None,      "bridge"),
    ("veth",                 "INTERFACE=veth1\n",                False, VIRTUAL, "1",     None,      "virtual"),
    ("wireguard",            "DEVTYPE=wireguard\n",              False, VIRTUAL, "65534", None,      "virtual"),
    ("vm on ha os",          "INTERFACE=enp0s3\n",               False, PCI,     "1",     "vm",      "virtual"),
    ("ethernet, any name",   "INTERFACE=end0\n",                 False, PCI,     "1",     None,      "ethernet"),
    ("usb adapter",          "INTERFACE=enx001122334455\n",      False, USB,     "1",     "desktop", "ethernet"),
    ("not ethernet framing", "INTERFACE=ib0\n",                  False, PCI,     "32",    None,      "unknown"),
    ("nothing read",         "",                                 False, None,    None,    None,      "unknown"),
]

# (exit code, stdout) from `ping -c 1` -> (replied, rtt, timing): ping's own RTT, not timed by Core
PING_CASES = [
    ("reply",             0, "rtt min/avg/max/mdev = 3.210/3.210/3.210/0.000 ms\n", (True, 3.21, None)),
    ("reply without rtt", 0, "unrecognized output\n",                               (True, None, None)),
    ("no reply",          1, "",                                                    (False, None, None)),
]
# fmt: on


@pytest.mark.parametrize(("description", "output", "expected"), TRACEROUTE_CASES, ids=[c[0] for c in TRACEROUTE_CASES])
def test_parse_traceroute_hops(description: str, output: str, expected: dict[int, str]) -> None:
    """Hop IPs come from numeric traceroute lines, hops 1-3, timeouts skipped."""
    assert parse_traceroute_hops(output, 3) == expected


@pytest.mark.parametrize(("description", "output", "expected"), PING_RTT_CASES, ids=[c[0] for c in PING_RTT_CASES])
def test_parse_ping_rtt_ms(description: str, output: str, expected: float | None) -> None:
    """Round-trip time comes from ping's own summary line."""
    assert parse_ping_rtt_ms(output) == expected


@pytest.mark.parametrize(("description", "lines", "expected"), ROUTE_CASES, ids=[c[0] for c in ROUTE_CASES])
def test_parse_proc_route(description: str, lines: list[str], expected: tuple[str | None, str | None]) -> None:
    """The default route that is up with the lowest metric gives the gateway, if it has one, and its interface."""
    assert parse_proc_route("\n".join([ROUTE_HEADER, *lines]) + "\n") == expected


@pytest.mark.parametrize(("description", "content", "expected"), RESOLV_CASES, ids=[c[0] for c in RESOLV_CASES])
def test_parse_resolv_conf(description: str, content: str, expected: str | None) -> None:
    """The first valid nameserver line wins."""
    assert parse_resolv_conf(content) == expected


@pytest.mark.parametrize(
    ("description", "uevent", "wireless", "path", "net_type", "chassis", "expected"),
    CONNECTION_CASES,
    ids=[c[0] for c in CONNECTION_CASES],
)
def test_connection_type(
    description: str,
    uevent: str,
    wireless: bool,
    path: str | None,
    net_type: str | None,
    chassis: str | None,
    expected: str,
) -> None:
    """What Linux reports, never the interface's name (ADR-022)."""
    assert linux.connection_type(uevent, wireless, path, net_type, chassis) == expected


def _sysfs(root: Path, name: str, device: str, uevent: str, net_type: str, wireless: bool = False) -> None:
    """A sysfs tree: the device directory, and class/net/<name> linking to it, as the kernel lays it out."""
    real = root / device / "net" / name
    real.mkdir(parents=True)
    (real / "uevent").write_text(uevent)
    (real / "type").write_text(net_type + "\n")
    if wireless:
        (real / "wireless").mkdir()
    (root / "class" / "net").mkdir(parents=True, exist_ok=True)
    (root / "class" / "net" / name).symlink_to(real)


# Interface in a fake sysfs -> connection type read from it
# fmt: off
READ_CASES = [
    ("wifi",     "wlp2s0", "devices/pci0000:00/0000:02:00.0",    "DEVTYPE=wlan\n",    "1", True,  "wifi"),
    ("ethernet", "end0",   "devices/platform/fd580000.ethernet", "INTERFACE=end0\n",  "1", False, "ethernet"),
    ("virtual",  "veth1",  "devices/virtual",                    "INTERFACE=veth1\n", "1", False, "virtual"),
]
# fmt: on


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="symlinks as sysfs lays them out")
@pytest.mark.parametrize(
    ("description", "name", "device", "uevent", "net_type", "wireless", "expected"),
    READ_CASES,
    ids=[c[0] for c in READ_CASES],
)
def test_read_connection_type(
    tmp_path: Path, description: str, name: str, device: str, uevent: str, net_type: str, wireless: bool, expected: str
) -> None:
    """The interface's own files and its resolved path are read; nothing else (R33)."""
    _sysfs(tmp_path, name, device, uevent, net_type, wireless)
    assert linux.read_connection_type(name, None, str(tmp_path)) == expected


@pytest.mark.parametrize("interface", [None, "", "..", "../../etc", "eth0/x", "missing0"])
def test_read_connection_type_refuses(tmp_path: Path, interface: str | None) -> None:
    """No interface, a name that is not one path component, or one sysfs lacks: unknown."""
    assert linux.read_connection_type(interface, None, str(tmp_path)) == "unknown"


@pytest.mark.parametrize(("description", "code", "stdout", "expected"), PING_CASES, ids=[c[0] for c in PING_CASES])
async def test_ping_command(description: str, code: int, stdout: str, expected: tuple) -> None:
    """Where no ICMP socket opens: a zero exit is a reply, its RTT ping's own, not timed by Core."""
    done = subprocess.CompletedProcess([], code, stdout, "")
    with (
        patch.object(linux, "choose_icmp_socket", return_value=None),
        patch("subprocess.run", return_value=done) as run,
    ):
        assert await LinuxPlatform().ping("192.168.1.1", 2) == expected
    assert run.call_args.args[0] == ["ping", "-c", "1", "-W", "2", "192.168.1.1"]
    assert run.call_args.kwargs["timeout"] == 2 + PING_PROCESS_GRACE_S


async def test_ping_missing_command() -> None:
    """No socket and no ping binary, or a ping that hangs, means no reply, not a crash."""
    for error in (FileNotFoundError(), subprocess.TimeoutExpired("ping", 5)):
        with (
            patch.object(linux, "choose_icmp_socket", return_value=None),
            patch("subprocess.run", side_effect=error),
        ):
            assert await LinuxPlatform().ping("192.168.1.1", 2) == (False, None, None)


class _FakeSocket:
    """An ICMP socket that opens or is refused, as the kernel decides (R38)."""

    def __init__(self, kind: int, allowed: set[int]) -> None:
        if kind not in allowed:
            raise PermissionError("refused")
        self.kind = kind
        self.connected: tuple[str, int] | None = None

    def __enter__(self) -> _FakeSocket:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def close(self) -> None:
        """Nothing to release."""

    def connect(self, address: tuple[str, int]) -> None:
        """Remember the peer; the kernel binds the socket's port, its echo identifier."""
        self.connected = address

    def getsockname(self) -> tuple[str, int]:
        """The port the kernel gave the socket."""
        return ("0.0.0.0", 4242)

    def setsockopt(self, *_: object) -> None:
        """Kernel stamps accepted."""

    def recvmsg(self) -> None:
        """Present, so stamps are tried."""


def _sockets(*allowed: int) -> object:
    """A socket.socket stand-in that opens only the given types."""
    return lambda family, kind, proto: _FakeSocket(kind, set(allowed))


# Socket types the kernel allows -> the one Core uses, in ADR-023's order (R38)
# fmt: off
CHOICE_CASES = [
    ("unprivileged allowed", (socket.SOCK_DGRAM, socket.SOCK_RAW), "dgram"),
    ("only raw (root)",      (socket.SOCK_RAW,),                   "raw"),
    ("neither",              (),                                   None),
]

# (socket kind, ping on PATH) -> required tools missing
MISSING_CASES = [
    ("socket, no ping",     "dgram", False, []),
    ("no socket, ping",     None,    True,  []),
    ("no socket, no ping",  None,    False, ["ping"]),
]
# fmt: on


@pytest.mark.parametrize(("description", "allowed", "expected"), CHOICE_CASES, ids=[c[0] for c in CHOICE_CASES])
def test_choose_icmp_socket(description: str, allowed: tuple[int, ...], expected: str | None) -> None:
    """The unprivileged socket first, then raw, else none: the ping command (ADR-023)."""
    with patch("solentlabs.internet_health_monitor_core.platforms.linux.socket.socket", _sockets(*allowed)):
        assert linux.choose_icmp_socket() == expected


@pytest.mark.parametrize(
    ("description", "kind", "ping_on_path", "expected"), MISSING_CASES, ids=[c[0] for c in MISSING_CASES]
)
def test_ping_needed_only_without_socket(
    description: str, kind: str | None, ping_on_path: bool, expected: list[str]
) -> None:
    """`ping` is required only where no ICMP socket opens."""

    def which(tool: str) -> str | None:
        return None if tool == "ping" and not ping_on_path else f"/usr/bin/{tool}"

    with patch.object(linux, "choose_icmp_socket", return_value=kind), patch.object(shutil, "which", which):
        assert LinuxPlatform().missing_tools() == expected


def test_socket_chosen_once() -> None:
    """The choice is made once per run, not per ping."""
    with patch.object(linux, "choose_icmp_socket", return_value="dgram") as choose:
        platform = LinuxPlatform()
        assert (platform.ping_method, platform.ping_method) == ("unprivileged_socket", "unprivileged_socket")
    choose.assert_called_once()


# Socket kind -> ping method reported, address the echo is sent to, whether replies carry an IPv4 header
# fmt: off
ECHO_CASES = [
    ("unprivileged", "dgram", socket.SOCK_DGRAM, "unprivileged_socket", None,                False),
    ("raw",          "raw",   socket.SOCK_RAW,   "raw_socket",          ("192.168.1.1", 0),  True),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "kind", "sock_type", "method", "address", "ip_header"), ECHO_CASES, ids=[c[0] for c in ECHO_CASES]
)
async def test_ping_through_socket(
    description: str, kind: str, sock_type: int, method: str, address: object, ip_header: bool
) -> None:
    """An echo built by icmp.py goes through the timed exchange; the reply's timing is reported (ADR-019)."""
    sent = {}

    def fake_exchange(sock, request, to, is_reply, timeout_s, stamped):  # type: ignore[no-untyped-def]
        ident, seq = struct.unpack_from("!HH", request, 4)
        sent.update(to=to, ident=ident, stamped=stamped, timeout=timeout_s, connected=sock.connected)
        reply = (_ip_header() if ip_header else b"") + _echo_reply(ident, seq)
        assert is_reply(reply)
        assert not is_reply((_ip_header() if ip_header else b"") + _echo_reply(ident ^ 1, seq))
        return Reply(reply, 1.25, "driver")

    with (
        patch.object(linux, "choose_icmp_socket", return_value=kind),
        patch("solentlabs.internet_health_monitor_core.platforms.linux.socket.socket", _sockets(sock_type)),
        patch.object(linux, "exchange", fake_exchange),
    ):
        platform = LinuxPlatform()
        assert await platform.ping("192.168.1.1", 2) == (True, 1.25, "driver")
        assert platform.ping_method == method
    assert sent["to"] == address
    assert sent["stamped"] is True
    assert sent["timeout"] == 2
    if kind == "dgram":  # the kernel's port is the identifier (R39)
        assert (sent["connected"], sent["ident"]) == (("192.168.1.1", 0), 4242)


@pytest.mark.parametrize("failure", ["timeout", "socket error"])
async def test_ping_through_socket_no_reply(failure: str) -> None:
    """No reply, or a socket that fails at ping time, is no reply, not a crash."""
    allowed = (socket.SOCK_DGRAM,) if failure == "timeout" else ()
    with (
        patch.object(linux, "choose_icmp_socket", return_value="dgram"),
        patch("solentlabs.internet_health_monitor_core.platforms.linux.socket.socket", _sockets(*allowed)),
        patch.object(linux, "exchange", return_value=None),
    ):
        assert await LinuxPlatform().ping("192.168.1.1", 2) == (False, None, None)


def _echo_reply(ident: int, seq: int) -> bytes:
    """An echo reply with a correct checksum (RFC 792, R39)."""
    body = struct.pack("!BBHHH", 0, 0, 0, ident, seq) + bytes(56)
    return body[:2] + struct.pack("!H", checksum(body)) + body[4:]


def _ip_header() -> bytes:
    """A 20-octet IPv4 header, as a raw socket returns before each reply (R39)."""
    return bytes([0x45]) + bytes(19)


async def test_default_gateway(tmp_path: Path) -> None:
    """Gateway comes from /proc/net/route; an unreadable file gives None."""
    routes = tmp_path / "route"
    routes.write_text(f"{ROUTE_HEADER}\n{DEFAULT_VIA}\n")
    with patch.object(linux, "ROUTE_PATH", str(routes)):
        assert await LinuxPlatform().default_gateway() == "192.168.1.1"
    with patch.object(linux, "ROUTE_PATH", str(tmp_path / "missing")):
        assert await LinuxPlatform().default_gateway() is None


@pytest.mark.parametrize("error", [FileNotFoundError, TimeoutError])
async def test_trace_unavailable(error: type[Exception]) -> None:
    """Missing or hung traceroute gives no hops."""
    with patch.object(linux, "_run", AsyncMock(side_effect=error)):
        assert await LinuxPlatform().trace("8.8.8.8", 3) == {}


async def test_trace_parses_output() -> None:
    """Trace returns the parsed hops."""
    with patch.object(linux, "_run", AsyncMock(return_value=(0, TRACEROUTE_CASES[0][1], ""))):
        assert await LinuxPlatform().trace("8.8.8.8", 3) == TRACEROUTE_CASES[0][2]


async def test_system_dns(tmp_path) -> None:
    """System DNS is the first nameserver in resolv.conf; a missing file gives None."""
    conf = tmp_path / "resolv.conf"
    conf.write_text("nameserver 9.9.9.9\n")
    with patch.object(linux, "RESOLV_CONF_PATH", str(conf)):
        assert await LinuxPlatform().system_dns() == "9.9.9.9"
    with patch.object(linux, "RESOLV_CONF_PATH", str(tmp_path / "missing")):
        assert await LinuxPlatform().system_dns() is None


async def test_host_environment(tmp_path: Path) -> None:
    """Connection type is read for the default route's interface, with HA's chassis."""
    routes = tmp_path / "route"
    routes.write_text(f"{ROUTE_HEADER}\n{_route('wlan0', '0.0.0.0', '192.168.1.1', 0x3, '0.0.0.0')}\n")
    with (
        patch.object(linux, "ROUTE_PATH", str(routes)),
        patch.object(linux, "_detect_container", return_value=None),
        patch.object(linux, "read_connection_type", return_value="wifi") as read,
    ):
        env = await LinuxPlatform().host_environment(chassis="laptop")
    assert (env.connection_type, env.interface_name, env.container_type) == ("wifi", "wlan0", None)
    read.assert_called_once_with("wlan0", "laptop")


# Marker files present -> container type
# fmt: off
ENVIRONMENT_CASES = [
    ("native",        set(),                  "",               "",              None),
    ("docker",        {"/.dockerenv"},        "",               "",              "docker"),
    ("docker cgroup", set(),                  "0::/docker/abc", "",              "docker"),
    ("podman",        {"/run/.containerenv"}, "",               "",              "podman"),
    ("lxc",           set(),                  "",               "container=lxc", "lxc"),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "files", "cgroup", "environ", "expected"), ENVIRONMENT_CASES, ids=[c[0] for c in ENVIRONMENT_CASES]
)
def test_detect_environment(description: str, files: set[str], cgroup: str, environ: str, expected: str | None) -> None:
    """Container type comes from marker files and /proc."""
    texts = {"/proc/1/cgroup": cgroup, "/proc/1/environ": environ}
    with (
        patch.object(os.path, "exists", side_effect=lambda p: p in files),
        patch.object(linux, "_read_text", side_effect=lambda p: texts.get(p)),
        patch.dict(os.environ, {}, clear=True),
    ):
        assert linux._detect_container() == expected


async def test_run_returns_exit_code_and_output() -> None:
    """_run captures a real (local, non-network) process."""
    code, out, _ = await linux._run(sys.executable, "-c", "print('ok')", timeout=10)
    assert (code, out.strip()) == (0, "ok")


async def test_run_kills_on_timeout() -> None:
    """A hung command is killed and the timeout raised."""
    with pytest.raises(TimeoutError):
        await linux._run(sys.executable, "-c", "import time; time.sleep(5)", timeout=0.2)


def test_read_text_missing(tmp_path) -> None:
    """An unreadable file gives None."""
    assert linux._read_text(str(tmp_path / "missing")) is None


# commands on PATH -> missing required tools
# fmt: off
MISSING_TOOL_CASES = [
    ("all present",    {"ping", "traceroute"}, []),
    ("no traceroute",  {"ping"},               []),
    ("nothing",        set(),                  ["ping"]),
]
# fmt: on


@pytest.mark.parametrize(
    ("description", "present", "expected"), MISSING_TOOL_CASES, ids=[c[0] for c in MISSING_TOOL_CASES]
)
def test_missing_tools(description: str, present: set[str], expected: list[str]) -> None:
    """Where no ICMP socket opens, ping is required; traceroute is optional."""
    with (
        patch.object(linux, "choose_icmp_socket", return_value=None),
        patch.object(shutil, "which", side_effect=lambda tool: f"/bin/{tool}" if tool in present else None),
    ):
        assert LinuxPlatform().missing_tools() == expected
        assert LinuxPlatform().missing_optional_tools() == ([] if "traceroute" in present else ["traceroute"])
