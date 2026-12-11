"""Navbat: bir vaqtda MAX_PARALLEL ta og'ir ish, qolganlari kelgan tartibida kutadi va o'rnini ko'radi."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)

PositionCallback = Callable[[int], Awaitable[object]]


class JobQueue:
    def __init__(self, size: int) -> None:
        self.size = size
        self._active = 0
        self._waiters: deque[tuple[asyncio.Future[None], PositionCallback | None]] = deque()
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def active(self) -> int:
        return self._active

    @property
    def waiting(self) -> int:
        return len(self._waiters)

    @asynccontextmanager
    async def slot(self, on_wait: PositionCallback | None = None) -> AsyncIterator[bool]:
        """Joy bo'shashini kutadi. Kutish kerak bo'lsa, on_wait(o'rin) chaqiriladi.

        Qaytaradi: True — navbatda kutgan bo'lsa.
        """
        waited = False
        if self._active < self.size and not self._waiters:
            self._active += 1
        else:
            waited = True
            future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            self._waiters.append((future, on_wait))
            self._notify(on_wait, len(self._waiters))
            try:
                await future
            except BaseException:
                if future.done() and not future.cancelled():
                    self._release()  # joy berilgan edi, lekin ish bekor bo'ldi: keyingisiga o'tkazamiz
                else:
                    self._waiters = deque(w for w in self._waiters if w[0] is not future)
                    self._update_positions()
                raise
        try:
            yield waited
        finally:
            self._release()

    def _release(self) -> None:
        while self._waiters:
            future, _ = self._waiters.popleft()
            if not future.done():
                future.set_result(None)  # joy to'g'ridan-to'g'ri navbatdagiga o'tadi
                self._update_positions()
                return
        self._active -= 1

    def _update_positions(self) -> None:
        for position, (_, callback) in enumerate(self._waiters, start=1):
            self._notify(callback, position)

    def _notify(self, callback: PositionCallback | None, position: int) -> None:
        if callback is None:
            return
        task = asyncio.create_task(self._safe(callback, position))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @staticmethod
    async def _safe(callback: PositionCallback, position: int) -> None:
        try:
            await callback(position)
        except Exception as exc:  # noqa: BLE001 — o'rinni ko'rsatib bo'lmasa ham, ish davom etadi
            logger.debug("Navbat o'rnini yangilab bo'lmadi: %r", exc)
