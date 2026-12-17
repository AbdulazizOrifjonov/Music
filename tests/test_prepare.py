"""Oldindan tayyorlash, bir ishni bir marta qilish, ombor kanali va Telegram "sekinroq" javobi."""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
from datetime import UTC, datetime

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import AnswerCallbackQuery, DeleteMessage, GetFile, SendAudio, SendMessage, SendVideo
from aiogram.types import (
    Chat, ChatMemberAdministrator, ChatMemberLeft, ChatMemberMember, ChatMemberUpdated, Message, User, Video,
)

from bot.handlers.download import BEST_RES, deliver
from bot.handlers import music
from bot.handlers.music import send_track
from bot.keyboards import MediaCb, SongCb, TrackCb
from bot.middlewares.retry import RetryAfter
from bot.services import prepare
from bot.services.downloader import DownloadError, FetchResult, RemoteFile, song_hint
from bot.services.links import cache_key
from bot.services.media import MediaInfo
from bot.services.lyrics import YoutubeVideo
from bot.services.prepare import audio_key, song_key
from bot.services.recognizer import RecognizerUnavailable, SongMatch
from bot.texts import t
from tests.conftest import TOKEN, USER_ID, FakeSession, until
from tests.test_flow import choose

LINK = "https://vm.tiktok.com/ZM1/"
SONG = "🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>"
CHANNEL = -100777


def kinds(tg) -> list[type]:
    return [type(c) for c in tg.calls]


async def bot_video(tg, url: str = LINK, size: int = 10) -> Message:
    """Bot yuborgan video (keshdagi file_id va file_unique_id bilan): ostidagi "🎵 Qo'shiqni yuklab olish" uchun."""
    _title, [item] = await tg.db.get_cached(cache_key(url, BEST_RES))
    return Message(
        message_id=900, date=datetime.now(UTC), chat=Chat(id=USER_ID, type="private"),
        from_user=User(id=1, is_bot=True, first_name="Bot"),
        video=Video(file_id=item["file_id"], file_unique_id=item["unique_id"], width=1, height=1, duration=5,
                    file_size=size),
    )


def later(tg, seconds: float) -> None:
    tg.db._clock = lambda: time.time() + seconds


# ---------------------------------------------------------------- video yuborilgach: qo'shiq oldindan tayyor


async def test_song_named_by_the_site_is_ready_before_the_button(tg, fake_dl):
    await choose(tg)
    tg.preparer.background = True
    fake_dl.prefetch_count = 3
    fake_dl.song = ("Ijrochi <1>", "Yor-yor")  # TikTok/YouTube videodagi qo'shiqni o'zi aytdi
    await tg.send(LINK)
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]  # kartochka o'zi chiqmaydi
    await tg.preparer.idle()
    assert tg.recognizer.calls == []  # Shazam kerak bo'lmadi
    # Variantlar oldindan yuklandi (hech narsa yuborilmadi).
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1",
                                   "https://www.youtube.com/watch?v=BBBBBBBBBB2"]
    video = await bot_video(tg)
    await tg.press(SongCb().pack(), window=video)
    assert kinds(tg) == PRESSED  # faqat kartochka: qo'shiq o'zi ketmaydi
    card = tg.calls[1]
    assert card.text.startswith(SONG) and card.reply_parameters.message_id == video.message_id
    assert SendAudio not in kinds(tg)
    await tg.press(TrackCb(kind="a", ref="AAAAAAAAAA1").pack(), window=window_of(card))
    assert SendAudio in kinds(tg)
    assert len(fake_dl.audio_calls) == 2  # oldindan yuklangani yuborildi


async def test_video_without_song_name_is_heard_in_background_and_shown_on_press(tg):
    await choose(tg)
    tg.preparer.background = True
    tg.session.bot_files = b"video-bytes"  # Telegram'dan olish mumkin bo'lsa ham — kerak emas
    await tg.send(LINK)
    await tg.preparer.idle()
    uid = (await bot_video(tg)).video.file_unique_id
    assert tg.recognizer.calls == [(f"{uid}.mka", b"fake")]  # yuklangan faylning o'z ovozi
    assert not any(isinstance(c, GetFile) for c in tg.calls)  # Telegram'dan qayta yuklanmadi
    assert nothing_after_video(tg)  # topildi, lekin o'zi yuborilmadi
    video = await bot_video(tg)
    await tg.press(SongCb().pack(), window=video)
    assert kinds(tg) == PRESSED
    assert song_card(tg.calls[1]) and tg.calls[1].reply_parameters.message_id == video.message_id
    assert len(tg.recognizer.calls) == 1  # qayta eshitilmadi


