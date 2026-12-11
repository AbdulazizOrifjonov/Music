"""Qo'shiq kartochkasi: nomi, YouTube'dagi variantlar, 🎬 Video / 📄 Matni va 1–10.

Alohida faylda: uni qo'shiq topish (music.py) ham, video yuborish (download.py) ham ishlatadi.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape

from aiogram.types import InlineKeyboardMarkup

from bot.keyboards import TrackCb, tracks_kb, youtube_kb
from bot.services.lyrics import YoutubeVideo, video_id
from bot.services.recognizer import SongMatch
from bot.texts import t


@dataclass(slots=True)
class Card:
    """Natija holat xabarining o'zida chiqadi (yangi xabar yuborilmaydi, eskisi o'chirilmaydi)."""

    text: str
    markup: InlineKeyboardMarkup


def clock(seconds: int | None) -> str:
    """213 -> " 3:33". Noma'lum bo'lsa — bo'sh."""
    if not seconds:
        return ""
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f" {hours}:{minutes:02}:{secs:02}" if hours else f" {minutes}:{secs:02}"


def card_view(lang: str | None, song: SongMatch, found: list[YoutubeVideo], bot_tag: str) -> Card:
    header = t(lang, "song_title", artist=escape(song.artist), title=escape(song.title))
    videos = [(video, vid) for video in found if (vid := video_id(video.url))]
    lines = [header, ""]
    for n, (video, _) in enumerate(videos, start=1):
        lines.append(t(lang, "song_item", n=n, title=escape(video.title, quote=False),
                       duration=clock(video.duration)))
    if videos:
        lines.append("")
    lines.append(t(lang, "found_by", bot=bot_tag))
    if videos:
        first = videos[0][1]
        markup = tracks_kb(lang, [TrackCb(kind="a", ref=vid) for _, vid in videos], video=first, lyrics=first)
    else:
        markup = youtube_kb(lang, song.title, song.artist)
    return Card("\n".join(lines), markup)
