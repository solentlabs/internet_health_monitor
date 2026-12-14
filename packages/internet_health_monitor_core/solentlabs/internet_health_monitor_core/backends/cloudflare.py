"""Cloudflare backend: speed.cloudflare.com's `__down` and `__up` endpoints (REFERENCES.md § R5).

Results are never posted to Cloudflare's `__results` endpoint.
"""

from __future__ import annotations

from typing import Literal

import aiohttp

from ..bufferbloat import LoadWindows
from ..speed_test import DataLimit, SpeedTestResult, Transfer
from ._http import HttpServer, measure

BASE_URL = "https://speed.cloudflare.com"
DOWNLOAD_BYTES = 25_000_000


class CloudflareBackend:
    """Download and upload against speed.cloudflare.com."""

    name: Literal["cloudflare"] = "cloudflare"

    def __init__(self, base_url: str = BASE_URL) -> None:
        """Use *base_url* (tests point it at an in-process server)."""
        self._base = base_url

    async def run(
        self,
        session: aiohttp.ClientSession,
        limit: DataLimit,
        transfer: Transfer,
        load: LoadWindows,
    ) -> SpeedTestResult:
        """Run one test."""
        server = HttpServer(
            name="speed.cloudflare.com",
            download_url=lambda _: f"{self._base}/__down?bytes={DOWNLOAD_BYTES}",
            upload_url=lambda: f"{self._base}/__up",
        )
        return await measure(session, self.name, server, limit, transfer, load)
