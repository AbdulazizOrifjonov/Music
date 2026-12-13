"""Ovozdan qo'shiqni tanish (shazamio — norasmiy kutubxona: ishlamay qolsa ham bot yiqilmaydi)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp_retry import ExponentialRetry
from shazamio import HTTPClient, RateLimited, Shazam

from bot.services.media import CLIP_SECONDS, MediaError, clip_offsets, cut_clip, probe_media

logger = logging.getLogger(__name__)

SHAZAM_TIMEOUT = 15  # soniya, bitta urinish (odatda ~1–1.5 s)
AUDD_TIMEOUT = 20  # AudD zaxira so'rovi (server IP laridan ham ishlaydi: Shazam 429 berganda qutqaradi)
AUDD_URL = "https://api.audd.io/recognize/"
# Reels/TikTok'da qo'shiq ko'pincha tezlashtirilgan ("sped up") yoki sekinlashtirilgan ("slowed") bo'ladi:
# Shazam bunday versiyani tanimaydi. Tezligini asliga qaytarib yana bir urinish (faqat Shazam bo'sh bo'lsa).
# 0.8 — sped-up ×1.25 ni, 1.25 — slowed ×0.8 ni, 0.67 — sped-up ×1.5 ni, 1.5 — slowed ×0.67 ni qaytaradi.
SPEED_RATES = (0.8, 1.25, 0.67, 1.5)


class RecognizerUnavailable(Exception):
    """Qo'shiq tanish xizmati javob bermadi (tarmoq, bloklash yoki API o'zgargan)."""


@dataclass(slots=True)
class SongMatch:
    title: str
    artist: str
    cover_url: str | None = None
    apple_music_url: str | None = None


def parse_track(data: dict[str, Any]) -> SongMatch | None:
    """Shazam javobidan kerakli qismi. Qo'shiq topilmagan bo'lsa — None."""
    track = data.get("track") or {}
    title, artist = track.get("title"), track.get("subtitle")
    if not title or not artist:
        return None
    images = track.get("images") or {}
    apple = None
    for option in (track.get("hub") or {}).get("options") or []:
        for action in option.get("actions") or []:
            uri = action.get("uri") or ""
            if uri.startswith("https://music.apple.com/"):
                apple = uri
    return SongMatch(
        title=title,
        artist=artist,
        cover_url=images.get("coverarthq") or images.get("coverart"),
        apple_music_url=apple,
    )


class Recognizer:
    def __init__(self, audd_token: str | None = None) -> None:
        # Shazam bilan aloqa ochiq qoladi: har safar yangi ulanish ochilmaydi (~0.2 s tejaladi).
        self._http: HTTPClient | None = None
        self._asked: deque[float] = deque(maxlen=20)  # Shazam'ga so'rov vaqtlari (chegarani hisoblash uchun)
        self._limited_at: float | None = None  # oxirgi marta "ko'p so'rov" (429) qachon kelgan
        self.audd_token = audd_token  # bo'lsa: Shazam band/topilmaganda AudD (audd.io) ga ham boriladi

    def recent_calls(self, seconds: float = 60) -> int:
        """Oxirgi shuncha soniyada Shazam'ga nechta so'rov ketgan (tekin chegara: daqiqasiga ~3–4 ta)."""
        now = time.monotonic()
        return sum(1 for at in self._asked if now - at < seconds)

    def limited_recently(self, seconds: float = 600) -> bool:
        """Yaqinda 429 kelganmi: Shazam bir necha daqiqa "dam oldiradi", so'rovni odamlarga qoldiramiz."""
        return self._limited_at is not None and time.monotonic() - self._limited_at < seconds

    async def _shazam(self, clip: Path) -> dict[str, Any]:
        if self._http is None:
            # Kutubxona odatda "ko'p so'rov" (429) javobida 20 martagacha, minutlab qayta urinadi.
            # Foydalanuvchi uzoq kutib qolmasin: 3 ta tez urinish, keyin "xizmat javob bermadi".
            # 429 (chegara) qayta so'ralmaydi: chegara daqiqalik, kutish faqat javobni kechiktiradi.
            retry = ExponentialRetry(attempts=3, max_timeout=5, statuses={500, 502, 503, 504})
            self._http = HTTPClient(retry_options=retry)
        self._asked.append(time.monotonic())
        try:
            return await Shazam(http_client=self._http).recognize(str(clip))
        except Exception:
            await self.close()  # buzilgan aloqa: keyingi safar yangisi ochiladi
            raise

    async def close(self) -> None:
        if self._http is not None:
            http, self._http = self._http, None
            await http.close()

    async def recognize_file(self, path: Path, workdir: Path, speeds: bool = True) -> SongMatch | None:
        """Fayldan 15 soniyalik bo'lak olib Shazam'ga beradi; topilmasa — boshqa joyidan yana bir marta.

        Ikkalasi ham mos kelmasa va oxirgi daqiqada Shazam'ga boshqa so'rov bo'lmagan bo'lsa (speeds=True) —
        tezligi asliga qaytarilgan parchalar ham sinaladi.
        Qaytaradi: topilgan qo'shiq yoki None. Faylda ovoz bo'lmasa — MediaError("no_audio").
        """
        quiet = not self.limited_recently() and self.recent_calls(seconds=20) < 2
        info = await probe_media(path)
        if info.audio_codec is None:
            raise MediaError("no_audio")
        offsets = clip_offsets(info.duration)
        failures = 0
        for n, start in enumerate(offsets):
            clip = workdir / f"clip{n}.wav"
            await cut_clip(path, clip, start)
            data = None
            for attempt in (1, 2):  # tarmoq xatosi bo'lsa — yangi ulanish bilan yana bir marta (masalan, uyqudan keyin)
                try:
                    data = await asyncio.wait_for(self._shazam(clip), SHAZAM_TIMEOUT)
                    break
                except RateLimited:
                    self._limited_at = time.monotonic()
                    # Shazam bir IP dan daqiqasiga bir necha so'rovga ruxsat beradi: yana so'rash chegarani
                    # uzaytiradi, xolos. AudD ulangan bo'lsa — shu parchani o'zingizdan so'raymiz,
                    # bo'lmasa darhol "xizmat band" deymiz.
                    logger.warning("Shazam: so'rovlar chegarasi (429), keyinroq urinish kerak")
                    if match := await self._audd(clip):
                        return match
                    raise RecognizerUnavailable from None
                except Exception as exc:  # noqa: BLE001 — norasmiy API: har qanday xato bo'lishi mumkin
                    logger.warning("Shazam xatosi (%d-urinish): %r", attempt, exc)
            if data is None:
                failures += 1
                continue
            match = parse_track(data)
            if match:
                return match
        if failures == len(offsets):
            if match := await self._audd_try(path, workdir, info.duration):
                return match
            raise RecognizerUnavailable
        if speeds and quiet:
            if match := await self._other_speeds(path, workdir, info.duration):
                return match
        return await self._audd_try(path, workdir, info.duration)

    async def _audd(self, clip: Path) -> SongMatch | None:
        """AudD (audd.io) bilan tanish: javobda artist/title bo'lsa — SongMatch, aks holda None."""
        if not self.audd_token:
            return None
        try:
            payload = await asyncio.to_thread(clip.read_bytes)
            form = aiohttp.FormData()
            form.add_field("api_token", self.audd_token)
            form.add_field("file", payload, filename=clip.name, content_type="audio/wav")
            timeout = aiohttp.ClientTimeout(total=AUDD_TIMEOUT)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(AUDD_URL, data=form) as response:
                    data = await response.json(content_type=None)
        except Exception as exc:  # noqa: BLE001 — zaxira xizmati: ishlamasa ham bot ishlayveradi
            logger.info("AudD javob bermadi: %r", exc)
            return None
        if not isinstance(data, dict) or data.get("status") != "success":
            return None
        result = data.get("result") or {}
        title, artist = result.get("title"), result.get("artist")
        if title and artist:
            logger.info("AudD topdi: %s — %s", artist, title)
            return SongMatch(title=title, artist=artist, apple_music_url=result.get("song_link"))
        return None

    async def _audd_try(self, path: Path, workdir: Path, duration: float | None) -> SongMatch | None:
        """Oxirgi chora: o'rtadan parcha kesib AudD ga berish (token bo'lmasa — darhol None)."""
        if not self.audd_token:
            return None
        start = round(max(0.0, duration / 2 - CLIP_SECONDS / 2), 1) if duration and duration > CLIP_SECONDS + 1 else 0.0
        clip = workdir / "audd.wav"
        try:
            await cut_clip(path, clip, start)
        except MediaError:
            return None
        return await self._audd(clip)

    async def _other_speeds(self, path: Path, workdir: Path, duration: float | None) -> SongMatch | None:
        """Tezligi asliga qaytarilgan parcha (o'rtasidan). 429 yoki xato bo'lsa — jim to'xtaydi: natija "topilmadi"."""
        start = round(max(0.0, duration / 2 - CLIP_SECONDS / 2), 1) if duration and duration > CLIP_SECONDS + 1 else 0.0
        for n, rate in enumerate(SPEED_RATES):
            clip = workdir / f"speed{n}.wav"
            await cut_clip(path, clip, start, rate)
            try:
                data = await asyncio.wait_for(self._shazam(clip), SHAZAM_TIMEOUT)
            except RateLimited:
                self._limited_at = time.monotonic()
                logger.warning("Shazam: so'rovlar chegarasi (429) tezlik sinovida")
                return None
            except Exception as exc:  # noqa: BLE001 — norasmiy API: oddiy parchalar javob bergan, shu yetarli
                logger.info("Shazam xatosi (tezlik sinovi): %r", exc)
                return None
            match = parse_track(data)
            if match:
                logger.info("Shazam: tezligi o'zgartirilgan versiya topildi (x%s)", rate)
                return match
        return None
