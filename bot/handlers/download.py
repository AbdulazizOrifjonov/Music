"""📥 Yuklash: link kelsa — video yoki rasmlar darhol yuboriladi (savol berilmaydi)."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramEntityTooLarge
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup, Message, ReplyParameters

from bot.config import Settings
from bot.db import Database, UserRecord
from bot.handlers.common import bot_name, delete_quietly, record_usage, take_turn
from bot.keyboards import video_kb
from bot.services.downloader import BEST_RES, DownloadError, Downloader
from bot.services.limits import UserLimits
from bot.services.prepare import Preparer
from bot.services.links import cache_key, check_link, find_links
from bot.services.queue import JobQueue
from bot.services.sender import SentItem, send_media, send_song
from bot.texts import t, variants

logger = logging.getLogger(__name__)
router = Router(name="download")

ERROR_KINDS = {"private", "hidden", "blocked", "unreachable", "not_found", "no_media", "live", "playlist", "too_big", "timeout", "failed"}
# Vaqtinchalik xatolar (sayt javob bermadi, vaqtincha chekladi): shuncha soniyadan keyin yana urinamiz.
RETRY_KINDS = {"timeout", "failed", "blocked"}
RETRY_DELAYS = (4, 10)  # jami 3 ta urinish
RETRY_MAX_ATTEMPT = 180  # soniya: urinishning o'zi shundan uzoq cho'zilgan bo'lsa, qayta urinilmaydi


class _Failed(Exception):
    """Yuklanmadi: xato turi va holat xabari (qayta urinishda yoki xato matni uchun ishlatiladi)."""

    def __init__(self, kind: str, status: Message | None, detail: str = "") -> None:
        super().__init__(kind)
        self.kind, self.status, self.detail = kind, status, detail


def error_text(lang: str | None, kind: str, settings: Settings) -> str:
    return t(lang, f"err_{kind if kind in ERROR_KINDS else 'failed'}", limit=settings.max_file_mb)


async def caption(bot: Bot, lang: str | None) -> str:
    """Har bir yuklangan fayl ostida: "@MFounders_bot orqali yuklab olindi 🚀📥"."""
    return t(lang, "video_caption", bot=await bot_name(bot))


_YOUTUBE_ID = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/live/)([A-Za-z0-9_-]{11})")


async def links_in(message: Message) -> dict[str, Any] | bool:
    """Filtr: xabarda link bo'lsa, ularni handlerga uzatadi."""
    links = find_links(message.text or message.caption)
    return {"raw_links": links} if links else False


@router.message(F.text.in_(variants("btn_download")))
async def download_menu(message: Message, lang: str | None, state: FSMContext) -> None:
    await state.clear()
    await message.answer(t(lang, "download_hint"))


@router.message(links_in)
async def on_link(
    message: Message,
    raw_links: list[str],
    user: UserRecord,
    lang: str | None,
    db: Database,
    settings: Settings,
    downloader: Downloader,
    queue: JobQueue,
    limits: UserLimits,
    bot: Bot,
    preparer: Preparer,
) -> None:
    checked = [check_link(raw) for raw in raw_links]
    link = next((one for one in checked if one.site is not None), checked[0])  # birinchi ruxsat etilgan link
    if link.site is None:
        await message.answer(t(lang, "bad_site"))
        return
    # Oldingi ish tugamagan bo'lsa ham link darhol, alohida boshlanadi: hech narsa kutmaydi.
    turn = await take_turn(limits, user.id, lang, message=message)
    if turn is None:
        return
    async with turn:  # guruhda — javob guruhning o'ziga, linkka javob tarzida
        await deliver(bot, message.chat.id, None, link.url, BEST_RES, lang, db, settings, downloader, queue,
                      preparer, reply_to=message.message_id, track_user_id=user.id)