async def test_background_listens_even_right_after_another_shazam(tg):
    await choose(tg)
    tg.preparer.background = True
    tg.recognizer.recent = 1  # avval bu holda fon Shazam'ni o'tkazib yuborardi
    await tg.send(LINK)
    await tg.preparer.idle()
    assert len(tg.recognizer.calls) == 1 and nothing_after_video(tg)
    video = await bot_video(tg)
    assert (await tg.db.get_result(song_key(video.video.file_unique_id)))[0]["song"]["title"] == "Yor-yor"


async def test_background_skips_shazam_after_a_recent_429(tg):
    await choose(tg)
    tg.preparer.background = True
    tg.session.bot_files = b"video-bytes"
    tg.recognizer.limited = True
    await tg.send(LINK)
    await tg.preparer.idle()
    assert tg.recognizer.calls == []


async def test_button_waits_for_running_preparation_instead_of_listening_again(tg):
    await choose(tg)
    tg.preparer.background = True
    tg.session.bot_files = b"video-bytes"
    tg.recognizer.gate = asyncio.Event()  # Shazam "o'ylayapti"
    await tg.send(LINK)
    for _ in range(200):
        if tg.recognizer.calls:
            break
        await asyncio.sleep(0.01)
    press = asyncio.ensure_future(tg.press(SongCb().pack(), window=await bot_video(tg)))
    await asyncio.sleep(0.05)
    tg.recognizer.gate.set()
    await press
    assert len(tg.recognizer.calls) == 1  # fondagi ish kutildi, qaytadan boshlanmadi
    assert kinds(tg) == PRESSED
    assert tg.calls[1].text.startswith(SONG)


async def test_cached_link_sent_again_also_finds_the_song_from_the_kept_sound(tg, fake_dl):
    await choose(tg)
    await tg.send(LINK)  # birinchi safar: fon o'chiq, lekin ovozi saqlandi
    tg.preparer.background = True
    await tg.send(LINK)  # keshdan darhol (fayl kompyuterda yo'q)
    await tg.preparer.idle()
    video = await bot_video(tg)
    assert (await tg.db.get_result(song_key(video.video.file_unique_id)))[0]["song"]["title"] == "Yor-yor"
    assert not any(isinstance(c, GetFile) for c in tg.calls)
    assert nothing_after_video(tg)


async def test_without_kept_sound_the_video_is_taken_from_telegram_once(tg, fake_dl):
    await choose(tg)
    await tg.send(LINK)
    shutil.rmtree(tg.sounds.root)  # masalan, nusxa 24 soatdan eskirgan
    tg.preparer.background = True
    tg.session.bot_files = b"video-bytes"
    await tg.send(LINK)  # keshdan
    await tg.preparer.idle()
    assert [data for _, data in tg.recognizer.calls] == [b"video-bytes"]  # oxirgi chora — Telegram
    assert any(isinstance(c, GetFile) for c in tg.calls)
    uid = (await bot_video(tg)).video.file_unique_id
    assert tg.sounds.get(uid).read_bytes() == b"video-bytes"  # keyingi safar Telegram kerak emas


async def test_background_prefetch_does_not_wait_for_busy_slots(tg, fake_dl):
    """3 ta qo'shiq birinchi o'rinda (egasining talabi): yuklash joylari band bo'lsa ham oldindan yuklanadi."""
    fake_dl.prefetch_count = 3
    async with tg.queue.slot(), tg.queue.slot():  # ikki joy ham band: odamlar ishi ketyapti
        await tg.preparer.prefetch(["AAAAAAAAAA1"])
        await tg.preparer.idle()
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]


# ---------------------------------------------------------------- bir xil fayl keyinroq yana kelsa


async def test_same_video_a_month_later_is_not_listened_again(tg):
    await choose(tg)
    first = await tg.send_file("video", data=b"video-bytes")
    assert len(tg.recognizer.calls) == 1
    later(tg, 31 * 24 * 3600)
    tg.youtube.found = [YoutubeVideo("Ijrochi - Yor-yor (Remix)", "https://www.youtube.com/watch?v=CCCCCCCCCC3", 200)]
    again = tg.user_message(video=Video(file_id="forwarded", file_unique_id=first.video.file_unique_id, width=1,
                                        height=1, duration=5, file_size=11))
    await tg._feed(message=again)  # boshqa odam forward qildi: file_id boshqa, fayl o'sha
    assert len(tg.recognizer.calls) == 1  # Shazam'siz
    assert kinds(tg) == [SendMessage]  # darhol natija
    assert "Remix" in tg.calls[0].text  # 30 kundan eski variantlar ro'yxati YouTube'dan yangilandi


async def test_song_not_found_is_retried_after_a_day(tg):
    await choose(tg)
    tg.recognizer.result = None
    first = await tg.send_file("voice")
    again = tg.user_message(voice=first.voice)
    await tg._feed(message=again)
    assert len(tg.recognizer.calls) == 1
    assert tg.calls[-1].text == t("uz", "song_not_found")
    later(tg, 25 * 3600)
    await tg._feed(message=again)
    assert len(tg.recognizer.calls) == 2


