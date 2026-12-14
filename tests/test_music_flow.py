"""Qo'shiq topish va ovoz ajratish: bot bilan "suhbat" (Shazam, Genius va FFmpeg soxta)."""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime

from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageText,
    GetFile,
    SendAudio,
    SendMessage,
    SendVideo,
)
from aiogram.types import Chat, Message, User, Video

from bot.handlers import music
from bot.keyboards import MediaCb, NavCb, PageCb, SongCb, TrackCb
from bot.services.limits import DailyLimit
from bot.services.lyrics import LyricsFinder, SongHit, YoutubeLyrics, YoutubeVideo
from bot.services.downloader import DownloadError
from bot.services.media import MediaError, MediaInfo
from bot.services.recognizer import RecognizerUnavailable
from bot.texts import t
from tests.conftest import USER_ID, until
from tests.test_flow import choose


def kinds(tg) -> list[type]:
    return [type(c) for c in tg.calls]


def buttons(markup) -> list[tuple[str, str | None]]:
    return [(b.text, b.url or b.callback_data) for row in markup.inline_keyboard for b in row]


# ---------------------------------------------------------------- ovozdan qo'shiq topish


async def test_audio_is_recognized_right_away(tg, fake_dl):
    await choose(tg)
    audio = await tg.send_file("audio", data=b"musiqa", file_name="track.mp3")

    # Natija holat xabarining o'zida: avval qo'shiq nomi (YouTube qidirilayotganda), keyin to'liq ro'yxat.
    assert kinds(tg) == [SendMessage, GetFile, EditMessageText, EditMessageText]
    status, _, title_first, card = tg.calls
    assert status.text == "🔎 Qidiryapman..."
    assert status.reply_parameters.message_id == audio.message_id
    assert title_first.text == "🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>\n\n🔎 Qidiryapman..."
    assert card.message_id == title_first.message_id
    assert tg.recognizer.calls == [("input.mp3", b"musiqa")]  # fayl Telegram'dan olindi
    assert tg.youtube.queries == ["Ijrochi <1> Yor-yor"]  # topilgan qo'shiq YouTube'dan qidirildi
    assert card.text == (
        "🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>\n\n"
        "1. Ijrochi - Yor-yor (Official Video) 2:08\n"
        "2. Ijrochi - Yor-yor (Slowed) 4:05\n\n"
        "@TestBot orqali topildi 🚀"
    )
    assert card.link_preview_options.is_disabled is True
    # 🎬 Video va 📄 Matni — birinchi qatorda ikkiga bo'lingan; 1, 2 — qo'shiqning o'zi (audio).
    assert buttons(card.reply_markup) == [
        ("🎬 Video", "tr:v:AAAAAAAAAA1"),
        ("📄 Matni", "tr:l:AAAAAAAAAA1"),
        ("1", "tr:a:AAAAAAAAAA1"),
        ("2", "tr:a:BBBBBBBBBB2"),
    ]
    assert [len(row) for row in card.reply_markup.inline_keyboard] == [2, 2]
    assert list(fake_dl.tmp_dir.iterdir()) == []  # vaqtinchalik fayl o'chdi


async def test_youtube_list_missing_gives_search_button(tg):
    await choose(tg)
    tg.youtube.found = []  # YouTube javob bermadi
    await tg.send_file("audio")
    card = tg.calls[-1]
    assert card.text == "🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>\n\n@TestBot orqali topildi 🚀"
    [(text, url)] = buttons(card.reply_markup)
    assert text == "▶️ YouTube'da" and url.startswith("https://www.youtube.com/results?search_query=")


async def test_song_not_found(tg):
    await choose(tg)
    tg.recognizer.result = None
    await tg.send_file("audio")
    assert tg.calls[-1].text == t("uz", "song_not_found")
    assert not any(isinstance(c, DeleteMessage) for c in tg.calls)  # javob holat xabarida qoldi


async def test_shazam_busy_answers_later_in_the_same_message(tg):
    await choose(tg)
    tg.recognizer.errors = [RecognizerUnavailable()]  # 429: keyingi urinishda javob beradi
    await tg.send_file("audio")
    busy = tg.calls[-1]
    assert busy.text == t("uz", "shazam_busy")
    assert not tg.limits.is_busy(USER_ID)  # odamning keyingi linklari kutib qolmaydi
    await tg.preparer.idle()  # fonda (testda kutishsiz) yana so'raldi
    card = tg.calls[-1]
    assert isinstance(card, EditMessageText) and card.message_id == busy.message_id
    assert card.text.startswith("🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>")
    assert len(tg.recognizer.calls) == 2


async def test_shazam_busy_for_minutes_gives_up_politely(tg):
    await choose(tg)
    tg.recognizer.error = RecognizerUnavailable()
    await tg.send_file("audio")
    await tg.preparer.idle()
    assert tg.calls[-1].text == t("uz", "shazam_gave_up")
    assert len(tg.recognizer.calls) == 4  # darhol + 3 marta keyinroq


async def test_shazam_busy_gives_up_by_file_name_if_possible(tg):
    await choose(tg)
    tg.recognizer.error = RecognizerUnavailable()
    await tg.send_file("audio", performer="Ummon", title="Yomg'ir")
    await tg.preparer.idle()
    assert tg.calls[-1].text.startswith(t("uz", "song_by_name"))
    assert tg.youtube.queries[-1] == "Ummon - Yomg'ir"


async def test_too_many_waiting_for_shazam_is_explained(tg, monkeypatch):
    from bot.services import prepare
    monkeypatch.setattr(prepare, "MAX_LATER", 0)
    await choose(tg)
    tg.recognizer.error = RecognizerUnavailable()
    await tg.send_file("audio")
    assert tg.calls[-1].text == t("uz", "err_recognizer")
    assert not tg.limits.is_busy(USER_ID)


