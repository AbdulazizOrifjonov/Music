"""Tayyor yt-dlp obyektlari: har safar yangisini ochmaslik uchun.

Ochiq obyekt YouTube bilan aloqani va yuklangan pleyer kodini saqlaydi: qidiruv ~1 s, qo'shiq yuklash
2–3 s tezroq (2026-12-10 da o'lchangan). Bitta obyektni bir vaqtda faqat bitta oqim ishlatadi:
bo'sh obyekt bo'lmasa — yangisi ochiladi, shuning uchun hech kim navbat kutmaydi.
"""

from __future__ import annotations

import queue
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import yt_dlp

# Shundan ko'p ishlatilmagan obyekt yopiladi: ulanishlari o'lik bo'lishi mumkin (kompyuter uxlagan,
# internet almashgan). Saytlar ham bo'sh ulanishni bir necha daqiqada yopadi, shuning uchun tezlik yo'qolmaydi.
MAX_IDLE = 300  # soniya


class YdlPool:
    def __init__(self, opts: dict[str, Any], keep: int = 4, clock: Callable[[], float] = time.monotonic) -> None:
        self.opts = opts
        self.keep = keep  # shuncha bo'sh obyekt saqlanadi, ortig'i yopiladi
        self._clock = clock
        self._free: queue.SimpleQueue[tuple[yt_dlp.YoutubeDL, float]] = queue.SimpleQueue()

    def _take(self) -> yt_dlp.YoutubeDL:
        while True:
            try:
                ydl, used = self._free.get_nowait()
            except queue.Empty:
                return yt_dlp.YoutubeDL(self.opts)
            if self._clock() - used <= MAX_IDLE:
                return ydl
            ydl.close()  # eskirgan: keyingisini olamiz

    @contextmanager
    def get(self) -> Iterator[yt_dlp.YoutubeDL]:
        ydl = self._take()
        try:
            yield ydl
        except BaseException:
            ydl.close()  # xatodan keyin ulanishi buzilgan bo'lishi mumkin: keyingi safar yangisi ochiladi
            raise
        if self._free.qsize() < self.keep:
            self._free.put((ydl, self._clock()))
        else:
            ydl.close()
