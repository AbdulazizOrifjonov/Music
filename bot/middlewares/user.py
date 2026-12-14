"""Har bir xabar va tugma bosilishidan oldin: foydalanuvchini bazadan olish (til, ban, menyu)."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Message, TelegramObject, User

from bot.config import Settings
from bot.db import Database, UserRecord
from bot.keyboards import MENU_VERSION, no_menu
from bot.services.links import check_link, find_links
from bot.texts import t

logger = logging.getLogger(__name__)


class UserMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        # Guruhda bot faqat ruxsat etilgan saytlarning linkiga javob beradi (egasining qarori, 2026-12-10):
        # oddiy gaplar, ovozli xabarlar, buyruqlar va boshqa linklarga aralashmaydi.
        private = not isinstance(event, Message) or event.chat.type == ChatType.PRIVATE
        if not private and not (event.chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) and has_site_link(event)):
            return None

        tg_user: User | None = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot:
            return None

        db: Database = data["db"]
        settings: Settings = data["settings"]
        user = await db.get_or_create_user(tg_user.id, settings.default_tz, MENU_VERSION)
        if user.is_banned:
            return None
        now = time.time()
        if now - user.last_seen >= 60:
            await db.touch_user(user.id, now)
            user.last_seen = now
        if isinstance(event, Message) and private and user.lang and user.menu < MENU_VERSION:
            await refresh_menu(event, user, db)

        data["user"] = user
        data["lang"] = user.lang  # None bo'lsa — hali til tanlamagan
        return await handler(event, data)


def has_site_link(message: Message) -> bool:
    """Xabarda ruxsat etilgan saytning (Instagram, YouTube, TikTok...) linki bormi."""
    return any(check_link(raw).site is not None for raw in find_links(message.text or message.caption))


async def refresh_menu(message: Message, user: UserRecord, db: Database) -> None:
    """Foydalanuvchida eski pastki menyu turibdi: uni bir marta olib tashlaymiz va nima qilishni aytamiz.

    Telegram oxirgi yuborilgan pastki tugmalarni bot o'zi olib tashlamaguncha saqlab turadi.
    """
    try:
        await message.answer(t(user.lang, "menu_updated"), reply_markup=no_menu())
    except TelegramAPIError as exc:  # yuborilmasa — keyingi xabarda yana urinamiz, asosiy ish to'xtamaydi
        logger.warning("Yangi menyuni yuborib bo'lmadi: %r", exc)
        return
    await db.set_menu(user.id, MENU_VERSION)
    user.menu = MENU_VERSION
