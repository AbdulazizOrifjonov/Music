"""Testlar uchun soxta Telegram: bot internetga chiqmaydi, yuborgan hamma narsasi ro'yxatga yoziladi."""

from __future__ import annotations

import asyncio
import itertools
import shutil
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import (
    GetFile,
    GetMe,
    SendAnimation,
    SendAudio,
    SendDocument,
    SendMediaGroup,
    SendMessage,
    SendPhoto,
    SendVideo,
    TelegramMethod,
)
from aiogram.types import (
    BotFullInfo,
    Animation,
    Audio,
    CallbackQuery,
    Chat,
    Document,
    File,
    InputMediaVideo,
    Message,
    PhotoSize,
    Update,
    User,
    Video,
    VideoNote,
    Voice,
)

from bot.config import Settings
from bot.db import Database
from bot.main import build_dispatcher
from bot.handlers import download as download_handlers
from bot.services import prepare as prepare_service
from bot.services import sender as sender_service
from bot.services.downloader import AudioFile, Downloader, FetchResult, MediaFile
from bot.services.limits import UserLimits
from bot.services.lyrics import SongHit, YoutubeVideo
from bot.services.prepare import Preparer
from bot.services.queue import JobQueue
from bot.services.sounds import SoundStore
from bot.services.recognizer import SongMatch

TOKEN = "123456:" + "A" * 35
USER_ID = 42

_KINDS = {
    SendVideo: "video", SendPhoto: "photo", SendAnimation: "animation", SendDocument: "document", SendAudio: "audio",
}


