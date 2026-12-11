"""Yuborilgan videolar ovozining nusxasi: qo'shiqni topish uchun videoni Telegram'dan qayta yuklamaslik.

Instagram videosini bot o'zi yuklamaydi (Telegram faylni saytdan o'zi oladi), boshqa saytlarda esa fayl
yuborilgach o'chadi. Avval Shazam uchun video Telegram'dan qayta yuklanardi: sekin internetda bu 2–5 daqiqa
cho'zilib, keyingi ishlar ham kutib qolardi (2026-12-10 logi: 334 s, Shazam'ning o'zi 4 s).

Endi ovoz video bilan birga olinadi: kompyuterdagi fayldan (ffmpeg, qayta kodlamasdan, ~0.3 s) yoki saytdagi
alohida ovoz faylidan (Instagram: ~0.5 MB). Nusxa file_unique_id bo'yicha 24 soat turadi, ko'pi bilan
MAX_SOUNDS ta; bot qayta yoqilganda o'chmaydi.
"""

from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path

from bot.services.media import FFMPEG
from bot.services.process import ProcessTimeout, run_process

logger = logging.getLogger(__name__)

SOUND_TTL = 24 * 3600  # soniya
MAX_SOUNDS = 300
KEEP_TIMEOUT = 60  # soniya: ovozni ajratish (qayta kodlanmaydi — odatda 1 s dan kam)
_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")


class SoundStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, uid: str) -> Path:
        return self.root / f"{_UNSAFE.sub('_', uid)}.mka"

    def get(self, uid: str | None) -> Path | None:
        """Shu videoning saqlangan ovozi yoki None."""
        if not uid:
            return None
        path = self._path(uid)
        try:
            fresh = time.time() - path.stat().st_mtime < SOUND_TTL
        except OSError:
            return None
        return path if fresh else None

    async def keep(self, uid: str | None, source: Path) -> Path | None:
        """Videodan (yoki ovoz faylidan) ovozni ajratib saqlaydi. Ovozsiz yoki o'qib bo'lmasa — None."""
        if not uid:
            return None
        target = self._path(uid)
        part = target.with_name(target.name + ".part")
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            ok = await self._extract(source, part)
            if not ok or not part.is_file() or part.stat().st_size == 0:
                part.unlink(missing_ok=True)
                return None
            os.replace(part, target)
        except OSError as exc:
            logger.info("Ovoz saqlanmadi: %r", exc)
            part.unlink(missing_ok=True)
            return None
        self.prune()
        return target

    async def _extract(self, source: Path, target: Path) -> bool:
        cmd = [*FFMPEG, "-i", str(source), "-vn", "-map", "0:a:0", "-c:a", "copy", "-f", "matroska", str(target)]
        try:
            code, _, err = await run_process(cmd, KEEP_TIMEOUT)
        except ProcessTimeout:
            logger.info("Ovozni ajratish %d s da tugamadi", KEEP_TIMEOUT)
            return False
        if code != 0:  # masalan, ovozsiz video
            logger.info("Videoning ovozi ajratilmadi: %s", err.strip()[-200:])
            return False
        return True

    def prune(self) -> None:
        """Eski (24 soatdan oshgan) va ortiqcha nusxalarni o'chiradi."""
        try:
            files = sorted(self.root.glob("*.mka"), key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            return
        now = time.time()
        for n, path in enumerate(files):
            try:
                if n >= MAX_SOUNDS or now - path.stat().st_mtime > SOUND_TTL:
                    path.unlink(missing_ok=True)
            except OSError:
                continue