async def test_song_not_found_searches_by_file_name(tg):
    await choose(tg)
    tg.recognizer.result = None
    await tg.send_file("audio", file_name="Shahzoda - Ayt.mp3")
    result = tg.calls[-1]
    assert result.text.startswith(t("uz", "song_by_name"))
    assert "1. Ijrochi - Yor-yor (Official Video)" in result.text
    assert tg.youtube.queries[-1] == "Shahzoda - Ayt"


async def title_keys(tg) -> list[str]:
    rows = await tg.db._conn.execute_fetchall("SELECT key FROM result_cache WHERE key LIKE 'title|%'")
    return [row[0] for row in rows]


async def test_song_not_found_searches_by_downloaded_video_title(tg, fake_dl):
    await choose(tg)
    fake_dl.title = "Shahzoda - Ayt (Official Video)"
    await tg.send("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    [key] = await title_keys(tg)  # yuborilgan videoning sarlavhasi eslab qolindi
    tg.session.bot_files = b"video"
    tg.recognizer.result = None
    sent = Message(  # bot yuborgan video, ostida "🎵 Qo'shiqni top"
        message_id=900, date=datetime.now(UTC), chat=Chat(id=USER_ID, type="private"),
        from_user=User(id=1, is_bot=True, first_name="Bot"),
        video=Video(file_id="sent-video", file_unique_id=key.split("|", 1)[1], width=1, height=1, duration=1),
    )
    await tg.press(SongCb().pack(), window=sent)
    assert tg.calls[-1].text.startswith(t("uz", "song_by_name"))
    assert tg.youtube.queries[-1] == "Shahzoda - Ayt (Official Video)"


async def test_generic_video_title_is_not_used(tg, fake_dl):
    await choose(tg)
    fake_dl.title = "Video by someone"  # Instagram sarlavhasi: qo'shiq haqida hech narsa demaydi
    await tg.send("https://vm.tiktok.com/ZM1/")
    assert await title_keys(tg) == []


async def test_slow_internet_while_taking_the_file_is_retried(tg):
    await choose(tg)
    tg.session.download_errors = [asyncio.TimeoutError(), asyncio.TimeoutError()]  # 3-urinishda oldi
    await tg.send_file("audio")
    assert tg.calls[-1].text.startswith("🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>")


async def test_file_that_never_arrives_is_explained(tg):
    await choose(tg)
    tg.session.download_errors = [asyncio.TimeoutError()] * 3
    await tg.send_file("audio")
    assert tg.calls[-1].text == t("uz", "err_tg_network")  # "xato yuz berdi" emas
    assert not tg.limits.is_busy(USER_ID)


async def test_file_over_20mb_is_not_downloaded(tg):
    await choose(tg)
    await tg.send_file("audio", size=25_000_000)
    [answer] = tg.calls
    assert answer.text == t("uz", "err_file_too_big")
    assert tg.recognizer.calls == []


async def test_file_over_20mb_is_allowed_with_local_bot_api(tg, monkeypatch, tmp_path):
    from aiogram.client.telegram import TelegramAPIServer
    from aiogram.types import Audio

    await choose(tg)
    local_file = tmp_path / "big.mp3"
    local_file.write_bytes(b"audio-bytes")
    fid = str(local_file)
    tg.session.files[fid] = b"audio-bytes"
    monkeypatch.setattr(tg.session, "api", TelegramAPIServer.from_base("http://local:8081", is_local=True))
    await tg._feed(message=tg.user_message(audio=Audio(
        file_id=fid, file_unique_id="u", duration=5, file_size=25_000_000, file_name="track.mp3",
    )))
    assert tg.recognizer.calls == [("input.mp3", b"audio-bytes")]


async def test_video_is_searched_right_away(tg):
    await choose(tg)
    video = await tg.send_file("video", data=b"video-bytes")
    assert kinds(tg) == [SendMessage, GetFile, EditMessageText, EditMessageText]  # savol berilmaydi
    assert tg.calls[0].text == t("uz", "listening")
    assert tg.calls[0].reply_parameters.message_id == video.message_id
    assert tg.recognizer.calls == [("input.mp4", b"video-bytes")]


async def test_round_video_and_video_file_are_searched_too(tg):
    await choose(tg)
    for kind, extra in (("video_note", {}), ("document", {"mime_type": "video/mp4", "file_name": "klip.mp4"}),
                        ("document", {"mime_type": "audio/mpeg", "file_name": "q.mp3"})):
        await tg.send_file(kind, **extra)
        assert tg.calls[0].text == t("uz", "listening"), kind
    assert len(tg.recognizer.calls) == 3


async def test_find_song_button_under_users_video(tg):
    await choose(tg)
    video = await tg.send_file("video", data=b"video-bytes")
    assert tg.recognizer.calls == [("input.mp4", b"video-bytes")]  # yuborilishi bilan eshitildi
    await tg.press(SongCb().pack(), reply_to=video)
    # Shu video allaqachon eshitilgan: Shazam ham, fayl olish ham yo'q — faqat kartochka oynaning o'zida
    # (qo'shiqning o'zi faqat 1–10 bosilganda keladi).
    assert kinds(tg) == [AnswerCallbackQuery, EditMessageText]
    assert tg.calls[1].text.startswith("🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>")
    assert len(tg.recognizer.calls) == 1


async def test_find_song_button_on_a_new_video_listens(tg):
    await choose(tg)
    tg.session.files["fresh"] = b"video-bytes"
    video = tg.user_message(video=Video(file_id="fresh", file_unique_id="fresh-u", width=1, height=1, duration=5,
                                        file_size=11))
    await tg.press(SongCb().pack(), reply_to=video)
    assert kinds(tg) == [AnswerCallbackQuery, EditMessageText, GetFile, EditMessageText, EditMessageText]
    assert tg.calls[1].text == t("uz", "listening")  # eski tugmali oyna holat xabariga aylandi
    assert tg.calls[-1].text.startswith("🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>")
    assert tg.recognizer.calls[-1] == ("input.mp4", b"video-bytes")


async def test_find_song_under_downloaded_video(tg):
    await choose(tg)
    fid = "bot-video-1"
    tg.session.files[fid] = b"downloaded"
    bot_video = Message(
        message_id=500, date=video_date(), chat=Chat(id=USER_ID, type="private"),
        from_user=User(id=1, is_bot=True, first_name="Bot"),
        video=Video(file_id=fid, file_unique_id=fid, width=1, height=1, duration=5, file_size=10),
    )
    await tg.press(SongCb().pack(), window=bot_video)
    # Video xabari o'zgartirilmaydi: faqat kartochka videoga javob bo'lib chiqadi (qo'shiq o'zi ketmaydi).
    assert kinds(tg) == [AnswerCallbackQuery, SendMessage, GetFile, EditMessageText, EditMessageText]
    assert tg.calls[1].reply_parameters.message_id == 500
    assert tg.calls[-1].text.startswith("🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>")
    assert tg.recognizer.calls == [("input.mp4", b"downloaded")]


def video_date():
    from datetime import UTC, datetime

    return datetime.now(UTC)


async def test_downloaded_video_over_20mb(tg):
    await choose(tg)
    bot_video = Message(
        message_id=501, date=video_date(), chat=Chat(id=USER_ID, type="private"),
        from_user=User(id=1, is_bot=True, first_name="Bot"),
        video=Video(file_id="big", file_unique_id="big", width=1, height=1, duration=5, file_size=45_000_000),
    )
    await tg.press(SongCb().pack(), window=bot_video)
    assert kinds(tg) == [AnswerCallbackQuery, SendMessage]
    assert tg.calls[1].text == t("uz", "err_file_too_big")


async def test_expired_buttons(tg):
    await choose(tg)
    for data in (SongCb().pack(), MediaCb(action="audio").pack(), MediaCb(action="lyrics").pack()):
        await tg.press(data)  # asl xabar o'chirilgan: reply_to yo'q
        [answer] = tg.calls
        assert answer.text == t("uz", "button_expired") and answer.show_alert is True


# ---------------------------------------------------------------- ovoz ajratish


async def test_extract_audio_from_video(tg, monkeypatch, fake_dl):
    async def fake_extract(src, dst):
        assert src.read_bytes() == b"video-bytes"
        dst.write_bytes(b"m4a")
        return MediaInfo(duration=12.4, audio_codec="aac")

    monkeypatch.setattr(music, "extract_audio", fake_extract)
    await choose(tg)
    video = await tg.send_file("video", data=b"video-bytes", file_name="To'y <kliplar>.mp4")
    await tg.press(MediaCb(action="audio").pack(), reply_to=video)
    assert kinds(tg) == [AnswerCallbackQuery, EditMessageText, GetFile, SendAudio, DeleteMessage]
    assert tg.calls[1].text == t("uz", "extracting")
    audio = tg.calls[3]
    assert audio.audio.filename == "Toy kliplar.m4a"  # xavfli belgilarsiz nom
    assert (audio.duration, audio.caption) == (12, "🔊 Videoning ovozi\n\n@TestBot orqali yuklab olindi 🚀📥")
    assert audio.reply_parameters.message_id == video.message_id
    assert list(fake_dl.tmp_dir.iterdir()) == []


async def test_video_without_sound(tg, monkeypatch):
    async def no_audio(src, dst):
        raise MediaError("no_audio")

    monkeypatch.setattr(music, "extract_audio", no_audio)
    await choose(tg)
    video = await tg.send_file("video")
    await tg.press(MediaCb(action="audio").pack(), reply_to=video)
    assert tg.calls[-1].text == t("uz", "err_no_audio")


async def test_extract_only_from_users_own_video(tg):
    await choose(tg)
    foreign = Message(
        message_id=777, date=video_date(), chat=Chat(id=USER_ID, type="private"),
        from_user=User(id=999, is_bot=False, first_name="Boshqa"),
        video=Video(file_id="x", file_unique_id="x", width=1, height=1, duration=5, file_size=10),
    )
    await tg.press(MediaCb(action="audio").pack(), reply_to=foreign)
    [answer] = tg.calls
    assert answer.text == t("uz", "button_expired")


# ---------------------------------------------------------------- ovozli xabar


async def test_voice_is_searched_right_away(tg):
    await choose(tg)
    await tg.send_file("voice")
    assert tg.recognizer.calls[-1][0] == "input.ogg"
    assert t("uz", "listening") in [c.text for c in tg.calls if hasattr(c, "text")]


# ---------------------------------------------------------------- so'zlardan qidirish


def results_text(query, items, bot="@TestBot"):
    lines = [f"🔍 <b>{query}</b>", "", *items, "", f"{bot} orqali topildi 🚀"]
    return "\n".join(lines)


def many_videos(n):
    return [YoutubeVideo(f"Qo'shiq {i}", f"https://www.youtube.com/watch?v=V{i:010}", 200) for i in range(1, n + 1)]


async def test_one_word_is_searched_on_youtube_like_instagrambot(tg):
    await choose(tg)
    await tg.send("🎵 Qo'shiq topish")
    [ask] = tg.calls
    assert ask.text == t("uz", "music_ask")
    assert buttons(ask.reply_markup) == [("❌ Bekor qilish", "nav:close")]

    await tg.send("Parvona")  # bitta so'z ham bo'ladi
    assert kinds(tg) == [SendMessage]  # natija darhol, ortiqcha "Qidiryapman" xabarisiz
    result = tg.calls[0]
    assert result.text == results_text("Parvona", ["1. Ijrochi - Yor-yor (Official Video) 2:08",
                                                   "2. Ijrochi - Yor-yor (Slowed) 4:05"])
    assert result.link_preview_options.is_disabled is True
    got = buttons(result.reply_markup)
    assert got[:2] == [("1", "tr:a:AAAAAAAAAA1"), ("2", "tr:a:BBBBBBBBBB2")]
    assert [text for text, _ in got[2:]] == ["⬅️", "❌", "➡️"]
    assert got[3][1] == "nav:close"
    assert [len(row) for row in result.reply_markup.inline_keyboard] == [2, 3]
    assert tg.youtube.queries == ["Parvona"] and tg.lyrics_finder.calls == []


async def test_ten_results_per_page_with_arrows(tg):
    await choose(tg)
    tg.youtube.found = many_videos(25)
    await tg.send("Parvona")
    first = tg.calls[0]
    assert first.text.count("\n") == 13  # 14 qator: sarlavha, bo'sh qator, 10 ta, bo'sh qator, "topildi"
    assert [len(row) for row in first.reply_markup.inline_keyboard] == [5, 5, 3]
    nav = first.reply_markup.inline_keyboard[-1]
    prev, nxt = PageCb.unpack(nav[0].callback_data), PageCb.unpack(nav[2].callback_data)
    assert (prev.page, nxt.page) == (-1, 1)

    await tg.press(nav[2].callback_data, reply_to=None)  # ➡️
    assert kinds(tg) == [AnswerCallbackQuery, EditMessageText]
    page2 = tg.calls[1]
    assert "11. Qo'shiq 11 3:20" in page2.text and "20. Qo'shiq 20 3:20" in page2.text
    assert "10. Qo'shiq 10" not in page2.text
    assert [b.text for b in page2.reply_markup.inline_keyboard[0]] == ["11", "12", "13", "14", "15"]

    page3_data = page2.reply_markup.inline_keyboard[-1][2].callback_data
    await tg.press(page3_data)
    page3 = tg.calls[1]
    assert [len(row) for row in page3.reply_markup.inline_keyboard] == [5, 3]  # qolgan 5 tasi

    await tg.press(page3.reply_markup.inline_keyboard[-1][2].callback_data)  # boshqa natija yo'q
    assert kinds(tg) == [AnswerCallbackQuery] and tg.calls[0].text == t("uz", "no_more_results")
    await tg.press(nav[0].callback_data)  # 1-sahifada ⬅️
    assert kinds(tg) == [AnswerCallbackQuery] and tg.calls[0].text == t("uz", "first_page")


async def test_close_button_deletes_results(tg):
    await choose(tg)
    await tg.send("Parvona")
    await tg.press(NavCb(action="close").pack())
    assert kinds(tg) == [AnswerCallbackQuery, DeleteMessage]


async def test_old_page_button_after_restart_is_expired(tg):
    await choose(tg)
    await tg.press(PageCb(key="yoqkalit", page=1).pack())
    assert tg.calls[0].text == t("uz", "button_expired") and tg.calls[0].show_alert is True


async def test_search_works_while_a_download_is_running(tg):
    await choose(tg)
    turn = tg.limits.join(USER_ID)  # masalan, video yuklanyapti
    await turn.__aenter__()
    await tg.send("Parvona")
    assert tg.calls[0].text.startswith("🔍 <b>Parvona</b>")  # qidiruv navbat kutmaydi
    assert tg.limits.jobs(USER_ID) == 1  # qidiruv navbatga tegmadi
    turn.leave()


async def test_too_many_searches(tg):
    await choose(tg)
    for n in range(tg.limits.searches_per_minute):
        await tg.send(f"qo'shiq {n}")
    await tg.send("yana bittasi")
    assert tg.calls[0].text == t("uz", "too_many_searches")


async def test_slow_search_shows_status_first(tg, monkeypatch):
    await choose(tg)
    monkeypatch.setattr(music, "SEARCH_STATUS_AFTER", 0.01)
    found = tg.youtube.found

    async def slow(query, need=10):
        await asyncio.sleep(0.1)
        return found
    monkeypatch.setattr(tg.youtube, "results", slow)
    await tg.send("Parvona")
    assert kinds(tg) == [SendMessage, EditMessageText]
    assert tg.calls[0].text == t("uz", "searching")
    assert tg.calls[1].text.startswith("🔍 <b>Parvona</b>")


async def test_text_without_words_asks_for_a_name(tg):
    await choose(tg)
    await tg.send("!!! ???")
    assert tg.calls[0].text == t("uz", "search_empty")
    assert tg.youtube.queries == []


async def test_lyrics_line_falls_back_to_genius_when_youtube_has_nothing(tg):
    await choose(tg)
    tg.youtube.found = []
    await tg.send("qora ko'zlaring meni aqldan ozdirdi")
    assert tg.lyrics_finder.calls == [("qora ko'zlaring meni aqldan ozdirdi", USER_ID)]
    result = tg.calls[-1]
    assert result.text == (
        t("uz", "lyrics_found") + "\n\n"
        + '1. <b>Song</b> — Artist &amp; Co · 📄 <a href="https://genius.com/song">Matni</a>'
        + "\n\n@TestBot orqali topildi 🚀"
    )
    [(text, data)] = buttons(result.reply_markup)
    assert text == "1" and data.startswith("tr:q:")


async def test_lyrics_not_found_offers_google(tg):
    await choose(tg)
    tg.youtube.found = []
    tg.lyrics_finder.hits = []
    await tg.send("🎵 Qo'shiq topish")
    await tg.send("bir ikki uch to'rt")
    last = tg.calls[-1]
    assert last.text == t("uz", "lyrics_not_found")
    [(text, url)] = buttons(last.reply_markup)
    assert text == "🔎 Google'da qidirish" and url.startswith("https://www.google.com/search?q=bir+ikki")


async def test_gemini_guesses_are_marked(tg):
    await choose(tg)
    tg.youtube.found = []
    tg.lyrics_finder.hits = [SongHit("Taxminiy", "Kimdir", guess=True)]
    await tg.send("🎵 Qo'shiq topish")
    await tg.send("bir ikki uch to'rt")
    text = tg.calls[-1].text
    assert text.startswith(t("uz", "lyrics_guessed"))
    assert "📄" not in text  # taxminda matn sahifasi yo'q


async def test_text_button_searches_lyrics(tg):
    await choose(tg)
    await tg.send("men seni sevaman doim")  # darhol qidiriladi
    original = tg.last_user_message
    await tg.press(MediaCb(action="lyrics").pack(), reply_to=original)  # eski xabardagi tugma ham ishlaydi
    assert kinds(tg) == [AnswerCallbackQuery, EditMessageText]
    assert tg.youtube.queries == ["men seni sevaman doim"] * 2


async def test_text_help_button(tg):
    await choose(tg)
    await tg.send("nimadir")
    await tg.press(MediaCb(action="help").pack(), reply_to=tg.last_user_message)
    assert tg.calls[-1].text == t("uz", "help")


async def test_menu_buttons_still_work_while_waiting_for_lyrics(tg):
    await choose(tg)
    await tg.send("🎵 Qo'shiq topish")
    await tg.send("❓ Yordam")
    assert tg.sent_texts() == [t("uz", "help")]
    assert tg.lyrics_finder.calls == []  # menyu tugmasi qo'shiq so'zi deb olinmadi


async def test_cancel_closes_music_window(tg):
    await choose(tg)
    await tg.send("🎵 Qo'shiq topish")
    await tg.press(NavCb(action="close").pack())
    assert kinds(tg) == [AnswerCallbackQuery, DeleteMessage]


async def test_link_still_downloads_in_lyrics_mode(tg, fake_dl):
    await choose(tg)
    await tg.send("🎵 Qo'shiq topish")
    await tg.send("https://vm.tiktok.com/ZM1/")
    assert fake_dl.calls == [("fetch", "https://vm.tiktok.com/ZM1/", 1080)]


# ---------------------------------------------------------------- cheklovlar


async def test_files_and_buttons_do_not_wait_for_each_other(tg):
    """Navbat yo'q: 1-fayl tinglanayotganda 2-fayl ham darhol tinglanadi (hech qanday "N-o'rin" yo'q)."""
    await choose(tg)
    tg.recognizer.gate = asyncio.Event()  # Shazam "o'ylayapti"
    first = asyncio.ensure_future(tg.send_file("audio", data=b"one"))
    await until(lambda: len(tg.recognizer.calls) == 1)
    second = asyncio.ensure_future(tg.send_file("voice", data=b"two"))
    await until(lambda: len(tg.recognizer.calls) == 2)  # 1-ni kutmasdan boshlandi
    assert tg.limits.jobs(USER_ID) == 2
    assert not any(isinstance(c, SendMessage) and "o'rin" in (c.text or "") for c in tg.calls)
    tg.recognizer.gate.set()
    await asyncio.gather(first, second)
    assert sorted(data for _, data in tg.recognizer.calls) == [b"one", b"two"]
    assert not tg.limits.is_busy(USER_ID)


async def test_unexpected_error_cleans_up(tg):
    await choose(tg)
    tg.recognizer.error = RuntimeError("kutilmagan")
    await tg.send_file("audio")
    assert DeleteMessage in kinds(tg)  # "🎧 Tinglayapman..." osilib qolmadi
    assert tg.sent_texts()[-1] == t("uz", "error")
    assert not tg.limits.is_busy(USER_ID) and tg.queue.active == 0


async def test_waiting_recognition_shows_no_number(tg):
    await choose(tg)
    tg.queue = type(tg.queue)(1)
    async with tg.queue.slot():
        task = asyncio.create_task(tg.send_file("audio"))
        await until(lambda: t("uz", "listening") in tg.sent_texts())
        await asyncio.sleep(0.05)
        assert not any(isinstance(c, EditMessageText) for c in tg.calls)  # "Navbatdasiz: 1-o'rin" yo'q
        assert tg.recognizer.calls == []
    await task
    assert any(isinstance(c, EditMessageText) and "orqali topildi" in (c.text or "") for c in tg.calls)


def test_callback_data_is_short():
    tracks = (
        TrackCb(kind="a", ref="AAAAAAAAAA1").pack(),
        TrackCb(kind="v", ref="AAAAAAAAAA1").pack(),
        TrackCb(kind="l", ref="AAAAAAAAAA1").pack(),
        TrackCb(kind="q", ref=music._remember("x" * 300)).pack(),
    )
    for data in (SongCb().pack(), *(MediaCb(action=a).pack() for a in ("audio", "lyrics", "help")), *tracks):
        assert len(data.encode()) <= 64


# ---------------------------------------------------------------- ro'yxatdan tanlash: 1–5 va 🎬 Video


async def test_number_sends_the_song_itself(tg, fake_dl):
    await choose(tg)
    card = await tg.send_file("audio")
    await tg.press("tr:a:AAAAAAAAAA1")
    assert kinds(tg) == [AnswerCallbackQuery, SendMessage, SendAudio, DeleteMessage]
    _, wait, song, _ = tg.calls
    assert wait.text == "⏳" and wait.reply_parameters is not None  # ro'yxatga javob tarzida
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]
    assert (song.performer, song.title, song.duration) == ("ANDROMEDA", "MONTAGEM COMA (Super Slowed)", 89)
    assert song.caption == "@TestBot orqali yuklab olindi 🚀📥"
    assert song.audio.filename == "ANDROMEDA - MONTAGEM COMA (Super Slowed).m4a"
    assert song.thumbnail is not None  # muqova bilan
    assert list(fake_dl.tmp_dir.iterdir()) == []  # vaqtinchalik fayllar o'chdi

    await tg.press("tr:a:AAAAAAAAAA1")  # 30 soniya ichida ikkinchi marta: takror yuborilmaydi ("Mana u" ham yo'q)
    assert kinds(tg) == [AnswerCallbackQuery]
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]
    assert not tg.limits.is_busy(USER_ID)


