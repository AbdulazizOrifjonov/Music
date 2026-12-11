"""Kutilmagan xatolarni ushlash: logga yoziladi, foydalanuvchiga sodda xabar boradi.

Bitta xato butun botni to'xtatmaydi: aiogram keyingi xabarlarni ishlashda davom etadi.
"""

from __future__ import annotations

import logging
from contextlib import suppress

from aiogram import Bot
from aiogram.types import ErrorEvent

from bot.db import Database
from bot.texts import t

logger = logging.getLogger(__name__)


async def on_error(event: ErrorEvent, bot: Bot, db: Database) -> bool:
    logger.error("Ishlov berishda xato: %r", event.exception, exc_info=event.exception)

    update = event.update
    user_id: int | None = None
    if update.callback_query is not None:
        user_id = update.callback_query.from_user.id
        with suppress(Exception):
            await bot.answer_callback_query(update.callback_query.id)
    elif update.message is not None and update.message.from_user is not None:
        user_id = update.message.from_user.id

    if user_id is not None:
        # Xabar yuborib bo'lmasa (masalan, foydalanuvchi botni bloklagan) — jim o'tamiz.
        with suppress(Exception):
            user = await db.get_user(user_id)
            await bot.send_message(user_id, t(user.lang if user else None, "error"))
    return True
