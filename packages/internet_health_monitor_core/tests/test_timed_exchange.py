"""Tests for the one timed exchange (ADR-019): stamp parsing, reply matching and timing.

Exchanges go to an in-process UDP echo server on loopback; no real network.
"""

from __future__ import annotations

import os
import select
import socket
import struct
import sys
import threading
from collections.abc import Iterator

import pytest

from solentlabs.internet_health_monitor_core import timed_exchange
from solentlabs.internet_health_monitor_core.timed_exchange import (
    SO_TIMESTAMPING_NEW,
    Reply,
    enable_kernel_stamps,
    exchange,
    receive_stamp,
    send_stamp,
)

SOL = socket.SOL_SOCKET
TIMEOUT_S = 2.0
# A descriptor past select()'s FD_SETSIZE (1024), as in a busy Home Assistant process.
HIGH_FD = 1500

# The system clock steps between the two kernel stamps (they are system time, not
# monotonic, R37) -> the thread's own clock times the reply instead.
# fmt: off
CLOCK_STEP_CASES: list[tuple[str, float]] = [
    ("stepped back an hour",    -3600.0),
    ("stepped forward an hour",  3600.0),
]
# fmt: on


def _timespec(sec: int, nsec: int) -> bytes:
    """scm_timestamping: three timespecs, the software stamp first (R37)."""
    return struct.pack("qq", sec, nsec) + bytes(32)


def _extended_err(origin: int, info: int) -> bytes:
    """struct sock_extended_err with ee_origin and ee_info set (R37)."""
    return struct.pack("=IBBBBII", 42, origin, 0, 0, 0, info, 0)


# Control messages -> receive stamp in seconds
# fmt: off
RECEIVE_CASES = [
    ("software stamp",     [(SOL, SO_TIMESTAMPING_NEW, _timespec(10, 500_000_000))], 10.5),
    ("no stamp message",   [],                                                       None),
    ("zero stamp",         [(SOL, SO_TIMESTAMPING_NEW, _timespec(0, 0))],            None),
    ("other message",      [(SOL, 29, _timespec(10, 0))],                            None),
    ("short message",      [(SOL, SO_TIMESTAMPING_NEW, b"\x00" * 8)],                None),
]

# Error-queue control messages -> (SCM_TSTAMP type, seconds)
STAMP = (SOL, SO_TIMESTAMPING_NEW, _timespec(5, 0))
SEND_CASES = [
    ("driver, IPv4",       [STAMP, (socket.IPPROTO_IP, 11, _extended_err(4, 0))],   (0, 5.0)),
    ("scheduler, IPv6",    [STAMP, (socket.IPPROTO_IPV6, 25, _extended_err(4, 1))], (1, 5.0)),
    ("an ICMP error",      [STAMP, (socket.IPPROTO_IP, 11, _extended_err(2, 0))],   None),
    ("no stamp",           [(socket.IPPROTO_IP, 11, _extended_err(4, 0))],          None),
    ("no extended error",  [STAMP],                                                 None),
]
# fmt: on


@pytest.mark.parametrize(("description", "ancillary", "expected"), RECEIVE_CASES, ids=[c[0] for c in RECEIVE_CASES])
def test_receive_stamp(description: str, ancillary: list[tuple[int, int, bytes]], expected: float | None) -> None:
    """Only a non-zero SO_TIMESTAMPING_NEW stamp counts."""
    assert receive_stamp(ancillary) == expected


@pytest.mark.parametrize(("description", "ancillary", "expected"), SEND_CASES, ids=[c[0] for c in SEND_CASES])
def test_send_stamp(
    description: str, ancillary: list[tuple[int, int, bytes]], expected: tuple[int, float] | None
) -> None:
    """A send stamp needs both its stamp and a timestamping-origin extended error giving its type."""
    assert send_stamp(ancillary) == expected


class _NoRecvmsg:
    """A socket without recvmsg, as on Windows."""


class _RefusingSocket:
    """A socket whose setsockopt refuses the option, as an old kernel would."""

    def recvmsg(self) -> None:
        """Present, unused."""

    def setsockopt(self, *_: object) -> None:
        """Refuse."""
        raise OSError("not supported")


@pytest.mark.parametrize("sock", [_NoRecvmsg(), _RefusingSocket()], ids=["no recvmsg", "option refused"])
def test_enable_kernel_stamps_unavailable(sock: object) -> None:
    """Where stamps cannot be had, the exchange falls back to the clock."""
    assert enable_kernel_stamps(sock) is False  # type: ignore[arg-type]


class _EchoServer:
    """A UDP server on loopback: sends decoys first, then echoes, or stays silent."""

    def __init__(self, decoys: int = 0, silent: bool = False) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(TIMEOUT_S)
        self.address = self.sock.getsockname()
        self.decoys = decoys
        self.silent = silent
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        """Answer one request."""
        try:
            data, peer = self.sock.recvfrom(4096)
        except OSError:
            return
        if self.silent:
            return
        for _ in range(self.decoys):
            self.sock.sendto(b"decoy", peer)
        self.sock.sendto(data, peer)

    def close(self) -> None:
        """Stop serving."""
        self.thread.join(TIMEOUT_S)
        self.sock.close()


