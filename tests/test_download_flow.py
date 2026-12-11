"""Link yuborilganda botning xatti-harakati (yuklovchi soxta, internetsiz)."""

from __future__ import annotations

import asyncio

from aiogram.methods import (
    AnswerCallbackQuery,
    DeleteMessage,
    EditMessageText,
    SendAnimation,
    SendAudio,
    SendMediaGroup,
    SendMessage,
    SendPhoto,
    SendVideo,
)

from aiogram.types import FSInputFile

from bot.keyboards import MediaCb, SongCb
from bot.services.downloader import DownloadError, FetchResult, RemoteFile
from bot.texts import t
from tests.conftest import USER_ID, until
from tests.test_flow import choose

MB = 1_000_000


def buttons(markup) -> list[tuple[str, str]]:
    return [(b.text, b.url or b.callback_data) for row in markup.inline_keyboard for b in row]


VIDEO_BUTTONS = [  # yuklangan video ostida: qo'shiq, ovozi, guruhga qo'shish (egasining talabi, 2026-12-10)
    ("🎵 Qo'shiqni yuklab olish", SongCb().pack()),
    ("🎧 Audioni yuklab olish", MediaCb(action="audio").pack()),
    ("➕ Guruhga qo'shish", "https://t.me/TestBot?startgroup=true"),
]


def kinds(tg) -> list[type]:
    return [type(c) for c in tg.calls]


def assert_hourglass(tg) -> None:
    """Birinchi javob — linkka javob tarzida katta ⏳; oxirida aynan shu ⏳ o'chiriladi."""
    hourglass, *_, last = tg.calls
    assert isinstance(hourglass, SendMessage) and hourglass.text == "⏳"
    assert hourglass.reply_parameters.message_id == tg.last_user_message.message_id
    assert isinstance(last, DeleteMessage)


async def test_youtube_downloads_right_away_in_best_quality(tg, fake_dl):
    await choose(tg)
    await tg.send("mana https://youtu.be/abc")

    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]  # sifat so'ralmaydi: ⏳ -> video -> ⏳ o'chdi
    assert_hourglass(tg)
    video = tg.calls[1]
    assert video.caption == "@TestBot orqali yuklab olindi 🚀📥"  # har bir fayl ostida bot nomi
    assert (video.duration, video.width, video.height, video.supports_streaming) == (19, 320, 240, True)
    assert buttons(video.reply_markup) == VIDEO_BUTTONS
    assert fake_dl.calls == [("fetch", "https://youtu.be/abc", 1080)]  # 1080p gacha eng yaxshisi
    assert not fake_dl.workdirs[-1].exists()  # vaqtinchalik fayl o'chirildi


async def test_other_sites_download_without_questions(tg, fake_dl):
    await choose(tg)
    urls = (
        "https://vm.tiktok.com/ZM1/",
        "https://www.instagram.com/reel/abc/",
        "https://pin.it/abc",
        "https://fb.watch/abc/",
        "https://www.snapchat.com/spotlight/abc",
    )
    for url in urls:
        await tg.send(url)
        assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage], url
        assert_hourglass(tg)
        assert fake_dl.calls[-1] == ("fetch", url, 1080)


async def test_photo_post_is_sent_as_albums(tg, fake_dl):
    await choose(tg)
    fake_dl.title = ""
    fake_dl.files = [("photo", f"{n:02}.jpg") for n in range(12)] + [("animation", "anim.gif")]
    await tg.send("https://www.pinterest.com/pin/123/")
    sent = [c for c in tg.calls if isinstance(c, (SendMediaGroup, SendPhoto, SendAnimation))]
    assert [type(c) for c in sent] == [SendMediaGroup, SendMediaGroup, SendAnimation]
    assert [len(c.media) for c in sent[:2]] == [10, 2]  # albomda 10 tagacha


