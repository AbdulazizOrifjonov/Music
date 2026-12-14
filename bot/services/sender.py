"""Tayyor fayllarni (yoki keshdagi Telegram file_id larni) yuborish: bitta fayl yoki 10 tadan albom."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import aiohttp
from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.types import (
    FSInputFile, InlineKeyboardMarkup, InputMediaPhoto, InputMediaVideo, Message, ReplyParameters,
)

from bot.services.downloader import AudioFile, MediaFile, RemoteFile
from bot.services.lyrics import split_title

logger = logging.getLogger(__name__)

UPLOAD_TIMEOUT = 900  # soniya: 50 MB – 2 GB fayl (Local Bot API) ham sekin internetda ulgursin
TG_DOWNLOAD_TIMEOUT = 300  # soniya: foydalanuvchi faylini Telegram'dan olish
# Telegram'dan fayl olish internet sekin bo'lganda uzilishi mumkin (2026-12-10 14:38 da shunday bo'lgan):
# shuncha soniyadan keyin yana urinamiz (jami 3 marta).
TG_DOWNLOAD_RETRY = (5, 15)


async def fetch_from_telegram(bot: Bot, file_id: str, path: Path) -> None:
    """Foydalanuvchi faylini Telegram'dan oladi. Tarmoq xatosi yoki vaqt tugasa — yana urinadi.

    Bo'lmasa — oxirgi xato ko'tariladi. TelegramBadRequest (masalan, 20 MB dan katta) qayta urinilmaydi.
    """
    for attempt in range(len(TG_DOWNLOAD_RETRY) + 1):
        try:
            await bot.download(file_id, destination=path, timeout=TG_DOWNLOAD_TIMEOUT)
            return
        except (asyncio.TimeoutError, TelegramNetworkError, aiohttp.ClientError) as exc:
            if attempt == len(TG_DOWNLOAD_RETRY):
                raise
            delay = TG_DOWNLOAD_RETRY[attempt]
            logger.warning("Fayl Telegram'dan olinmadi (%r), %d s dan keyin qayta urinaman", exc, delay)
            path.unlink(missing_ok=True)
            await asyncio.sleep(delay)
ALBUM_SIZE = 10  # Telegram bitta albomda 10 tagacha rasm/video qabul qiladi


@dataclass(slots=True)
class SentItem:
    """Yuborilgan fayl: keyingi safar qayta yuklamasdan shu file_id bilan yuboriladi."""

    kind: str  # "video" | "photo" | "animation" | "document"
    file_id: str
    duration: int | None = None
    width: int | None = None
    height: int | None = None
    # Faylning doimiy belgisi: qayta yuborilgan yoki forward qilingan nusxada ham bir xil (qo'shiq keshi kaliti).
    unique_id: str | None = None
    # Shu chatdagi xabar (qo'shiq kartochkasi unga javob bo'ladi). Keshga yozilmaydi: boshqa chatda boshqacha.
    message_id: int | None = field(default=None, compare=False)

    def to_dict(self) -> dict:
        data = asdict(self)
        data.pop("message_id")
        return data

    @classmethod
    def from_dict(cls, data: dict) -> SentItem:
        return cls(**data)


def song_file_name(performer: str, title: str, suffix: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "", f"{performer} - {title}" if performer else title).strip()
    return f"{name[:80] or 'audio'}{suffix}"


async def send_song(
    bot: Bot, chat_id: int, song: AudioFile, caption: str | None, reply_to: int | None = None,
) -> Message:
    """Qo'shiq (M4A): Telegram'da musiqa bo'lib — nomi, ijrochisi va muqovasi bilan chiqadi."""
    performer, title = split_title(song.title, song.channel)
    reply = ReplyParameters(message_id=reply_to, allow_sending_without_reply=True) if reply_to else None
    return await bot.send_audio(
        chat_id, FSInputFile(song.path, filename=song_file_name(performer, title, song.path.suffix)),
        caption=caption, title=title or song.title, performer=performer or None, duration=song.duration,
        thumbnail=FSInputFile(song.thumb) if song.thumb else None, request_timeout=UPLOAD_TIMEOUT,
        reply_parameters=reply,
    )


Item = MediaFile | SentItem | RemoteFile
# Telegram fayl manzilini ocholmasa: fayllarni o'zimiz yuklab, mahalliy fayllar ro'yxatini beradi.
Localize = Callable[[list[Item]], Awaitable[list[Item]]]