# ---------------------------------------------------------------- bir vaqtda bir xil ish bir marta


async def test_same_link_from_many_people_is_downloaded_once(tg, fake_dl):
    await asyncio.gather(*(
        deliver(tg.bot, 100 + n, None, LINK, BEST_RES, "uz", tg.db, tg.settings, fake_dl, tg.queue, tg.preparer)
        for n in range(5)
    ))
    assert [c for c in fake_dl.calls if c[0] == "fetch"] == [("fetch", LINK, BEST_RES)]
    videos = [c for c in tg.calls if isinstance(c, SendVideo)]
    assert sorted(c.chat_id for c in videos) == [100, 101, 102, 103, 104]
    assert sum(isinstance(c.video, str) for c in videos) == 4  # qolganlar tayyor file_id bilan oldi


async def test_same_song_from_many_people_is_downloaded_once(tg, fake_dl):
    cards = [Message(message_id=n, date=datetime.now(UTC), chat=Chat(id=200 + n, type="private")).as_(tg.bot)
             for n in range(5)]
    await asyncio.gather(*(
        send_track(tg.bot, card, [(None, "AAAAAAAAAA1")], None, "uz", tg.db, tg.settings, fake_dl, tg.queue, tg.youtube,
                   tg.preparer)
        for card in cards
    ))
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]
    assert sum(isinstance(c, SendAudio) for c in tg.calls) == 5


# ---------------------------------------------------------------- ombor kanali


async def test_prefetched_songs_are_saved_to_the_storage_channel(tg, fake_dl):
    await choose(tg)
    tg.preparer.storage_chat_id = CHANNEL
    fake_dl.prefetch_count = 3
    await tg.preparer.prefetch(["AAAAAAAAAA1", "BBBBBBBBBB2"])
    await tg.preparer.idle()
    stored = [c for c in tg.calls if isinstance(c, SendAudio)]
    assert [c.chat_id for c in stored] == [CHANNEL, CHANNEL]
    assert all(c.caption is None and c.title for c in stored)
    assert await tg.db.get_cached(audio_key("AAAAAAAAAA1")) is not None
    assert not (fake_dl.tmp_dir / "audio-cache" / "AAAAAAAAAA1").exists()  # diskdan o'chdi: Telegram'da bor
    await tg.press("tr:a:AAAAAAAAAA1")
    [sent] = [c for c in tg.calls if isinstance(c, SendAudio)]
    assert sent.chat_id == USER_ID and isinstance(sent.audio, str)  # file_id: yuklash ham, fayl yuborish ham yo'q
    assert len(fake_dl.audio_calls) == 2


async def test_card_video_is_saved_to_the_channel_after_the_three_songs(tg, fake_dl):
    """Tartib (egasining talabi): avval 3 ta qo'shiq, keyin 🎬 Video. Bosilganda — Telegram'dagi nusxa, darhol."""
    await choose(tg)
    tg.preparer.storage_chat_id = CHANNEL
    fake_dl.prefetch_count = 3
    await tg.preparer.prefetch(["AAAAAAAAAA1", "BBBBBBBBBB2"], with_video=True)
    await tg.preparer.idle()
    to_channel = [type(c) for c in tg.calls if getattr(c, "chat_id", None) == CHANNEL]
    assert to_channel == [SendAudio, SendAudio, SendVideo]  # video oxirida
    assert fake_dl.calls == [("fetch", "https://www.youtube.com/watch?v=AAAAAAAAAA1", BEST_RES)]  # eng yaxshi sifat
    card = Message(message_id=960, date=datetime.now(UTC), chat=Chat(id=USER_ID, type="private"),
                   from_user=User(id=1, is_bot=True, first_name="Bot"), text="kartochka")
    await tg.press(TrackCb(kind="v", ref="AAAAAAAAAA1").pack(), window=card)  # 🎬 Video
    [sent] = [c for c in tg.calls if isinstance(c, SendVideo)]
    assert sent.chat_id == USER_ID and isinstance(sent.video, str)  # file_id: yuklash ham, fayl yuborish ham yo'q
    assert len(fake_dl.calls) == 1


async def test_without_channel_the_video_is_not_downloaded_ahead(tg, fake_dl):
    fake_dl.prefetch_count = 3
    await tg.preparer.prefetch(["AAAAAAAAAA1"], with_video=True)
    await tg.preparer.idle()
    assert fake_dl.calls == []  # kanalsiz oldindan yuklangan video baribir sekin yuborilardi: internet tejaladi


