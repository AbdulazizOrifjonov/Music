"""Admin Mini App HTTP sahifasi va autentifikatsiya qilingan API nuqtalari."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import time
from collections import deque
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiohttp import web

from bot.config import Settings
from bot.db import Database
from bot.handlers.common import clear_admin_commands, miniapp_url, sync_admin_commands
from bot.keyboards import admin_reply_kb
from bot.services.downloader import Downloader
from bot.texts import t

logger = logging.getLogger(__name__)

MINIAPP_PATH = "/miniapp"
HTML_FILE = Path(__file__).with_name("index.html")
MAX_INIT_AGE = 86_400  # 24 soat: eskirgan initData qabul qilinmaydi
_SECRET_RE = re.compile(
    r"\b\d{5,}:[A-Za-z0-9_-]{20,}\b|"
    r"(?:bot_token|api_key|cookies?_text|sessionid|csrftoken|password|secret)=[^\s&;\"']+",
    re.IGNORECASE,
)
_LOG_LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+\s+(ERROR|WARNING|INFO)\s+([^:]+):\s*(.*)$")


def verify_init_data(
    init_data: str,
    bot_token: str,
    max_age: int = MAX_INIT_AGE,
    now: float | None = None,
) -> dict[str, Any] | None:
    """Telegram WebApp initData imzosini HMAC-SHA256 bilan tekshiradi.

    Imzo to'g'ri va muddati o'tmagan bo'lsa foydalanuvchi lug'atini (user) qaytaradi, aks holda None.
    """
    raw = (init_data or "").strip()
    if not raw or not bot_token:
        return None
    pairs = parse_qsl(raw, keep_blank_values=True)
    data = dict(pairs)
    received_hash = data.pop("hash", "")
    if not re.fullmatch(r"[0-9a-f]{64}", received_hash):
        return None
    try:
        auth_date = int(data.get("auth_date", ""))
    except ValueError:
        return None
    current = time.time() if now is None else now
    if auth_date > current + 60 or current - auth_date > max_age:
        return None
    check_string = "\n".join(f"{k}={v}" for k, v in sorted((k, v) for k, v in pairs if k != "hash"))
    secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        return None
    try:
        user = json.loads(data.get("user", "{}"))
    except ValueError:
        return None
    if not isinstance(user, dict) or not isinstance(user.get("id"), int) or isinstance(user.get("id"), bool):
        return None
    return user


def _redact(text: str) -> str:
    return _SECRET_RE.sub("[HIDDEN]", text)


def _read_recent_logs(log_file: Path, limit: int = 45) -> list[dict[str, str]]:
    """Log faylning oxirgi qatorlarini maxfiy ma'lumotlarsiz o'qiydi."""
    if not log_file.is_file():
        return []
    try:
        size = log_file.stat().st_size
        with log_file.open("rb") as fh:
            if size > 65_536:
                fh.seek(-65_536, os.SEEK_END)
            chunk = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    tail = deque(chunk.splitlines(), maxlen=limit * 2)
    entries: list[dict[str, str]] = []
    for line in reversed(tail):
        clean = _redact(line.strip())
        if not clean:
            continue
        match = _LOG_LINE_RE.match(clean)
        if match:
            entries.append({
                "time": match.group(1),
                "level": match.group(2),
                "logger": match.group(3),
                "message": match.group(4)[:300],
            })
        elif entries:
            entries[-1]["message"] = f"{clean[:150]} | {entries[-1]['message']}"[:300]
        if len(entries) >= limit:
            break
    return entries


async def _dashboard_payload(
    viewer: dict[str, Any],
    settings: Settings,
    db: Database,
    bot: Bot,
    downloader: Downloader | None,
) -> dict[str, Any]:
    uid = int(viewer["id"])
    owners = list(settings.owner_ids)
    extras = [a for a in await db.list_admins() if a not in settings.owner_ids]
    stats = asdict(await db.get_stats())
    stats["total_admins"] = len(owners) + len(extras)
    bot_username = ""
    with suppress(Exception):
        me = await bot.me()
        bot_username = me.username or ""
    yt_cookie = bool(
        (downloader and downloader.youtube_cookies and downloader.youtube_cookies.is_file())
        or settings.youtube_cookies_text
        or (settings.youtube_cookies and settings.youtube_cookies.is_file())
    )
    ig_cookie = bool(
        (downloader and downloader.instagram_cookies and downloader.instagram_cookies.is_file())
        or settings.instagram_cookies_text
        or (settings.instagram_cookies and settings.instagram_cookies.is_file())
    )
    return {
        "viewer": {
            "id": uid,
            "first_name": str(viewer.get("first_name") or ""),
            "username": str(viewer.get("username") or ""),
            "is_owner": uid in settings.owner_ids,
        },
        "bot": {"username": bot_username},
        "stats": stats,
        "daily": await db.daily_stats(14),
        "admins": {"owners": owners, "extras": extras},
        "recent_users": await db.recent_users(15),
        "system": {
            "max_file_mb": settings.max_file_mb,
            "max_parallel": settings.max_parallel,
            "prefetch_count": settings.prefetch_count,
            "local_bot_api": bool(settings.telegram_api_url),
            "storage_chat_set": settings.storage_chat_id is not None,
            "youtube_cookies": yt_cookie,
            "instagram_cookies": ig_cookie,
            "gemini_enabled": bool(settings.gemini_api_key and settings.gemini_model),
            "audd_enabled": bool(settings.audd_api_key),
        },
        "logs": _read_recent_logs(settings.log_file),
        "server_time": int(time.time()),
    }


def register_miniapp_routes(
    app: web.Application,
    settings: Settings,
    db: Database,
    bot: Bot,
    downloader: Downloader | None = None,
) -> None:
    """Mini App HTML sahifasi va JSON API yo'llarini aiohttp serveriga ulaydi."""
    token = settings.bot_token.get_secret_value()

    async def _require_admin(request: web.Request, *, owner_only: bool = False) -> dict[str, Any]:
        init_data = request.headers.get("X-Telegram-Init-Data", "")
        viewer = verify_init_data(init_data, token)
        if viewer is None:
            raise web.HTTPUnauthorized(
                text=json.dumps({"error": "invalid_init_data"}),
                content_type="application/json",
            )
        uid = int(viewer["id"])
        if not await db.is_admin(uid, settings.owner_ids):
            raise web.HTTPForbidden(
                text=json.dumps({"error": "not_admin"}),
                content_type="application/json",
            )
        if owner_only and uid not in settings.owner_ids:
            raise web.HTTPForbidden(
                text=json.dumps({"error": "owner_only"}),
                content_type="application/json",
            )
        return viewer

    async def index(_request: web.Request) -> web.Response:
        if not HTML_FILE.is_file():
            raise web.HTTPNotFound(text="Mini App sahifasi topilmadi")
        html_text = HTML_FILE.read_text(encoding="utf-8")
        return web.Response(
            text=html_text,
            content_type="text/html",
            charset="utf-8",
            headers={"Cache-Control": "no-store"},
        )

    async def get_data(request: web.Request) -> web.Response:
        viewer = await _require_admin(request)
        return web.json_response(await _dashboard_payload(viewer, settings, db, bot, downloader))

    async def add_admin(request: web.Request) -> web.Response:
        viewer = await _require_admin(request, owner_only=True)
        try:
            body = await request.json()
        except ValueError:
            return web.json_response({"error": "bad_json"}, status=400)
        raw_id = str((body or {}).get("user_id", "")).strip()
        if not raw_id.isdigit() or int(raw_id) <= 0:
            return web.json_response({"error": "invalid_user_id"}, status=400)
        target_id = int(raw_id)
        if target_id in settings.owner_ids:
            return web.json_response({"error": "already_owner"}, status=409)
        added = await db.add_admin(target_id, int(viewer["id"]))
        if not added:
            return web.json_response({"error": "already_admin"}, status=409)
        target_user = await db.get_user(target_id)
        target_lang = target_user.lang if target_user else None
        await sync_admin_commands(bot, target_id, target_lang)
        mini = miniapp_url()
        with suppress(TelegramAPIError):
            await bot.send_message(
                target_id, t(target_lang, "adm_granted"),
                reply_markup=admin_reply_kb(target_lang, mini) if mini else None,
            )
        payload = await _dashboard_payload(viewer, settings, db, bot, downloader)
        payload["notice"] = f"added:{target_id}"
        return web.json_response(payload)

    async def remove_admin(request: web.Request) -> web.Response:
        viewer = await _require_admin(request, owner_only=True)
        raw_uid = request.match_info.get("user_id", "")
        if not raw_uid.isdigit() or int(raw_uid) <= 0:
            return web.json_response({"error": "invalid_user_id"}, status=400)
        target_id = int(raw_uid)
        if target_id in settings.owner_ids:
            return web.json_response({"error": "cannot_remove_owner"}, status=403)
        if await db.remove_admin(target_id):
            await clear_admin_commands(bot, target_id)
        payload = await _dashboard_payload(viewer, settings, db, bot, downloader)
        payload["notice"] = f"removed:{target_id}"
        return web.json_response(payload)

    app.router.add_get(MINIAPP_PATH, index)
    app.router.add_get(f"{MINIAPP_PATH}/", index)
    app.router.add_get(f"{MINIAPP_PATH}/api/data", get_data)
    app.router.add_post(f"{MINIAPP_PATH}/api/admins", add_admin)
    app.router.add_delete(rf"{MINIAPP_PATH}/api/admins/{{user_id:\d+}}", remove_admin)
