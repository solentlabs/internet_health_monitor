"""Latency around every speed test, the same for every backend, and Waveform's grade (ADR-017).

An echo goes to each target every 0.1 s, 8 s idle and then while the backend
loads each direction; each is timed off the event loop by the platform's own
echo (ADR-019). The grade comes from one measured input, the larger latency
increase under load, read against a cited scale (R3), so it is a reading, not
a composite (docs/ARCHITECTURE_DECISIONS.md § ADR-004).
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import statistics
import threading
import time
from collections.abc import Awaitable, Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Literal

from . import timing
from .platforms.base import Ping

Direction = Literal["download", "upload"]
# A blocking echo, as a platform sends one: (address, timeout s) -> the reply
Echo = Callable[[str, int], Ping]

Grade = Literal["A+", "A", "B", "C", "D", "F"]

# Increase in ms below which each grade applies; WORST from the last bound up (R3).
SCALE: tuple[tuple[float, Grade], ...] = (
    (5.0, "A+"),
    (30.0, "A"),
    (60.0, "B"),
    (200.0, "C"),
    (400.0, "D"),
)


WORST: Grade = "F"
# "Anything worse than a B may affect video calls, gaming, and other real-time applications" (R3).
MAY_AFFECT_REAL_TIME: tuple[Grade, ...] = ("C", "D", "F")


def grade(increase_ms: float) -> Grade:
    """Waveform's grade for a latency increase under load."""
    for bound, label in SCALE:
        if increase_ms < bound:
            return label
    return WORST


@dataclass(frozen=True)
class Targets:
    """What a speed test pings: hops 1 to 3 in order (None where not detected) and the internet reference."""

    hops: tuple[str | None, ...]
    reference: str | None

    def addresses(self) -> list[str]:
        """Each address once, hops first."""
        return list(dict.fromkeys(a for a in (*self.hops, self.reference) if a))


@dataclass(frozen=True)
class Sample:
    """One answered echo: when it was sent and its reply was in (time.perf_counter s), and its round trip."""

    sent: float
    received: float
    ms: float


class LoadWindows:
    """When each direction's load ran (time.perf_counter s): the backend marks it, the probes are read against it."""

    def __init__(self) -> None:
        """No direction has run yet."""
        self.windows: dict[Direction, tuple[float, float]] = {}

    @contextlib.contextmanager
    def loading(self, direction: Direction) -> Iterator[None]:
        """Mark the block as *direction*'s load, from its start to its end."""
        start = time.perf_counter()
        try:
            yield
        finally:
            self.windows[direction] = (start, time.perf_counter())


def phase_mean(samples: Sequence[Sample], start: float, end: float) -> float | None:
    """The mean round trip of echoes sent in [start, end] whose reply came before end, to 0.1 ms; None if none."""
    readings = [s.ms for s in samples if s.sent >= start and s.received <= end]
    return round(statistics.fmean(readings), 1) if readings else None


def loaded_mean(samples: Sequence[Sample], window: tuple[float, float]) -> float | None:
    """A direction's mean after its warm-up; the whole run when it ended inside the warm-up (ADR-017)."""
    start, end = window
    warm = start + timing.SPEED_TEST_WARMUP_S
    return phase_mean(samples, warm if warm < end else start, end)


