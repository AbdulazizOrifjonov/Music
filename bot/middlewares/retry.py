"""Telegram "sekinroq" desa (429, flood control): aytilgan vaqt kutib, so'rovni bir marta qayta yuboradi.

Telegram chegarasi: bitta chatga ~1 xabar/soniya, hammaga ~30 xabar/soniya. Ko'p foydalanuvchi bir vaqtda
yozganda xato o'rniga javob biroz kechroq keladi.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from aiogram import Bot
from aiogram.client.session.middlewares.base import BaseRequestMiddleware, NextRequestMiddlewareType
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import TelegramMethod

logger = logging.getLogger(__name__)

MAX_WAIT = 30  # soniya: Telegram bundan uzoq kutishni aytsa, kutmaymiz (foydalanuvchi baribir ketib qoladi)


class RetryAfter(BaseRequestMiddleware):
    async def __call__(self, make_request: NextRequestMiddlewareType[Any], bot: Bot,
                       method: TelegramMethod[Any]) -> Any:
        try:
            return await make_request(bot, method)
        except TelegramRetryAfter as exc:
            if exc.retry_after > MAX_WAIT:
                raise
            logger.warning("Telegram: sekinroq (%s, %d s kutaman)", type(method).__name__, exc.retry_after)
            await asyncio.sleep(exc.retry_after)
            return await make_request(bot, method)
