"""FFmpeg bilan ishlash: qo'shiq tanish uchun parcha kesish va videodan ovozni ajratish."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from bot.services.process import ProcessTimeout, run_process

logger = logging.getLogger(__name__)

CLIP_SECONDS = 15  # Shazam shundan 12 soniyasini tinglaydi
PROBE_TIMEOUT = 30
FFMPEG_TIMEOUT = 180
FFMPEG = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y"]


class MediaError(Exception):
    """kind: no_audio — faylda ovoz yo'q, bad_file — faylni o'qib bo'lmadi, timeout."""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


@dataclass(slots=True)
class MediaInfo:
    duration: float | None  # soniya; None — noma'lum
    audio_codec: str | None  # None — faylda ovoz yo'q


async def _run(cmd: list[str], timeout: float) -> tuple[int, str, str]:
    try:
        return await run_process(cmd, timeout)
    except ProcessTimeout:
        raise MediaError("timeout") from None


async def probe_media(path: Path) -> MediaInfo:
    code, out, err = await _run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name:format=duration",
         "-of", "json", str(path)],
        PROBE_TIMEOUT,
    )
    if code != 0:
        logger.info("ffprobe faylni o'qiy olmadi: %s", err.strip()[-300:])
        raise MediaError("bad_file")
    data = json.loads(out or "{}")
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    try:
        duration = float(data.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        duration = None
    return MediaInfo(duration=duration, audio_codec=audio.get("codec_name") if audio else None)


def clip_offsets(duration: float | None) -> list[float]:
    """Qo'shiqni tanish uchun parchalar qayerdan boshlanadi.

    Qisqa yozuvlarda 1–2 ta, 90 soniyadan uzunlarida 3 ta joy: qo'shiq tuzilishining
    turli qismlari (boshlanish, o'rta, oxirgi xit) qoplanadi — topilm-quvvat ortadi.
    Har bir qo'shimcha joy faqat oldingilari topilmaganda so'raladi.
    """
    if not duration or duration <= CLIP_SECONDS + 1:
        return [0.0]  # qisqa yozuv: butunligicha bitta urinish
    last = duration - CLIP_SECONDS
    if duration <= 2 * CLIP_SECONDS:
        return [0.0, round(last, 1)]
    if duration <= 90:
        # Boshidagi kirish qismini tashlab, o'rtaroqdan ikki joy.
        return [round(duration * 0.3, 1), round(min(duration * 0.65, last), 1)]
    return [round(duration * 0.2, 1), round(duration * 0.45, 1), round(min(duration * 0.7, last), 1)]


async def cut_clip(src: Path, dst: Path, start: float, rate: float = 1.0) -> None:
    """Qo'shiq tanish uchun bo'lak: mono, 16 kHz WAV.

    rate != 1: tezligi (va ohangi) o'zgartiriladi. Masalan, 0.8 — tezlashtirilgan ("sped up") versiyani asliga
    qaytaradi, 1.25 — sekinlashtirilgan ("slowed") versiyani.
    """
    speed = ["-af", f"aresample=44100,asetrate={round(44100 * rate)},aresample=16000"] if rate != 1.0 else []
    code, _, err = await _run(
        [*FFMPEG, "-ss", str(start), "-i", str(src), "-t", str(CLIP_SECONDS),
         "-vn", *speed, "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)],
        FFMPEG_TIMEOUT,
    )
    if code != 0 or not dst.exists():
        logger.info("ffmpeg parcha kesolmadi: %s", err.strip()[-300:])
        raise MediaError("bad_file")


async def extract_audio(src: Path, dst: Path) -> MediaInfo:
    """Videodan ovoz yo'lini M4A qilib ajratadi. AAC bo'lsa — qayta siqmasdan (sifat yo'qolmaydi)."""
    info = await probe_media(src)
    if info.audio_codec is None:
        raise MediaError("no_audio")
    attempts = [["-c:a", "aac", "-b:a", "192k"]]
    if info.audio_codec == "aac":
        attempts.insert(0, ["-c:a", "copy"])
    for codec in attempts:
        code, _, err = await _run(
            [*FFMPEG, "-i", str(src), "-map", "0:a:0", "-vn", *codec, "-movflags", "+faststart", str(dst)],
            FFMPEG_TIMEOUT,
        )
        if code == 0 and dst.exists() and dst.stat().st_size > 0:
            return info
        logger.info("ffmpeg ovozni ajratolmadi (%s): %s", codec[1], err.strip()[-300:])
    raise MediaError("bad_file")