class Probes:
    """An echo to each address every SPEED_TEST_PROBE_INTERVAL_S while running, each on a worker of its own.

    One thread keeps the schedule, so a slow reply never delays the next echo (ADR-019).
    """

    def __init__(self, echo: Echo, addresses: Sequence[str]) -> None:
        """Nothing is sent until the block starts."""
        self._echo, self._addresses = echo, list(addresses)
        self.samples: dict[str, list[Sample]] = {a: [] for a in self._addresses}
        self.sent = 0
        self._stop = threading.Event()
        self._lock = threading.Lock()
        # Enough workers for every echo that can be out at once: each blocks at most the timeout, plus
        # the process grace when the ping command answers (ADR-023). Threads start only as needed.
        echo_bound = timing.DEFAULT_PING_TIMEOUT + timing.PING_PROCESS_GRACE_S
        in_flight = math.ceil(echo_bound / timing.SPEED_TEST_PROBE_INTERVAL_S) + 1
        self._pool = ThreadPoolExecutor(len(self._addresses) * in_flight, thread_name_prefix="ihm-bufferbloat")
        self._scheduler = threading.Thread(target=self._schedule, name="ihm-bufferbloat", daemon=True)

    async def __aenter__(self) -> Probes:
        """Start sending."""
        self._scheduler.start()
        return self

    async def __aexit__(self, *_: object) -> None:
        """Stop sending and wait, off the loop, for every echo still out: none outlives the test."""
        self._stop.set()
        await asyncio.to_thread(self._join)

    def _join(self) -> None:
        """The scheduler, then every worker."""
        self._scheduler.join()
        self._pool.shutdown(wait=True)

    def _schedule(self) -> None:
        """Start one echo per address each interval; a late tick starts the next interval from now, not in a burst."""
        due = time.perf_counter()
        while not self._stop.is_set():
            for address in self._addresses:
                self._pool.submit(self._one, address)
            self.sent += len(self._addresses)
            due = max(due + timing.SPEED_TEST_PROBE_INTERVAL_S, time.perf_counter())
            self._stop.wait(due - time.perf_counter())

    def _one(self, address: str) -> None:
        """One echo; an answered one is kept with when it was sent and answered."""
        sent = time.perf_counter()
        ping = self._echo(address, timing.DEFAULT_PING_TIMEOUT)
        if ping.reached and ping.ms is not None:
            with self._lock:
                self.samples[address].append(Sample(sent, time.perf_counter(), ping.ms))


@dataclass(frozen=True)
class Readings:
    """Latency around one test: the reference's idle and loaded means, each hop's loaded means, the echoes sent."""

    idle_latency_ms: float | None
    download_latency_ms: float | None
    upload_latency_ms: float | None
    hop_download_latency_ms: list[float | None]
    hop_upload_latency_ms: list[float | None]
    pings_sent: int


class Bufferbloat:
    """Latency around one speed test: idle, then each direction the backend loads (ADR-017)."""

    def __init__(self, targets: Targets | None, echo: Echo | None) -> None:
        """No targets, or no way to echo, measures nothing: the test reports throughput only."""
        self.load = LoadWindows()
        self._targets = targets
        addresses = targets.addresses() if targets else []
        self._probes = Probes(echo, addresses) if addresses and echo else None

    @property
    def pings_sent(self) -> int:
        """Echoes started so far, answered or not."""
        return self._probes.sent if self._probes else 0

    async def measure[T](self, test: Callable[[], Awaitable[T]]) -> tuple[T, Readings | None]:
        """Probe 8 s idle, run *test* (which marks its load in self.load); its result and the readings, if any."""
        if self._probes is None or self._targets is None:
            return await test(), None
        async with self._probes:
            start = time.perf_counter()
            await asyncio.sleep(timing.SPEED_TEST_IDLE_S)
            idle = (start, time.perf_counter())
            result = await test()
        samples, windows, reference = self._probes.samples, self.load.windows, self._targets.reference

        def loaded(address: str | None, direction: Direction) -> float | None:
            window = windows.get(direction)
            return loaded_mean(samples[address], window) if address and window else None

        hops = self._targets.hops
        return result, Readings(
            idle_latency_ms=phase_mean(samples[reference], *idle) if reference else None,
            download_latency_ms=loaded(reference, "download"),
            upload_latency_ms=loaded(reference, "upload"),
            hop_download_latency_ms=[loaded(hop, "download") for hop in hops],
            hop_upload_latency_ms=[loaded(hop, "upload") for hop in hops],
            pings_sent=self._probes.sent,
        )
