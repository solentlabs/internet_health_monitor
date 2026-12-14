"""Tests for the DNS probe: query bytes, reply parsing, and a timed UDP exchange."""

from __future__ import annotations

import asyncio
import socket
import struct
import sys
import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from solentlabs.internet_health_monitor_core.dns_probe import (
    QTYPE_TXT,
    RCODE_NOERROR,
    RCODE_NXDOMAIN,
    build_query,
    parse_rcode,
    parse_txt_answers,
    query_txt,
    timed_query,
)


def _reply(query_id: int, rcode: int, qr: bool = True) -> bytes:
    """A reply header (RFC 1035 § 4.1.1) with no records."""
    flags = (0x8000 if qr else 0) | 0x0100 | 0x0080 | rcode
    return struct.pack("!HHHHHH", query_id, flags, 1, 0, 0, 0)


# Reply bytes -> RCODE for query id 0x1234; None means not a reply to this query
# fmt: off
RCODE_CASES = [
    ("nxdomain",         _reply(0x1234, 3),            RCODE_NXDOMAIN),
    ("noerror",          _reply(0x1234, 0),            RCODE_NOERROR),
    ("servfail",         _reply(0x1234, 2),            2),
    ("other query's id", _reply(0x9999, 3),            None),
    ("a query, not reply", _reply(0x1234, 0, qr=False), None),
    ("truncated header", b"\x12\x34\x81",              None),
]
# fmt: on

# On Linux the kernel stamps both ends (ADR-019, R37); elsewhere the clock times it
KERNEL_TIMINGS = ("driver", "scheduler")

# How long the event loop stays busy while a reply waits (ADR-019)
BUSY_LOOP_S = 0.3


def test_build_query() -> None:
    """Header asks one recursive question; the name is length-prefixed labels; type A, class IN."""
    data = build_query(0x1234, "_ihm-ab12.example.com")
    assert data[:12] == struct.pack("!HHHHHH", 0x1234, 0x0100, 1, 0, 0, 0)
    assert data[12:] == b"\x09_ihm-ab12\x07example\x03com\x00" + struct.pack("!HH", 1, 1)


@pytest.mark.parametrize(("description", "data", "expected"), RCODE_CASES, ids=[c[0] for c in RCODE_CASES])
def test_parse_rcode(description: str, data: bytes, expected: int | None) -> None:
    """Only a reply (QR set) carrying our query id counts."""
    assert parse_rcode(data, 0x1234) == expected


class _FakeDnsServer(asyncio.DatagramProtocol):
    """In-process DNS server on 127.0.0.1 answering with a fixed RCODE, optionally after a stray reply."""

    def __init__(self, rcode: int | None, stray_first: bool) -> None:
        self.rcode = rcode
        self.stray_first = stray_first
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        query_id = struct.unpack("!H", data[:2])[0]
        if self.stray_first and self.transport:
            self.transport.sendto(_reply(query_id ^ 0xFFFF, RCODE_NXDOMAIN), addr)
        if self.rcode is not None and self.transport:
            self.transport.sendto(_reply(query_id, self.rcode), addr)


# Server behavior -> measured? (NOERROR and NXDOMAIN both mean resolution finished;
# a reply carrying another query's id is skipped)
# fmt: off
EXCHANGE_CASES = [
    ("nxdomain answered",        RCODE_NXDOMAIN, False, True),
    ("noerror answered",         RCODE_NOERROR,  False, True),
    ("servfail",                 2,              False, False),
    ("no answer",                None,           False, False),
    ("stray reply, then answer", RCODE_NXDOMAIN, True,  True),
    ("stray reply only",         None,           True,  False),
]
# fmt: on


# Loopback only: an in-process server on 127.0.0.1. The fixture, not the enable_socket marker: it
# runs after every plugin's setup hook, so HA's socket block cannot follow it.
@pytest.mark.usefixtures("socket_enabled")
@pytest.mark.parametrize(
    ("description", "rcode", "stray_first", "measured"), EXCHANGE_CASES, ids=[c[0] for c in EXCHANGE_CASES]
)
async def test_timed_query(description: str, rcode: int | None, stray_first: bool, measured: bool) -> None:
    """A finished resolution gives a timed reply; failure or silence gives None."""
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: _FakeDnsServer(rcode, stray_first), local_addr=("127.0.0.1", 0)
    )
    port = transport.get_extra_info("sockname")[1]
    try:
        result = await timed_query("127.0.0.1", timeout_s=0.3, port=port)
    finally:
        transport.close()
    assert (result is not None) is measured
    if result is not None:
        assert 0 <= result.ms < 300
        assert result.timing in (KERNEL_TIMINGS if sys.platform.startswith("linux") else ("clock",))


def _answer_when_told(server: socket.socket, rcode: int, received: threading.Event, send: threading.Event) -> None:
    """Take one query, signal it arrived, and answer once told to, all off the event loop."""
    data, addr = server.recvfrom(512)
    received.set()
    send.wait(2)
    server.sendto(_reply(struct.unpack("!H", data[:2])[0], rcode), addr)


