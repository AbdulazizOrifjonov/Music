from __future__ import annotations

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendAnimation, SendDocument, SendMediaGroup, SendPhoto, SendVideo
from aiogram.types import FSInputFile

from bot.services.downloader import MediaFile, RemoteFile
from bot.services.sender import SentItem, send_media
from tests.conftest import FakeTelegram


def files(tmp_path, *kinds):
    ext = {"video": "mp4", "photo": "jpg", "animation": "gif", "document": "png"}
    result = []
    for n, kind in enumerate(kinds):
        path = tmp_path / f"{n}.{ext[kind]}"
        path.write_bytes(b"x")
        result.append(MediaFile(path, kind, 5, 10, 20) if kind == "video" else MediaFile(path, kind))
    return result


async def test_single_video_with_button(tg: FakeTelegram, tmp_path):
    from bot.keyboards import video_kb

    sent = await send_media(tg.bot, 1, files(tmp_path, "video"), "cap", video_kb("uz"))
    [call] = tg.calls
    assert isinstance(call, SendVideo) and isinstance(call.video, FSInputFile)
    assert call.caption == "cap" and call.reply_markup is not None
    assert sent == [SentItem("video", "file-1", 5, 10, 20, "uniq-1")]  # file_unique_id: qo'shiq keshi kaliti


async def test_single_photo_has_no_button(tg: FakeTelegram, tmp_path):
    from bot.keyboards import video_kb

    sent = await send_media(tg.bot, 1, files(tmp_path, "photo"), None, video_kb("uz"))
    [call] = tg.calls
    assert isinstance(call, SendPhoto) and call.reply_markup is None
    assert sent == [SentItem("photo", "file-1")]


async def test_album_chunks_and_caption_once(tg: FakeTelegram, tmp_path):
    items = files(tmp_path, *(["photo"] * 11), "video", "animation", "document")
    sent = await send_media(tg.bot, 1, items, "cap")
    assert [type(c) for c in tg.calls] == [SendMediaGroup, SendMediaGroup, SendAnimation, SendDocument]
    first, second = tg.calls[:2]
    assert len(first.media) == 10 and len(second.media) == 2
    assert [m.caption for m in first.media] == ["cap"] + [None] * 9
    assert all(m.caption is None for m in second.media)
    assert tg.calls[2].caption is None
    assert [s.kind for s in sent] == ["photo"] * 11 + ["video", "animation", "document"]


async def test_lonely_last_item_is_sent_alone(tg: FakeTelegram, tmp_path):
    await send_media(tg.bot, 1, files(tmp_path, *(["photo"] * 11)), "cap")
    assert [type(c) for c in tg.calls] == [SendMediaGroup, SendPhoto]  # albomda kamida 2 ta bo'lishi kerak


async def test_cached_items_sent_by_file_id(tg: FakeTelegram):
    items = [SentItem("video", "old-1", 5, 10, 20), SentItem("photo", "old-2")]
    await send_media(tg.bot, 1, items, "cap")
    [group] = tg.calls
    assert [m.media for m in group.media] == ["old-1", "old-2"]
    assert SentItem.from_dict(items[0].to_dict()) == items[0]


def remote(*kinds):
    return [RemoteFile(f"https://x.fbcdn.net/{n}.{'mp4' if k == 'video' else 'jpg'}", k) for n, k in enumerate(kinds)]


async def test_remote_files_are_sent_by_link(tg: FakeTelegram):
    sent = await send_media(tg.bot, 1, remote("video"), "cap", localize=None)
    [call] = tg.calls
    assert isinstance(call, SendVideo) and call.video == "https://x.fbcdn.net/0.mp4"
    assert [s.kind for s in sent] == ["video"]


async def test_link_refused_then_uploaded(tg: FakeTelegram, tmp_path):
    tg.session.reject_file_ids = True  # Telegram manzildan faylni ololmadi
    asked = []

    async def localize(items):
        asked.append(len(items))
        return files(tmp_path, *[i.kind for i in items])

    sent = await send_media(tg.bot, 1, remote("photo", "photo"), "cap", localize=localize)
    assert asked == [2]
    assert [type(c) for c in tg.calls] == [SendMediaGroup, SendMediaGroup]
    assert all(isinstance(m.media, FSInputFile) for m in tg.calls[1].media)
    assert tg.calls[1].media[0].caption == "cap"
    assert len(sent) == 2


async def test_only_refused_album_is_uploaded_again(tg: FakeTelegram, tmp_path):
    tg.session.reject_file_ids = True
    asked = []

    async def localize(items):
        asked.append(len(items))
        return files(tmp_path, *[i.kind for i in items])

    items = files(tmp_path, *["photo"] * 10) + remote("photo", "video")
    await send_media(tg.bot, 1, items, "cap", localize=localize)
    assert asked == [2]  # birinchi albom (10 ta) qayta yuborilmadi
    assert [len(c.media) for c in tg.calls] == [10, 2, 2]


async def test_link_refused_without_fallback_raises(tg: FakeTelegram):
    tg.session.reject_file_ids = True
    with pytest.raises(TelegramBadRequest):
        await send_media(tg.bot, 1, remote("photo"), None)