def _file(item: Item) -> str | FSInputFile:
    if isinstance(item, SentItem):
        return item.file_id
    if isinstance(item, RemoteFile):
        return item.url  # Telegram faylni shu manzildan o'zi yuklab oladi
    return FSInputFile(item.path)


def _sent(item: Item, msg: Message) -> SentItem | None:
    if msg.video:
        return SentItem("video", msg.video.file_id, item.duration, item.width, item.height, msg.video.file_unique_id,
                        msg.message_id)
    if msg.photo:
        return SentItem("photo", msg.photo[-1].file_id)
    if msg.animation:
        return SentItem("animation", msg.animation.file_id)
    if msg.document:
        return SentItem("document", msg.document.file_id)
    return None


async def _send_one(bot: Bot, chat_id: int, item: Item, caption: str | None,
                    markup: InlineKeyboardMarkup | None) -> Message:
    file = _file(item)
    common = {"caption": caption, "request_timeout": UPLOAD_TIMEOUT}
    if item.kind == "video":
        return await bot.send_video(
            chat_id, file, duration=item.duration, width=item.width, height=item.height,
            supports_streaming=True, reply_markup=markup, **common,
        )
    if item.kind == "photo":
        return await bot.send_photo(chat_id, file, **common)
    if item.kind == "animation":
        return await bot.send_animation(chat_id, file, **common)
    return await bot.send_document(chat_id, file, **common)


def _input_media(item: Item, caption: str | None) -> InputMediaPhoto | InputMediaVideo:
    if item.kind == "video":
        return InputMediaVideo(
            media=_file(item), caption=caption, duration=item.duration,
            width=item.width, height=item.height, supports_streaming=True,
        )
    return InputMediaPhoto(media=_file(item), caption=caption)


async def send_media(
    bot: Bot, chat_id: int, items: Sequence[Item], caption: str | None,
    video_markup: InlineKeyboardMarkup | None = None, localize: Localize | None = None,
) -> list[SentItem]:
    """Yuboradi va keshga yoziladigan ro'yxatni qaytaradi (bo'sh ro'yxat — keshlab bo'lmaydi).

    video_markup faqat bitta videoli javobga qo'shiladi (albomga tugma qo'yib bo'lmaydi).
    localize berilsa va Telegram manzildagi faylni ololmasa, o'sha qism o'zimiz yuklagan fayllar bilan
    qayta yuboriladi (oldin yuborilgan albomlar takrorlanmaydi).
    """
    Sent = list[tuple[Item, Message]]

    async def safely(send: Callable[[list[Item]], Awaitable[Sent]], chunk: list[Item]) -> Sent:
        try:
            return await send(chunk)
        except TelegramBadRequest as exc:
            if localize is None or not any(isinstance(i, RemoteFile) for i in chunk):
                raise
            logger.info("Telegram faylni manzildan ololmadi (%s): o'zim yuklab yuboraman", exc.message)
            return await send(await localize(chunk))

    def one(cap: str | None, markup: InlineKeyboardMarkup | None):
        async def send(chunk: list[Item]) -> Sent:
            return [(chunk[0], await _send_one(bot, chat_id, chunk[0], cap, markup))]
        return send

    def group(cap: str | None):
        async def send(chunk: list[Item]) -> Sent:
            media = [_input_media(item, cap if n == 0 else None) for n, item in enumerate(chunk)]
            return list(zip(chunk, await bot.send_media_group(chat_id, media, request_timeout=UPLOAD_TIMEOUT)))
        return send

    if len(items) == 1:
        item = items[0]
        markup = video_markup if item.kind == "video" else None
        [(item, msg)] = await safely(one(caption, markup), [item])
        sent = _sent(item, msg)
        return [sent] if sent else []

    pairs: Sent = []
    groupable = [i for i in items if i.kind in ("photo", "video")]
    others = [i for i in items if i.kind not in ("photo", "video")]  # GIF va katta rasmlar alohida
    for start in range(0, len(groupable), ALBUM_SIZE):
        chunk = groupable[start:start + ALBUM_SIZE]
        # Albomda kamida 2 ta fayl bo'lishi kerak.
        pairs += await safely(one(caption, None) if len(chunk) == 1 else group(caption), chunk)
        caption = None  # sarlavha faqat birinchi albomda
    for item in others:
        pairs += await safely(one(caption, None), [item])
        caption = None
    results = [_sent(item, msg) for item, msg in pairs]
    return [r for r in results if r] if all(results) else []
