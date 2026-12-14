"""Tests for the ICMP echo module: request bytes, checksum and reply matching (RFC 792, R39)."""

from __future__ import annotations

import struct

import pytest

from solentlabs.internet_health_monitor_core.icmp import (
    ECHO_DATA_SIZE,
    build_echo_request,
    checksum,
    is_reply_to,
)

IDENT = 0x1234
SEQ = 7


def _message(icmp_type: int, ident: int, seq: int, data: bytes = b"\x00" * ECHO_DATA_SIZE) -> bytes:
    """An ICMP message with a correct checksum (RFC 792)."""
    body = struct.pack("!BBHHH", icmp_type, 0, 0, ident, seq) + data
    return body[:2] + struct.pack("!H", checksum(body)) + body[4:]


def _ip_header(ihl_words: int = 5) -> bytes:
    """An IPv4 header of ihl_words 32-bit words, protocol ICMP; raw sockets return one (raw(7), R39)."""
    header = struct.pack("!BBHHHBBH4s4s", 0x40 | ihl_words, 0, 0, 0, 0, 64, 1, 0, bytes(4), bytes(4))
    return header + b"\x01\x01\x01\x00" * (ihl_words - 5)  # options: NOP padding


def _bad_checksum(message: bytes) -> bytes:
    """The message with one checksum bit flipped."""
    return message[:2] + bytes([message[2] ^ 0x01]) + message[3:]


# Checksum cases (RFC 1071 § 3 example; odd length padded with a zero octet, RFC 792)
# fmt: off
CHECKSUM_CASES = [
    ("rfc1071 example", bytes.fromhex("0001f203f4f5f6f7"), 0x220D),
    ("odd length",      b"\x01",                           0xFEFF),
    ("all zero",        bytes(4),                          0xFFFF),
]
# fmt: on

# Packet, whether it starts with an IPv4 header -> whether it replies to echo (IDENT, SEQ)
# fmt: off
REPLY_CASES = [
    ("reply, datagram socket",   _message(0, IDENT, SEQ),                         False, True),
    ("reply, raw socket",        _ip_header() + _message(0, IDENT, SEQ),          True,  True),
    ("reply, ip options",        _ip_header(6) + _message(0, IDENT, SEQ),         True,  True),
    ("another program's ident",  _ip_header() + _message(0, 0x9999, SEQ),         True,  False),
    ("an earlier sequence",      _message(0, IDENT, SEQ - 1),                     False, False),
    ("our own echo request",     _ip_header() + _message(8, IDENT, SEQ),          True,  False),
    ("destination unreachable",  _ip_header() + _message(3, IDENT, SEQ),          True,  False),
    ("bad checksum",             _bad_checksum(_message(0, IDENT, SEQ)),          False, False),
    ("truncated",                _message(0, IDENT, SEQ)[:6],                     False, False),
    ("ip header only",           _ip_header(),                                    True,  False),
    ("empty",                    b"",                                             True,  False),
]
# fmt: on


@pytest.mark.parametrize(("description", "data", "expected"), CHECKSUM_CASES, ids=[c[0] for c in CHECKSUM_CASES])
def test_checksum(description: str, data: bytes, expected: int) -> None:
    """The one's complement of the one's complement sum of 16-bit words (RFC 1071)."""
    assert checksum(data) == expected


def test_build_echo_request() -> None:
    """Type 8, code 0, the identifier and sequence number, ECHO_DATA_SIZE data octets, a checksum that checks."""
    packet = build_echo_request(IDENT, SEQ)
    icmp_type, code, _, ident, seq = struct.unpack_from("!BBHHH", packet)
    assert (icmp_type, code, ident, seq) == (8, 0, IDENT, SEQ)
    assert len(packet) == 8 + ECHO_DATA_SIZE
    assert checksum(packet) == 0  # RFC 1071: the sum over the message, checksum included, is all ones


def test_echo_is_64_octets() -> None:
    """ping's default size; the size ADR-017's data cost counts."""
    assert len(build_echo_request(IDENT, SEQ)) == 64


@pytest.mark.parametrize(("description", "data", "ip", "expected"), REPLY_CASES, ids=[c[0] for c in REPLY_CASES])
def test_is_reply_to(description: str, data: bytes, ip: bool, expected: bool) -> None:
    """Only an intact echo reply carrying our identifier and sequence number matches."""
    assert is_reply_to(data, IDENT, SEQ, ip_header=ip) is expected


def test_reply_to_built_request() -> None:
    """A peer's reply to our request (type changed to 0, checksum recomputed, data returned) matches it."""
    request = build_echo_request(IDENT, SEQ)
    body = b"\x00\x00\x00\x00" + request[4:]
    reply = body[:2] + struct.pack("!H", checksum(body)) + body[4:]
    assert is_reply_to(reply, IDENT, SEQ, ip_header=False)