async def deliver(
    bot: Bot, chat_id: int, status: Message | None, url: str, res: int, lang: str | None,
    db: Database, settings: Settings, downloader: Downloader, queue: JobQueue, preparer: Preparer,
    reply_to: int | None = None, song_card: bool = True, track_user_id: int | None = None,
) -> list[SentItem]:
    """Keshda bo'lsa — darhol yuboradi. Bo'lmasa: tez yo'l yoki navbat -> yuklash -> yuborish -> kesh.

    Ish davomida linkka javob tarzida katta ⏳ turadi; natija yuborilgach u o'chadi.
    Xato bo'lsa, ⏳ xato matniga aylanadi. Vaqtinchalik fayllar har doim o'chadi.
    Bir xil link bir vaqtda bir marta yuklanadi: boshqalar kutib, tayyor faylni keshdan oladi.
    Sayt vaqtincha javob bermasa — 10 va 30 soniyadan keyin jimgina yana urinadi (jami 3 marta).
    Video yuborilgach: qo'shig'i ma'lum bo'lsa — kartochka darhol; bo'lmasa — Shazam fonda videoning ovozini
    tinglaydi, topsa kartochka o'zi keladi (topmasa — "🎵 Qo'shiqni yuklab olish" tugmasi qoladi).
    Qaytaradi: yuborilgan narsalar (xato bo'lsa — bo'sh ro'yxat).
    """
    key = cache_key(url, res)
    if (sent := await _send_cached(bot, chat_id, status, key, url, lang, db, preparer, song_card,
                                   track_user_id)) is not None:
        return sent
    if preparer.flights.busy(key):  # boshqa odam (yoki oldindan yuklash) ayni shu linkni yuklayapti: kutamiz
        status = await hourglass(bot, chat_id, status, lang, reply_to)
    async with preparer.flights.hold(key):
        if (sent := await _send_cached(bot, chat_id, status, key, url, lang, db, preparer, song_card,
                                       track_user_id)) is not None:
            return sent
        total = len(RETRY_DELAYS) + 1
        for attempt in range(1, total + 1):
            started = time.monotonic()
            try:
                return await _deliver_fresh(bot, chat_id, status, url, res, lang, db, settings, downloader, queue,
                                            preparer, reply_to, song_card, track_user_id)
            except _Failed as exc:
                kind, status, detail = exc.kind, exc.status, exc.detail
            if (kind not in RETRY_KINDS or attempt == total
                    or (kind == "blocked" and "not a bot" in detail.lower())
                    or time.monotonic() - started > RETRY_MAX_ATTEMPT):
                break
            # Jim: odamga sanoq ko'rsatilmaydi ("2/3" yo'q), ⏳ o'z joyida turadi. Faqat logga yoziladi.
            logger.info("%s: yuklanmadi (%s), %d s dan keyin qayta urinaman (%d/%d)",
                        check_link(url).site, kind, RETRY_DELAYS[attempt - 1], attempt + 1, total)
            await asyncio.sleep(RETRY_DELAYS[attempt - 1])
        await _show(bot, chat_id, status, error_text(lang, kind, settings))
    return []


async def _send_cached(
    bot: Bot, chat_id: int, status: Message | None, key: str, url: str, lang: str | None, db: Database,
    preparer: Preparer, song_card: bool = True, track_user_id: int | None = None,
) -> list[SentItem] | None:
    """Keshdagi fayl (Telegram'da bor) darhol yuboriladi. Keshda yo'q yoki eskirgan bo'lsa — None."""
    cached = await db.get_cached(key)
    if cached is None:
        return None
    title, raw_items = cached
    try:
        sent = await send_media(bot, chat_id, [SentItem.from_dict(i) for i in raw_items],
                                await caption(bot, lang), await video_markup(bot, lang))
    except TelegramBadRequest as exc:  # file_id eskirgan bo'lishi mumkin: qayta yuklaymiz
        logger.info("Keshdagi fayl yuborilmadi (%s), qayta yuklayman", exc)
        await db.delete_cached(key)
        return None
    await record_usage(db, track_user_id or chat_id, "download", check_link(url).site)
    await delete_quietly(status)
    await after_sent(bot, chat_id, sent, title, None, lang, preparer, song_card)
    return sent