async def test_newer_card_video_replaces_a_slow_one(tg, fake_dl):
    """Bitta video bilan ovora bo'lib qolmaydi: yangi qo'shiq kelsa, eski video tashlanadi."""
    tg.preparer.storage_chat_id = CHANNEL
    stuck = fake_dl.gates["https://www.youtube.com/watch?v=AAAAAAAAAA1"] = asyncio.Event()
    await tg.preparer.prefetch(["AAAAAAAAAA1"], with_video=True)
    await until(lambda: fake_dl.calls)
    await tg.preparer.prefetch(["BBBBBBBBBB2"], with_video=True)
    await tg.preparer.idle()
    assert not stuck.is_set()
    assert await tg.db.get_cached(cache_key("https://www.youtube.com/watch?v=BBBBBBBBBB2", BEST_RES)) is not None
    assert await tg.db.get_cached(cache_key("https://www.youtube.com/watch?v=AAAAAAAAAA1", BEST_RES)) is None


async def test_slow_card_video_is_dropped_after_the_limit(tg, fake_dl, monkeypatch):
    monkeypatch.setattr(prepare, "VIDEO_PREFETCH_LIMIT", 0.05)
    tg.preparer.storage_chat_id = CHANNEL
    fake_dl.gates["https://www.youtube.com/watch?v=AAAAAAAAAA1"] = asyncio.Event()  # hech qachon tugamaydi
    await tg.preparer.prefetch(["AAAAAAAAAA1"], with_video=True)
    await asyncio.wait_for(tg.preparer.idle(), 3)
    assert not tg.preparer.flights.busy(cache_key("https://www.youtube.com/watch?v=AAAAAAAAAA1", BEST_RES))


async def test_storage_channel_failure_does_not_break_songs(tg, fake_dl, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("kanal yo'q")

    await choose(tg)
    monkeypatch.setattr(prepare, "send_song", broken)
    tg.preparer.storage_chat_id = CHANNEL
    fake_dl.prefetch_count = 1
    await tg.preparer.prefetch(["AAAAAAAAAA1"])
    await tg.preparer.idle()
    assert await tg.db.get_cached(audio_key("AAAAAAAAAA1")) is None
    await tg.press("tr:a:AAAAAAAAAA1")
    [sent] = [c for c in tg.calls if isinstance(c, SendAudio)]
    assert sent.chat_id == USER_ID and not isinstance(sent.audio, str)  # diskdagi tayyor fayl yuborildi
    assert len(fake_dl.audio_calls) == 1  # qayta yuklanmadi


async def test_storage_channel_respects_telegram_limit(tg, fake_dl):
    tg.preparer.storage_chat_id = CHANNEL
    fake_dl.prefetch_count = 1
    tg.preparer._channel_sent.extend([time.monotonic()] * prepare.CHANNEL_PER_MINUTE)
    await tg.preparer.prefetch(["AAAAAAAAAA1"])
    await tg.preparer.idle()
    assert not any(isinstance(c, SendAudio) for c in tg.calls)
    assert await fake_dl.ready_audio("AAAAAAAAAA1") is not None  # diskda tayyor turibdi


async def test_storage_check_turns_channel_off_when_bot_is_not_admin(tg, monkeypatch):
    async def member(chat_id, user_id, **kwargs):
        return ChatMemberMember(user=User(id=user_id, is_bot=True, first_name="Bot"))

    monkeypatch.setattr(tg.bot, "get_chat_member", member)
    tg.preparer.storage_chat_id = CHANNEL
    await tg.preparer.check_storage()
    assert tg.preparer.storage_chat_id is None


async def test_channel_id_is_logged_when_bot_becomes_admin(tg, caplog):
    me = User(id=1, is_bot=True, first_name="Bot")
    admin = ChatMemberAdministrator(
        user=me, can_be_edited=False, is_anonymous=False, can_manage_chat=True, can_delete_messages=True,
        can_manage_video_chats=True, can_restrict_members=True, can_promote_members=False, can_change_info=True,
        can_invite_users=True, can_post_stories=True, can_edit_stories=True, can_delete_stories=True,
        can_send_welcome_messages=True, can_post_messages=True,
    )
    event = ChatMemberUpdated(chat=Chat(id=-100555, type="channel", title="Ombor"), from_user=tg.user,
                              date=datetime.now(UTC), old_chat_member=ChatMemberLeft(user=me), new_chat_member=admin)
    with caplog.at_level(logging.INFO, logger="bot.handlers.storage"):
        await tg._feed(my_chat_member=event)
    assert "STORAGE_CHAT_ID=-100555" in caplog.text


# ---------------------------------------------------------------- Telegram "sekinroq"


class Flooded(FakeSession):
    def __init__(self, wait: int) -> None:
        super().__init__()
        self.wait, self.floods = wait, 1

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage) and self.floods:
            self.floods -= 1
            raise TelegramRetryAfter(method=method, message="Too Many Requests", retry_after=self.wait)
        return await super().make_request(bot, method, timeout)


