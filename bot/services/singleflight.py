"""Bir xil ish bir vaqtda bir marta: 100 kishi bir xil linkni yuborsa, video bir marta yuklanadi.

Qolganlar shu ish tugashini kutadi, keyin natijani keshdan (Telegram file_id) darhol oladi.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager


class SingleFlight:
    def __init__(self) -> None:
        self._locks: dict[str, tuple[asyncio.Lock, int]] = {}  # kalit -> (qulf, nechta ish kutyapti yoki ishlayapti)

    def busy(self, key: str) -> bool:
        """Shu kalitli ish ayni paytda ketyaptimi."""
        entry = self._locks.get(key)
        return entry is not None and entry[0].locked()

    @asynccontextmanager
    async def hold(self, key: str) -> AsyncIterator[None]:
        lock, users = self._locks.get(key, (None, 0))
        lock = lock or asyncio.Lock()
        self._locks[key] = (lock, users + 1)
        try:
            async with lock:
                yield
        finally:
            lock, users = self._locks[key]
            if users <= 1:
                del self._locks[key]  # hech kim kutmayapti: xotirada qolmaydi
            else:
                self._locks[key] = (lock, users - 1)