async def after_sent(
    bot: Bot, chat_id: int, sent: list[SentItem], title: str | None, hint: tuple[str, str] | None,
    lang: str | None, preparer: Preparer, song_card: bool = True, sound_url: str | None = None,
) -> None:
    """Video yuborildi: qo'shig'i fonda topiladi va tayyorlanadi (3 ta qo'shiq, keyin 🎬 Video).

    Hech narsa o'zi yuborilmaydi (egasining talabi, 2026-12-10): kartochka faqat "🎵 Qo'shiqni yuklab olish"
    bosilganda chiqadi, qo'shiqning o'zi esa raqam (1–10) bosilganda yuklab yuboriladi.
    song_card=False — 🎬 Video: qo'shig'i allaqachon ma'lum, fonda tayyorlash shart emas.
    """
    await preparer.remember_title(sent, title)
    if song_card:
        preparer.after_video(sent, hint, sound_url)


async def _deliver_fresh(
    bot: Bot, chat_id: int, status: Message | None, url: str, res: int, lang: str | None,
    db: Database, settings: Settings, downloader: Downloader, queue: JobQueue, preparer: Preparer,
    reply_to: int | None, song_card: bool = True, track_user_id: int | None = None,
) -> list[SentItem]:
    # Tez yo'l (Instagram, Pinterest): fayl manzili Telegram'ga beriladi, Telegram faylni o'zi oladi.
    # ⏳ va post ma'lumotini olish bir vaqtda boshlanadi: ⏳ hech narsani sekinlashtirmaydi.
    waiting = asyncio.ensure_future(hourglass(bot, chat_id, status, lang, reply_to))
    started = time.monotonic()
    try:
        result = await downloader.direct(url)
        status = await waiting
        if result is not None:
            prepared = time.monotonic()
            async with downloader.job_dir() as workdir:
                sent = await send_media(bot, chat_id, result.files, await caption(bot, lang),
                                        await video_markup(bot, lang), localize=_localizer(downloader, workdir))
            _log_timing(url, started, prepared)
    except DownloadError as exc:
        raise _Failed(exc.kind, await waiting, exc.detail) from None
    except TelegramEntityTooLarge:
        raise _Failed("too_big", await waiting) from None
    except Exception:
        await delete_quietly(await waiting)  # xabarni umumiy xato ushlagichi yuboradi
        raise
    if result is None:
        return await _download_and_send(bot, chat_id, status, url, res, lang, db, settings, downloader, queue,
                                        preparer, reply_to, song_card, track_user_id)
    if sent:
        await db.set_cached(cache_key(url, res), result.title, [item.to_dict() for item in sent])
    await record_usage(db, track_user_id or chat_id, "download", check_link(url).site)
    await delete_quietly(status)
    await after_sent(bot, chat_id, sent, result.title, result.song, lang, preparer, song_card, result.sound_url)
    return sent