async def test_telegram_flood_wait_is_waited_out():
    session = Flooded(wait=0)
    session.middleware(RetryAfter())
    msg = await Bot(TOKEN, session=session).send_message(1, "salom")
    assert msg.text == "salom" and session.floods == 0


async def test_very_long_flood_wait_is_not_waited():
    session = Flooded(wait=600)
    session.middleware(RetryAfter())
    with pytest.raises(TelegramRetryAfter):
        await Bot(TOKEN, session=session).send_message(1, "salom")


# ---------------------------------------------------------------- videodagi qo'shiq nomi


def test_song_name_from_video_info():
    assert song_hint({"track": "Yor-yor", "artists": ["Ijrochi", "Hamkor"]}) == ("Ijrochi, Hamkor", "Yor-yor")
    assert song_hint({"track": "Yor-yor", "artist": "Ijrochi"}) == ("Ijrochi", "Yor-yor")
    assert song_hint({"track": "original sound - user123", "artists": ["user123"]}) is None
    assert song_hint({"track": "Оригинальный звук", "artist": "x"}) is None
    assert song_hint({"title": "video"}) is None


@pytest.mark.parametrize(("raw", "query"), [
    ("Ummon - Yomg'ir.mp3", "Ummon - Yomg'ir"),
    ("Shahzoda - Ayt (Official Video)", "Shahzoda - Ayt (Official Video)"),
    ("Video by ali_01", None),  # Instagram: hech narsa demaydi
    ("Spotlight Snap", None),
    ("Snapchat Story", None),
    ("VID_20240101_1234.mp4", None),  # kamera fayli
    ("IMG_1234", None),
    ("#fyp #viral @someone", None),
    ("audio", None),
    (None, None),
    ("Sevgi qo'shig'i #trend https://t.me/x", "Sevgi qo'shig'i"),
    ("AQPChqHwGe7ncex3t5tbk_mqtqpbbr906fsflwchvk2.mp4", None),
])
def test_name_query(raw, query):
    from bot.services.prepare import name_query
    assert name_query(raw) == query


async def test_background_miss_without_speeds_still_tries_speeds_on_button(tg):
    await choose(tg)
    tg.preparer.background = True
    tg.session.bot_files = b"video-bytes"
    # Fonda speeds=False bilan topilmaydi (2 marta None), tugma bosilganda speeds=True bilan topiladi (3-urinishda).
    tg.recognizer.result = None
    await tg.send(LINK)
    await tg.preparer.idle()
    assert len(tg.recognizer.calls) == 1
    tg.recognizer.result = SongMatch("Yor-yor", "Ijrochi <1>")
    await tg.press(SongCb().pack(), window=await bot_video(tg))
    assert len(tg.recognizer.calls) == 2
    assert (tg.calls[-1].text or "").startswith("🎵 <b>")


# ---------------------------------------------------------------- qo'shiq ma'lum bo'lsa: kartochka darhol


MENE_GEL = "🎵 <b>Uzeyir Mehdizade — Mene Gel</b>"
INSTAGRAM_SONG = ("Uzeyir Mehdizade", "Mene Gel")


def is_card(call) -> bool:
    return isinstance(call, SendMessage) and call.text.startswith(MENE_GEL)


# "🎵 Qo'shiqni yuklab olish" bosilganda (hammasi tayyor): faqat kartochka chiqadi.
PRESSED = [AnswerCallbackQuery, SendMessage]


def nothing_after_video(tg) -> bool:
    """Video yuborilgach hech narsa o'zi chiqmadi (kartochka faqat tugma bosilganda — egasining talabi)."""
    return not any(song_card(c) for c in tg.calls)


def song_card(call) -> bool:
    """Istalgan qo'shiq kartochkasi (Shazam topgani ham)."""
    return isinstance(call, SendMessage) and (call.text or "").startswith("🎵 <b>")


def callbacks(markup) -> list[str]:
    return [b.callback_data for row in markup.inline_keyboard for b in row]


async def test_song_named_by_the_site_waits_for_the_button(tg, fake_dl):
    await choose(tg)
    tg.preparer.background = True
    fake_dl.song = INSTAGRAM_SONG  # sayt qo'shiqni o'zi aytdi
    await tg.send(LINK)
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]  # ⏳, video, ⏳ o'chdi — kartochka yo'q
    await tg.preparer.idle()
    assert tg.recognizer.calls == []  # Shazam kerak bo'lmadi
    assert tg.youtube.queries == ["Uzeyir Mehdizade Mene Gel"]
    await tg.press(SongCb().pack(), window=await bot_video(tg))
    card = tg.calls[1]
    assert is_card(card)
    assert TrackCb(kind="a", ref="AAAAAAAAAA1").pack() in callbacks(card.reply_markup)
    assert SendAudio not in kinds(tg)  # raqam bosilmaguncha qo'shiq yuborilmaydi


