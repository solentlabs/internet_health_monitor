"""The one timed exchange: send a probe on a blocking socket and time its reply.

Every latency reading Core times itself goes through here: DNS and TXT queries
over UDP and pings over ICMP (docs/ARCHITECTURE_DECISIONS.md § ADR-019,
ADR-023). Callers run it on a worker thread, never on the event loop.

On Linux the kernel stamps the reply as it arrives and the request as the
driver sends it, else as it enters the packet scheduler (SO_TIMESTAMPING_NEW,
docs/REFERENCES.md § R37). Without both stamps, as on Windows, the thread
reads the clock right before it sends and right after the reply arrives. Each
reply says which way it was timed, so diagnostics can count them.
"""

from __future__ import annotations

import select
import socket
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

Timing = Literal["driver", "scheduler", "clock"]

# Kernel values Python's socket module does not define (R37).
SO_TIMESTAMPING_NEW = 65
_TX_SOFTWARE = 1 << 1
_RX_SOFTWARE = 1 << 3
_SOFTWARE = 1 << 4
_TX_SCHED = 1 << 8
_OPT_TSONLY = 1 << 11
STAMP_FLAGS = _TX_SOFTWARE | _RX_SOFTWARE | _SOFTWARE | _TX_SCHED | _OPT_TSONLY
_SCM_TSTAMP_SND = 0  # driver passed the packet to the device
_SCM_TSTAMP_SCHED = 1  # the packet entered the scheduler
_SO_EE_ORIGIN_TIMESTAMPING = 4
# Send stamps in the order ADR-019 prefers them.
_SEND_STAMPS: tuple[tuple[int, Timing], ...] = ((_SCM_TSTAMP_SND, "driver"), (_SCM_TSTAMP_SCHED, "scheduler"))
_RECVERR = {(socket.IPPROTO_IP, 11), (socket.IPPROTO_IPV6, 25)}  # IP_RECVERR, IPV6_RECVERR
_MSG_ERRQUEUE = 0x2000
_TIMESPEC = struct.Struct("qq")  # struct __kernel_timespec
_EXTENDED_ERR = struct.Struct("=IBBBBII")  # struct sock_extended_err
_ANCILLARY_SIZE = 512
_MAX_PACKET = 4096


@dataclass(frozen=True)
class Reply:
    """A matched reply, its round trip in ms and how it was timed."""

    data: bytes
    ms: float
    timing: Timing


def enable_kernel_stamps(sock: socket.socket) -> bool:
    """Ask the kernel to stamp sends and replies on sock; False where it cannot."""
    if not hasattr(sock, "recvmsg"):  # Windows
        return False
    try:
        sock.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPING_NEW, STAMP_FLAGS)
    except OSError:
        return False
    return True


def receive_stamp(ancillary: list[tuple[int, int, bytes]]) -> float | None:
    """The kernel's software receive stamp in seconds, from a reply's control messages."""
    for level, kind, data in ancillary:
        if level == socket.SOL_SOCKET and kind == SO_TIMESTAMPING_NEW and len(data) >= _TIMESPEC.size:
            sec, nsec = _TIMESPEC.unpack_from(data)
            if sec or nsec:
                return float(sec + nsec / 1e9)
    return None


def send_stamp(ancillary: list[tuple[int, int, bytes]]) -> tuple[int, float] | None:
    """(SCM_TSTAMP type, seconds) from one error-queue message's control messages."""
    stamp = receive_stamp(ancillary)
    for level, kind, data in ancillary:
        if (level, kind) in _RECVERR and len(data) >= _EXTENDED_ERR.size:
            _, origin, _, _, _, info, _ = _EXTENDED_ERR.unpack_from(data)
            if origin == _SO_EE_ORIGIN_TIMESTAMPING and stamp is not None:
                return info, stamp
    return None


def _read_send_stamps(sock: socket.socket, stamps: dict[int, float]) -> None:
    """Move every send stamp waiting on sock's error queue into stamps, by type."""
    while True:
        try:
            _, ancillary, _, _ = sock.recvmsg(1, _ANCILLARY_SIZE, _MSG_ERRQUEUE | socket.MSG_DONTWAIT)
        except OSError:  # BlockingIOError: the queue is empty
            return
        found = send_stamp(ancillary)
        if found is not None:
            stamps.setdefault(found[0], found[1])


def _readable(sock: socket.socket, timeout_s: float) -> bool:
    """Wait until sock has a packet; poll() on POSIX, where select() refuses a descriptor past 1024."""
    if hasattr(select, "poll"):
        poller = select.poll()
        poller.register(sock, select.POLLIN)
        return bool(poller.poll(timeout_s * 1000))
    readable, _, _ = select.select([sock], [], [], timeout_s)  # Windows: no descriptor-number limit
    return bool(readable)


def _await_reply(
    sock: socket.socket, is_reply: Callable[[bytes], bool], deadline: float, stamped: bool, stamps: dict[int, float]
) -> tuple[bytes, list[tuple[int, int, bytes]], float] | None:
    """Wait for the packet is_reply accepts; (data, control messages, clock time), or None."""
    while True:
        if not _readable(sock, max(deadline - time.perf_counter(), 0)):
            return None
        try:
            if stamped:
                _read_send_stamps(sock, stamps)
                data, ancillary, _, _ = sock.recvmsg(_MAX_PACKET, _ANCILLARY_SIZE, socket.MSG_DONTWAIT)
            else:
                data, _ = sock.recvfrom(_MAX_PACKET)
                ancillary = []
        except (BlockingIOError, InterruptedError):
            continue  # only a send stamp was waiting
        except OSError:  # a refused port, on a connected socket
            return None
        received_at = time.perf_counter()
        if is_reply(data):
            return data, ancillary, received_at


def exchange(
    sock: socket.socket,
    request: bytes,
    address: Any,
    is_reply: Callable[[bytes], bool],
    timeout_s: float,
    stamped: bool,
) -> Reply | None:
    """Send request to address and wait on this thread for the packet is_reply accepts.

    Packets it rejects are skipped. None on timeout or socket error.
    address: None sends on a connected socket.
    stamped: enable_kernel_stamps succeeded on sock.
    """
    stamps: dict[int, float] = {}
    if stamped:
        _read_send_stamps(sock, {})  # a late stamp from an earlier send is not this one's
    sent_at = time.perf_counter()
    try:
        if address is None:
            sock.send(request)
        else:
            sock.sendto(request, address)
    except OSError:
        return None
    got = _await_reply(sock, is_reply, sent_at + timeout_s, stamped, stamps)
    if got is None:
        return None
    data, ancillary, received_at = got
    if stamped:
        _read_send_stamps(sock, stamps)
    received = receive_stamp(ancillary)
    for kind, timing in _SEND_STAMPS:
        if received is not None and kind in stamps:
            # Stamps are system time, which can step (R37): a difference outside the wait is not a round trip.
            if 0 <= received - stamps[kind] <= timeout_s:
                return Reply(data, (received - stamps[kind]) * 1000, timing)
            break
    return Reply(data, (received_at - sent_at) * 1000, "clock")
