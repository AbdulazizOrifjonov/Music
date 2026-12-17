"""Oldindan tayyorlash: tugma bosilganda javob tayyor tursin, bir ish ikki marta qilinmasin.

- Video yuborilgach (foydalanuvchi so'ramasa ham) videodagi qo'shiq fonda topiladi. Avval saytning o'z
  ma'lumotidan (TikTok, YouTube, Instagram), bo'lmasa Shazam videoning ovozini tinglaydi (so'nggi 10 daqiqada
  429 bo'lmagan bo'lsa). **Hech narsa o'zi yuborilmaydi (egasining talabi, 2026-12-10):** topilgan qo'shiq
  bazaga yoziladi, dastlabki 3 varianti, keyin 🎬 Video oldindan yuklanadi. Kartochka faqat
  "🎵 Qo'shiqni yuklab olish" bosilganda chiqadi, qo'shiqning o'zi esa raqam (1–10) bosilganda keladi.
- Ovoz Telegram'dan qayta yuklanmaydi (sekin internetda 2–5 daqiqa edi): video bilan birga saqlangan nusxa
  (sounds.py) yoki saytdagi alohida ovoz fayli (Instagram, ~0.5 MB). Telegram — faqat ikkalasi bo'lmasa.
- Topilgan qo'shiq video fayli bo'yicha (file_unique_id) bazada saqlanadi: shu video 1 oydan keyin yana
  kelsa ham qayta eshitilmaydi.
- Yopiq kanal sozlangan bo'lsa (.env: STORAGE_CHAT_ID), tayyor audio va 🎬 Video (1080p gacha) kanalga
  yuboriladi: Telegram faylni eslab qoladi, tugma bosilganda istalgan odamga ~0.3–1 s da yuboriladi.
  Tartib: avval 3 ta qo'shiq, keyin video. Video VIDEO_PREFETCH_LIMIT soniyada tayyor bo'lmasa yoki yangi
  qo'shiq kelsa — tashlab, keyingisiga o'tadi (bitta video bilan ovora bo'lib qolmaydi).
- Fon ishlari navbat joyini egallamaydi: odamlarning ishlari ularni kutmaydi.
- Shazam band (429) bo'lsa, odam "xizmat javob bermadi" olmaydi: 1, 2 va 4 daqiqadan keyin fonda yana
  so'raladi, javob o'sha xabarga yoziladi (listen_later). Bot shu paytda qayta yoqilsa, bu urinishlar yo'qoladi.
- Yuklangan videoning sarlavhasi eslab qolinadi: Shazam topmasa, qo'shiq nomi bo'yicha qidiriladi.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

from bot.db import Database
from bot.services.downloader import BEST_RES, Downloader, DownloadError, MediaFile
from bot.services.links import cache_key
from bot.services.lyrics import YoutubeVideo, video_id, watch_url, words
from bot.services.media import MediaError
from bot.services.queue import JobQueue
from bot.services.recognizer import RecognizerUnavailable, SongMatch
from bot.services.sender import SentItem, fetch_from_telegram, send_media, send_song
from bot.services.singleflight import SingleFlight
from bot.services.sounds import SoundStore

logger = logging.getLogger(__name__)

NOT_FOUND_TTL = 24 * 3600  # soniya: "qo'shiq topilmadi" shuncha eslab qolinadi, keyin qayta sinaladi
VIDEOS_TTL = 30 * 24 * 3600  # soniya: qo'shiqning o'zi doim eslab qolinadi, variantlar ro'yxati shuncha
WAIT_PREPARE = 30  # soniya: tugma bosilganda ayni ketayotgan tayyorlashni shuncha kutamiz
VIDEO_PREFETCH_LIMIT = 240  # soniya: 🎬 Video'ni oldindan yuklash va kanalga yuborish. Oshsa — tashlanadi
MAX_PENDING = 50  # navbatdagi fon ishlari: ko'p bo'lsa, yangilari tashlanadi (yuklama katta)
CHANNEL_PER_MINUTE = 18  # Telegram bitta kanalga daqiqasiga ~20 ta xabar qabul qiladi
# Shazam band bo'lsa, shuncha soniyadan keyin yana so'raladi (tekin chegara bir necha daqiqada tiklanadi).
LATER_DELAYS = (60, 120, 240)
MAX_LATER = 200  # bir vaqtda kutayotgan bunday urinishlar (ko'p bo'lsa — darhol "xizmat javob bermadi")
TITLE_TTL = 30 * 24 * 3600  # soniya: video sarlavhasi (qo'shiq nomi bo'yicha qidirish uchun)
# Hech narsa demaydigan sarlavhalar: "Video by user", "Reel", kamera fayl nomlari (VID_2024..., IMG_1234).
_GENERIC_NAME = re.compile(
    r"^(?:(?:video|reel|post|photo|clip|story|audio|voice|tiktok|instagram|facebook|pinterest|youtube)(?:\s+by\b.*)?"
    r"|(?:snapchat|spotlight)(?:\s+(?:snap|story|spotlight|video|by\b.*))?"
    r"|(?:vid|img|video|audio|voice|rec|aud|mov|pxl)[\s_-]*\d.*)$",
    re.IGNORECASE,
)
_MEDIA_SUFFIX = re.compile(r"\.(?:mp3|m4a|mp4|ogg|oga|opus|wav|aac|flac|webm|mov|mkv|wma)$", re.IGNORECASE)
_RANDOM_TOKEN = re.compile(r"^(?=.*\d)[a-z0-9]{12,}$|^[A-Za-z0-9_-]{18,}$")


def _looks_random(word: str) -> bool:
    if _RANDOM_TOKEN.match(word):
        return True
    # Masalan: "aqpchqhwge7ncex3t5tbk" (unli kam yoki aralash tasodifiy fayl nomi)
    if len(word) >= 12 and sum(ch in "aeiouyAEIOUY" for ch in word) <= 2:
        return True
    return False


def name_query(*parts: str | None) -> str | None:
    """Fayl nomi, ijrochi/nom yoki video sarlavhasi -> qidiruv so'zi. Ma'nosiz bo'lsa — None."""
    text = " ".join(p for p in parts if p)
    text = _MEDIA_SUFFIX.sub("", text.strip())
    text = re.sub(r"https?://\S+|[#@]\S+", " ", text)  # havolalar, heshteglar, @odamlar
    tokens = [tok for tok in text.replace("_", " ").split() if not _looks_random(tok)]
    text = " ".join(tokens)[:100]
    letters = sum(ch.isalpha() for ch in text)
    if letters < 3 or not words(text) or _GENERIC_NAME.match(text):
        return None
    return text


