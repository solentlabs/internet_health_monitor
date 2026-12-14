"""M-Lab NDT7 backend: Locate API v2, then the ndt7 WebSocket protocol (REFERENCES.md § R9).

M-Lab publishes every result with the client's public IP address. Hosts must
get the user's informed consent before running this backend (ADR-006).
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, Literal

import aiohttp

from .. import timing
from ..bufferbloat import LoadWindows
from ..speed_test import CLIENT_NAME, CLIENT_VERSION, DataLimit, EndedBy, SpeedTestError, SpeedTestResult, Transfer, now
from ._http import HEADERS, REQUEST_TIMEOUT, check_status

LOCATE_URL = "https://locate.measurementlab.net/v2/nearest/ndt/ndt7"
PROTOCOL = "net.measurementlab.ndt.v7"
DOWNLOAD_KEY = "wss:///ndt/v7/download"
UPLOAD_KEY = "wss:///ndt/v7/upload"
# Upload messages start at 1 << 13 bytes and double, up to 1 << 24 (R9).
FIRST_MESSAGE = 1 << 13
MAX_MESSAGE = 1 << 24
_PAYLOAD = os.urandom(MAX_MESSAGE)
# ClientWSTimeout is an old-style attrs class whose fields pyright cannot see; mypy checks the call.
WS_TIMEOUT = aiohttp.ClientWSTimeout(
    ws_receive=timing.SPEED_TEST_REQUEST_TIMEOUT_S,  # pyright: ignore[reportCallIssue]
    ws_close=timing.SPEED_TEST_NDT7_WS_CLOSE_S,  # pyright: ignore[reportCallIssue]
)


class _Redirected(aiohttp.ClientError):
    """A WebSocket handshake answered with a redirect, which IHM never follows."""


async def _refuse_redirect(_session: object, _context: object, params: aiohttp.TraceRequestRedirectParams) -> None:
    """Stop before a redirect is followed, so a server cannot aim the test's load elsewhere."""
    raise _Redirected(f"M-Lab server redirected to {params.response.headers.get('Location')}")


@asynccontextmanager
async def _no_redirects(session: aiohttp.ClientSession) -> AsyncIterator[aiohttp.ClientSession]:
    """A session on *session*'s connection pool that follows no redirect: ws_connect takes no allow_redirects."""
    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(_refuse_redirect)
    ws_session = aiohttp.ClientSession(connector=session.connector, connector_owner=False, trace_configs=[trace])
    try:
        yield ws_session
    finally:
        await ws_session.close()


class _Received:
    """What the server says it received during the upload: its AppInfo (R9)."""

    def __init__(self) -> None:
        self.app_bytes: int | None = None
        self.app_elapsed_us: float | None = None

    def add(self, text: str) -> None:
        """Record one Measurement message; a message that is not JSON is ignored."""
        try:
            message: dict[str, Any] = json.loads(text)
        except ValueError:
            return
        app = message.get("AppInfo") or {}
        if app.get("NumBytes") is not None and app.get("ElapsedTime"):
            self.app_bytes, self.app_elapsed_us = int(app["NumBytes"]), float(app["ElapsedTime"])


@dataclass(frozen=True)
class _Run:
    """One direction's result: throughput, bytes moved, what ended it and how long it ran."""

    mbps: float
    moved: int
    ended_by: EndedBy
    seconds: float


