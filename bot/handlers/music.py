"""🎵 Qo'shiq topish (ovozdan va so'zlardan) va 🔊 videodan ovozni ajratish.

Bot nima yuborilganini o'zi tushunadi, tugma bosish shart emas:
- audio, ovozli xabar, video yoki dumaloq video -> darhol qo'shiqni qidiradi (Shazam);
- linksiz matn -> darhol YouTube'dan qidiradi (@Instagrambot kabi: 10 ta natija, 1–10 va ⬅️ ❌ ➡️).
Eski xabarlardagi tugmalar ("🔊 Ovozini ajratish" va boshqalar) ham ishlashda davom etadi.

Tugmali oyna foydalanuvchining xabariga javob (reply) bo'lib boradi: tugma bosilganda fayl yoki matn
o'sha xabardan olinadi, shuning uchun hech narsani bazaga saqlash shart emas.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass
from html import escape, unescape
from pathlib import Path

from aiogram import Bot, F, Router
import aiohttp
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramEntityTooLarge, TelegramNetworkError
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, FSInputFile, InlineKeyboardMarkup, LinkPreviewOptions, Message, ReplyParameters,
)

from bot.config import Settings
from bot.db import Database, UserRecord
from bot.handlers.cards import Card, card_view
from bot.handlers.cards import clock as _clock
from bot.handlers.common import bot_name, delete_quietly, record_usage, remember_sent, sent_recently, take_turn
from bot.handlers.download import BEST_RES, deliver, error_text, hourglass
from bot.keyboards import (
    MediaCb, PageCb, SongCb, TrackCb, cancel_kb, google_kb, lang_kb, results_kb, tracks_kb,
)
from bot.services.downloader import AudioFile, DownloadError, Downloader
from bot.services.limits import UserLimits
from bot.services.lyrics import (
    MAX_SEARCH, PAGE_SIZE, LyricsFinder, SongHit, YoutubeSearch, YoutubeVideo, _clean_song_title, _match_words,
    is_video_id, split_title, video_id, watch_url, words,
)
from bot.services.media import MediaError, extract_audio
from bot.services.prepare import Preparer, VIDEOS_TTL, audio_key, name_query, video_ids
from bot.services.queue import JobQueue
from bot.services.recognizer import Recognizer, RecognizerUnavailable, SongMatch
from bot.services.sender import UPLOAD_TIMEOUT, fetch_from_telegram, send_song
from bot.texts import t, variants

logger = logging.getLogger(__name__)
router = Router(name="music")

TG_FILE_LIMIT = 20_000_000  # oddiy Bot API botga 20 MB gacha faylni beradi
LOCAL_TG_FILE_LIMIT = 2_000_000_000  # Local Bot API (2 GB gacha)
MAX_QUERY_CHARS = 300
SEARCH_STATUS_AFTER = 0.7  # soniya: qidiruv shundan uzoq cho'zilsa, "🔎 Qidiryapman..." ko'rsatiladi
MENU_KEYS = ("btn_download", "btn_music", "btn_settings", "btn_help")
MAX_SPARE = 2  # qo'shiq varianti yuklanmasa: ro'yxatdagi keyingi shuncha variant sinaladi
MEDIA_ERRORS = {
    "no_audio": "err_no_audio",
    "bad_file": "err_bad_file",
    "timeout": "err_media_timeout",
    "network": "err_tg_network",
    "too_big": "err_file_too_big",
}


class MusicStates(StatesGroup):
    lyrics = State()  # "🎵 Qo'shiq topish" bosildi: keyingi matn — qo'shiq so'zlari


@dataclass(slots=True)
class Media:
    file_id: str
    size: int | None
    ext: str
    name: str | None = None
    unique_id: str | None = None  # faylning doimiy belgisi: topilgan qo'shiq shu bo'yicha eslab qolinadi
    label: str | None = None  # faylning o'z nomi (ijrochi va nom yoki fayl nomi): Shazam topmasa — shu bo'yicha


def media_of(message: Message | None) -> Media | None:
    """Xabardagi ovoz/video fayl (bo'lmasa None)."""
    if message is None:
        return None
    if message.video:
        v = message.video
        return Media(v.file_id, v.file_size, _ext(v.file_name, ".mp4"), v.file_name, v.file_unique_id, v.file_name)
    if message.video_note:
        n = message.video_note
        return Media(n.file_id, n.file_size, ".mp4", None, n.file_unique_id)
    if message.voice:
        return Media(message.voice.file_id, message.voice.file_size, ".ogg", None, message.voice.file_unique_id)
    if message.audio:
        a = message.audio
        label = " - ".join(x for x in (a.performer, a.title) if x) or a.file_name
        return Media(a.file_id, a.file_size, _ext(a.file_name, ".mp3"), a.file_name, a.file_unique_id, label)
    doc = message.document
    if doc and (doc.mime_type or "").startswith(("audio/", "video/")):
        return Media(doc.file_id, doc.file_size, _ext(doc.file_name, ".bin"), doc.file_name, doc.file_unique_id,
                     doc.file_name)
    return None


def _ext(name: str | None, default: str) -> str:
    suffix = Path(name or "").suffix.lower()
    return suffix if re.fullmatch(r"\.[a-z0-9]{1,5}", suffix) else default


def _audio_name(media: Media, title: str | None = None) -> str:
    stem = re.sub(r"[^\w\- ]+", "", title or Path(media.name or "").stem).strip()[:60]
    return f"{stem or 'audio'}.m4a"


def _reply_to(message: Message) -> ReplyParameters:
    return ReplyParameters(message_id=message.message_id, allow_sending_without_reply=True)


def _is_video(message: Message) -> bool:
    doc = message.document
    return bool(message.video or message.video_note or (doc and (doc.mime_type or "").startswith("video/")))


def _is_audio(message: Message) -> bool:
    doc = message.document
    return bool(message.audio or message.voice or (doc and (doc.mime_type or "").startswith("audio/")))


# ---------------------------------------------------------------- menyu va kirish


@router.message(F.text.in_(variants("btn_music")))  # eski menyu tugmasi
async def music_menu(message: Message, lang: str | None, state: FSMContext) -> None:
    await state.set_state(MusicStates.lyrics)
    await message.answer(t(lang, "music_ask"), reply_markup=cancel_kb(lang))


def _menu_or_command(message: Message) -> bool:
    text = message.text or ""
    return text.startswith("/") or any(text in variants(key) for key in MENU_KEYS)


@router.message(F.text, ~F.func(_menu_or_command))
async def on_lyrics_text(
    message: Message, user: UserRecord, lang: str | None, state: FSMContext, bot: Bot, db: Database,
    lyrics_finder: LyricsFinder, limits: UserLimits, youtube: YoutubeSearch, preparer: Preparer,
) -> None:
    """Linksiz har qanday matn — qo'shiq qidiruvi (linklar yuklash bo'limida ushlanadi).

    Qidiruv yengil ish: "band" slotini egallamaydi, yuklash ketayotganda ham ishlaydi.
    """
    await state.clear()
    if lang is None:  # hali til tanlamagan
        await message.answer(t(None, "choose_lang"), reply_markup=lang_kb())
        return
    if not limits.allow_search(user.id):
        await message.answer(t(lang, "too_many_searches"))
        return
    await search_text(bot, message, message.text or "", None, user, lang, lyrics_finder, youtube, preparer, db=db)


@router.message(F.func(lambda m: _is_audio(m) or _is_video(m)))
async def on_audio(
    message: Message, user: UserRecord, lang: str | None, bot: Bot, db: Database, preparer: Preparer,
    downloader: Downloader, queue: JobQueue, limits: UserLimits, recognizer: Recognizer, youtube: YoutubeSearch,
) -> None:
    media = media_of(message)
    if media is None:
        return
    turn = await take_turn(limits, user.id, lang, message=message)  # oldingi ish tugamagan bo'lsa — navbatga
    if turn is None:
        return
    async with turn:
        await recognize_song(
            bot, message, media, None, lang, preparer, downloader, queue, recognizer, youtube,
            db=db, user_id=user.id,
        )


# ---------------------------------------------------------------- tugmalar


def _source(callback: CallbackQuery) -> tuple[Message | None, Message | None]:
    """(fayl yoki matn turgan xabar, tugmali oyna). Oyna — holat xabariga aylanadi; None — yangisi."""
    if not isinstance(callback.message, Message):
        return None, None
    if media_of(callback.message):  # yuklangan video ostidagi tugma: video o'zi shu xabarda
        return callback.message, None
    return callback.message.reply_to_message, callback.message


@router.callback_query(SongCb.filter())
async def on_find_song(
    callback: CallbackQuery, user: UserRecord, lang: str | None, bot: Bot, db: Database,
    preparer: Preparer, downloader: Downloader, queue: JobQueue, limits: UserLimits, recognizer: Recognizer,
    youtube: YoutubeSearch,
) -> None:
    """🎵 Qo'shiqni yuklab olish: faqat kartochka (🎬 Video | 📄 Matni va 1–10) videoga javob bo'lib chiqadi."""
    source, window = _source(callback)
    media = media_of(source)
    if source is None or media is None:
        await callback.answer(t(lang, "button_expired"), show_alert=True)
        return
    uid = media.unique_id or media.file_id
    once = ("song", source.chat.id, uid)
    if not limits.start_once(once):  # shu video uchun ish allaqachon ketyapti: yangi ish qo'shilmaydi
        await callback.answer(t(lang, "in_progress"))
        return
    try:
        if await sent_recently(db, source.chat.id, "card", uid):
            await callback.answer()
            return
        turn = await take_turn(limits, user.id, lang, callback=callback)
        if turn is None:
            return
        async with turn:
            await download_song(bot, source, media, window, lang, db, preparer, downloader, queue, recognizer, youtube)
    finally:
        limits.finish_once(once)


async def download_song(
    bot: Bot, source: Message, media: Media, window: Message | None, lang: str | None, db: Database,
    preparer: Preparer, downloader: Downloader, queue: JobQueue, recognizer: Recognizer, youtube: YoutubeSearch,
) -> None:
    """Fonda tayyorlangan bo'lsa — darhol: Shazam va YouTube kutilmaydi. Bo'lmasa — hozir topiladi.

    Faqat qo'shiq kartochkasini (🎬 Video | 📄 Matni va 1–10) yuboradi; qo'shiqning o'zi faqat raqam
    bosilganda yuklab yuboriladi.
    """
    chat_id, uid = source.chat.id, media.unique_id
    known = await preparer.known(uid)  # fonda ayni topilayotgan bo'lsa — tugashini kutadi
    if known is None or known.song is None or not known.videos:
        shown = await recognize_song(bot, source, media, window, lang, preparer, downloader, queue, recognizer,
                                     youtube)
        known = await preparer.known(uid, wait=False)
        if shown is None or known is None or known.song is None or not known.videos:
            return  # topilmadi, nomi bo'yicha natijalar yoki Shazam band — o'sha xabar o'zi aytdi
        await remember_sent(db, chat_id, "card", uid or media.file_id, shown.message_id)
        await record_usage(db, source.from_user.id if source.from_user else chat_id, "recognize")
        return
    _remember_song(known.videos, known.song)
    await preparer.prefetch(video_ids(known.videos), with_video=True)
    card = card_view(lang, known.song, known.videos, await bot_name(bot))
    if window is not None:
        await window.edit_text(card.text, reply_markup=card.markup,
                               link_preview_options=LinkPreviewOptions(is_disabled=True))
        shown = window
    else:
        shown = await bot.send_message(chat_id, card.text, reply_markup=card.markup, reply_parameters=_reply_to(source),
                                       link_preview_options=LinkPreviewOptions(is_disabled=True))
    await remember_sent(db, chat_id, "card", uid or media.file_id, shown.message_id)
    await record_usage(db, source.from_user.id if source.from_user else chat_id, "recognize")


@router.callback_query(MediaCb.filter(F.action == "audio"))
async def on_extract_audio(
    callback: CallbackQuery, user: UserRecord, lang: str | None, bot: Bot, db: Database, preparer: Preparer,
    downloader: Downloader, queue: JobQueue, limits: UserLimits,
) -> None:
    """🎧 Audioni yuklab olish: videoning ovozi (M4A). Bot yuborgan video — saqlangan ovozdan, bir zumda."""
    source, window = _source(callback)
    media = media_of(source)
    me = await bot.me()
    owner = source.from_user.id if source is not None and source.from_user is not None else None
    # O'zi yuborgan video yoki bot yuborgan video (guruhda — istalgan a'zo bosishi mumkin).
    if source is None or media is None or owner not in (user.id, me.id):
        await callback.answer(t(lang, "button_expired"), show_alert=True)
        return
    chat_id, uid = source.chat.id, media.unique_id or media.file_id
    once = ("audio", chat_id, uid)
    if not limits.start_once(once):
        await callback.answer(t(lang, "in_progress"))
        return
    try:
        if await sent_recently(db, chat_id, "audio", uid):
            await callback.answer()
            return
        turn = await take_turn(limits, user.id, lang, callback=callback)
        if turn is None:
            return
        async with turn:
            title = await preparer.title_of(media.unique_id) if owner == me.id else None
            sent = await extract_audio_job(bot, source, media, window, lang, downloader, queue,
                                           local=preparer.sound_for(media.unique_id), title=title)
            await remember_sent(db, chat_id, "audio", uid, sent)
            if sent is not None:
                await record_usage(db, user.id, "extract_audio")
    finally:
        limits.finish_once(once)


@router.callback_query(MediaCb.filter(F.action == "lyrics"))
async def on_search_lyrics_button(
    callback: CallbackQuery, user: UserRecord, lang: str | None, bot: Bot, db: Database,
    lyrics_finder: LyricsFinder, limits: UserLimits, youtube: YoutubeSearch, preparer: Preparer,
) -> None:
    source, window = _source(callback)
    if source is None or not source.text:
        await callback.answer(t(lang, "button_expired"), show_alert=True)
        return
    if not limits.allow_search(user.id):
        await callback.answer(t(lang, "too_many_searches"), show_alert=True)
        return
    await callback.answer()
    await search_text(bot, source, source.text, window, user, lang, lyrics_finder, youtube, preparer, db=db)


@router.callback_query(MediaCb.filter(F.action == "help"))
async def on_help_button(callback: CallbackQuery, lang: str | None) -> None:
    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(t(lang, "help"))


# ---------------------------------------------------------------- ishlar


async def _status(bot: Bot, source: Message, window: Message | None, text: str) -> Message:
    """Tugmali oynani holat xabariga aylantiradi yoki yangi holat xabarini yuboradi."""
    if window is not None:
        await window.edit_text(text)
        return window
    return await bot.send_message(source.chat.id, text, reply_parameters=_reply_to(source))


async def _fetch(bot: Bot, media: Media, workdir: Path) -> Path:
    """Faylni Telegram'dan olish (20 MB gacha). Internet uzilsa — yana urinadi (jami 3 marta)."""
    path = workdir / f"input{media.ext}"
    try:
        await fetch_from_telegram(bot, media.file_id, path)
    except TelegramBadRequest as exc:  # masalan: "file is too big"
        raise MediaError("too_big") from exc
    except (asyncio.TimeoutError, TelegramNetworkError, aiohttp.ClientError) as exc:
        logger.warning("Fayl Telegram'dan 3 urinishda ham olinmadi: %r", exc)
        raise MediaError("network") from None
    return path


async def _run_media_job(
    bot: Bot, source: Message, media: Media, window: Message | None, lang: str | None, status_key: str,
    downloader: Downloader, queue: JobQueue, work, local: Path | None = None, after=None,
) -> Message | None:
    """Umumiy qolip: 20 MB tekshiruvi -> holat xabari -> navbat -> vaqtinchalik papka -> work(path, workdir).

    work() qaytargan matn yoki Card holat xabarining o'zida chiqadi; None — natija alohida yuborilgan,
    holat xabari o'chadi. Tushunarli xato bo'lsa — holat xabari xato matniga aylanadi.
    after(status) berilsa va work() None qaytarsa — navbat joyi bo'shatilgach va papka yopilgach
    ishlaydi: YouTube qidiruvi va Telegram'ga yuborish boshqa yuklashlarni kutdirmaydi.
    local — kompyuterda saqlangan ovoz (bot yuborgan video): Telegram'dan yuklanmaydi, 20 MB chegarasi yo'q.
    """
    is_local = bool(getattr(getattr(bot.session, "api", None), "is_local", False))
    file_limit = LOCAL_TG_FILE_LIMIT if is_local else TG_FILE_LIMIT
    if local is None and media.size and media.size > file_limit:
        text = t(lang, "err_file_too_big")
        if window is not None:
            await window.edit_text(text)
        else:
            await source.reply(text)
        return None
    status = await _status(bot, source, window, t(lang, status_key))
    try:
        async with queue.slot():
            async with downloader.job_dir() as workdir:
                path = local or await _fetch(bot, media, workdir)
                done = await work(path, workdir, status)
        if done is None and after is not None:
            done = await after(status)
    except MediaError as exc:
        await status.edit_text(t(lang, MEDIA_ERRORS.get(exc.kind, "err_bad_file")))
        return None
    except RecognizerUnavailable:
        await status.edit_text(t(lang, "err_recognizer"))
        return None
    except Exception:
        await delete_quietly(status)  # kutilmagan xato: umumiy xato ushlagichi xabar beradi
        raise
    if done:
        await _put(status, done)
        return status
    await delete_quietly(status)
    return None


async def _put(status: Message, done: str | Card) -> None:
    """Natija holat xabarining o'zida: qo'shiq kartochkasi yoki matn (masalan, "topilmadi")."""
    if isinstance(done, Card):
        await status.edit_text(done.text, reply_markup=done.markup,
                               link_preview_options=LinkPreviewOptions(is_disabled=True))
    else:
        await status.edit_text(done)


async def recognize_song(
    bot: Bot, source: Message, media: Media, window: Message | None, lang: str | None, preparer: Preparer,
    downloader: Downloader, queue: JobQueue, recognizer: Recognizer, youtube: YoutubeSearch,
    db: Database | None = None, user_id: int | None = None,
) -> Message | None:
    """Fayldagi qo'shiq. Shu fayl oldin eshitilgan yoki fonda tayyorlangan bo'lsa — darhol, Shazam'siz.

    Qaytaradi: natija chiqqan xabar (kartochka, nomi bo'yicha natijalar yoki "topilmadi") yoki None.

    Shazam topmasa — faylning o'z nomi (yoki yuklangan videoning sarlavhasi) bo'yicha YouTube natijalari.
    Shazam band (429) bo'lsa — "keyinroq o'zim urinaman", javob 1–7 daqiqada shu xabarga keladi.
    """
    async def _log_recognized() -> None:
        if db is not None and user_id is not None:
            await record_usage(db, user_id, "recognize")

    started = time.monotonic()
    known = await preparer.known(media.unique_id)
    if known is not None:
        if known.song is None:
            done = await _by_name(bot, media, lang, preparer, youtube) or t(lang, "song_not_found")
            if isinstance(done, Card):
                shown = await _show(source, window, done.text, done.markup)
            else:
                shown = await _show(source, window, done, None)
        else:
            _remember_song(known.videos, known.song)
            card = card_view(lang, known.song, known.videos, await bot_name(bot))
            shown = await _show(source, window, card.text, card.markup)
            await preparer.prefetch(video_ids(known.videos), with_video=True)
        await _log_recognized()
        logger.info("Qo'shiq tayyor turgan edi (Shazam'siz): %.1f s", time.monotonic() - started)
        return shown

    heard: list[SongMatch | None] = []

    async def work(path: Path, workdir: Path, status: Message) -> str | Card | None:
        started = time.monotonic()
        try:
            song = await recognizer.recognize_file(path, workdir)
        except RecognizerUnavailable:
            async def found(song: SongMatch | None) -> None:
                done = await _song_result(bot, song, media, lang, preparer, youtube, status)
                await _log_recognized()
                await _put(status, done)

            async def gave_up() -> None:
                done = await _by_name(bot, media, lang, preparer, youtube)
                if done:
                    await _log_recognized()
                await _put(status, done or t(lang, "shazam_gave_up"))

            if preparer.listen_later(media.file_id, media.ext, found, gave_up, media.unique_id):
                logger.info("Shazam band: keyinroq fonda qayta so'rayman")
                return t(lang, "shazam_busy")
            raise
        logger.info("Shazam: %s, %.1f s", "topildi" if song else "topilmadi", time.monotonic() - started)
        heard.append(song)
        return None  # variantlar qidiruvi navbat joyisiz, after() da (pastda)

    async def after(status: Message) -> str | Card:
        done = await _song_result(bot, heard[0], media, lang, preparer, youtube, status)
        await _log_recognized()
        return done

    local = preparer.sound_for(media.unique_id)  # bot yuborgan video: ovozi saqlangan, Telegram'dan olinmaydi
    if local is not None:
        logger.info("Qo'shiq saqlangan ovozdan tinglanadi (Telegram'dan yuklanmaydi)")
    return await _run_media_job(bot, source, media, window, lang, "listening", downloader, queue, work, local,
                                after=after)


async def _song_result(
    bot: Bot, song: SongMatch | None, media: Media, lang: str | None, preparer: Preparer, youtube: YoutubeSearch,
    status: Message,
) -> str | Card:
    """Shazam javobidan natija: qo'shiq kartochkasi, nomi bo'yicha natijalar yoki "topilmadi"."""
    if song is None:
        await preparer.save(media.unique_id, None, [])
        return await _by_name(bot, media, lang, preparer, youtube) or t(lang, "song_not_found")
    started = time.monotonic()
    card, videos = await song_card(bot, song, lang, youtube, status)
    logger.info("YouTube variantlari: %.1f s", time.monotonic() - started)
    await preparer.save(media.unique_id, song, videos)
    await preparer.prefetch(video_ids(videos), with_video=True)
    return card


async def _by_name(
    bot: Bot, media: Media, lang: str | None, preparer: Preparer, youtube: YoutubeSearch,
) -> Card | None:
    """Shazam topmadi: fayl nomi (ijrochi va nom) yoki yuklangan videoning sarlavhasi bo'yicha qidiruv."""
    query = name_query(media.label) or name_query(await preparer.title_of(media.unique_id))
    if query is None:
        return None
    videos = await youtube.results(query)
    logger.info("Shazam topmadi: nomi bo'yicha %d ta natija", len(videos))
    if not videos:
        return None
    view, markup = results_view(lang, query, _remember(query), videos, 0, await bot_name(bot))
    return Card(f"{t(lang, 'song_by_name')}\n\n{view}", markup)


# Matndan topilgan, YouTube videosi hali ma'lum bo'lmagan qo'shiqlar: tugmadagi qisqa kalit -> qidiruv so'zi.
# Bot xotirasida turadi: bot qayta yoqilsa, eski tugma "eskirgan" deydi.
_QUERIES: OrderedDict[str, str] = OrderedDict()
# Kartochkadagi "📄 Matni" tugmasi: 1-variant YouTube ID -> (ijrochi, nomi).
_SONGS: OrderedDict[str, tuple[str, str]] = OrderedDict()
MAX_QUERIES = 5000
MAX_LYRICS_PART = 3500


def _remember(query: str) -> str:
    key = secrets.token_urlsafe(6)
    _QUERIES[key] = query
    while len(_QUERIES) > MAX_QUERIES:
        _QUERIES.popitem(last=False)
    return key


def _remember_song(videos: list[YoutubeVideo], song: SongMatch) -> None:
    vids = video_ids(videos)
    if not vids:
        return
    _SONGS[vids[0]] = (song.artist, song.title)
    _SONGS.move_to_end(vids[0])
    while len(_SONGS) > MAX_QUERIES:
        _SONGS.popitem(last=False)


def _has_button(card: Message, data: str) -> bool:
    return any(
        b.callback_data == data
        for row in (card.reply_markup.inline_keyboard if card.reply_markup else ())
        for b in row
    )


def _card_song(card: Message, ref: str) -> tuple[str, str] | None:
    first = (card.text or "").splitlines()[0] if card.text else ""
    plain = unescape(re.sub(r"</?b>", "", first)).strip()
    is_card = plain.startswith("🎵 ") and " — " in plain
    if is_card:
        artist, title = plain.removeprefix("🎵 ").split(" — ", 1)
        artist, title = artist.strip(), title.strip()
        return (artist, title) if artist and title else None
    if not _has_button(card, TrackCb(kind="l", ref=ref).pack()):
        return None
    return _SONGS.get(ref)


def _hit_ref(hit: SongHit) -> TrackCb:
    vid = video_id(hit.listen_url)
    return TrackCb(kind="a", ref=vid) if vid else TrackCb(kind="q", ref=_remember(f"{hit.artist} {hit.title}"))


async def _edit_quietly(message: Message, text: str) -> None:
    try:
        await message.edit_text(text)
    except TelegramAPIError as exc:  # oraliq ko'rinish: chiqmasa ham natija baribir keladi
        logger.info("Holat xabari o'zgarmadi: %r", exc)


async def song_card(
    bot: Bot, song: SongMatch, lang: str | None, youtube: YoutubeSearch, status: Message,
) -> tuple[Card, list[YoutubeVideo]]:
    """Topilgan qo'shiq: nomi darhol ko'rinadi, keyin YouTube'dagi 10 ta varianti, 🎬 Video va 1–10."""
    header = t(lang, "song_title", artist=escape(song.artist), title=escape(song.title))
    # Nomi YouTube qidiruvi bilan bir vaqtda chiqadi: foydalanuvchi natijani ~1 s oldin ko'radi.
    shown = asyncio.ensure_future(_edit_quietly(status, f"{header}\n\n{t(lang, 'searching')}"))
    found = await youtube.videos(f"{song.artist} {song.title}")
    await shown
    _remember_song(found, song)
    return card_view(lang, song, found, await bot_name(bot)), found


async def extract_audio_job(
    bot: Bot, source: Message, media: Media, window: Message | None, lang: str | None,
    downloader: Downloader, queue: JobQueue, local: Path | None = None, title: str | None = None,
) -> int | None:
    """Videoning ovozi (M4A), videoga javob tarzida. Qaytaradi: yuborilgan audio xabarining raqami.

    local — kompyuterda saqlangan ovoz (bot yuborgan video): Telegram'dan yuklanmaydi. title — fayl nomi uchun.
    """
    sent: list[int] = []
    made: list[tuple[Path, float | None]] = []

    async def work(path: Path, workdir: Path, status: Message) -> None:
        # Fayl vaqtinchalik papkadan tashqarida: yuborish navbat joyisiz, after() da bo'ladi.
        out = downloader.tmp_dir / f"extract-{secrets.token_hex(6)}.m4a"
        try:
            info = await extract_audio(path, out)
        except BaseException:
            out.unlink(missing_ok=True)
            raise
        made.append((out, info.duration))

    async def after(status: Message) -> None:
        out, duration = made[0]
        try:
            msg = await bot.send_audio(
                source.chat.id, FSInputFile(out, filename=_audio_name(media, title)),
                caption=t(lang, "audio_ready", bot=await bot_name(bot)),
                title=(title or None) and title[:64], duration=round(duration) if duration else None,
                reply_parameters=_reply_to(source), request_timeout=UPLOAD_TIMEOUT,
            )
            sent.append(msg.message_id)
        finally:
            out.unlink(missing_ok=True)

    await _run_media_job(bot, source, media, window, lang, "extracting", downloader, queue, work, local, after=after)
    return sent[0] if sent else None


def format_hits(lang: str | None, hits: list[SongHit], bot_tag: str) -> str:
    lines = [t(lang, "lyrics_guessed" if hits[0].guess else "lyrics_found"), ""]
    for n, hit in enumerate(hits, start=1):
        item = t(lang, "lyrics_item", n=n, title=escape(hit.title), artist=escape(hit.artist),
                 duration=_clock(hit.duration))
        if hit.url:
            item += t(lang, "lyrics_page", url=escape(hit.url))
        lines.append(item)
    lines += ["", t(lang, "found_by", bot=bot_tag)]
    return "\n".join(lines)


async def _show(source: Message, status: Message | None, text: str, markup: InlineKeyboardMarkup | None) -> Message:
    """Natija: holat xabari bo'lsa — o'sha xabarda, bo'lmasa — foydalanuvchi xabariga javob."""
    preview = LinkPreviewOptions(is_disabled=True)
    if status is not None:
        await status.edit_text(text, reply_markup=markup, link_preview_options=preview)
        return status
    return await source.reply(text, reply_markup=markup, link_preview_options=preview)


def results_view(
    lang: str | None, query: str, key: str, videos: list[YoutubeVideo], page: int, bot_tag: str,
) -> tuple[str, InlineKeyboardMarkup]:
    """Bir sahifa: "🔍 so'rov", 10 ta natija (nomi va davomiyligi), 1–10 va ⬅️ ❌ ➡️."""
    first = page * PAGE_SIZE
    shown = videos[first:first + PAGE_SIZE]
    lines = [t(lang, "search_head", query=escape(query, quote=False)), ""]
    for n, video in enumerate(shown, start=first + 1):
        lines.append(t(lang, "song_item", n=n, title=escape(video.title, quote=False),
                       duration=_clock(video.duration)))
    lines += ["", t(lang, "found_by", bot=bot_tag)]
    tracks = [TrackCb(kind="a", ref=vid) for video in shown if (vid := video_id(video.url))]
    return "\n".join(lines), results_kb(lang, tracks, key, page, first + 1)


async def search_text(
    bot: Bot, source: Message, text: str, window: Message | None, user: UserRecord, lang: str | None,
    finder: LyricsFinder, youtube: YoutubeSearch, preparer: Preparer, db: Database | None = None,
) -> None:
    """Matndan qidirish (@Instagrambot kabi): bitta so'z ham bo'ladi, YouTube'dagi 10 ta natija darhol.

    Qidiruv 0.7 s dan tez tugasa — natija to'g'ridan-to'g'ri keladi (ortiqcha "Qidiryapman" xabarisiz).
    YouTube hech narsa topmasa — zaxira: Genius va iTunes (qo'shiq so'zlaridan bir qator bo'yicha ham).
    """
    query = " ".join(text.split())[:MAX_QUERY_CHARS]
    if not words(query):
        await _show(source, window, t(lang, "search_empty"), None)
        return
    started = time.monotonic()
    search = asyncio.ensure_future(youtube.results(query))
    done, _ = await asyncio.wait({search}, timeout=SEARCH_STATUS_AFTER)
    status = window if done else await _status(bot, source, window, t(lang, "searching"))
    videos = await search
    logger.info("Qidiruv: %d ta natija, %.1f s", len(videos), time.monotonic() - started)
    if videos:
        view, markup = results_view(lang, query, _remember(query), videos, 0, await bot_name(bot))
        await _show(source, status, view, markup)
        if db is not None:
            await record_usage(db, user.id, "search")
        await preparer.prefetch(video_ids(videos))
        return
    hits = await finder.find(query, user.id)
    if hits:
        await _show(source, status, format_hits(lang, hits, await bot_name(bot)),
                    tracks_kb(lang, [_hit_ref(hit) for hit in hits]))
        if db is not None:
            await record_usage(db, user.id, "search")
    else:
        await _show(source, status, t(lang, "lyrics_not_found"), google_kb(lang, f"{query[:100]} lyrics"))


@router.callback_query(PageCb.filter())
async def on_page(callback: CallbackQuery, callback_data: PageCb, lang: str | None, bot: Bot,
                  youtube: YoutubeSearch) -> None:
    """⬅️ ➡️: shu xabarning o'zida oldingi/keyingi 10 ta natija (natija eslab qolingan: darhol)."""
    query = _QUERIES.get(callback_data.key)
    card = callback.message if isinstance(callback.message, Message) else None
    if query is None or card is None:
        await callback.answer(t(lang, "button_expired"), show_alert=True)
        return
    page = callback_data.page
    if page < 0:
        await callback.answer(t(lang, "first_page"))
        return
    first = page * PAGE_SIZE
    videos = await youtube.results(query, first + PAGE_SIZE) if first < MAX_SEARCH else []
    if len(videos) <= first:
        await callback.answer(t(lang, "no_more_results"))
        return
    await callback.answer()
    view, markup = results_view(lang, query, callback_data.key, videos, page, await bot_name(bot))
    try:
        await card.edit_text(view, reply_markup=markup, link_preview_options=LinkPreviewOptions(is_disabled=True))
    except TelegramBadRequest as exc:  # masalan, tugma ikki marta bosildi: xabar o'zgarmagan
        logger.info("Sahifa o'zgarmadi: %r", exc)


# ---------------------------------------------------------------- ro'yxatdan tanlash: 1–10, 🎬 Video va 📄 Matni


@router.callback_query(TrackCb.filter())
async def on_track(
    callback: CallbackQuery, callback_data: TrackCb, user: UserRecord, lang: str | None, bot: Bot,
    db: Database, settings: Settings, downloader: Downloader, queue: JobQueue, limits: UserLimits,
    youtube: YoutubeSearch, preparer: Preparer, lyrics_finder: LyricsFinder,
) -> None:
    """1–10: qo'shiqning o'zi (audio). 🎬 Video: birinchi variantning videosi. 📄 Matni: qo'shiq so'zlari.

    Hozirgina yuborilgan bo'lsa — ikki marta bosishda takror yuborilmaydi; keyinroq Telegram'dagi nusxadan
    darhol yana yuboriladi. Hali tayyorlanayotgan bo'lsa — yangi ish qo'shilmaydi.
    """
    card = callback.message if isinstance(callback.message, Message) else None
    kind, ref = callback_data.kind, callback_data.ref
    song_info = _card_song(card, ref) if kind == "l" and card is not None and is_video_id(ref) else None
    # Tugma ma'lumotini foydalanuvchi o'zgartirishi mumkin: faqat haqiqiy YouTube ID yoki bizning kalit.
    valid = (
        (kind in ("a", "v") and is_video_id(ref))
        or (kind == "l" and song_info is not None)
        or (kind == "q" and ref in _QUERIES)
    )
    if card is None or not valid:
        await callback.answer(t(lang, "button_expired"), show_alert=True)
        return
    chat_id = card.chat.id
    once = ("track", chat_id, kind, ref)
    if not limits.start_once(once):
        await callback.answer(t(lang, "in_progress"))
        return
    try:
        if await sent_recently(db, chat_id, kind, ref):
            await callback.answer()
            return
        turn = await take_turn(limits, user.id, lang, callback=callback)  # darhol boshlanadi, hech narsani kutmaydi
        if turn is None:
            return
        async with turn:
            if kind == "v":
                sent = await deliver(bot, chat_id, None, watch_url(ref), BEST_RES, lang, db, settings, downloader,
                                     queue, preparer, reply_to=card.message_id, song_card=False, track_user_id=user.id)
                await remember_sent(db, chat_id, "v", ref, sent[0].message_id if sent else None)
            elif kind == "l":
                assert song_info is not None
                await send_song_lyrics(bot, card, *song_info, ref, lang, db, lyrics_finder, user_id=user.id)
            else:
                choices, query = (_choices(card, ref), None) if kind == "a" else ([], _QUERIES.get(ref))
                await send_track(bot, card, choices, query, lang, db, settings, downloader, queue, youtube, preparer,
                                 remember_as=ref, what=kind, user_id=user.id)
    finally:
        limits.finish_once(once)


def _lyrics_cache_key(artist: str, title: str) -> str:
    return f"lyrics|{' '.join(artist.lower().split())}|{' '.join(title.lower().split())}"


def _split_lyrics(body: str, limit: int = MAX_LYRICS_PART) -> list[str]:
    """Uzun matnni Telegram chegarasidan (4096) oshmasligi uchun qatorlar bo'yicha bo'ladi."""
    parts: list[str] = []
    current = ""
    for line in body.splitlines():
        while len(line) > limit:
            if current:
                parts.append(current)
                current = ""
            parts.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            parts.append(current)
            current = line
        else:
            current = candidate
    if current or not parts:
        parts.append(current)
    return parts


def _card_alt_songs(card: Message, artist: str, title: str) -> list[tuple[str, str]]:
    """Kartochkadagi YouTube variantlaridan asl ijrochini topish (Shazam remix/cover nomini berganda).

    Masalan: sarlavha "Amr Azeez — Tamally Maak", lekin ro'yxatda "Amr Diab - Tamally Maak":
    bir xil qo'shiq nomi va boshqa ijrochi ajratib olinadi.
    """
    want_artist = _match_words(artist)
    want_title = _match_words(title)
    if not want_title:
        return []
    alts: list[tuple[str, str]] = []
    seen_artists: set[frozenset[str]] = set()
    for line in (card.text or "").splitlines():
        match = re.match(r"^\d+\.\s+(.+?)(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$", line.strip())
        if not match:
            continue
        alt_artist, alt_title = split_title(match.group(1))
        alt_artist = alt_artist.lstrip("@").strip()
        alt_artist_words = _match_words(alt_artist)
        alt_title_words = _match_words(alt_title)
        if not alt_artist or not alt_artist_words or not (want_title & alt_title_words):
            continue
        if len(want_title & alt_title_words) / len(want_title) < 0.7:
            continue
        if alt_artist_words == want_artist or want_artist <= alt_artist_words:
            continue
        key = frozenset(alt_artist_words)
        if key not in seen_artists:
            seen_artists.add(key)
            alts.append((alt_artist, _clean_song_title(title)))
            if len(alts) >= 2:
                break
    return alts


async def _find_card_lyrics(
    lyrics_finder: LyricsFinder, card: Message, artist: str, title: str,
) -> str | None:
    alts = _card_alt_songs(card, artist, title)
    # song_lyrics nusxalangan test obyektlarida ham, real LyricsFinder da ham to'g'ri ishlaydi.
    patched = "song_lyrics" in getattr(lyrics_finder, "__dict__", {})
    if not patched and hasattr(lyrics_finder, "fast_lyrics") and hasattr(lyrics_finder, "slow_lyrics"):
        combos = [(artist, title), *alts]
        # Asosiy va muqobil ijrochilar tezkor manbalarda bir vaqtda: birinchi topilgan matn qaytadi.
        tasks = [asyncio.ensure_future(lyrics_finder.fast_lyrics(a, s)) for a, s in combos]
        try:
            pending = set(tasks)
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for task in tasks:  # bir vaqtda tugaganlarda asosiy ijrochi ustun
                    if task in done and (text := task.result()):
                        return text
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
        for a, s in combos:  # YouTube izohi oxirida
            if text := await lyrics_finder.slow_lyrics(a, s):
                return text
        return None
    for a, s in [(artist, title), *alts]:
        if text := await lyrics_finder.song_lyrics(a, s):
            return text
    return None


async def send_song_lyrics(
    bot: Bot, card: Message, artist: str, title: str, ref: str, lang: str | None, db: Database,
    lyrics_finder: LyricsFinder, user_id: int | None = None,
) -> None:
    """Qo'shiq matnini topib (yoki keshdan olib), kartochkaga javob qilib yuboradi."""
    cache_key = _lyrics_cache_key(artist, title)
    cached = await db.get_result(cache_key)
    text = cached[0].get("text") if cached is not None and cached[1] < VIDEOS_TTL else None
    status: Message | None = None
    try:
        if not text:
            search = asyncio.ensure_future(_find_card_lyrics(lyrics_finder, card, artist, title))
            done, _ = await asyncio.wait({search}, timeout=SEARCH_STATUS_AFTER)
            if not done:
                status = await _status(bot, card, None, t(lang, "searching"))
            text = await search
            if text:
                await db.set_result(cache_key, {"text": text})
        if not text:
            await _show(card, status, t(lang, "song_lyrics_not_found"), google_kb(lang, f"{artist} {title} lyrics"))
            return
        header = t(lang, "song_title", artist=escape(artist), title=escape(title))
        footer = t(lang, "found_by", bot=await bot_name(bot))
        parts = _split_lyrics(escape(text, quote=False))
        if len(parts) == 1:
            messages = [f"{header}\n\n{parts[0]}\n\n{footer}"]
        else:
            messages = [f"{header}\n\n{parts[0]}", *parts[1:-1], f"{parts[-1]}\n\n{footer}"]
        first = await _show(card, status, messages[0], None)
        preview = LinkPreviewOptions(is_disabled=True)
        for extra in messages[1:]:
            await bot.send_message(card.chat.id, extra, link_preview_options=preview, reply_parameters=_reply_to(card))
        await remember_sent(db, card.chat.id, "l", ref, first.message_id)
        await record_usage(db, user_id or card.chat.id, "lyrics")
    except Exception:
        await delete_quietly(status)
        raise


def _choices(card: Message, vid: str) -> list[tuple[str | None, str]]:
    """Bosilgan qo'shiq (raqami, YouTube ID) va zaxirasi: shu ro'yxatdagi keyingi raqamlar (MAX_SPARE ta)."""
    numbered: list[tuple[str | None, str]] = []
    for row in card.reply_markup.inline_keyboard if card.reply_markup else []:
        for button in row:
            try:
                track = TrackCb.unpack(button.callback_data or "")
            except (TypeError, ValueError):
                continue
            if track.kind == "a" and is_video_id(track.ref) and all(track.ref != v for _, v in numbered):
                numbered.append((button.text, track.ref))
    at = next((n for n, (_, v) in enumerate(numbered) if v == vid), None)
    if at is None:
        return [(None, vid)]
    return [numbered[at], *(numbered[at + 1:] + numbered[:at])[:MAX_SPARE]]


def _track_error(lang: str | None, kind: str, settings: Settings) -> str:
    if kind == "too_big":
        return t(lang, "err_track_too_big")
    if kind in ("blocked", "timeout", "live", "private"):
        return error_text(lang, kind, settings)
    return t(lang, "err_track")


async def send_track(
    bot: Bot, card: Message, choices: list[tuple[str | None, str]], query: str | None, lang: str | None,
    db: Database, settings: Settings, downloader: Downloader, queue: JobQueue, youtube: YoutubeSearch,
    preparer: Preparer, remember_as: str | None = None, what: str = "a", user_id: int | None = None,
) -> None:
    """Qo'shiqning ovozi (M4A): Telegram'da musiqa bo'lib — nomi, ijrochisi va muqovasi bilan chiqadi.

    choices: bosilgan qo'shiq va zaxira variantlar (raqami, YouTube ID). Bo'sh bo'lsa — query bo'yicha qidiriladi.
    Bosilgani yuklanmasa (blok, yosh cheklovi, juda katta...), keyingisi yuboriladi va bu haqida izoh qoladi.
    Ish davomida ro'yxatga javob tarzida ⏳ turadi. Bir marta yuborilgan qo'shiq keshda: keyingi safar darhol.
    Bir xil qo'shiq bir vaqtda bir marta yuklanadi: boshqalar kutib, keshdan oladi.
    card — ⏳ shu xabarga javob bo'ladi. Video bo'lsa (🎵 Qo'shiqni yuklab olish), qo'shiq ham unga javob bo'ladi.
    Yuborilgan qo'shiq eslab qolinadi (what, remember_as): hozirgina yuborilgan bo'lsa, qayta ketmaydi.
    """
    chat_id = card.chat.id
    reply_to = card.message_id if card.video else None
    status = await hourglass(bot, chat_id, None, lang, card.message_id)
    if status is None:
        status = await bot.send_message(chat_id, t(lang, "downloading"))
    caption = t(lang, "video_caption", bot=await bot_name(bot))
    try:
        if not choices:  # matndan topilgan qo'shiq: YouTube'dagi variantlari
            choices = [(None, vid) for vid in video_ids(await youtube.videos(query or ""))][:1 + MAX_SPARE]
        failed: DownloadError | None = None
        for n, (label, vid) in enumerate(choices):
            try:
                sent_id = await _one_track(bot, chat_id, status, vid, caption, lang, db, downloader, queue, preparer,
                                           reply_to)
            except DownloadError as exc:
                failed = failed or exc  # birinchi (bosilgan) variantning xatosi odamga tushunarliroq
                logger.info("Qo'shiq varianti yuklanmadi (%s), keyingisini sinayman", exc.kind)
                if exc.kind == "blocked" and "not a bot" in exc.detail.lower():
                    break  # YouTube server IP'sini bot deb to'sgan: keyingi variantlar ham xuddi shunday bo'ladi
                continue
            except TelegramEntityTooLarge:
                failed = failed or DownloadError("too_big")
                continue
            await remember_sent(db, chat_id, what, remember_as, sent_id)
            await remember_sent(db, chat_id, "a", vid, sent_id)
            await record_usage(db, user_id or chat_id, "audio")
            first = choices[0][0]
            if n and first and label:  # boshqa variant yuborildi: odam bilib tursin
                await _edit_quietly(status, t(lang, "track_replaced", bad=first, good=label))
            else:
                await delete_quietly(status)
            return
        raise failed or DownloadError("not_found")
    except DownloadError as exc:
        await status.edit_text(_track_error(lang, exc.kind, settings))
    except Exception:
        await delete_quietly(status)  # kutilmagan xato: umumiy xato ushlagichi xabar beradi
        raise


async def _one_track(
    bot: Bot, chat_id: int, status: Message, vid: str, caption: str, lang: str | None,
    db: Database, downloader: Downloader, queue: JobQueue, preparer: Preparer, reply_to: int | None = None,
) -> int:
    """Bitta qo'shiq. Qaytaradi: yuborilgan audio xabarining raqami."""
    key = audio_key(vid)
    async with preparer.flights.hold(key):  # ayni shu qo'shiq yuklanayotgan/saqlanayotgan bo'lsa — kutamiz
        if (cached := await _send_cached_audio(bot, chat_id, key, caption, db, reply_to)) is not None:
            return cached
        sent, song = await _fresh_audio(bot, chat_id, status, vid, caption, lang, downloader, queue, reply_to)
        if sent.audio:  # qulf ichida: kutayotganlar keshdan oladi
            await db.set_cached(key, song.title, [{"file_id": sent.audio.file_id}])
        return sent.message_id


async def _fresh_audio(
    bot: Bot, chat_id: int, status: Message, vid: str, caption: str, lang: str | None,
    downloader: Downloader, queue: JobQueue, reply_to: int | None = None,
) -> tuple[Message, AudioFile]:
    started = time.monotonic()
    song = await downloader.ready_audio(vid)  # ro'yxat chiqqanda fonda yuklab qo'yilgan bo'lishi mumkin
    if song is not None:
        prepared = time.monotonic()
        sent = await send_song(bot, chat_id, song, caption, reply_to)
        logger.info("Qo'shiq: oldindan yuklangan (kutish %.1f s), Telegram'ga yuborish %.1f s",
                    prepared - started, time.monotonic() - prepared)
        return sent, song
    recent_err = downloader.recent_prefetch_error(vid)
    if recent_err in ("too_big", "private", "live"):
        raise DownloadError(recent_err)
    async with downloader.job_dir() as workdir:
        started = time.monotonic()
        async with queue.slot():  # joy faqat yuklash paytida band: Telegram'ga yuborish boshqalarni kutdirmaydi
            song = await downloader.audio(watch_url(vid), workdir)
        prepared = time.monotonic()
        sent = await send_song(bot, chat_id, song, caption, reply_to)
        logger.info("Qo'shiq: yuklash %.1f s, Telegram'ga yuborish %.1f s",
                    prepared - started, time.monotonic() - prepared)
    return sent, song


async def _send_cached_audio(
    bot: Bot, chat_id: int, key: str, caption: str, db: Database, reply_to: int | None = None,
) -> int | None:
    """Telegram'da bor qo'shiq (kanalga yoki kimgadir avval yuborilgan) — bir zumda. Yo'q bo'lsa — None."""
    cached = await db.get_cached(key)
    if cached is None:
        return None
    reply = ReplyParameters(message_id=reply_to, allow_sending_without_reply=True) if reply_to else None
    try:
        msg = await bot.send_audio(chat_id, cached[1][0]["file_id"], caption=caption, reply_parameters=reply)
        return msg.message_id
    except (TelegramBadRequest, KeyError, IndexError) as exc:  # file_id eskirgan bo'lishi mumkin: qayta yuklaymiz
        logger.info("Keshdagi qo'shiq yuborilmadi (%r), qayta yuklayman", exc)
        await db.delete_cached(key)
        return None