def title_key(unique_id: str) -> str:
    return f"title|{unique_id}"


def audio_key(vid: str) -> str:
    """Qo'shiq audiosining Telegram keshidagi kaliti (media_cache)."""
    return f"audio|youtube.com/watch?v={vid}"


def song_key(unique_id: str) -> str:
    return f"song|{unique_id}"


def video_ids(videos: list[YoutubeVideo]) -> list[str]:
    return [vid for video in videos if (vid := video_id(video.url))]


@dataclass(slots=True)
class KnownSong:
    song: SongMatch | None  # None — bu videoda qo'shiq topilmagan
    videos: list[YoutubeVideo]


class Preparer:
    def __init__(
        self, bot: Bot, db: Database, downloader: Downloader, recognizer: Any, youtube: Any, queue: JobQueue,
        storage_chat_id: int | None = None, background: bool = True, sounds: SoundStore | None = None,
    ) -> None:
        self.bot, self.db, self.downloader = bot, db, downloader
        self.recognizer, self.youtube, self.queue = recognizer, youtube, queue
        self.storage_chat_id = storage_chat_id
        self.background = background  # False: video yuborilgach hech narsa qilinmaydi (testlar uchun)
        self.sounds = sounds  # videolar ovozining nusxasi (None — saqlanmaydi)
        self.flights = SingleFlight()
        self._lane = asyncio.Lock()  # qo'shiqni topish: bir vaqtda bittadan
        self._tasks: dict[str, asyncio.Future[None]] = {}  # video file_unique_id -> fon ishi
        self._running: str | None = None
        self._stores: dict[str, asyncio.Future[None]] = {}  # YouTube ID -> kanalga yuborish
        self._channel_lane = asyncio.Lock()
        self._channel_sent: deque[float] = deque()
        self._later: set[asyncio.Future[None]] = set()  # Shazam bo'shashini kutayotgan urinishlar
        self._later_lane = asyncio.Lock()  # ular bir vaqtda bittadan: chegarani yana to'ldirib qo'ymaslik uchun
        self._video: tuple[str, asyncio.Future[None]] | None = None  # oldindan yuklanayotgan 🎬 Video (eng yangisi)

    # ------------------------------------------------------------ qo'shiqni topish

    def after_video(self, items: list[SentItem], hint: tuple[str, str] | None, sound_url: str | None = None) -> None:
        """Foydalanuvchiga video yuborildi: undagi qo'shiq fonda topiladi va tayyorlanadi (hech narsa yuborilmaydi).

        hint — sayt aytgan (ijrochi, nomi). sound_url — saytdagi ovoz fayli (Instagram).
        """
        if not self.background or len(items) != 1 or items[0].kind != "video" or not items[0].unique_id:
            return
        uid = items[0].unique_id
        if uid in self._tasks or len(self._tasks) >= MAX_PENDING:
            return
        task = asyncio.ensure_future(self._prepare(uid, items[0].file_id, hint, sound_url))
        self._tasks[uid] = task
        task.add_done_callback(lambda _, uid=uid: self._tasks.pop(uid, None))

    async def keep_sound(self, items: list[SentItem], files: list[Any]) -> None:
        """Video yuborildi, fayli hali kompyuterda: ovozi saqlanadi (qo'shiqni topishda Telegram'dan olinmaydi)."""
        if self.sounds is None or len(items) != 1 or items[0].kind != "video" or not items[0].unique_id:
            return
        local = next((f for f in files if isinstance(f, MediaFile) and f.kind == "video"), None)
        if local is None or self.sounds.get(items[0].unique_id) is not None:
            return
        started = time.monotonic()
        try:
            kept = await self.sounds.keep(items[0].unique_id, local.path)
        except Exception as exc:  # noqa: BLE001 — video allaqachon yuborilgan: bu xato unga ta'sir qilmasin
            logger.info("Video ovozi saqlanmadi: %r", exc)
            return
        if kept:
            logger.info("Video ovozi saqlandi: %.1f s", time.monotonic() - started)

    def sound_for(self, uid: str | None) -> Path | None:
        """Shu videoning saqlangan ovozi (Telegram'dan yuklash shart emas) yoki None."""
        return self.sounds.get(uid) if self.sounds is not None else None

    async def _prepare(self, uid: str, file_id: str, hint: tuple[str, str] | None, sound_url: str | None) -> None:
        started = time.monotonic()
        known: KnownSong | None = None
        song: SongMatch | None = None
        how = ""
        try:
            # Lane (bir vaqtda bitta tinglash) faqat Shazamni qamraydi: YouTube variantlarini qidirish
            # 10+ soniya cho'zilsa ham, keyingi videolarning fonda tayyorlanishi to'xtamaydi.
            async with self._lane:
                self._running = uid
                try:
                    known = await self.known(uid, wait=False)
                    if known is None:
                        if hint is not None:
                            song, how = SongMatch(title=hint[1], artist=hint[0]), "sayt ma'lumotidan"
                        elif not self.recognizer.limited_recently() or self.recognizer.audd_token:
                            # Shazam band bo'lsa ham AudD zaxirasi fonda urinishi mumkin.
                            song = await self._listen(file_id, speeds=False, uid=uid, sound_url=sound_url)
                            how = "Shazam"
                        else:
                            logger.info("Qo'shiq fonda topilmadi: Shazam yaqinda band edi (429), tugma qoladi")
                            return
                        # Avval qo'shiqning o'zi (variantsiz): tugma bosilsa ham darhol ishlatiladi,
                        # ro'yxat known() orqali yangilanadi.
                        await self.save(uid, song, [], speeds=False)
                finally:
                    self._running = None
            if known is None:
                videos = await self.youtube.videos(f"{song.artist} {song.title}") if song else []
                if song:
                    await self.save(uid, song, videos, speeds=False)
                known = KnownSong(song, videos)
                logger.info("Qo'shiq fonda %s: %s, %.1f s (tugma bosilishini kutadi)", how,
                            "topildi" if song else "topilmadi", time.monotonic() - started)
            elif known.song is not None and not known.videos:
                videos = await self.youtube.videos(f"{known.song.artist} {known.song.title}")
                if videos:
                    await self.save(uid, known.song, videos)
                    known = KnownSong(known.song, videos)
            if known.song is not None:
                await self.prefetch(video_ids(known.videos), with_video=True)
        except _Skip as exc:
            logger.info("Oldindan topish o'tkazib yuborildi: %s", exc)
        except Exception as exc:  # noqa: BLE001 — fon ishi: xato bo'lsa, tugma bosilganda oddiy yo'l ishlaydi
            logger.info("Qo'shiq oldindan topilmadi: %r", exc)

    async def _listen(
        self, file_id: str, ext: str = ".mp4", speeds: bool = True, uid: str | None = None,
        sound_url: str | None = None,
    ) -> SongMatch | None:
        async with self.downloader.job_dir() as workdir:
            path = await self._sound(uid, file_id, ext, sound_url, workdir)
            try:
                return await self.recognizer.recognize_file(path, workdir, speeds=speeds)
            except MediaError as exc:
                if exc.kind == "no_audio":
                    return None  # ovozsiz video: qo'shiq yo'q
                raise

    async def _sound(self, uid: str | None, file_id: str, ext: str, sound_url: str | None, workdir: Path) -> Path:
        """Tinglash uchun fayl: saqlangan ovoz -> saytdagi ovoz (~0.5 MB) -> Telegram (eng sekini, oxirgi chora)."""
        local = self.sound_for(uid)
        if local is not None:
            return local
        if sound_url:
            path = workdir / "sound-source"
            started = time.monotonic()
            try:
                await self.downloader.save_sound(sound_url, path)
            except DownloadError as exc:
                logger.info("Ovoz saytdan olinmadi (%s): Telegram'dan olaman", exc.kind)
            else:
                logger.info("Ovoz saytdan olindi: %d KB, %.1f s", path.stat().st_size // 1024,
                            time.monotonic() - started)
                return await self._keep(uid, path) or path
        path = workdir / f"input{ext}"
        try:
            await fetch_from_telegram(self.bot, file_id, path)
        except TelegramBadRequest as exc:  # 20 MB dan katta: oddiy Bot API bermaydi
            raise _Skip(f"video Telegram'dan olinmadi ({exc.message})") from None
        return await self._keep(uid, path) or path

    async def _keep(self, uid: str | None, path: Path) -> Path | None:
        return await self.sounds.keep(uid, path) if self.sounds is not None else None

    async def known(self, uid: str | None, wait: bool = True) -> KnownSong | None:
        """Bazadagi qo'shiq yoki None. Ayni paytda tayyorlanayotgan bo'lsa — kutadi (qaytadan boshlamaydi),
        navbatda tursa — bekor qiladi (tugmani bosgan odam uni o'zi darhol bajaradi)."""
        if uid is None:
            return None
        task = self._tasks.get(uid) if wait else None
        if task is not None:
            if self._running == uid:
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), WAIT_PREPARE)
            else:
                task.cancel()
        row = await self.db.get_result(song_key(uid))
        if row is None:
            return None
        data, age = row
        if data.get("song") is None:
            # Fonda tezlik sinovisiz topilmagan bo'lsa, foydalanuvchi tugmani bosganda tezlik sinovi bilan urinadi.
            if wait and data.get("speeds") is False:
                return None
            return KnownSong(None, []) if age < NOT_FOUND_TTL else None
        song = SongMatch(title=data["song"]["title"], artist=data["song"]["artist"])
        videos = [YoutubeVideo(title, url, duration) for title, url, duration in data.get("videos") or []]
        if age > VIDEOS_TTL or not videos:  # eski ro'yxat: YouTube'dan yangilanadi (~1 s)
            fresh = await self.youtube.videos(f"{song.artist} {song.title}")
            if fresh:
                videos = fresh
                await self.save(uid, song, videos)
        return KnownSong(song, videos)

    async def save(self, uid: str | None, song: SongMatch | None, videos: list[YoutubeVideo],
                   speeds: bool = True) -> None:
        if uid is None:
            return
        await self.db.set_result(song_key(uid), {
            "song": None if song is None else {"artist": song.artist, "title": song.title},
            "videos": [[v.title, v.url, v.duration] for v in videos],
            "speeds": speeds,
        })

    # ------------------------------------------------------------ Shazam band bo'lsa: keyinroq

    def listen_later(
        self, file_id: str, ext: str,
        found: Callable[[SongMatch | None], Awaitable[None]], gave_up: Callable[[], Awaitable[None]],
        uid: str | None = None,
    ) -> bool:
        """Shazam'ni LATER_DELAYS dan keyin yana so'raydi; javob found(qo'shiq yoki None) ga beriladi.

        Hamma urinish band chiqsa (yoki fayl olinmasa) — gave_up(). False — kutayotganlar juda ko'p, qabul qilinmadi.
        """
        if len(self._later) >= MAX_LATER:
            return False
        task = asyncio.ensure_future(self._listen_later(file_id, ext, found, gave_up, uid))
        self._later.add(task)
        task.add_done_callback(self._later.discard)
        return True

    async def _listen_later(
        self, file_id: str, ext: str,
        found: Callable[[SongMatch | None], Awaitable[None]], gave_up: Callable[[], Awaitable[None]],
        uid: str | None = None,
    ) -> None:
        song: SongMatch | None = None
        heard = False
        for attempt, delay in enumerate(LATER_DELAYS, start=1):
            await asyncio.sleep(delay)
            async with self._later_lane:
                try:
                    song, heard = await self._listen(file_id, ext, uid=uid), True
                except RecognizerUnavailable:
                    logger.info("Shazam hali band (%d/%d urinish)", attempt, len(LATER_DELAYS))
                    continue
                except Exception as exc:  # noqa: BLE001 — fon ishi: odamga tushunarli javob beriladi
                    logger.info("Shazam'ni qayta so'rab bo'lmadi: %r", exc)
                    break
            logger.info("Shazam %d-urinishda javob berdi: %s", attempt, "topildi" if song else "topilmadi")
            break
        try:
            await (found(song) if heard else gave_up())
        except Exception as exc:  # noqa: BLE001 — masalan, xabar o'chirilgan
            logger.info("Kechikkan javob yuborilmadi: %r", exc)

    @property
    def pending_later(self) -> int:
        return len(self._later)

    # ------------------------------------------------------------ video sarlavhasi

    async def remember_title(self, items: list[SentItem], title: str | None) -> None:
        """Bitta video yuborilgan bo'lsa, uning sarlavhasi saqlanadi (Shazam topmasa — nomi bo'yicha qidiruv)."""
        if len(items) != 1 or items[0].kind != "video" or not items[0].unique_id or not name_query(title):
            return
        try:
            await self.db.set_result(title_key(items[0].unique_id), {"title": title})
        except Exception as exc:  # noqa: BLE001 — saqlanmasa ham video yuborilgan, boshqa narsa buzilmaydi
            logger.info("Video sarlavhasi saqlanmadi: %r", exc)

    async def title_of(self, unique_id: str | None) -> str | None:
        if unique_id is None:
            return None
        row = await self.db.get_result(title_key(unique_id))
        if row is None or row[1] > TITLE_TTL:
            return None
        return row[0].get("title")

    # ------------------------------------------------------------ audio: oldindan yuklash va kanal

    async def prefetch(self, vids: list[str], with_video: bool = False) -> None:
        """Ro'yxatning dastlabki qo'shiqlari fonda yuklanadi (PREFETCH_COUNT ta), kanal bo'lsa — saqlanadi.

        with_video — qo'shiq kartochkasi uchun: 3 ta qo'shiqdan keyin 🎬 Video (1-variant) ham kanalga yuklanadi.
        Avval yuborilgan qo'shiq (Telegram keshida bor) qayta yuklanmaydi.
        """
        todo = [vid for vid in vids[:self.downloader.prefetch_count] if await self.db.get_cached(audio_key(vid)) is None]
        self.downloader.prefetch(todo)
        if self.storage_chat_id is None:
            return
        for vid in todo:
            if vid not in self._stores and len(self._stores) < MAX_PENDING:
                task = asyncio.ensure_future(self._store(vid))
                self._stores[vid] = task
                task.add_done_callback(lambda _, vid=vid: self._stores.pop(vid, None))
        if with_video and vids and self.storage_chat_id is not None:
            self._want_video(vids[0])

    def _want_video(self, vid: str) -> None:
        """🎬 Video'ni oldindan kanalga yuklash. Yangisi kelsa, eskisi tashlanadi: eng so'nggi kartochka birinchi."""
        if self._video is not None:
            if self._video[0] == vid:
                return
            if not self._video[1].done():
                logger.info("Oldindan yuklanayotgan video tashlandi: yangi qo'shiq keldi")
                self._video[1].cancel()
        task = asyncio.ensure_future(self._prefetch_video(vid))
        self._video = (vid, task)

    async def _prefetch_video(self, vid: str) -> None:
        # Avval qo'shiqlar: ular yuklanib, kanalga saqlanib bo'lsin (odamlar ko'pincha 1–3 ni bosadi).
        while busy := [*self.downloader._prefetch_tasks.values(), *self._stores.values()]:
            await asyncio.wait(busy)
        key = cache_key(watch_url(vid), BEST_RES)
        if self.flights.busy(key) or await self.db.get_cached(key) is not None:
            return  # kimdir allaqachon bosgan yoki avval saqlangan
        started = time.monotonic()
        async with self.flights.hold(key):  # shu payt 🎬 Video bosilsa — tayyor bo'lishini kutadi (qayta yuklamaydi)
            try:
                await asyncio.wait_for(self._video_to_channel(vid, key, started), VIDEO_PREFETCH_LIMIT)
            except asyncio.TimeoutError:
                logger.info("Video oldindan yuklanmadi: %d s dan oshdi, tashlab ketdim", VIDEO_PREFETCH_LIMIT)
            except DownloadError as exc:
                logger.info("Video oldindan yuklanmadi (%s)", exc.kind)
            except Exception as exc:  # noqa: BLE001 — fonda: tugma bosilganda oddiy yo'l ishlaydi
                logger.info("Video oldindan yuklanmadi: %r", exc)

    async def _video_to_channel(self, vid: str, key: str, started: float) -> None:
        async with self.downloader.job_dir() as workdir:
            result = await self.downloader.fetch(watch_url(vid), workdir, BEST_RES)
            if len(result.files) != 1 or result.files[0].kind != "video":
                return
            prepared = time.monotonic()
            async with self._channel_lane:
                now = time.monotonic()
                while self._channel_sent and now - self._channel_sent[0] > 60:
                    self._channel_sent.popleft()
                if self.storage_chat_id is None or len(self._channel_sent) >= CHANNEL_PER_MINUTE:
                    logger.info("Video oldindan saqlanmadi: kanal yo'q yoki daqiqalik chegara")
                    return
                self._channel_sent.append(now)
                sent = await send_media(self.bot, self.storage_chat_id, result.files, None)
        if sent:
            await self.db.set_cached(key, result.title, [item.to_dict() for item in sent])
            logger.info("Video oldindan kanalga saqlandi: yuklash %.1f s, kanalga %.1f s",
                        prepared - started, time.monotonic() - prepared)

    async def _store(self, vid: str) -> None:
        song = await self.downloader.prefetched(vid)
        if song is None:
            return
        key = audio_key(vid)
        async with self._channel_lane, self.flights.hold(key):  # shu payt bosilsa — yuborish tugashini kutadi
            if self.storage_chat_id is None or await self.db.get_cached(key) is not None:
                return
            now = time.monotonic()
            while self._channel_sent and now - self._channel_sent[0] > 60:
                self._channel_sent.popleft()
            if len(self._channel_sent) >= CHANNEL_PER_MINUTE:
                logger.info("Kanalga saqlash o'tkazib yuborildi (daqiqalik chegara): %s", vid)
                return
            self._channel_sent.append(now)
            try:
                msg = await send_song(self.bot, self.storage_chat_id, song, None)
            except Exception as exc:  # noqa: BLE001 — saqlanmasa, raqam bosilganda oddiy yuboriladi
                logger.warning("Qo'shiq kanalga saqlanmadi (%s): %r", vid, exc)
                return
            if msg.audio:
                await self.db.set_cached(key, song.title, [{"file_id": msg.audio.file_id}])
                self.downloader.forget(vid)
                logger.info("Kanalga saqlandi: %s, %.1f s", vid, time.monotonic() - now)

    async def check_storage(self) -> None:
        """Bot yoqilganda: kanal bormi va bot unga yoza oladimi. Bo'lmasa — kanalsiz ishlaydi."""
        if self.storage_chat_id is None:
            return
        try:
            member = await self.bot.get_chat_member(self.storage_chat_id, (await self.bot.me()).id)
            ok = member.status == "administrator" and getattr(member, "can_post_messages", None) is not False
            reason = f"bot holati: {member.status}"
        except Exception as exc:  # noqa: BLE001 — tekshirib bo'lmasa, kanalsiz ishlaymiz
            ok, reason = False, getattr(exc, "message", None) or repr(exc)
        if ok:
            logger.info("Ombor kanali tayyor: qo'shiqlar oldindan Telegram'ga saqlanadi")
            return
        logger.warning("STORAGE_CHAT_ID dagi kanalga bot yoza olmaydi (%s): kanalsiz ishlayman. "
                       "Botni kanalga admin qiling (xabar yuborish huquqi bilan).", reason)
        self.storage_chat_id = None

    async def idle(self) -> None:
        """Hamma fon ishlari tugashini kutadi (testlar va to'xtatish uchun)."""
        while self._tasks or self._stores or self._later or self.downloader._prefetch_tasks or self._video_busy():
            await asyncio.wait({*self._tasks.values(), *self._stores.values(), *self._later,
                                *self.downloader._prefetch_tasks.values(),
                                *([self._video[1]] if self._video_busy() else [])})

    def _video_busy(self) -> bool:
        return self._video is not None and not self._video[1].done()


class _Skip(Exception):
    """Fon ishini bajarib bo'lmaydi (masalan, video 20 MB dan katta): tugma bosilganda oddiy yo'l ishlaydi."""