async def test_song_is_resent_from_cache_after_cooldown(tg, fake_dl):
    await choose(tg)
    await tg.send_file("audio")
    await tg.press("tr:a:AAAAAAAAAA1")
    tg.db._clock = lambda: time.time() + 31  # 30 soniyadan keyin — Telegram keshidan darhol qayta yuboriladi
    await tg.press("tr:a:AAAAAAAAAA1")
    assert SendAudio in kinds(tg)
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]


async def test_pressing_a_number_many_times_sends_one_song(tg, fake_dl):
    """Avval 7 marta bosish 7 ta bir xil qo'shiq yuborgan edi."""
    await choose(tg)
    await tg.send_file("audio")
    fake_dl.audio_gate = asyncio.Event()  # qo'shiq yuklanyapti
    first = asyncio.ensure_future(tg.press("tr:a:AAAAAAAAAA1"))
    await until(lambda: fake_dl.audio_calls)
    for _ in range(6):
        await tg.press("tr:a:AAAAAAAAAA1")
        assert kinds(tg) == [AnswerCallbackQuery]
        assert tg.calls[0].text == t("uz", "in_progress")  # qalqib chiqadigan yozuv, xabar emas
    fake_dl.audio_gate.set()
    await first
    assert sum(1 for a in tg.session.answers if a.audio) == 1
    assert len(fake_dl.audio_calls) == 1