async def test_instagram_reel_song_is_ready_without_shazam(tg, fake_dl):
    await choose(tg)
    tg.preparer.background = True
    fake_dl.direct_result = FetchResult([RemoteFile("https://x.fbcdn.net/r.mp4", "video", 13)], "Video by someone",
                                        song=INSTAGRAM_SONG)
    await tg.send("https://www.instagram.com/reel/Dgpzq17zqTW/")
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]
    await tg.preparer.idle()
    await tg.press(SongCb().pack(), window=await bot_video(tg, "https://www.instagram.com/reel/Dgpzq17zqTW/"))
    assert is_card(tg.calls[1]) and tg.recognizer.calls == []


async def test_cached_video_with_known_song_sends_nothing_by_itself(tg, fake_dl):
    await choose(tg)
    tg.preparer.background = True
    fake_dl.song = INSTAGRAM_SONG
    await tg.send(LINK)
    await tg.preparer.idle()
    fake_dl.song = None
    await tg.send(LINK)  # keshdan: sayt so'ralmaydi, qo'shiq bazada
    await tg.preparer.idle()
    assert kinds(tg) == [SendVideo] and tg.recognizer.calls == []


async def test_video_without_known_song_keeps_only_the_button(tg):
    await choose(tg)
    await tg.send(LINK)
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]
    assert callbacks(tg.calls[1].reply_markup)[0] == SongCb().pack()


async def test_no_youtube_variants_but_button_still_knows_the_song(tg, fake_dl):
    await choose(tg)
    tg.preparer.background = True
    fake_dl.song = INSTAGRAM_SONG
    tg.youtube.found = []
    await tg.send(LINK)
    await tg.preparer.idle()
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]
    await tg.press(SongCb().pack(), window=await bot_video(tg))
    assert tg.calls[-1].text.startswith(MENE_GEL)  # qo'shiq nomi saqlangan: Shazam'siz
    assert tg.recognizer.calls == [] and SendAudio not in kinds(tg)  # yuklanadigan variant yo'q


async def test_slow_youtube_does_not_hold_the_link(tg, fake_dl):
    await choose(tg)
    tg.preparer.background = True

    async def slow(query):
        await asyncio.sleep(1)
        return []
    tg.youtube.videos = slow
    fake_dl.song = INSTAGRAM_SONG
    started = time.monotonic()
    await tg.send(LINK)
    assert time.monotonic() - started < 0.8  # YouTube fonda so'raladi: video kutmaydi
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]
    await tg.preparer.idle()


async def test_shazam_of_one_video_does_not_hold_the_next_link(tg, fake_dl):
    await choose(tg)
    tg.preparer.background = True
    tg.session.bot_files = b"video-bytes"
    tg.recognizer.gate = asyncio.Event()  # 1-videodagi qo'shiq Shazam'da "o'ylanyapti"
    await tg.send("https://vm.tiktok.com/ZM1/")
    await until(lambda: tg.recognizer.calls)
    await asyncio.wait_for(tg.send("https://vm.tiktok.com/ZM2/"), 3)  # Shazam'ni kutmaydi
    assert SendVideo in kinds(tg)
    tg.recognizer.gate.set()
    await tg.preparer.idle()


async def card_by_button(tg, fake_dl) -> SendMessage:
    """Sayt qo'shiqni aytgan video: tugma bosiladi, kartochka chiqadi."""
    tg.preparer.background = True
    fake_dl.song = INSTAGRAM_SONG
    await tg.send(LINK)
    await tg.preparer.idle()
    await tg.press(SongCb().pack(), window=await bot_video(tg))
    card = tg.calls[1]
    assert is_card(card)
    return card


def window_of(card: SendMessage, message_id: int = 950) -> Message:
    return Message(message_id=message_id, date=datetime.now(UTC), chat=Chat(id=USER_ID, type="private"),
                   from_user=User(id=1, is_bot=True, first_name="Bot"), text="kartochka",
                   reply_markup=card.reply_markup)


async def test_video_button_of_a_card_does_not_repeat_the_card(tg, fake_dl):
    await choose(tg)
    card = await card_by_button(tg, fake_dl)
    await tg.press(TrackCb(kind="v", ref="AAAAAAAAAA1").pack(), window=window_of(card))  # 🎬 Video
    assert any(isinstance(c, SendVideo) for c in tg.calls)
    assert not any(is_card(c) for c in tg.calls)  # kartochka o'zida bor: qayta yuborilmaydi