# Loopback only. The fixture, not the enable_socket marker: it runs after every plugin's
# setup hook, so HA's socket block cannot follow it (as in test_dns_probe.py).
@pytest.fixture
def client(socket_enabled: None) -> Iterator[socket.socket]:
    """A UDP client socket."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    yield sock
    sock.close()


def _run(client: socket.socket, server: _EchoServer, stamped: bool, timeout_s: float = TIMEOUT_S) -> Reply | None:
    """One exchange with server; the reply is the request echoed back."""
    try:
        return exchange(client, b"probe", server.address, lambda data: data == b"probe", timeout_s, stamped)
    finally:
        server.close()


# How the exchange waits for a reply -> both find it: poll() on POSIX, select() where there is no poll (Windows).
WAIT_CASES = ["poll", "select"]


@pytest.mark.parametrize("wait", WAIT_CASES)
def test_clock_timing(client: socket.socket, monkeypatch: pytest.MonkeyPatch, wait: str) -> None:
    """Without stamps the thread's clock times the reply."""
    if wait == "select":
        monkeypatch.delattr(select, "poll", raising=False)
    reply = _run(client, _EchoServer(), stamped=False)
    assert reply is not None
    assert (reply.data, reply.timing) == (b"probe", "clock")
    assert 0 < reply.ms < TIMEOUT_S * 1000


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="kernel stamps are Linux only")
def test_kernel_timing(client: socket.socket) -> None:
    """On Linux the kernel stamps both ends, driver stamp first (R37)."""
    assert enable_kernel_stamps(client)
    reply = _run(client, _EchoServer(), stamped=True)
    assert reply is not None
    assert reply.data == b"probe"
    assert reply.timing in ("driver", "scheduler")
    assert 0 < reply.ms < TIMEOUT_S * 1000


@pytest.mark.parametrize("stamped", [False, True], ids=["clock", "kernel"])
def test_skips_packets_it_rejects(client: socket.socket, stamped: bool) -> None:
    """Decoys before the reply are skipped; the reply still counts."""
    if stamped and not enable_kernel_stamps(client):
        pytest.skip("kernel stamps unavailable")
    reply = _run(client, _EchoServer(decoys=3), stamped=stamped)
    assert reply is not None
    assert reply.data == b"probe"


@pytest.mark.parametrize("stamped", [False, True], ids=["clock", "kernel"])
def test_timeout(client: socket.socket, stamped: bool) -> None:
    """No reply by the timeout: None."""
    if stamped and not enable_kernel_stamps(client):
        pytest.skip("kernel stamps unavailable")
    assert _run(client, _EchoServer(silent=True), stamped=stamped, timeout_s=0.2) is None


def test_send_error(client: socket.socket) -> None:
    """A send the socket refuses: None."""
    client.close()
    assert exchange(client, b"probe", ("127.0.0.1", 9), lambda _: True, TIMEOUT_S, False) is None


@pytest.mark.parametrize("stamped", [False, True], ids=["clock", "kernel"])
def test_refused_port(client: socket.socket, stamped: bool) -> None:
    """A connected socket's refused port (ICMP port unreachable) ends the exchange: None."""
    if stamped and not enable_kernel_stamps(client):
        pytest.skip("kernel stamps unavailable")
    closed = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    closed.bind(("127.0.0.1", 0))
    address = closed.getsockname()
    closed.close()
    client.connect(address)
    assert exchange(client, b"probe", address, lambda _: True, TIMEOUT_S, stamped) is None


def test_connected_socket_without_address(client: socket.socket) -> None:
    """address None sends on a connected socket, as DNS does so a refused port is seen."""
    server = _EchoServer()
    client.connect(server.address)
    try:
        reply = exchange(client, b"probe", None, lambda data: data == b"probe", TIMEOUT_S, False)
    finally:
        server.close()
    assert reply is not None and reply.data == b"probe"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="kernel stamps are Linux only")
@pytest.mark.parametrize(("description", "step_s"), CLOCK_STEP_CASES, ids=[c[0] for c in CLOCK_STEP_CASES])
def test_clock_step_falls_back_to_the_thread_clock(
    client: socket.socket, monkeypatch: pytest.MonkeyPatch, description: str, step_s: float
) -> None:
    """A stamp difference outside 0 to the timeout is not a round trip: the thread's clock is used."""
    real = timed_exchange.send_stamp

    def stepped(ancillary: list[tuple[int, int, bytes]]) -> tuple[int, float] | None:
        """The send stamp taken before the step, so the reply's lies step_s after it."""
        stamp = real(ancillary)
        return None if stamp is None else (stamp[0], stamp[1] - step_s)

    monkeypatch.setattr(timed_exchange, "send_stamp", stepped)
    assert enable_kernel_stamps(client)
    reply = _run(client, _EchoServer(), stamped=True)
    assert reply is not None
    assert reply.timing == "clock"
    assert 0 < reply.ms < TIMEOUT_S * 1000


@pytest.mark.skipif(sys.platform == "win32", reason="dup2 to a chosen descriptor is POSIX")
def test_descriptor_past_fd_setsize(socket_enabled: None) -> None:
    """A socket whose descriptor is past 1024 still exchanges: select() would refuse it."""
    plain = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    os.dup2(plain.fileno(), HIGH_FD)
    plain.close()
    high = socket.socket(fileno=HIGH_FD)
    try:
        reply = _run(high, _EchoServer(), stamped=False)
    finally:
        high.close()
    assert reply is not None
    assert reply.data == b"probe"
