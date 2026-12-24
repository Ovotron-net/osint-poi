"""Lazily connected Temporal client shared by API requests."""

import asyncio

from temporalio.client import Client


class TemporalClientProvider:
    """Connects on first use, so the API starts (and reports readiness) without Temporal."""

    def __init__(self, address: str, client: Client | None = None) -> None:
        self._address = address
        self._client = client
        self._lock = asyncio.Lock()

    async def get(self) -> Client:
        if self._client is None:
            async with self._lock:
                if self._client is None:
                    self._client = await Client.connect(self._address)
        return self._client
