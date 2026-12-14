"""Bufferbloat: latency around every speed test, its increase under load and Waveform's grade (ADR-017, R3)."""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any

import aiohttp
import pytest

from solentlabs.internet_health_monitor_core import bufferbloat, speed_test_runner, timing
from solentlabs.internet_health_monitor_core.bufferbloat import LoadWindows, Sample, Targets, grade
from solentlabs.internet_health_monitor_core.platforms.base import Ping
from solentlabs.internet_health_monitor_core.speed_test import DataLimit, SpeedTestError, SpeedTestResult, Transfer
from solentlabs.internet_health_monitor_core.speed_test_runner import run_speed_test

LIMIT = DataLimit(4, 4)

# Increase in ms -> grade. Each bound belongs to the grade below it ("Less than 5 ms" is A+).
# ┌──────────┬───────┐
# │ ms       │ grade │
# ├──────────┼───────┤
# │ -2       │ A+    │
# │ 0 to 4.9 │ A+    │
# │ 5        │ A     │
# │ 29.9     │ A     │
# │ 30       │ B     │
# │ 59.9     │ B     │
# │ 60       │ C     │
# │ 199.9    │ C     │
# │ 200      │ D     │
# │ 399.9    │ D     │
# │ 400      │ F     │
# └──────────┴───────┘
# fmt: off
GRADE_CASES: list[tuple[float, str]] = [
    (-2.0,  "A+"), (0.0,   "A+"), (4.9,   "A+"),
    (5.0,   "A"),  (29.9,  "A"),
    (30.0,  "B"),  (59.9,  "B"),
    (60.0,  "C"),  (199.9, "C"),
    (200.0, "D"),  (399.9, "D"),
    (400.0, "F"),  (5000.0, "F"),
]
# fmt: on


@pytest.mark.parametrize("increase,expected", GRADE_CASES)
def test_grade(increase: float, expected: str) -> None:
    """Waveform's thresholds, each an upper bound."""
    assert grade(increase) == expected


# (idle, download loaded, upload loaded) -> (download increase, upload increase, grade).
# The worse direction decides the grade; a missing reading gives no grade.
# Loaded below idle reads 0, as Waveform shows it (REFERENCES.md § R3).
# fmt: off
RESULT_CASES: list[tuple[str, tuple[float | None, ...], tuple[float | None, float | None, str | None]]] = [
    ("upload worse",     (12.0, 48.5, 310.0), (36.5, 298.0, "D")),
    ("download worse",   (12.0, 75.0, 20.0),  (63.0, 8.0,   "C")),
    ("both quiet",       (12.0, 13.0, 14.9),  (1.0,  2.9,   "A+")),
    ("idle above loaded", (25.3, 23.6, 20.7), (0.0,  0.0,   "A+")),
    ("one below idle",   (12.0, 11.0, 20.0),  (0.0,  8.0,   "A")),
    ("no idle reading",  (None, 48.5, 310.0), (None, None,  None)),
    ("no upload reading", (12.0, 48.5, None), (36.5, None,  None)),
]
# fmt: on


@pytest.mark.parametrize("description,latencies,expected", RESULT_CASES, ids=[c[0] for c in RESULT_CASES])
def test_result_increases_and_grade(
    description: str, latencies: tuple[float | None, ...], expected: tuple[float | None, float | None, str | None]
) -> None:
    """Each direction's increase over idle; the grade is the worse one's, as Waveform grades."""
    idle, down, up = latencies
    result = SpeedTestResult("cloudflare", "s", 100.0, 10.0, idle, down, up, 1.0, 0.0)
    got = (result.download_latency_increase_ms, result.upload_latency_increase_ms, result.bufferbloat_grade)
    assert got == expected
    # The number the grade reads: the larger increase, only when both exist.
    larger = max(expected[0], expected[1]) if None not in expected[:2] else None  # type: ignore[type-var]
    assert result.bufferbloat_increase_ms == larger
    data = result.to_dict()
    assert (data["download_latency_increase_ms"], data["bufferbloat_grade"]) == (expected[0], expected[2])
    assert data["bufferbloat_increase_ms"] == larger


# Replies (sent s, received s, ms) and a phase (start s, end s) -> the phase's mean (ADR-017).
# fmt: off
PHASE_CASES: list[tuple[str, list[tuple[float, float, float]], tuple[float, float], float | None]] = [
    ("mean, not median",       [(1.0, 1.01, 10.0), (1.1, 1.11, 10.0), (1.2, 1.24, 40.0)], (0.0, 8.0), 20.0),
    ("sent before the phase",  [(0.9, 1.01, 99.0), (1.1, 1.11, 10.0)],                     (1.0, 8.0), 10.0),
    ("reply after its end",    [(1.0, 1.01, 10.0), (7.9, 8.05, 150.0)],                    (0.0, 8.0), 10.0),
    ("to 0.1 ms",              [(1.0, 1.01, 10.04), (1.1, 1.11, 10.0)],                    (0.0, 8.0), 10.0),
    ("no reply in it",         [(9.0, 9.01, 10.0)],                                        (0.0, 8.0), None),
]