async def test_second_request_uses_cache(tg, fake_dl, db):
    await choose(tg)
    await tg.send("https://www.instagram.com/reel/abc/?igsh=share1")
    first_video = next(c for c in tg.calls if isinstance(c, SendVideo))
    assert not isinstance(first_video.video, str)  # birinchi marta — fayl yuklandi

    # Xuddi shu post, boshqa ulashish izi bilan: qayta yuklanmaydi, file_id bilan yuboriladi.
    await tg.send("https://instagram.com/reel/abc?igsh=share2")
    assert kinds(tg) == [SendVideo]
    assert isinstance(tg.calls[0].video, str) and tg.calls[0].video.startswith("file-")
    assert tg.calls[0].caption == "@TestBot orqali yuklab olindi 🚀📥"
    assert [c[0] for c in fake_dl.calls] == ["fetch"]


async def test_stale_cache_is_downloaded_again(tg, fake_dl, db):
    await choose(tg)
    await tg.send("https://www.instagram.com/reel/abc/")
    tg.session.reject_file_ids = True  # Telegram eski file_id ni qabul qilmadi
    await tg.send("https://www.instagram.com/reel/abc/")
    videos = [c for c in tg.calls if isinstance(c, SendVideo)]
    assert isinstance(videos[0].video, str) and not isinstance(videos[-1].video, str)
    assert [c[0] for c in fake_dl.calls] == ["fetch", "fetch"]


async def test_youtube_second_request_uses_cache(tg, fake_dl):
    await choose(tg)
    await tg.send("https://youtu.be/abc")
    await tg.send("https://www.youtube.com/watch?v=abc")  # o'sha video — keshdan
    assert kinds(tg) == [SendVideo]
    assert isinstance(tg.calls[0].video, str)
    assert [c[0] for c in fake_dl.calls] == ["fetch"]


async def test_waiting_for_a_free_slot_shows_no_number(tg, fake_dl):
    await choose(tg)
    tg.queue = type(tg.queue)(1)
    async with tg.queue.slot():  # boshqa odamning ishi joyni band qilib turibdi
        task = asyncio.create_task(tg.send("https://vm.tiktok.com/ZM1/"))
        await asyncio.sleep(0.05)
        assert tg.sent_texts() == [t("uz", "downloading")]  # faqat ⏳, "N-o'rin" yo'q
        assert not any(isinstance(c, EditMessageText) for c in tg.calls)
        assert fake_dl.calls == []
    await task
    assert any(isinstance(c, SendVideo) for c in tg.calls)
    assert not any(isinstance(c, EditMessageText) for c in tg.calls)


async def test_unknown_sites_are_rejected(tg, fake_dl):
    await choose(tg)
    for url in ("https://example.com/video.mp4", "https://youtube.com.evil.com/watch?v=1"):
        await tg.send(url)
        assert tg.sent_texts() == [t("uz", "bad_site")]
    assert fake_dl.calls == []


async def test_download_error_is_explained_simply(tg, fake_dl):
    await choose(tg)
    fake_dl.error = DownloadError("private", "ERROR: [Instagram] technical details")
    await tg.send("https://www.instagram.com/reel/abc/")
    last = tg.calls[-1]
    assert isinstance(last, EditMessageText)  # ⏳ xato matniga aylandi
    assert last.text == t("uz", "err_private")
    assert "technical" not in last.text
    assert not any(isinstance(c, SendVideo) for c in tg.calls)


async def test_instagram_photos_need_login_message(tg, fake_dl):
    await choose(tg)
    fake_dl.error = DownloadError("no_media")
    await tg.send("https://www.instagram.com/p/abc/")
    assert tg.calls[-1].text == t("uz", "err_no_media")


async def test_too_big_message_has_limit(tg, fake_dl):
    await choose(tg)
    fake_dl.error = DownloadError("too_big")
    fake_dl.audio_error = DownloadError("failed")  # ovozi ham olinmadi
    await tg.send("https://vm.tiktok.com/ZM1/")
    assert tg.calls[-1].text == t("uz", "err_too_big", limit=50)


async def test_too_big_video_from_any_site_sends_its_sound(tg, fake_dl):
    await choose(tg)
    fake_dl.error = DownloadError("too_big")
    await tg.send("https://www.facebook.com/watch/?v=123")
    assert fake_dl.audio_calls == ["https://www.facebook.com/watch/?v=123"]  # YouTube bo'lmasa — linkning o'zi
    assert any(isinstance(c, SendAudio) for c in tg.calls)
    assert t("uz", "too_big_audio", limit=50) in [getattr(c, "text", None) for c in tg.calls]


