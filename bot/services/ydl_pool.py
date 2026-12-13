"""Tayyor yt-dlp obyektlari: har safar yangisini ochmaslik uchun.

Ochiq obyekt YouTube bilan aloqani va yuklangan pleyer kodini saqlaydi: qidiruv ~1 s, qo'shiq yuklash
2–3 s tezroq (2026-12-10 da o'lchangan). Bitta obyektni bir vaqtda faqat bitta oqim ishlatadi:
bo'sh obyekt bo'lmasa — yangisi ochiladi, shuning uchun hech kim navbat kutmaydi.
"""

from __future__ import annotations

import queue
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from typing import Any

import yt_dlp

# Shundan ko'p ishlatilmagan obyekt yopiladi: ulanishlari o'lik bo'lishi mumkin (kompyuter uxlagan,
# internet almashgan). Saytlar ham bo'sh ulanishni bir necha daqiqada yopadi, shuning uchun tezlik yo'qolmaydi.
MAX_IDLE = 300  # soniya


def _close(ydl: yt_dlp.YoutubeDL) -> None:
    with suppress(Exception):
        ydl.close()


class YdlPool:
    def __init__(
        self, opts: dict[str, Any], keep: int = 4, clock: Callable[[], float] = time.monotonic,
        setup: Callable[[yt_dlp.YoutubeDL], None] | None = None,
    ) -> None:
        self.opts = opts
        self.keep = keep  # shuncha bo'sh obyekt saqlanadi, ortig'i yopiladi
        self._clock = clock
        self._setup = setup  # yangi obyektga kerakli sozlash (masalan, Instagram qo'shiq o'qish)
        self._free: queue.SimpleQueue[tuple[yt_dlp.YoutubeDL, float]] = queue.SimpleQueue()

    def _take(self) -> yt_dlp.YoutubeDL:
        while True:
            try:
                ydl, used = self._free.get_nowait()
            except queue.Empty:
                # Nusxa: yt-dlp params ni o'zida saqlaydi — umumiy lug'at bo'lsa, parallel ishlar
                # bir-birining outtmpl ini bosib ketadi (fayllar aralashadi, Windowsda rename xatosi).
                ydl = yt_dlp.YoutubeDL({**self.opts})
                if self._setup is not None:
                    self._setup(ydl)
                return ydl
            if self._clock() - used <= MAX_IDLE:
                return ydl
            _close(ydl)  # eskirgan: keyingisini olamiz

    @contextmanager
    def get(self, discard: Callable[[], bool] | None = None) -> Iterator[yt_dlp.YoutubeDL]:
        """Obyektni ishlatishga beradi.

        discard — ish tugagach so'raladigan belgi: True bo'lsa, obyekt hovuzga qaytmaydi, yopiladi
        (masalan, await vaqti tugab, oqim orqada qolgan bo'lsa — sessiya ishonchsiz bo'lishi mumkin).
        """
        ydl = self._take()
        done = False
        try:
            yield ydl
            done = True
        finally:
            if done and not (discard is not None and discard()) and self._free.qsize() < self.keep:
                self._free.put((ydl, self._clock()))
            else:
                _close(ydl)  # xato yoki belgilangan: ulanishi buzilgan bo'lishi mumkin