class FakeSession(BaseSession):
    """Soxta Telegram serveri: so'rovlarni yozib boradi, fayllar uchun file_id "beradi"."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod[Any]] = []
        self.reject_file_ids = False  # True: file_id (yoki URL) bilan yuborish rad etiladi
        self.files: dict[str, bytes] = {}  # foydalanuvchi yuborgan fayllar: file_id -> mazmuni
        self.bot_files: bytes | None = None  # berilsa: bot yuborgan fayllarni ham Telegram'dan olish mumkin
        self.download_errors: list[Exception] = []  # fayl olishda navbatma-navbat (masalan, sekin internet)
        self.answers: list[Message] = []  # Telegram qaytargan xabarlar (masalan, video xabarining raqami)
        self.deleted: set[int] = set()  # foydalanuvchi o'chirgan xabarlar: ularga javob yuborib bo'lmaydi
        self.can_read_groups = False  # BotFather'dagi Group Privacy o'chiqmi (guruhdagi hamma xabarni ko'radimi)
        self._ids = itertools.count(1)
        self._unique: dict[str, str] = {}  # file_id -> file_unique_id (haqiqiy Telegram kabi: fayl o'zgarmasa, bir xil)

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None) -> Any:
        if isinstance(method, GetMe):
            flags = {name: False for name, f in BotFullInfo.model_fields.items()
                     if f.is_required() and f.annotation is bool}
            return BotFullInfo(**{**flags, "id": 1, "is_bot": True, "first_name": "Bot", "username": "TestBot",
                                  "can_read_all_group_messages": self.can_read_groups})
        self.requests.append(method)
        reply = getattr(method, "reply_parameters", None)
        if reply is not None and reply.message_id in self.deleted and not reply.allow_sending_without_reply:
            raise TelegramBadRequest(method=method, message="Bad Request: message to be replied not found")
        media = getattr(method, "media", None) or getattr(method, "video", None) or getattr(method, "photo", None)
        if self.reject_file_ids and isinstance(method, (SendVideo, SendPhoto, SendMediaGroup)):
            first = media[0].media if isinstance(media, list) else media
            if isinstance(first, str):
                raise TelegramBadRequest(method=method, message="Bad Request: wrong file identifier")
        if isinstance(method, GetFile):
            data = self.files.get(method.file_id, self.bot_files)
            if data is None:
                raise TelegramBadRequest(method=method, message="Bad Request: file is too big")
            return File(file_id=method.file_id, file_unique_id="u", file_size=len(data), file_path=method.file_id)
        if isinstance(method, SendMediaGroup):
            return [
                self._message(bot, method.chat_id, "video" if isinstance(m, InputMediaVideo) else "photo")
                for m in method.media
            ]
        if method.__returning__ is Message:
            kind = _KINDS.get(type(method))
            file = getattr(method, kind, None) if kind else None
            answer = self._message(bot, method.chat_id, kind, getattr(method, "text", None),
                                   file if isinstance(file, str) else None)
            self.answers.append(answer)
            return answer
        return True

    def _message(self, bot: Bot, chat_id: Any, kind: str | None, text: str | None = None,
                 resent: str | None = None) -> Message:
        n = next(self._ids)
        fid, uid = f"file-{n}", f"uniq-{n}"
        if resent in self._unique:  # file_id bilan qayta yuborildi: o'sha fayl
            fid, uid = resent, self._unique[resent]
        self._unique[fid] = uid
        extra: dict[str, Any] = {}
        if kind == "video":
            extra["video"] = Video(file_id=fid, file_unique_id=uid, width=1, height=1, duration=1)
        elif kind == "photo":
            extra["photo"] = [PhotoSize(file_id=fid, file_unique_id=uid, width=1, height=1)]
        elif kind == "animation":
            extra["animation"] = Animation(file_id=fid, file_unique_id=uid, width=1, height=1, duration=1)
        elif kind == "document":
            extra["document"] = Document(file_id=fid, file_unique_id=uid)
        elif kind == "audio":
            extra["audio"] = Audio(file_id=fid, file_unique_id=uid, duration=1)
        # Haqiqiy aiogram kabi: javob botga "ulanadi", shunda msg.edit_text() ishlaydi.
        return Message(
            message_id=n, date=datetime.now(UTC), chat=Chat(id=int(chat_id), type="private" if int(chat_id) > 0
                                                            else "supergroup"), text=text, **extra
        ).as_(bot)

    async def close(self) -> None:
        pass

    async def stream_content(self, url: str, headers: Any = None, timeout: int = 30,
                             chunk_size: int = 65536, raise_for_status: bool = True) -> AsyncGenerator[bytes, None]:
        if self.download_errors:
            raise self.download_errors.pop(0)
        yield self.files.get(url.rsplit("/", 1)[-1], self.bot_files or b"")  # bot.download() shu yerdan o'qiydi


class FakeDownloader(Downloader):
    """Internetga chiqmaydi: fetch() kichik fayllar yozadi."""

    def __init__(self, tmp_dir) -> None:
        super().__init__(tmp_dir, max_bytes=50_000_000)
        self.clean_tmp()
        self.files: list[tuple[str, str]] = [("video", "01.mp4")]  # fetch() "yuklaydigan" fayllar
        self.title = "Test <video>"
        self.song: tuple[str, str] | None = None  # sayt aytgan qo'shiq (ijrochi, nomi)
        self.error: Exception | None = None
        self.errors: list[Exception] = []  # navbatma-navbat: birinchi urinish xato, keyingisi... (qayta urinish uchun)
        self.gate: asyncio.Event | None = None  # berilsa: yuklash shu hodisagacha "davom etadi"
        self.gates: dict[str, asyncio.Event] = {}  # faqat shu link "osilib qoladi" (boshqalari darhol)
        self.audio_gate: asyncio.Event | None = None  # qo'shiq yuklash shu hodisagacha "davom etadi"
        self.calls: list[tuple[Any, ...]] = []
        self.workdirs: list[Any] = []
        self.direct_result: FetchResult | None = None  # Instagram: Telegram'ga beriladigan manzillar
        self.saved_remote: list[list[Any]] = []  # Telegram manzilni ocholmaganda o'zimiz yuklaganlar
        self.audio_calls: list[str] = []  # ro'yxatdan tanlangan qo'shiqlar (YouTube linklari)
        self.audio_error: Exception | None = None
        self.audio_errors: dict[str, Exception] = {}  # faqat shu linklar yuklanmaydi
        self.sound_calls: list[str] = []  # qo'shiqni topish uchun saytdan olingan ovozlar
        self.sound_error: Exception | None = None

    async def save_sound(self, url: str, path) -> None:
        self.sound_calls.append(url)
        if self.sound_error:
            raise self.sound_error
        path.write_bytes(b"site-sound")

    async def audio(self, url: str, workdir) -> AudioFile:
        self.audio_calls.append(url)
        if self.audio_gate is not None:
            await self.audio_gate.wait()
        if url in self.audio_errors:
            raise self.audio_errors[url]
        if self.audio_error:
            raise self.audio_error
        path = workdir / "audio.m4a"
        path.write_bytes(b"song")
        thumb = workdir / "cover.jpg"
        thumb.write_bytes(b"jpg")
        return AudioFile(path, "ANDROMEDA - MONTAGEM COMA (Super Slowed)", "elysian.", 89, thumb)

    async def direct(self, url: str) -> FetchResult | None:
        if self.direct_result is not None:
            self.calls.append(("direct", url))
        return self.direct_result

    async def save_remote(self, items, workdir):
        self.saved_remote.append(list(items))
        result = []
        for n, item in enumerate(items):
            path = workdir / f"remote-{n}.{'mp4' if item.kind == 'video' else 'jpg'}"
            path.write_bytes(b"fake")
            result.append(MediaFile(path, item.kind, item.duration, item.width, item.height))
        return result

    async def fetch(self, url: str, workdir, max_res: int) -> FetchResult:
        self.calls.append(("fetch", url, max_res))
        self.workdirs.append(workdir)
        gate = self.gates.get(url, self.gate)
        if gate is not None:
            await gate.wait()
        if self.errors:
            raise self.errors.pop(0)
        if self.error:
            raise self.error
        files = []
        for kind, name in self.files:
            path = workdir / name
            path.write_bytes(b"fake")
            files.append(MediaFile(path, kind, 19, 320, 240) if kind == "video" else MediaFile(path, kind))
        return FetchResult(files=files, title=self.title, song=self.song)


class FakeSounds(SoundStore):
    """ffmpeg'siz: videoning "ovozi" — faylning o'z nusxasi."""

    async def _extract(self, source, target) -> bool:
        shutil.copyfile(source, target)
        return True


class FakeRecognizer:
    """Shazam o'rniga: oldindan berilgan natijani qaytaradi va qaysi fayl kelganini yozib oladi."""

    def __init__(self) -> None:
        self.result: SongMatch | None = SongMatch("Yor-yor", "Ijrochi <1>", "https://img/cover.jpg", None)
        self.error: Exception | None = None
        self.errors: list[Exception] = []  # navbatma-navbat (masalan, avval 429, keyin javob)
        self.calls: list[tuple[str, bytes]] = []
        self.recent = 0  # oxirgi daqiqadagi Shazam so'rovlari (chegara)
        self.limited = False  # yaqinda 429 kelganmi
        self.gate: asyncio.Event | None = None  # berilsa: Shazam shu hodisagacha "o'ylaydi"

    def recent_calls(self, seconds: float = 60) -> int:
        return self.recent

    def limited_recently(self, seconds: float = 600) -> bool:
        return self.limited

    async def recognize_file(self, path, workdir, speeds: bool = True) -> SongMatch | None:
        self.calls.append((path.name, path.read_bytes()))
        if self.gate is not None:
            await self.gate.wait()
        if self.errors:
            raise self.errors.pop(0)
        if self.error:
            raise self.error
        return self.result