async def test_number_after_lyrics_search_finds_song_on_youtube(tg, fake_dl):
    await choose(tg)
    tg.youtube.found = []  # matn YouTube'da topilmadi: Genius natijasi
    await tg.send("qora ko'zlaring meni aqldan ozdirdi")
    tg.youtube.found = tg.youtube.found or [
        YoutubeVideo("Ijrochi - Yor-yor (Official Video)", "https://www.youtube.com/watch?v=AAAAAAAAAA1", 128)]
    [(_, data)] = buttons(tg.calls[-1].reply_markup)
    await tg.press(data)
    assert tg.youtube.queries[-1] == "Artist & Co Song"
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]  # YouTube'dagi birinchi varianti
    assert SendAudio in kinds(tg)


async def test_lyrics_hit_with_youtube_video_goes_straight_to_it(tg, fake_dl):
    await choose(tg)
    tg.youtube.found = []
    tg.lyrics_finder.hits = [SongHit("Song", "Artist", listen_url="https://www.youtube.com/watch?v=BBBBBBBBBB2")]
    await tg.send("qora ko'zlaring meni aqldan ozdirdi")
    assert buttons(tg.calls[-1].reply_markup) == [("1", "tr:a:BBBBBBBBBB2")]


async def test_video_button_sends_the_video(tg, fake_dl):
    await choose(tg)
    await tg.press("tr:v:AAAAAAAAAA1")
    assert ("fetch", "https://www.youtube.com/watch?v=AAAAAAAAAA1", 1080) in fake_dl.calls
    assert SendVideo in kinds(tg)