async def test_lyrics_button_of_a_card_sends_lyrics_for_site_song(tg, fake_dl):
    await choose(tg)
    card = await card_by_button(tg, fake_dl)
    assert [b.text for b in card.reply_markup.inline_keyboard[0]] == ["🎬 Video", "📄 Matni"]
    await tg.press(TrackCb(kind="l", ref="AAAAAAAAAA1").pack(), window=window_of(card))
    assert tg.lyrics_finder.lyrics_calls == [INSTAGRAM_SONG]
    assert tg.calls[-1].text.startswith(MENE_GEL) and "Birinchi qator" in tg.calls[-1].text


async def test_video_button_pressed_again_skips_double_tap_and_resends_later(tg, fake_dl):
    await choose(tg)
    card = await card_by_button(tg, fake_dl)
    await tg.press(TrackCb(kind="v", ref="AAAAAAAAAA1").pack(), window=window_of(card))
    fetched = len(fake_dl.calls)
    await tg.press(TrackCb(kind="v", ref="AAAAAAAAAA1").pack(), window=window_of(card))
    assert kinds(tg) == [AnswerCallbackQuery]  # 30 s ichida takror yuborilmaydi ("Mana u" ham yo'q)
    later(tg, 31)
    await tg.press(TrackCb(kind="v", ref="AAAAAAAAAA1").pack(), window=window_of(card))
    assert any(isinstance(c, SendVideo) for c in tg.calls)
    assert len(fake_dl.calls) == fetched  # keshdan, qayta yuklanmadi


async def test_song_button_pressed_again_skips_double_tap_and_resends_later(tg, fake_dl):
    await choose(tg)
    card = await card_by_button(tg, fake_dl)
    await tg.press(SongCb().pack(), window=await bot_video(tg))
    assert kinds(tg) == [AnswerCallbackQuery]  # 30 s ichida kartochka takror kelmaydi
    later(tg, 31)
    await tg.press(SongCb().pack(), window=await bot_video(tg))  # 30 s dan keyin: kartochka yana chiqadi
    assert kinds(tg) == [AnswerCallbackQuery, SendMessage] and is_card(tg.calls[1])
    await tg.press(TrackCb(kind="a", ref="AAAAAAAAAA1").pack(), window=window_of(card))
    assert SendAudio in kinds(tg)


# ---------------------------------------------------------------- ovozdan qo'shiq: Telegram'dan qayta yuklamasdan

INSTA_SOUND = "https://x.fbcdn.net/a.m4a"
REEL_LINK = "https://www.instagram.com/reel/Dgpzq17zqTW/"


def insta_reel(sound_url: str | None = INSTA_SOUND) -> FetchResult:
    """Instagram "original ovoz" reel: qo'shiq nomi yo'q, postda alohida ovoz fayli bor."""
    return FetchResult([RemoteFile("https://x.fbcdn.net/r.mp4", "video", 13)], "Video by someone",
                       sound_url=sound_url)


async def test_instagram_original_audio_is_heard_from_the_site_sound(tg, fake_dl):
    await choose(tg)
    tg.preparer.background = True
    tg.session.bot_files = b"video-bytes"
    fake_dl.direct_result = insta_reel()
    await tg.send(REEL_LINK)
    await tg.preparer.idle()
    assert fake_dl.sound_calls == [INSTA_SOUND]  # ~0.5 MB ovoz saytdan, butun video Telegram'dan emas
    assert [data for _, data in tg.recognizer.calls] == [b"site-sound"]
    assert not any(isinstance(c, GetFile) for c in tg.calls)
    video = next(a for a in tg.session.answers if a.video)
    assert nothing_after_video(tg)
    assert tg.sounds.get(video.video.file_unique_id) is not None  # tugma bosilsa — saytga ham qayta borilmaydi
    pressed = await bot_video(tg, REEL_LINK)
    await tg.press(SongCb().pack(), window=pressed)
    assert kinds(tg) == PRESSED and tg.calls[1].reply_parameters.message_id == pressed.message_id


async def test_site_sound_failure_falls_back_to_telegram(tg, fake_dl):
    await choose(tg)
    tg.preparer.background = True
    tg.session.bot_files = b"video-bytes"
    fake_dl.direct_result = insta_reel()
    fake_dl.sound_error = DownloadError("failed")
    await tg.send(REEL_LINK)
    await tg.preparer.idle()
    assert [data for _, data in tg.recognizer.calls] == [b"video-bytes"]
    uid = (await bot_video(tg, REEL_LINK)).video.file_unique_id
    assert (await tg.db.get_result(song_key(uid)))[0]["song"]["title"] == "Yor-yor"