# A direction's load window -> what its mean reads: after the 4 s warm-up (ADR-017).
# Replies every 1 s from 10 s, 10 ms before 14 s and 30 ms from it.
LOADED_CASES: list[tuple[str, tuple[float, float], float | None]] = [
    ("warm-up left out",           (10.0, 20.0), 30.0),
    ("limit inside the warm-up",   (10.0, 12.5), 10.0),  # the whole run is measured
]
# fmt: on


@pytest.mark.parametrize(("description", "replies", "phase", "expected"), PHASE_CASES, ids=[c[0] for c in PHASE_CASES])
def test_phase_mean(
    description: str, replies: list[tuple[float, float, float]], phase: tuple[float, float], expected: float | None
) -> None:
    """A phase's mean counts each echo sent in it whose reply came back before it ended."""
    assert bufferbloat.phase_mean([Sample(*r) for r in replies], *phase) == expected


@pytest.mark.parametrize(("description", "window", "expected"), LOADED_CASES, ids=[c[0] for c in LOADED_CASES])
def test_loaded_mean(description: str, window: tuple[float, float], expected: float | None) -> None:
    """Loaded latency leaves out each direction's first 4 s; a direction shorter than that counts whole."""
    samples = [Sample(t, t + 0.01, 10.0 if t < 14.0 else 30.0) for t in range(10, 20)]
    assert bufferbloat.loaded_mean(samples, window) == expected


class _Echo:
    """A platform's blocking echo: each target answers after its own delay, or never."""

    def __init__(self, delays: dict[str, float | None]) -> None:
        self.delays = delays
        self.sent: list[tuple[str, float]] = []
        self.lock = threading.Lock()

    def __call__(self, host: str, timeout_s: int) -> Ping:
        with self.lock:
            self.sent.append((host, time.perf_counter()))
        delay = self.delays[host]
        if delay is None:
            time.sleep(0.05)  # waits for a reply that never comes
            return Ping(False, None, None)
        time.sleep(delay)
        return Ping(True, delay * 1000, "driver")


@pytest.fixture
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    """Short phases, an echo every 10 ms: a test of the method, not of the clock."""
    monkeypatch.setattr(timing, "SPEED_TEST_PROBE_INTERVAL_S", 0.01)
    monkeypatch.setattr(timing, "SPEED_TEST_IDLE_S", 0.15)
    monkeypatch.setattr(timing, "SPEED_TEST_WARMUP_S", 0.05)


@pytest.mark.usefixtures("fast")
async def test_slow_reply_never_delays_the_next() -> None:
    """Echoes go out on schedule while earlier ones wait, each on its own worker; all are joined at the end."""
    await asyncio.to_thread(lambda: None)  # the loop's own executor stays, as a host's does
    before = set(threading.enumerate())
    echo = _Echo({"198.51.100.1": 0.1, "192.168.1.1": 0.001})
    async with bufferbloat.Probes(echo, ["198.51.100.1", "192.168.1.1"]) as probes:
        await asyncio.sleep(0.2)
    slow = [t for host, t in echo.sent if host == "198.51.100.1"]
    assert len(slow) >= 10  # every 10 ms for 0.2 s, though each reply takes 100 ms
    assert set(threading.enumerate()) <= before
    assert probes.sent == len(echo.sent)
    assert all(s.ms == pytest.approx(100.0) for s in probes.samples["198.51.100.1"])


@pytest.mark.usefixtures("fast")
async def test_ping_command_echoes_go_out_on_schedule(monkeypatch: pytest.MonkeyPatch) -> None:
    """The ping command can block past the timeout by its process grace; echoes still start every interval."""
    monkeypatch.setattr(timing, "DEFAULT_PING_TIMEOUT", 0.02)
    monkeypatch.setattr(timing, "PING_PROCESS_GRACE_S", 0.08)
    echo = _Echo({"198.51.100.1": 0.09})  # within timeout plus grace, as `ping` can take
    async with bufferbloat.Probes(echo, ["198.51.100.1"]):
        await asyncio.sleep(0.2)
        stopped = time.perf_counter()
    on_time = [t for _, t in echo.sent if t < stopped]
    assert len(on_time) >= 10  # every 10 ms for 0.2 s, none left queued for the join