async def test_forged_or_old_track_buttons_are_refused(tg, fake_dl):
    await choose(tg)
    for data in (
        "tr:a:bad", "tr:a:../../etc", "tr:v:AAAAAAAAAA1x", "tr:l:bad", "tr:l:AAAAAAAAAA1",
        "tr:q:yo'qkalit", "tr:x:AAAAAAAAAA1",
    ):
        await tg.press(data)
        [answer] = tg.calls
        assert isinstance(answer, AnswerCallbackQuery) and answer.show_alert, data
    assert fake_dl.audio_calls == [] and fake_dl.calls == []


async def test_track_errors_are_explained(tg, fake_dl):
    await choose(tg)
    for error, key in ((DownloadError("too_big"), "err_track_too_big"), (DownloadError("failed"), "err_track"),
                       (DownloadError("not_found"), "err_track")):
        fake_dl.audio_error = error
        await tg.press("tr:a:AAAAAAAAAA1")
        assert tg.calls[-1].text == t("uz", key)
    assert not tg.limits.is_busy(USER_ID)


def card_window(card) -> Message:
    """Qo'shiq kartochkasi (raqamli tugmalari bilan), tugma shu xabarda bosiladi."""
    return Message(message_id=card.message_id, date=datetime.now(UTC), chat=Chat(id=USER_ID, type="private"),
                   from_user=User(id=1, is_bot=True, first_name="Bot"), text="ro'yxat", reply_markup=card.reply_markup)


