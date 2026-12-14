"""Bench Core's ICMP socket against the `ping` command on one Linux host (ADR-023, Open Verification Item 7).

Echoes are interleaved by method, alternating which goes first each round, to the
gateway, a far hop and the internet reference. It prints each method's mean round
trip and jitter (consecutive differences, ADR-009) per target and their difference.
It judges nothing: whether they agree is read from the numbers.

Run on a real Linux host, not WSL, from a copy of Core's source (stdlib only), with
`ping` and, unless --far-hop is given, `traceroute` on the PATH:
    PYTHONPATH=packages/internet_health_monitor_core python3 scripts/dev/bench_icmp.py > bench.json
On NixOS: sudo nix-shell -p python3 traceroute --run "PYTHONPATH=... python3 bench_icmp.py > bench.json".
Options: --rounds N (default 200), --far-hop ADDRESS (else traced), --reference ADDRESS.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time

from solentlabs.internet_health_monitor_core.network_diagnostics import consecutive_jitter
from solentlabs.internet_health_monitor_core.platforms import linux

TIMEOUT_S = 2
PAUSE_S = 0.2  # between rounds, so neither method's echo queues behind the other's


def _summary(rtts: list[float], sent: int) -> dict[str, float | int | None]:
    """Mean, median and jitter of the replies, and how many were lost."""
    return {
        "replies": len(rtts),
        "lost": sent - len(rtts),
        "mean_ms": round(statistics.fmean(rtts), 3) if rtts else None,
        "median_ms": round(statistics.median(rtts), 3) if rtts else None,
        "jitter_ms": round(j, 3) if (j := consecutive_jitter(rtts)) is not None else None,
    }


def _bench(target: str, kind: linux.IcmpSocket, rounds: int) -> dict[str, object]:
    """Interleave socket and ping-command echoes to one target."""
    by_method: dict[str, list[float]] = {"socket": [], "ping_command": []}
    timings: dict[str, int] = {}
    for n in range(rounds):
        order = ("socket", "ping_command") if n % 2 == 0 else ("ping_command", "socket")
        for method in order:
            if method == "socket":
                reply = linux._echo_blocking(target, kind, TIMEOUT_S)
                if reply is not None:
                    by_method[method].append(reply.ms)
                    timings[reply.timing] = timings.get(reply.timing, 0) + 1
            else:
                ping = linux._ping_command(target, TIMEOUT_S)
                if ping.reached and ping.ms is not None:
                    by_method[method].append(ping.ms)
        time.sleep(PAUSE_S)
    socket_s, command_s = _summary(by_method["socket"], rounds), _summary(by_method["ping_command"], rounds)
    diff = {
        k: round(socket_s[k] - command_s[k], 3)  # type: ignore[operator]
        for k in ("mean_ms", "median_ms", "jitter_ms")
        if socket_s[k] is not None and command_s[k] is not None
    }
    return {
        "target": target,
        "socket": socket_s,
        "ping_command": command_s,
        "socket_minus_command": diff,
        "socket_timed_by": timings,
    }


async def _targets(far_hop: str | None, reference: str) -> list[str]:
    """The gateway from the default route, a far hop (traced if not given) and the reference."""
    gateway, _ = await linux._default_route()
    platform = linux.LinuxPlatform()
    if far_hop is None:
        hops = await platform.trace(reference, 3)
        far_hop = hops.get(3) or hops.get(2)
    return [t for t in (gateway, far_hop, reference) if t]


def main() -> int:
    """Run the bench and print one JSON document."""
    parser = argparse.ArgumentParser(description="Bench Core's ICMP socket against the ping command (ADR-023).")
    parser.add_argument("--rounds", type=int, default=200)
    parser.add_argument("--far-hop")
    parser.add_argument("--reference", default="1.1.1.1")
    args = parser.parse_args()
    kind = linux.choose_icmp_socket()
    if kind is None:
        print("No ICMP socket opens for this user (ping_group_range, or root/CAP_NET_RAW): nothing to bench.")
        return 1
    targets = asyncio.run(_targets(args.far_hop, args.reference))
    print(f"socket: {kind}; targets: {', '.join(targets)}; {args.rounds} rounds each", file=sys.stderr)
    results = [_bench(t, kind, args.rounds) for t in targets]
    print(json.dumps({"socket_kind": kind, "rounds": args.rounds, "results": results}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