async def test_too_big_youtube_video_sends_its_sound(tg, fake_dl):
    from aiogram.methods import SendAudio
    await choose(tg)
    fake_dl.error = DownloadError("too_big")
    await tg.send("https://youtu.be/vX-6WAwJZYY")  # 22 daqiqalik tilovat: video 50 MB ga sig'maydi
    assert fake_dl.audio_calls == ["https://www.youtube.com/watch?v=vX-6WAwJZYY"]
    assert t("uz", "too_big_audio", limit=50) in [getattr(c, "text", None) for c in tg.calls]
    assert any(isinstance(c, SendAudio) for c in tg.calls)


async def test_too_big_youtube_sound_too_big_says_so(tg, fake_dl):
    await choose(tg)
    fake_dl.error = DownloadError("too_big")
    fake_dl.audio_error = DownloadError("too_big")  # 3 soatlik video: ovozi ham sig'maydi
    await tg.send("https://youtu.be/vX-6WAwJZYY")
    assert tg.calls[-1].text == t("uz", "err_too_big", limit=50)


async def test_unexpected_error_does_not_leave_status_hanging(tg, fake_dl):
    await choose(tg)
    fake_dl.error = RuntimeError("kutilmagan")
    await tg.send("https://vm.tiktok.com/ZM1/")
    assert any(isinstance(c, DeleteMessage) for c in tg.calls)  # ⏳ osilib qolmadi
    assert tg.sent_texts()[-1] == t("uz", "error")
    assert not tg.limits.is_busy(USER_ID)  # keyingi linkni qabul qiladi
    assert tg.queue.active == 0  # navbatdagi joy bo'shadi


async def test_many_links_in_a_minute_are_all_done(tg, fake_dl):
    await choose(tg)
    for n in range(7):  # avval 6-link "juda ko'p" deb tashlanardi
        await tg.send(f"https://vm.tiktok.com/ZM{n}/")
    assert len(fake_dl.calls) == 7
    assert not any("Juda" in text for text in tg.sent_texts())


async def test_a_stuck_link_does_not_hold_back_the_next_ones(tg, fake_dl):
    """Navbat yo'q (egasining talabi): 1-link osilib qolsa ham 2- va 3-link darhol yuklanadi."""
    await choose(tg)
    stuck = fake_dl.gates["https://vm.tiktok.com/ZM1/"] = asyncio.Event()
    first = asyncio.ensure_future(tg.send("https://vm.tiktok.com/ZM1/"))
    await until(lambda: len(fake_dl.calls) == 1)
    for n in (2, 3):
        await asyncio.wait_for(tg.send(f"https://vm.tiktok.com/ZM{n}/"), 3)  # 1-ni kutmaydi
        assert any(isinstance(c, SendVideo) for c in tg.calls)
    assert tg.limits.jobs(USER_ID) == 1  # faqat osilgani qoldi
    stuck.set()
    await first
    assert not tg.limits.is_busy(USER_ID)


async def test_queue_of_one_person_has_a_limit(tg, fake_dl):
    await choose(tg)
    tg.limits.max_queued = 2
    fake_dl.gate = asyncio.Event()
    jobs = [asyncio.ensure_future(tg.send(f"https://vm.tiktok.com/ZM{n}/")) for n in range(2)]
    await until(lambda: tg.limits.jobs(USER_ID) == 2)
    await tg.send("https://vm.tiktok.com/ZM9/")
    assert t("uz", "too_many_queued") in tg.sent_texts()
    fake_dl.gate.set()
    await asyncio.gather(*jobs)
    assert [call[1] for call in fake_dl.calls] == ["https://vm.tiktok.com/ZM0/", "https://vm.tiktok.com/ZM1/"]


async def test_temporary_error_is_retried(tg, fake_dl):
    await choose(tg)
    fake_dl.errors = [DownloadError("blocked"), DownloadError("timeout")]  # 3-urinishda ochildi
    await tg.send("https://vm.tiktok.com/ZM1/")
    assert len(fake_dl.calls) == 3
    assert any(isinstance(c, SendVideo) for c in tg.calls)
    assert not any(isinstance(c, EditMessageText) for c in tg.calls)  # jim: "(2/3)", "(3/3)" yo'q
    assert tg.sent_texts() == [t("uz", "downloading")]  # bitta ⏳, oxirida o'chadi