async def test_failed_variant_is_replaced_by_the_next_one(tg, fake_dl):
    await choose(tg)
    await tg.send_file("audio")
    window = card_window(tg.calls[-1])
    fake_dl.audio_errors = {"https://www.youtube.com/watch?v=AAAAAAAAAA1": DownloadError("blocked")}
    await tg.press("tr:a:AAAAAAAAAA1", window=window)
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1",
                                   "https://www.youtube.com/watch?v=BBBBBBBBBB2"]
    assert SendAudio in kinds(tg)
    assert tg.calls[-1].text == t("uz", "track_replaced", bad="1", good="2")  # odam bilib turadi


async def test_second_number_falls_back_to_the_first(tg, fake_dl):
    await choose(tg)
    await tg.send_file("audio")
    window = card_window(tg.calls[-1])
    fake_dl.audio_errors = {"https://www.youtube.com/watch?v=BBBBBBBBBB2": DownloadError("private")}
    await tg.press("tr:a:BBBBBBBBBB2", window=window)
    assert fake_dl.audio_calls[-1] == "https://www.youtube.com/watch?v=AAAAAAAAAA1"
    assert tg.calls[-1].text == t("uz", "track_replaced", bad="2", good="1")


async def test_all_variants_failing_explains_the_first_error(tg, fake_dl):
    await choose(tg)
    await tg.send_file("audio")
    window = card_window(tg.calls[-1])
    fake_dl.audio_error = DownloadError("too_big")
    await tg.press("tr:a:AAAAAAAAAA1", window=window)
    assert len(fake_dl.audio_calls) == 2  # ikkala variant sinaldi
    assert tg.calls[-1].text == t("uz", "err_track_too_big")