class FakeLyricsFinder:
    def __init__(self) -> None:
        self.hits: list[SongHit] = [SongHit("Song", "Artist & Co", "https://genius.com/song")]
        self.calls: list[tuple[str, int]] = []
        self.lyrics_text: str | None = "Birinchi qator\nIkkinchi qator <3"
        self.lyrics_calls: list[tuple[str, str]] = []

    async def find(self, query: str, user_id: int) -> list[SongHit]:
        self.calls.append((query, user_id))
        return self.hits

    async def song_lyrics(self, artist: str, title: str) -> str | None:
        self.lyrics_calls.append((artist, title))
        return self.lyrics_text


class FakeYoutube:
    """YouTube qidiruvi o'rniga: matndan qidiruv natijalari va topilgan qo'shiqning variantlari."""

    def __init__(self) -> None:
        self.found: list[YoutubeVideo] = [
            YoutubeVideo("Ijrochi - Yor-yor (Official Video)", "https://www.youtube.com/watch?v=AAAAAAAAAA1", 128),
            YoutubeVideo("Ijrochi - Yor-yor (Slowed)", "https://www.youtube.com/watch?v=BBBBBBBBBB2", 245),
        ]
        self.queries: list[str] = []

    async def results(self, query: str, need: int = 10) -> list[YoutubeVideo]:
        self.queries.append(query)
        return self.found

    async def videos(self, query: str) -> list[YoutubeVideo]:
        return (await self.results(query))[:10]