async def test_busy_shazam_sends_no_card_and_keeps_the_button(tg):
    await choose(tg)
    tg.preparer.background = True
    tg.recognizer.error = RecognizerUnavailable()
    await tg.send(LINK)
    await tg.preparer.idle()
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]  # kartochka ham, xato ham yo'q
    assert callbacks(tg.calls[1].reply_markup)[0] == SongCb().pack()


async def test_song_not_found_by_shazam_sends_nothing(tg):
    await choose(tg)
    tg.preparer.background = True
    tg.recognizer.result = None
    await tg.send(LINK)
    await tg.preparer.idle()
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]


async def test_button_listens_to_the_kept_sound_even_for_a_big_video(tg):
    await choose(tg)
    await tg.send(LINK)  # fon o'chiq: faqat ovozi saqlandi
    video = await bot_video(tg, size=30_000_000)  # 20 MB dan katta: Telegram bermasdi
    await tg.press(SongCb().pack(), window=video)
    assert tg.recognizer.calls == [(f"{video.video.file_unique_id}.mka", b"fake")]
    assert not any(isinstance(c, GetFile) for c in tg.calls)
    assert any((getattr(c, "text", None) or "").startswith(SONG) for c in tg.calls)
    assert SendAudio not in kinds(tg)


async def test_pressing_the_button_again_adds_no_new_job(tg):
    await choose(tg)
    await tg.send(LINK)
    tg.recognizer.gate = asyncio.Event()  # Shazam "o'ylayapti"
    video = await bot_video(tg)
    first = asyncio.ensure_future(tg.press(SongCb().pack(), window=video))
    await until(lambda: tg.recognizer.calls)
    for _ in range(3):  # javob kelmayapti deb yana bosiladi
        await tg.press(SongCb().pack(), window=video)
        assert kinds(tg) == [AnswerCallbackQuery]
    assert tg.limits.jobs(USER_ID) == 1  # navbatga yangi ish qo'shilmadi
    tg.recognizer.gate.set()
    await first
    assert len(tg.recognizer.calls) == 1 and not tg.limits.is_busy(USER_ID)
    await tg.press(SongCb().pack(), window=video)  # ish tugagach — qulf yechilgan (30 s ichida takror yubormaydi)
    assert kinds(tg) == [AnswerCallbackQuery]
    later(tg, 31)
    await tg.press(SongCb().pack(), window=video)  # 30 s dan keyin — kartochka yana chiqadi
    assert kinds(tg) == [AnswerCallbackQuery, SendMessage] and song_card(tg.calls[1])


async def test_broken_sound_saving_does_not_touch_the_video(tg, monkeypatch):
    await choose(tg)

    async def broken(source, target):
        raise RuntimeError("ffmpeg buzildi")
    monkeypatch.setattr(tg.sounds, "_extract", broken)
    await tg.send(LINK)
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]
    assert t("uz", "error") not in tg.sent_texts()


async def test_video_from_a_card_is_not_listened_again(tg, fake_dl):
    await choose(tg)
    card = await card_by_button(tg, fake_dl)
    fake_dl.song = None  # 🎬 Video: qo'shiq nomi kelmaydi, lekin qo'shig'i allaqachon ma'lum
    await tg.press(TrackCb(kind="v", ref="AAAAAAAAAA1").pack(), window=window_of(card, 951))
    await tg.preparer.idle()
    assert any(isinstance(c, SendVideo) for c in tg.calls)
    assert tg.recognizer.calls == []  # fonda Shazam ishlamadi
    assert not any(is_card(c) for c in tg.calls)




# ---------------------------------------------------------------- 🎧 Audioni yuklab olish


async def test_audio_button_under_bot_video_uses_the_kept_sound(tg, fake_dl, monkeypatch):
    async def fake_extract(src, dst):
        dst.write_bytes(b"m4a")
        return MediaInfo(5.0, "aac")
    monkeypatch.setattr(music, "extract_audio", fake_extract)
    await choose(tg)
    fake_dl.title = "Ajoyib qo'shiq"
    await tg.send(LINK)  # ovozi saqlandi
    video = await bot_video(tg, size=30_000_000)  # 20 MB dan katta: Telegram bermasdi
    await tg.press(MediaCb(action="audio").pack(), window=video)
    assert not any(isinstance(c, GetFile) for c in tg.calls)
    [audio] = [c for c in tg.calls if isinstance(c, SendAudio)]
    assert audio.reply_parameters.message_id == video.message_id
    assert audio.audio.filename == "Ajoyib qoshiq.m4a"
    await tg.press(MediaCb(action="audio").pack(), window=video)  # 30 s ichida: takror yuborilmaydi
    assert kinds(tg) == [AnswerCallbackQuery]
    later(tg, 31)
    await tg.press(MediaCb(action="audio").pack(), window=video)  # 30 s dan keyin: yana yuboriladi
    assert any(isinstance(c, SendAudio) for c in tg.calls)