class _Backend:
    """A backend that only loads: each direction marked for *load_s*, or a failure partway."""

    name = "cloudflare"

    def __init__(self, load_s: float = 0.1, fail: bool = False) -> None:
        self.load_s, self.fail = load_s, fail

    async def run(self, session: Any, limit: DataLimit, transfer: Transfer, load: LoadWindows) -> SpeedTestResult:
        for direction in ("download", "upload"):
            with load.loading(direction):  # type: ignore[arg-type]
                await asyncio.sleep(self.load_s)
                if self.fail:
                    raise aiohttp.ClientConnectionError("refused")
        return SpeedTestResult("cloudflare", "s", 100.0, 10.0, None, None, None, 1.0, 0.0)


class _Platform:
    """A platform with only what bufferbloat uses: its blocking echo."""

    def __init__(self, echo: _Echo) -> None:
        self.echo = echo


REFERENCE, HOP_1, HOP_2 = "1.1.1.1", "192.168.1.1", "10.0.0.1"

# Targets -> what the result reads, with the reference at 20 ms and hops 1 and 2 answering (ADR-017).
# fmt: off
TARGET_CASES: list[tuple[str, Targets | None, bool, bool]] = [
    # (description,         targets,                                        reference read, hops read)
    ("hops and reference",  Targets((HOP_1, HOP_2, None), REFERENCE),       True,           True),
    ("reference off",       Targets((HOP_1, HOP_2, None), None),            False,          True),
    ("nothing to ping",     None,                                           False,          False),
]
# fmt: on


@pytest.mark.usefixtures("fast")
@pytest.mark.parametrize(
    ("description", "targets", "reference", "hops"), TARGET_CASES, ids=[c[0] for c in TARGET_CASES]
)
async def test_latency_around_a_test(
    monkeypatch: pytest.MonkeyPatch, description: str, targets: Targets | None, reference: bool, hops: bool
) -> None:
    """Idle, then each direction loaded: the reference's means are the test's latency, each hop's its own."""
    monkeypatch.setattr(speed_test_runner, "_backends", lambda: {"cloudflare": _Backend})
    echo = _Echo({REFERENCE: 0.02, HOP_1: 0.001, HOP_2: 0.008})
    result = await run_speed_test("cloudflare", None, LIMIT, targets, _Platform(echo))  # type: ignore[arg-type]
    ms = (result.idle_latency_ms, result.download_latency_ms, result.upload_latency_ms)
    assert ms == ((20.0, 20.0, 20.0) if reference else (None, None, None))
    assert result.bufferbloat_grade == ("A+" if reference else None)
    if hops:
        assert result.hop_download_latency_ms[2] is None  # no hop 3
        assert result.hop_download_latency_ms[1] == pytest.approx(8.0, abs=0.5)
        assert result.hop_upload_latency_ms[0] == pytest.approx(1.0, abs=0.5)
    else:
        assert (result.hop_download_latency_ms, result.hop_upload_latency_ms) == ([], [])
    assert result.pings_sent == len(echo.sent)
    assert (result.pings_sent > 0) == (targets is not None)


@pytest.mark.usefixtures("fast")
async def test_failed_test_reports_its_pings(monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that fails partway still counts the pings it sent, as it counts the data it moved."""
    monkeypatch.setattr(speed_test_runner, "_backends", lambda: {"cloudflare": lambda: _Backend(fail=True)})
    echo = _Echo({REFERENCE: 0.001})
    with pytest.raises(SpeedTestError) as err:
        await run_speed_test("cloudflare", None, LIMIT, Targets((), REFERENCE), _Platform(echo))  # type: ignore[arg-type]
    assert err.value.pings_sent == len(echo.sent) > 0


@pytest.mark.usefixtures("fast")
async def test_silent_target_reads_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """A target that never answers has no reading, and no grade comes from it."""
    monkeypatch.setattr(speed_test_runner, "_backends", lambda: {"cloudflare": _Backend})
    echo = _Echo({REFERENCE: None, HOP_1: 0.001})
    targets = Targets((HOP_1, None, None), REFERENCE)
    result = await run_speed_test("cloudflare", None, LIMIT, targets, _Platform(echo))  # type: ignore[arg-type]
    assert (result.idle_latency_ms, result.bufferbloat_grade) == (None, None)
    assert result.hop_download_latency_ms[0] is not None


def test_targets_pinged_once() -> None:
    """A reference that is also a hop is pinged once."""
    assert Targets((HOP_1, REFERENCE, None), REFERENCE).addresses() == [HOP_1, REFERENCE]