async def test_retries_stop_after_three_tries(tg, fake_dl):
    await choose(tg)
    fake_dl.error = DownloadError("failed")
    await tg.send("https://vm.tiktok.com/ZM1/")
    assert len(fake_dl.calls) == 3
    assert tg.calls[-1].text == t("uz", "err_failed")


async def test_permanent_error_is_not_retried(tg, fake_dl):
    await choose(tg)
    fake_dl.error = DownloadError("not_found")  # o'chirilgan video: qayta urinish befoyda
    await tg.send("https://vm.tiktok.com/ZM1/")
    assert len(fake_dl.calls) == 1
    assert tg.calls[-1].text == t("uz", "err_not_found")


async def test_old_quality_button_is_answered(tg, fake_dl):
    await choose(tg)
    await tg.press("q:1:360")  # eski xabardagi sifat tugmasi
    [answer] = tg.calls
    assert isinstance(answer, AnswerCallbackQuery) and answer.text == t("uz", "button_expired")
    assert fake_dl.calls == []


async def test_find_song_button_is_answered(tg):
    await choose(tg)
    await tg.press(SongCb().pack())
    [answer] = tg.calls
    assert isinstance(answer, AnswerCallbackQuery) and answer.show_alert is True


async def test_instagram_is_sent_by_link_without_downloading(tg, fake_dl, db):
    await choose(tg)
    url = "https://www.instagram.com/reel/abc/"
    fake_dl.direct_result = FetchResult([RemoteFile("https://x.fbcdn.net/r.mp4", "video", 16)], "Reel")
    await tg.send(url)
    assert kinds(tg) == [SendMessage, SendVideo, DeleteMessage]  # ⏳ -> video -> ⏳ o'chdi (navbatsiz)
    assert_hourglass(tg)
    video = tg.calls[1]
    assert video.video == "https://x.fbcdn.net/r.mp4"  # Telegram faylni o'zi oladi
    assert buttons(video.reply_markup) == VIDEO_BUTTONS
    assert fake_dl.calls == [("direct", url)] and fake_dl.saved_remote == []  # biz hech narsa yuklamadik

    await tg.send(url)  # ikkinchi marta — keshdan
    assert kinds(tg) == [SendVideo]


async def test_instagram_link_refused_falls_back_to_upload(tg, fake_dl):
    await choose(tg)
    tg.session.reject_file_ids = True  # Telegram manzildan ololmadi
    fake_dl.direct_result = FetchResult(
        [RemoteFile("https://x.fbcdn.net/1.jpg", "photo"), RemoteFile("https://x.fbcdn.net/2.jpg", "photo")], "Post")
    await tg.send("https://www.instagram.com/p/abc/")
    groups = [c for c in tg.calls if isinstance(c, SendMediaGroup)]
    assert len(groups) == 2 and isinstance(groups[1].media[0].media, FSInputFile)
    assert len(fake_dl.saved_remote) == 1
    assert kinds(tg) == [SendMessage, SendMediaGroup, SendMediaGroup, DeleteMessage]
    assert_hourglass(tg)


async def test_unreachable_site_is_explained(tg, fake_dl):
    from tests.test_flow import choose
    await choose(tg)
    fake_dl.error = DownloadError("unreachable")
    await tg.send("https://www.tiktok.com/t/ZPNEMDkDd/")
    assert tg.calls[-1].text.startswith("🚫 Bu sayt botning internetida ochilmayapti")


async def test_not_a_bot_block_does_not_waste_time_retrying(tg, fake_dl):
    await choose(tg)
    fake_dl.error = DownloadError("blocked", "ERROR: [youtube] x: Sign in to confirm you're not a bot")
    await tg.send("https://youtube.com/shorts/MK8O1Qtf59I")
    assert len(fake_dl.calls) == 1
    assert tg.calls[-1].text == t("uz", "err_blocked")
