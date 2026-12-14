"""Speed tests: one interface and one result that every backend shares (ADR-003).

Each backend lives in `backends/` and implements `SpeedTestBackend`: it only
loads the line and reports throughput. Hosts run one through
`speed_test_runner.run_speed_test`, which alone knows the backends, so this
module imports none of them. Latency is `bufferbloat.py`'s (ADR-017).
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from importlib.metadata import PackageNotFoundError, version
from typing import Any, Literal, Protocol

import aiohttp

from .bufferbloat import Grade, LoadWindows, grade

BackendName = Literal["cloudflare", "mlab", "librespeed"]
# What stopped a direction: its time window (or, for M-Lab's download, the server), or its data limit.
EndedBy = Literal["time", "data_limit"]

try:
    _VERSION = version("solentlabs-internet-health-monitor-core")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without install metadata
    _VERSION = "0"

CLIENT_NAME = "internet-health-monitor"
CLIENT_VERSION = _VERSION
# Honest identification (ADR-003): every request a backend sends carries this.
USER_AGENT = f"{CLIENT_NAME}/{CLIENT_VERSION} (+https://github.com/solentlabs/internet_health_monitor)"


class SpeedTestError(Exception):
    """A speed test could not produce a result; the message says why.

    It still reports the data it moved and the pings it sent before failing, which count in usage totals.
    """

    def __init__(self, message: str, downloaded_mb: float = 0.0, uploaded_mb: float = 0.0, pings_sent: int = 0) -> None:
        """Record the reason, the MB received and sent, and the pings sent before the failure."""
        super().__init__(message)
        self.downloaded_mb = downloaded_mb
        self.uploaded_mb = uploaded_mb
        self.pings_sent = pings_sent


@dataclass
class Transfer:
    """Bytes a test has moved so far: received, and handed to the network to send."""

    downloaded: int = 0
    uploaded: int = 0

    def mb(self) -> tuple[float, float]:
        """(downloaded, uploaded) in MB, to 0.1."""
        return round(self.downloaded / 1e6, 1), round(self.uploaded / 1e6, 1)


@dataclass(frozen=True)
class DataLimit:
    """MB each direction may use; a direction stops when it reaches its own."""

    download_mb: int
    upload_mb: int

    @classmethod
    def even(cls, total_mb: int) -> DataLimit:
        """A limit for the whole test, split evenly between the directions."""
        return cls(total_mb // 2, total_mb - total_mb // 2)

    @property
    def total_mb(self) -> int:
        """Both directions together: the most the test may use."""
        return self.download_mb + self.upload_mb


@dataclass(frozen=True)
class SpeedTestResult:
    """One completed test. Latencies are IHM's own: means in ms of pings to the internet reference (ADR-017).

    None where there is no reading: the reference Off, or no reply in the phase.
    """

    backend: BackendName
    server: str
    download_mbps: float
    upload_mbps: float
    idle_latency_ms: float | None
    download_latency_ms: float | None
    upload_latency_ms: float | None
    data_used_mb: float
    started_at: float
    downloaded_mb: float = 0.0  # the two parts of data_used_mb
    uploaded_mb: float = 0.0
    # How each direction ended, and how long it was loaded, in seconds: whether the test was whole.
    download_ended_by: EndedBy | None = None
    upload_ended_by: EndedBy | None = None
    download_s: float | None = None
    upload_s: float | None = None
    # Each hop's mean while loaded, hops 1 to 3 (None: no reading); empty when nothing was pinged.
    hop_download_latency_ms: list[float | None] = field(default_factory=list)
    hop_upload_latency_ms: list[float | None] = field(default_factory=list)
    pings_sent: int = 0  # every echo the test's latency readings sent, answered or not

    @property
    def download_latency_increase_ms(self) -> float | None:
        """Loaded minus idle latency while downloading: bufferbloat in that direction."""
        return _increase(self.download_latency_ms, self.idle_latency_ms)

    @property
    def upload_latency_increase_ms(self) -> float | None:
        """Loaded minus idle latency while uploading: bufferbloat in that direction."""
        return _increase(self.upload_latency_ms, self.idle_latency_ms)

    @property
    def bufferbloat_increase_ms(self) -> float | None:
        """The larger of the two increases, which the grade reads; None without both."""
        down, up = self.download_latency_increase_ms, self.upload_latency_increase_ms
        return max(down, up) if down is not None and up is not None else None

    @property
    def bufferbloat_grade(self) -> Grade | None:
        """Waveform's grade of the larger increase (bufferbloat.py); None without both."""
        increase = self.bufferbloat_increase_ms
        return grade(increase) if increase is not None else None

    def to_dict(self) -> dict[str, Any]:
        """Plain data for JSON output and diagnostics, with the increases and grade."""
        return {
            **asdict(self),
            "download_latency_increase_ms": self.download_latency_increase_ms,
            "upload_latency_increase_ms": self.upload_latency_increase_ms,
            "bufferbloat_increase_ms": self.bufferbloat_increase_ms,
            "bufferbloat_grade": self.bufferbloat_grade,
        }


def _increase(loaded_ms: float | None, idle_ms: float | None) -> float | None:
    """Loaded minus idle, to 0.1 ms and at least 0, as Waveform shows it (R3); None if either is missing."""
    return max(0.0, round(loaded_ms - idle_ms, 1)) if loaded_ms is not None and idle_ms is not None else None


class SpeedTestBackend(Protocol):
    """One provider. `run` loads both directions and reports throughput, or raises SpeedTestError."""

    @property
    def name(self) -> BackendName:
        """The backend's key in BACKEND_NAMES."""
        ...

    async def run(
        self,
        session: aiohttp.ClientSession,
        limit: DataLimit,
        transfer: Transfer,
        load: LoadWindows,
    ) -> SpeedTestResult:
        """Run one test; each direction stops at its *limit*; add every byte moved to *transfer* as it moves.

        Each direction's load runs inside `load.loading(direction)`, so latency is read against it (ADR-017).
        The result's latencies are None: `bufferbloat.py` fills them.
        """
        ...


BACKEND_NAMES: tuple[BackendName, ...] = ("cloudflare", "mlab", "librespeed")


def now() -> float:
    """Wall-clock start time for results (seconds since the epoch)."""
    return time.time()