async def test_ten_variants_in_rows_of_five(tg):
    await choose(tg)
    tg.youtube.found = [YoutubeVideo(f"Ijrochi - Yor-yor {n}", f"https://www.youtube.com/watch?v=AAAAAAAAA{n:02}", 60)
                        for n in range(10)]
    await tg.send_file("audio")
    card = tg.calls[-1]
    assert card.text.count("\n") == 13  # nomi, bo'sh qator, 10 ta variant, bo'sh qator, imzo
    assert [len(row) for row in card.reply_markup.inline_keyboard] == [2, 5, 5]
    assert [b.text for b in card.reply_markup.inline_keyboard[0]] == ["🎬 Video", "📄 Matni"]
    assert [b.text for row in card.reply_markup.inline_keyboard[1:] for b in row] == [str(n) for n in range(1, 11)]


async def test_lyrics_button_sends_lyrics_and_remembers_it(tg):
    await choose(tg)
    await tg.send_file("audio")
    card = tg.calls[-1]
    window = Message(
        message_id=card.message_id, date=datetime.now(UTC), chat=Chat(id=USER_ID, type="private"),
        from_user=User(id=1, is_bot=True, first_name="Bot"), text=card.text, reply_markup=card.reply_markup,
    )
    await tg.press("tr:l:AAAAAAAAAA1", window=window)
    assert kinds(tg) == [AnswerCallbackQuery, SendMessage]
    msg = tg.calls[1]
    assert msg.text == (
        "🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>\n\n"
        "Birinchi qator\nIkkinchi qator &lt;3\n\n"
        "@TestBot orqali topildi 🚀"
    )
    assert msg.reply_parameters.message_id == card.message_id
    assert tg.lyrics_finder.lyrics_calls == [("Ijrochi <1>", "Yor-yor")]

    # 30 soniya ichida qayta bosilsa — takror yuborilmaydi ("Mana u" ham chiqmaydi).
    await tg.press("tr:l:AAAAAAAAAA1", window=window)
    assert kinds(tg) == [AnswerCallbackQuery]
    assert len(tg.lyrics_finder.lyrics_calls) == 1

    # 30 soniyadan keyin bosilsa — DB keshdan darhol qayta yuboradi (internetga chiqmaydi).
    tg.db._clock = lambda: time.time() + 31
    await tg.press("tr:l:AAAAAAAAAA1", window=window)
    assert any(isinstance(c, SendMessage) and "Birinchi qator" in (c.text or "") for c in tg.calls)
    assert len(tg.lyrics_finder.lyrics_calls) == 1


async def test_lyrics_button_works_after_restart_from_card_text(tg):
    await choose(tg)
    music._SONGS.clear()  # bot qayta yoqilgan: xotira bo'sh
    old_card = Message(
        message_id=888, date=datetime.now(UTC), chat=Chat(id=USER_ID, type="private"),
        from_user=User(id=1, is_bot=True, first_name="Bot"),
        text="🎵 Uzeyir Mehdizade — Mene Gel\n\n1. Mene Gel 3:30\n\n@TestBot orqali topildi 🚀",
    )
    await tg.press("tr:l:AAAAAAAAAA1", window=old_card)
    assert tg.lyrics_finder.lyrics_calls == [("Uzeyir Mehdizade", "Mene Gel")]
    assert "Birinchi qator" in tg.calls[1].text


async def test_lyrics_not_found_offers_google_and_allows_retry(tg):
    await choose(tg)
    tg.lyrics_finder.lyrics_text = None
    await tg.send_file("audio")
    card = tg.calls[-1]
    await tg.press("tr:l:AAAAAAAAAA1", window=card_window(card))
    last = tg.calls[-1]
    assert last.text == t("uz", "song_lyrics_not_found")
    [(text, url)] = buttons(last.reply_markup)
    assert text == "🔎 Google'da qidirish" and "Yor-yor" in url

    # Keyinroq matn paydo bo'lsa — yana bosganda qayta qidiradi.
    tg.lyrics_finder.lyrics_text = "Topilgan matn"
    await tg.press("tr:l:AAAAAAAAAA1", window=card_window(card))
    assert "Topilgan matn" in tg.calls[-1].text