async def _download_and_send(
    bot: Bot, chat_id: int, status: Message | None, url: str, res: int, lang: str | None,
    db: Database, settings: Settings, downloader: Downloader, queue: JobQueue, preparer: Preparer,
    reply_to: int | None = None, song_card: bool = True, track_user_id: int | None = None,
) -> list[SentItem]:
    """Oddiy yo'l (YouTube, TikTok, Facebook...): navbat -> yuklash -> yuborish. Butun ish davomida ⏳.

    Video 50 MB ga sig'masa (masalan, uzun konsert yoki tilovat) — xato o'rniga uning ovozi yuboriladi.
    """
    status = await hourglass(bot, chat_id, status, lang, reply_to)
    if status is None:  # javob tarzida yuborilmadi — oddiy xabar
        status = await bot.send_message(chat_id, t(lang, "downloading"))
    try:
        async with downloader.job_dir() as workdir:
            started = time.monotonic()
            song = None
            # Yuklash joyi faqat yuklash paytida band: Telegram'ga sekin yuborilayotgan video boshqalarni kutdirmaydi.
            async with queue.slot():
                try:
                    result = await downloader.fetch(url, workdir, res)
                except DownloadError as exc:
                    if exc.kind != "too_big":
                        raise
                    await status.edit_text(t(lang, "too_big_audio", limit=settings.max_file_mb))
                    try:
                        song = await downloader.audio(_audio_url(url), workdir)
                    except DownloadError as audio_exc:
                        logger.info("Video katta, ovozi ham olinmadi (%s)", audio_exc.kind)
                        raise exc from None
            prepared = time.monotonic()
            if song is not None:
                await send_song(bot, chat_id, song, await caption(bot, lang))
                await record_usage(db, track_user_id or chat_id, "download", check_link(url).site)
                logger.info("%s: video katta, ovozi yuborildi: tayyorlash %.1f s, yuborish %.1f s",
                            check_link(url).site, prepared - started, time.monotonic() - prepared)
                await delete_quietly(status)
                return []
            sent = await send_media(bot, chat_id, result.files, await caption(bot, lang), await video_markup(bot, lang),
                                    localize=_localizer(downloader, workdir))
            await record_usage(db, track_user_id or chat_id, "download", check_link(url).site)
            _log_timing(url, started, prepared)
            await delete_quietly(status)  # video ko'rindi: ⏳ ovoz saqlanayotganda ham turib qolmasin
            status = None
            await preparer.keep_sound(sent, result.files)  # fayl hali shu yerda: Shazam uchun ovozi qoladi
    except DownloadError as exc:
        raise _Failed(exc.kind, status, exc.detail) from None
    except TelegramEntityTooLarge:
        raise _Failed("too_big", status) from None
    except Exception:
        # Kutilmagan xato: holat xabari osilib qolmasin, xabarni umumiy xato ushlagichi yuboradi.
        await delete_quietly(status)
        raise
    if sent:
        await db.set_cached(cache_key(url, res), result.title, [item.to_dict() for item in sent])
    await delete_quietly(status)
    await after_sent(bot, chat_id, sent, result.title, result.song, lang, preparer, song_card)
    return sent


async def video_markup(bot: Bot, lang: str | None) -> InlineKeyboardMarkup:
    """Video ostidagi tugmalar: qo'shiqni yuklab olish, audioni yuklab olish, guruhga qo'shish."""
    me = await bot.me()
    return video_kb(lang, me.username)


def _audio_url(url: str) -> str:
    """Ovozini olish uchun link: YouTube'da toza video linki (muqova shu ID dan olinadi), boshqalarda — o'zi."""
    found = _YOUTUBE_ID.search(url) if check_link(url).site == "youtube" else None
    return f"https://www.youtube.com/watch?v={found.group(1)}" if found else url


def _localizer(downloader: Downloader, workdir):
    """Telegram fayl manzilini ocholmasa: fayllarni o'zimiz yuklab olamiz (keyin oddiy yuboriladi)."""
    async def localize(items: list[Any]) -> list[Any]:
        return await downloader.save_remote(items, workdir)
    return localize


async def hourglass(
    bot: Bot, chat_id: int, status: Message | None, lang: str | None, reply_to: int | None,
) -> Message | None:
    """Linkka javob tarzida katta ⏳ (yolg'iz emoji Telegram'da katta va harakatlanuvchi bo'lib chiqadi).

    Holat xabari allaqachon bo'lsa — o'shani qaytaradi. Yuborilmasa — None: ish baribir davom etadi.
    """
    if status is not None:
        return status
    reply = ReplyParameters(message_id=reply_to, allow_sending_without_reply=True) if reply_to else None
    try:
        return await bot.send_message(chat_id, t(lang, "downloading"), reply_parameters=reply)
    except TelegramAPIError as exc:
        logger.info("⏳ yuborilmadi: %r", exc)
        return None


async def _show(bot: Bot, chat_id: int, status: Message | None, text: str) -> None:
    if status is not None:
        await status.edit_text(text)
    else:
        await bot.send_message(chat_id, text)


def _log_timing(url: str, started: float, prepared: float) -> None:
    # Sekinlik sababini logdan darhol ko'rish uchun (link o'zi yozilmaydi).
    logger.info("%s: tayyorlash %.1f s, Telegram'ga yuborish %.1f s", check_link(url).site,
                prepared - started, time.monotonic() - prepared)