class Ndt7Backend:
    """Download and upload against the nearest M-Lab server."""

    name: Literal["mlab"] = "mlab"

    def __init__(self, locate_url: str = LOCATE_URL, require_tls: bool = True) -> None:
        """Use the given Locate API; tests point it at an in-process server and allow ws://."""
        self._locate = locate_url
        self._require_tls = require_tls

    async def _locate_servers(self, session: aiohttp.ClientSession) -> list[dict[str, Any]]:
        """Candidate servers, nearest first; 204 is M-Lab's rate-limit or no-capacity reply."""
        params = {"client_name": CLIENT_NAME, "client_version": CLIENT_VERSION}
        async with session.get(
            self._locate, params=params, headers=HEADERS, timeout=REQUEST_TIMEOUT, allow_redirects=False
        ) as resp:
            if resp.status == 204:
                raise SpeedTestError("M-Lab declined the test: daily limit reached or no capacity; try later")
            check_status(resp)
            reply = await resp.json(content_type=None)
        results = [r for r in reply.get("results") or [] if DOWNLOAD_KEY in r.get("urls", {})]
        if not results:
            raise SpeedTestError("M-Lab's Locate API returned no servers")
        return results

    async def _download(
        self, session: aiohttp.ClientSession, url: str, max_bytes: int, transfer: Transfer, load: LoadWindows
    ) -> _Run:
        """Receive until the server closes, the protocol's longest run passes, or *max_bytes* arrive."""
        total = 0
        async with session.ws_connect(
            url, protocols=(PROTOCOL,), headers=HEADERS, max_msg_size=0, timeout=WS_TIMEOUT
        ) as ws:
            start = time.perf_counter()  # the loop's clock ticks every 15.6 ms on Windows
            with load.loading("download"):
                async for msg in ws:
                    if msg.type in (aiohttp.WSMsgType.BINARY, aiohttp.WSMsgType.TEXT):
                        total += len(msg.data)
                        transfer.downloaded += len(msg.data)
                    if time.perf_counter() - start >= timing.SPEED_TEST_NDT7_MAX_S or total >= max_bytes:
                        break
            elapsed = time.perf_counter() - start
        if total <= 0 or elapsed <= 0:
            raise SpeedTestError("M-Lab server sent no data")
        return _Run(total * 8 / 1e6 / elapsed, total, _ended(total, max_bytes), elapsed)

    async def _upload(
        self, session: aiohttp.ClientSession, url: str, max_bytes: int, transfer: Transfer, load: LoadWindows
    ) -> _Run:
        """Send for SPEED_TEST_DIRECTION_S or *max_bytes*; throughput is what the server says it received."""
        received, sent, size = _Received(), 0, FIRST_MESSAGE
        async with session.ws_connect(
            url, protocols=(PROTOCOL,), headers=HEADERS, max_msg_size=0, timeout=WS_TIMEOUT
        ) as ws:

            async def read() -> None:
                async for msg in ws:
                    if msg.type is aiohttp.WSMsgType.TEXT:
                        received.add(msg.data)

            reader = asyncio.create_task(read())
            start = time.perf_counter()  # the loop's clock ticks every 15.6 ms on Windows
            try:
                with load.loading("upload"):
                    while (
                        time.perf_counter() - start < timing.SPEED_TEST_DIRECTION_S
                        and sent < max_bytes
                        and not ws.closed
                    ):
                        await ws.send_bytes(_PAYLOAD[:size])
                        sent += size
                        transfer.uploaded += size
                        # Bytes sent so far stand in for the protocol's "queued bytes" (R9).
                        if size < MAX_MESSAGE and size < sent // 16:
                            size *= 2
                elapsed = time.perf_counter() - start
                # close() discards messages still arriving, so let the server report what it
                # received (or close the test itself) first.
                await asyncio.wait({reader}, timeout=timing.SPEED_TEST_NDT7_CLOSE_GRACE_S)
                await ws.close()
            finally:
                reader.cancel()
        ended_by = _ended(sent, max_bytes)
        if received.app_bytes and received.app_elapsed_us:
            return _Run(received.app_bytes * 8 / received.app_elapsed_us, sent, ended_by, elapsed)
        if sent <= 0 or elapsed <= 0:
            raise SpeedTestError("M-Lab server accepted no data")
        return _Run(sent * 8 / 1e6 / elapsed, sent, ended_by, elapsed)

    async def run(
        self,
        session: aiohttp.ClientSession,
        limit: DataLimit,
        transfer: Transfer,
        load: LoadWindows,
    ) -> SpeedTestResult:
        """Run one test, falling back to the next candidate if a server cannot be reached."""
        started = now()
        candidates = await self._locate_servers(session)
        async with _no_redirects(session) as ws_session:
            return await self._first_reachable(ws_session, candidates, limit, transfer, load, started)

    async def _first_reachable(
        self,
        session: aiohttp.ClientSession,
        candidates: list[dict[str, Any]],
        limit: DataLimit,
        transfer: Transfer,
        load: LoadWindows,
        started: float,
    ) -> SpeedTestResult:
        """Test with the first candidate whose download connects."""
        last_error: Exception | None = None
        for candidate in candidates:
            urls = candidate["urls"]
            if self._require_tls and not all(urls.get(k, "").startswith("wss://") for k in (DOWNLOAD_KEY, UPLOAD_KEY)):
                last_error = SpeedTestError(f"{candidate.get('machine')} offered no wss:// URL")
                continue
            try:
                down = await self._download(session, urls[DOWNLOAD_KEY], limit.download_mb * 1_000_000, transfer, load)
            except (aiohttp.ClientError, OSError) as err:
                last_error = err
                continue
            up = await self._upload(session, urls[UPLOAD_KEY], limit.upload_mb * 1_000_000, transfer, load)
            city = (candidate.get("location") or {}).get("city")
            machine = str(candidate.get("machine", "M-Lab"))
            return SpeedTestResult(
                backend=self.name,
                server=f"{machine} ({city})" if city else machine,
                download_mbps=round(down.mbps, 2),
                upload_mbps=round(up.mbps, 2),
                idle_latency_ms=None,
                download_latency_ms=None,
                upload_latency_ms=None,
                data_used_mb=round((down.moved + up.moved) / 1e6, 1),
                started_at=started,
                downloaded_mb=round(down.moved / 1e6, 1),
                uploaded_mb=round(up.moved / 1e6, 1),
                download_ended_by=down.ended_by,
                upload_ended_by=up.ended_by,
                download_s=round(down.seconds, 1),
                upload_s=round(up.seconds, 1),
            )
        raise SpeedTestError(f"no M-Lab server could be reached: {last_error}")


def _ended(moved: int, max_bytes: int) -> EndedBy:
    """The data limit ended the direction if it was reached; otherwise time or the server did."""
    return "data_limit" if moved >= max_bytes else "time"