async def test_long_lyrics_are_split_into_multiple_messages(tg):
    await choose(tg)
    tg.lyrics_finder.lyrics_text = "\n".join(f"Qator {i} " + ("a" * 80) for i in range(60))
    await tg.send_file("audio")
    card = tg.calls[-1]
    await tg.press("tr:l:AAAAAAAAAA1", window=card_window(card))
    sent = [c for c in tg.calls if isinstance(c, SendMessage)]
    assert len(sent) >= 2
    assert sent[0].text.startswith("🎵 <b>Ijrochi &lt;1&gt; — Yor-yor</b>")
    assert sent[-1].text.endswith("@TestBot orqali topildi 🚀")
    assert all(len(m.text) <= 4096 for m in sent)


async def test_slow_lyrics_lookup_shows_status_first(tg, monkeypatch):
    await choose(tg)
    monkeypatch.setattr(music, "SEARCH_STATUS_AFTER", 0.01)

    async def slow(artist, title):
        await asyncio.sleep(0.1)
        return "Sekin matn"

    monkeypatch.setattr(tg.lyrics_finder, "song_lyrics", slow)
    await tg.send_file("audio")
    card = tg.calls[-1]
    await tg.press("tr:l:AAAAAAAAAA1", window=card_window(card))
    assert kinds(tg) == [AnswerCallbackQuery, SendMessage, EditMessageText]
    assert tg.calls[1].text == t("uz", "searching")
    assert "Sekin matn" in tg.calls[2].text


# ---------------------------------------------------------------- oldindan yuklangan qo'shiq


async def wait_prefetch(fake_dl):
    for _ in range(200):
        if not fake_dl._prefetch_tasks:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("oldindan yuklash tugamadi")


async def test_first_result_is_prefetched_and_sent_without_new_download(tg, fake_dl):
    await choose(tg)
    fake_dl.prefetch_count = 1
    await tg.send("Parvona")
    await wait_prefetch(fake_dl)
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]  # faqat 1-natija
    await tg.press("tr:a:AAAAAAAAAA1", reply_to=None)
    assert SendAudio in kinds(tg)
    assert len(fake_dl.audio_calls) == 1  # qayta yuklanmadi: tayyor fayl yuborildi
    await tg.press("tr:a:BBBBBBBBBB2", reply_to=None)  # boshqa raqam — oddiy yuklanadi
    assert fake_dl.audio_calls[-1] == "https://www.youtube.com/watch?v=BBBBBBBBBB2"


async def test_song_already_in_telegram_is_not_prefetched(tg, fake_dl):
    await choose(tg)
    fake_dl.prefetch_count = 1
    await tg.db.set_cached("audio|youtube.com/watch?v=AAAAAAAAAA1", "x", [{"file_id": "F1"}])
    await tg.send("Parvona")
    await wait_prefetch(fake_dl)
    assert fake_dl.audio_calls == []


async def test_shazam_card_prefetches_first_variant(tg, fake_dl):
    await choose(tg)
    fake_dl.prefetch_count = 1
    await tg.send_file("audio")
    await wait_prefetch(fake_dl)
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]


async def test_lyrics_button_uses_alternate_artist_from_card_tracks(tg):
    await choose(tg)
    called = []

    async def fake_lyrics(artist, title):
        called.append((artist, title))
        return "Tamally Maak lyrics" if artist == "Amr Diab" else None

    tg.lyrics_finder.song_lyrics = fake_lyrics
    card = Message(
        message_id=999, date=datetime.now(UTC), chat=Chat(id=USER_ID, type="private"),
        from_user=User(id=1, is_bot=True, first_name="Bot"),
        text=(
            "🎵 Amr Azeez — Tamally Maak\n\n"
            "1. Amr Diab - Tamally Maak (Dim Zach edit) 6:00\n"
            "2. @AmrDiab - Tamally Maak | Official Music Video 4:20\n\n"
            "@TestBot orqali topildi 🚀"
        ),
    )
    await tg.press("tr:l:AAAAAAAAAA1", window=card)
    assert called == [("Amr Azeez", "Tamally Maak"), ("Amr Diab", "Tamally Maak")]
    assert "Tamally Maak lyrics" in tg.calls[1].text


async def test_lyrics_button_checks_fast_sources_on_alt_artist_before_youtube(tg):
    await choose(tg)
    calls = []

    class FastSrc:
        async def lyrics(self, artist, title):
            calls.append(("fast", artist, title))
            return "Fast Tamally Maak" if artist == "Amr Diab" else None

    class SlowSrc(YoutubeLyrics):
        async def lyrics(self, artist, title):
            calls.append(("yt", artist, title))
            raise AssertionError("Tezkor muqobil manba topganda YouTube chaqirilmasligi kerak")

    tg.lyrics_finder = LyricsFinder([], None, DailyLimit(5), [FastSrc(), SlowSrc()])
    card = Message(
        message_id=1000, date=datetime.now(UTC), chat=Chat(id=USER_ID, type="private"),
        from_user=User(id=1, is_bot=True, first_name="Bot"),
        text=(
            "🎵 Amr Azeez — Tamally Maak\n\n"
            "1. Amr Diab - Tamally Maak 6:00\n\n"
            "@TestBot orqali topildi 🚀"
        ),
    )
    await tg.press("tr:l:AAAAAAAAAA1", window=card)
    assert calls == [("fast", "Amr Azeez", "Tamally Maak"), ("fast", "Amr Diab", "Tamally Maak")]
    assert "Fast Tamally Maak" in tg.calls[1].text
