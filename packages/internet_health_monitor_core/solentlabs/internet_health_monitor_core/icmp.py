"""ICMP echo messages: build a request, compute the checksum, match a reply.

Message format per RFC 792, checksum per RFC 1071 (docs/REFERENCES.md § R39).
This module holds only the bytes; sending and timing are the timed exchange's
(docs/ARCHITECTURE_DECISIONS.md § ADR-019, ADR-023). On an unprivileged ICMP
socket the kernel replaces the identifier with the socket's port, so the
caller matches on that port; a raw socket returns each reply after its IPv4
header and also receives other programs' replies (R39).
"""

from __future__ import annotations

import struct

ECHO_REQUEST = 8
ECHO_REPLY = 0
# Data octets after the 8-octet header: ping's default, 64 octets in all.
ECHO_DATA_SIZE = 56
_HEADER = struct.Struct("!BBHHH")
_DATA = bytes(ECHO_DATA_SIZE)


def checksum(data: bytes) -> int:
    """The one's complement of the one's complement sum of data's 16-bit words (RFC 1071)."""
    if len(data) % 2:
        data += b"\x00"
    total: int = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def build_echo_request(ident: int, seq: int) -> bytes:
    """An echo request (type 8, code 0) carrying ident and seq, with its checksum (RFC 792)."""
    body = _HEADER.pack(ECHO_REQUEST, 0, 0, ident, seq) + _DATA
    return body[:2] + struct.pack("!H", checksum(body)) + body[4:]


def is_reply_to(packet: bytes, ident: int, seq: int, ip_header: bool) -> bool:
    """Whether packet is an intact echo reply to the request (ident, seq).

    ip_header: the packet starts with its IPv4 header, as on a raw socket.
    """
    if ip_header:
        if not packet:
            return False
        packet = packet[(packet[0] & 0x0F) * 4 :]
    if len(packet) < _HEADER.size or checksum(packet) != 0:
        return False
    icmp_type, code, _, reply_ident, reply_seq = _HEADER.unpack_from(packet)
    return (icmp_type, code, reply_ident, reply_seq) == (ECHO_REPLY, 0, ident, seq)
