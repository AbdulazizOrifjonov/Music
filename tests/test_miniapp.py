"""🛡 Admin Mini App: initData imzo tekshiruvi, API ruxsatlari va WebApp tugmalari testlari."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from aiogram import Dispatcher
from aiogram.methods import SendMessage, SetChatMenuButton
from aiogram.types import ReplyKeyboardMarkup
from aiohttp.test_utils import TestClient, TestServer

from bot.handlers.common import miniapp_url
from bot.main import create_web_app
from bot.miniapp import verify_init_data
from tests.conftest import TOKEN, USER_ID
from tests.test_flow import choose


def _make_init_data(user: dict[str, object], bot_token: str = TOKEN, auth_date: int | None = None) -> str:
    fields = {
        "auth_date": str(auth_date if auth_date is not None else int(time.time())),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(user, separators=(",", ":")),
    }
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def test_verify_init_data_checks_hmac_and_expiry():
    now = 1_700_000_000
    signed = _make_init_data({"id": 1594150529, "first_name": "Boss"}, auth_date=now - 30)
    assert verify_init_data(signed, TOKEN, now=now) == {"id": 1594150529, "first_name": "Boss"}
    assert verify_init_data(signed, "99999:WrongTokenValueForTestingOnly000", now=now) is None
    assert verify_init_data(signed.replace("Boss", "Fake"), TOKEN, now=now) is None
    assert verify_init_data(_make_init_data({"id": 1594150529}, auth_date=now - 90_000), TOKEN, now=now) is None
    assert verify_init_data("", TOKEN, now=now) is None


async def test_miniapp_api_auth_stats_logs_and_admin_management(tg, db, tmp_path):
    tg.settings.admin_ids = (1594150529, 7307638835)
    log_path = tmp_path / "bot.log"
    log_path.write_text(
        f"2026-12-15 08:00:00,123 ERROR bot.services.downloader: token {TOKEN} leaked here\n"
        "2026-12-15 08:01:00,456 WARNING bot: GEMINI_API_KEY yo'q\n",
        encoding="utf-8",
    )
    tg.settings.log_file = log_path
    await db.get_or_create_user(USER_ID, "Asia/Tashkent")
    await db.set_lang(USER_ID, "uz")
    await db.touch_user(USER_ID)
    await db.log_event(USER_ID, "download", "instagram")
    await db.log_event(USER_ID, "audio")

    dp = Dispatcher()
    app, _ = create_web_app(dp, tg.bot, settings=tg.settings, db=db, downloader=tg.downloader)

    async with TestClient(TestServer(app)) as client:
        page = await client.get("/miniapp")
        assert page.status == 200
        html_text = await page.text()
        assert "MusicFinder" in html_text and "Ilovalar va funksiyalar" in html_text

        # Imzosiz va admin bo'lmagan so'rovlar rad etiladi
        assert (await client.get("/miniapp/api/data")).status == 401
        non_admin_hdr = {"X-Telegram-Init-Data": _make_init_data({"id": USER_ID, "first_name": "User"})}
        assert (await client.get("/miniapp/api/data", headers=non_admin_hdr)).status == 403

        # Super-admin ma'lumotlari + loglarda token yashirilishi
        owner_hdr = {"X-Telegram-Init-Data": _make_init_data({"id": 1594150529, "first_name": "Super"})}
        resp = await client.get("/miniapp/api/data", headers=owner_hdr)
        assert resp.status == 200
        data = await resp.json()
        assert data["viewer"]["is_owner"] is True
        assert data["admins"]["owners"] == [1594150529, 7307638835]
        assert data["stats"]["by_site"] == [["instagram", 1]]
        assert data["stats"]["music_counts"] == {"audio": 1}
        assert len(data["daily"]) == 14
        assert data["daily"][-1]["active"] >= 1
        assert data["daily"][-1]["downloads"] == 1
        assert data["daily"][-1]["music"] == 1
        assert len(data["recent_users"]) == 1
        assert all(TOKEN not in entry["message"] for entry in data["logs"])
        assert any("[HIDDEN]" in entry["message"] for entry in data["logs"])

        # Super-admin yangi admin (4004) qo'shadi
        await db.get_or_create_user(4004, "Asia/Tashkent")
        await db.set_lang(4004, "en")
        added = await client.post("/miniapp/api/admins", headers=owner_hdr, json={"user_id": 4004})
        assert added.status == 200
        assert (await added.json())["admins"]["extras"] == [4004]
        assert any(isinstance(c, SendMessage) and c.chat_id == 4004 for c in tg.calls)

        # Tayinlangan admin (4004) ko'ra oladi, lekin boshqalarni o'zgartira olmaydi
        sub_hdr = {"X-Telegram-Init-Data": _make_init_data({"id": 4004, "first_name": "Sub"})}
        sub_data = await client.get("/miniapp/api/data", headers=sub_hdr)
        assert sub_data.status == 200 and (await sub_data.json())["viewer"]["is_owner"] is False
        assert (await client.post("/miniapp/api/admins", headers=sub_hdr, json={"user_id": 5005})).status == 403
        assert (await client.delete("/miniapp/api/admins/4004", headers=sub_hdr)).status == 403

        # Super-admin o'zini/boshqa super-adminni o'chirolmaydi, lekin 4004 ni o'chiradi
        assert (await client.delete("/miniapp/api/admins/7307638835", headers=owner_hdr)).status == 403
        removed = await client.delete("/miniapp/api/admins/4004", headers=owner_hdr)
        assert removed.status == 200 and (await removed.json())["admins"]["extras"] == []


async def test_miniapp_url_and_webapp_buttons(tg, monkeypatch):
    assert miniapp_url({}) is None
    assert miniapp_url({"RENDER_EXTERNAL_URL": "http://localhost:8000"}) is None
    assert miniapp_url({"RENDER_EXTERNAL_URL": "https://musicfinder.onrender.com/"}) == (
        "https://musicfinder.onrender.com/miniapp"
    )

    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://musicfinder.onrender.com")
    tg.settings.admin_id = USER_ID
    await choose(tg, "uz")
    shortcut = next(c for c in reversed(tg.calls) if isinstance(c, SendMessage))
    assert isinstance(shortcut.reply_markup, ReplyKeyboardMarkup)
    assert shortcut.reply_markup.keyboard[0][0].text == "📊 Dashboard"
    assert shortcut.reply_markup.keyboard[0][0].web_app.url == "https://musicfinder.onrender.com/miniapp"
    assert any(
        isinstance(c, SetChatMenuButton)
        and getattr(c.menu_button, "web_app", None) is not None
        and c.menu_button.web_app.url == "https://musicfinder.onrender.com/miniapp"
        for c in tg.calls
    )

    await tg.send("/admin")
    [panel] = [c for c in tg.calls if isinstance(c, SendMessage)]
    assert isinstance(panel.reply_markup, ReplyKeyboardMarkup)
    assert panel.reply_markup.keyboard[0][0].web_app.url == "https://musicfinder.onrender.com/miniapp"

    await tg.send("/settings")
    [st] = [c for c in tg.calls if isinstance(c, SendMessage)]
    assert any(
        b.web_app and b.web_app.url == "https://musicfinder.onrender.com/miniapp"
        for row in st.reply_markup.inline_keyboard for b in row
    )
