"""Where a Liaison gets "now".

A Liaison never reads its own system clock. It asks the hub, so that when a test or a demo
moves the hub clock every Liaison moves with it.
"""
from typing import Protocol

import httpx


class Clock(Protocol):
    async def now(self) -> str: ...


class HubClock:
    def __init__(self, hub_url: str, http: httpx.AsyncClient) -> None:
        self._url = f"{hub_url}/clock"
        self._http = http

    async def now(self) -> str:
        r = await self._http.get(self._url, timeout=5)
        r.raise_for_status()
        return r.json()["now"]


class FixedClock:
    """For tests."""

    def __init__(self, iso: str) -> None:
        self.iso = iso

    async def now(self) -> str:
        return self.iso