# Loopback only, as above; the server runs on its own thread so it answers while the loop is busy.
@pytest.mark.usefixtures("socket_enabled")
async def test_timed_query_excludes_busy_loop() -> None:
    """A reply that arrives while the event loop is busy is timed at its arrival (ADR-019)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as server:
        server.bind(("127.0.0.1", 0))
        server.settimeout(2)
        received, send = threading.Event(), threading.Event()
        thread = threading.Thread(target=_answer_when_told, args=(server, RCODE_NXDOMAIN, received, send))
        thread.start()
        task = asyncio.create_task(timed_query("127.0.0.1", timeout_s=2, port=server.getsockname()[1]))
        while not received.is_set():
            await asyncio.sleep(0.001)
        send.set()
        time.sleep(BUSY_LOOP_S)  # the loop does other work while the reply arrives
        result = await task
        thread.join()
    assert result is not None and result.ms < BUSY_LOOP_S * 1000 / 2


def txt_reply(query: bytes, rcode: int, texts: list[list[str]]) -> bytes:
    """Answer query with TXT records; each answer's name is a pointer to the question (RFC 1035 § 4.1.4)."""
    query_id = struct.unpack("!H", query[:2])[0]
    header = struct.pack("!HHHHHH", query_id, 0x8180 | rcode, 1, len(texts), 0, 0)
    answers = b""
    for strings in texts:
        rdata = b"".join(bytes([len(x)]) + x.encode() for x in strings)
        answers += b"\xc0\x0c" + struct.pack("!HHIH", QTYPE_TXT, 1, 300, len(rdata)) + rdata
    return header + query[12:] + answers


# TXT answers in a reply -> strings returned; split strings are joined
# fmt: off
TXT_PARSE_CASES = [
    ("one answer",      [["15169 | 8.8.8.0/24 | US | arin | 1992-12-01"]],
                        ["15169 | 8.8.8.0/24 | US | arin | 1992-12-01"]),
    ("split string",    [["15169 | GOOGLE", " - Google LLC, US"]], ["15169 | GOOGLE - Google LLC, US"]),
    ("two answers",     [["a"], ["b"]],                             ["a", "b"]),
    ("no answers",      [],                                         []),
]
# fmt: on


@pytest.mark.parametrize(("description", "texts", "expected"), TXT_PARSE_CASES, ids=[c[0] for c in TXT_PARSE_CASES])
def test_parse_txt_answers(description: str, texts: list[list[str]], expected: list[str]) -> None:
    """TXT strings are read from the answer section, past compressed names."""
    query = build_query(0x1234, "8.8.8.8.origin.asn.cymru.com", QTYPE_TXT)
    assert parse_txt_answers(txt_reply(query, RCODE_NOERROR, texts)) == expected


def test_build_query_txt_type() -> None:
    """The question carries the requested type."""
    assert build_query(1, "example.com", QTYPE_TXT)[-4:] == struct.pack("!HH", QTYPE_TXT, 1)


class _TxtServer(asyncio.DatagramProtocol):
    """In-process DNS server answering TXT queries with a fixed reply."""

    def __init__(self, rcode: int, texts: list[list[str]]) -> None:
        self.rcode, self.texts = rcode, texts
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport: asyncio.BaseTransport) -> None:
        self.transport = transport  # type: ignore[assignment]

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        if self.transport:
            self.transport.sendto(txt_reply(data, self.rcode, self.texts), addr)


# Server reply -> query_txt result ([] = name has no record, None = failed)
# fmt: off
QUERY_TXT_CASES = [
    ("answer",   RCODE_NOERROR,  [["x | y"]], ["x | y"]),
    ("nxdomain", RCODE_NXDOMAIN, [],          []),
    ("servfail", 2,              [],          None),
]
# fmt: on


# Loopback only: an in-process server on 127.0.0.1. The fixture, not the enable_socket marker: it
# runs after every plugin's setup hook, so HA's socket block cannot follow it.
@pytest.mark.usefixtures("socket_enabled")
@pytest.mark.parametrize(
    ("description", "rcode", "texts", "expected"), QUERY_TXT_CASES, ids=[c[0] for c in QUERY_TXT_CASES]
)
async def test_query_txt(description: str, rcode: int, texts: list[list[str]], expected: list[str] | None) -> None:
    """A TXT query returns its answers, [] for no such name, None on failure."""
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(lambda: _TxtServer(rcode, texts), local_addr=("127.0.0.1", 0))
    try:
        result = await query_txt("127.0.0.1", "example.com", 0.3, port=transport.get_extra_info("sockname")[1])
    finally:
        transport.close()
    assert result == expected


async def test_timed_query_no_route() -> None:
    """A server the host has no route to fails at connect, before anything is sent: None."""
    sock = MagicMock()
    sock.__enter__.return_value = sock
    sock.connect.side_effect = OSError("network is unreachable")
    with patch("solentlabs.internet_health_monitor_core.dns_probe.socket.socket", return_value=sock):
        assert await timed_query("192.0.2.1", timeout_s=0.3) is None
    sock.send.assert_not_called()
