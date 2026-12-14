"""The interface every OS module implements, and the data it returns."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple, Protocol

from ..timed_exchange import Timing

# What Linux reports for the default route's interface (ADR-022); in a container without
# host networking it is the container's own interface (.github/README.md § Known Limitations).
ConnectionType = Literal["wifi", "bridge", "virtual", "ethernet", "unknown"]


@dataclass
class HostEnvironment:
    """Information about the host environment."""

    # Network connection
    connection_type: ConnectionType = "unknown"
    interface_name: str | None = None

    # Container/virtualization
    container_type: str | None = None  # docker, podman, lxc, None (native)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary."""
        return {
            "connection_type": self.connection_type,
            "interface_name": self.interface_name,
            "container_type": self.container_type,
        }


def is_ip(value: str) -> bool:
    """Whether *value* is a literal IPv4 or IPv6 address: the only thing a probe may target."""
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


# How pings are sent: Core's own ICMP socket (ADR-023), the ping command, or Windows' IcmpSendEcho
PingMethod = Literal["unprivileged_socket", "raw_socket", "ping_command", "icmp_send_echo"]


class Ping(NamedTuple):
    """One echo: whether it was answered, the round trip in ms, and how Core timed it."""

    reached: bool
    ms: float | None
    timing: Timing | None  # None: timed by the ping command or Windows, not by Core


class UnsupportedPlatformError(RuntimeError):
    """Raised when no OS module exists for the running platform."""


class Platform(Protocol):
    """OS-specific probes. Everything else in Core is shared across OSes."""

    name: str

    @property
    def ping_method(self) -> PingMethod:
        """How this platform sends pings, chosen once per run."""
        ...

    async def default_gateway(self) -> str | None:
        """Return the default gateway IP, or None if there is none."""
        ...

    async def system_dns(self) -> str | None:
        """Return the first DNS server the OS is configured to use, or None."""
        ...

    async def ping(self, host: str, timeout_s: int) -> Ping:
        """Send one echo request off the event loop."""
        ...

    def echo(self, host: str, timeout_s: int) -> Ping:
        """Send one echo request and wait for it, blocking: run on a worker thread (ADR-019)."""
        ...

    async def trace(self, target: str, max_hops: int) -> dict[int, str]:
        """Return {hop number: IP} for hops 1 to max_hops; unanswered hops are left out."""
        ...

    async def host_environment(self, chassis: str | None = None) -> HostEnvironment:
        """Describe the host: connection type, given HA's chassis where it has one, and container."""
        ...

    def missing_tools(self) -> list[str]:
        """Return required system tools that are not installed (blocking: run in an executor)."""
        ...

    def missing_optional_tools(self) -> list[str]:
        """Return optional tools that are not installed; each disables part of the measurements."""
        ...