class FakeTelegram:
    """Foydalanuvchi nomidan xabar yozadi va tugma bosadi."""

    def __init__(self, dp: Dispatcher, db: Database, settings: Settings, downloader: FakeDownloader) -> None:
        self.dp, self.db, self.settings, self.downloader = dp, db, settings, downloader
        self.limits = UserLimits()
        self.queue = JobQueue(2)
        self.recognizer = FakeRecognizer()
        self.lyrics_finder = FakeLyricsFinder()
        self.youtube = FakeYoutube()
        self.last_user_message: Message | None = None
        self.session = FakeSession()
        self.bot = Bot(TOKEN, session=self.session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        self._ids = itertools.count(1)
        self.user = User(id=USER_ID, is_bot=False, first_name="Test")
        # Fon ishlari testlarda o'chiq (natija aniq bo'lsin): kerakli testlar background = True qiladi.
        self.sounds = FakeSounds(downloader.tmp_dir.parent / "sounds")
        self.preparer = Preparer(self.bot, db, downloader, self.recognizer, self.youtube, self.queue,
                                 background=False, sounds=self.sounds)

    async def _feed(self, **update: Any) -> None:
        self.session.requests.clear()
        await self.dp.feed_update(
            self.bot,
            Update(update_id=next(self._ids), **update),
            db=self.db,
            settings=self.settings,
            downloader=self.downloader,
            limits=self.limits,
            queue=self.queue,
            recognizer=self.recognizer,
            lyrics_finder=self.lyrics_finder,
            youtube=self.youtube,
            preparer=self.preparer,
        )

    def user_message(self, chat: Chat | None = None, **fields: Any) -> Message:
        return Message(
            message_id=next(self._ids), date=datetime.now(UTC), chat=chat or Chat(id=USER_ID, type="private"),
            from_user=self.user, **fields,
        )

    async def send(self, text: str, chat: Chat | None = None) -> None:
        self.last_user_message = self.user_message(chat, text=text)
        await self._feed(message=self.last_user_message)

    async def send_file(self, kind: str, data: bytes = b"sound", size: int | None = None, **extra: Any) -> Message:
        """Foydalanuvchi fayl yuboradi. kind: video, video_note, voice, audio, document."""
        fid = f"user-file-{next(self._ids)}"
        self.session.files[fid] = data
        common = {"file_id": fid, "file_unique_id": fid, "file_size": len(data) if size is None else size}
        objects = {
            "video": lambda: Video(width=1, height=1, duration=5, **common, **extra),
            "video_note": lambda: VideoNote(length=1, duration=5, **common),
            "voice": lambda: Voice(duration=5, **common),
            "audio": lambda: Audio(duration=5, **common, **extra),
            "document": lambda: Document(**common, **extra),
        }
        self.last_user_message = self.user_message(**{kind: objects[kind]()})
        await self._feed(message=self.last_user_message)
        return self.last_user_message

    async def press(self, data: str, reply_to: Message | None = None, window: Message | None = None) -> None:
        """Tugmani bosish. reply_to — tugmali oyna javob bo'lgan xabar; window — tugma turgan xabarning o'zi."""
        window = window or Message(
            message_id=next(self._ids),
            date=datetime.now(UTC),
            chat=Chat(id=USER_ID, type="private"),
            from_user=User(id=1, is_bot=True, first_name="Bot"),
            text="oyna",
            reply_to_message=reply_to,
        )
        query = CallbackQuery(id=str(next(self._ids)), from_user=self.user, chat_instance="ci", data=data, message=window)
        await self._feed(callback_query=query)

    @property
    def calls(self) -> list[TelegramMethod[Any]]:
        return self.session.requests

    def sent_texts(self) -> list[str]:
        return [r.text for r in self.calls if isinstance(r, SendMessage)]


async def until(condition, seconds: float = 5) -> None:
    """Fon ishlari shu holatga kelguncha kutadi (cheksiz emas: kelmasa — test yiqiladi).

    Baza alohida oqimda ishlaydi: qadamlar sonini emas, vaqtni sanaymiz.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    while not condition():
        if loop.time() > deadline:
            raise AssertionError("kutilgan holat bo'lmadi")
        await asyncio.sleep(0.001)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    """Qayta urinishlar orasidagi kutish testlarda yo'q (aks holda har bir test 40 s – 7 daqiqa kutadi)."""
    monkeypatch.setattr(download_handlers, "RETRY_DELAYS", (0, 0))
    monkeypatch.setattr(prepare_service, "LATER_DELAYS", (0, 0, 0))
    monkeypatch.setattr(sender_service, "TG_DOWNLOAD_RETRY", (0, 0))


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, bot_token=TOKEN, admin_ids=())


@pytest.fixture
async def db(tmp_path) -> AsyncGenerator[Database, None]:
    database = Database(tmp_path / "test.db")
    await database.connect()
    yield database
    await database.close()


@pytest.fixture(scope="session")
def dp() -> Dispatcher:
    # Routerlar faqat bitta dispatcherga ulanadi, shuning uchun u bitta.
    # db va settings har bir testda alohida uzatiladi (FakeTelegram._feed).
    return build_dispatcher(settings=None, db=None)  # type: ignore[arg-type]


@pytest.fixture
def fake_dl(tmp_path) -> FakeDownloader:
    return FakeDownloader(tmp_path / "tmp")


@pytest.fixture
async def tg(dp: Dispatcher, db: Database, settings: Settings, fake_dl: FakeDownloader) -> FakeTelegram:
    return FakeTelegram(dp, db, settings, fake_dl)
