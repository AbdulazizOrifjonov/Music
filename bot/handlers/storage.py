"""Ombor kanali: bot kanalga admin qilinganda kanal ID si logga yoziladi (.env ga STORAGE_CHAT_ID qilib yozish uchun)."""

from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import ChatMemberUpdated

logger = logging.getLogger(__name__)
router = Router(name="storage")


@router.my_chat_member(F.chat.type == "channel")
async def on_channel_admin(event: ChatMemberUpdated) -> None:
    if event.new_chat_member.status != "administrator":
        return
    logger.info("Bot kanalga admin qilindi: «%s». Ombor kanali qilish uchun .env ga shu qatorni yozing va botni "
                "qayta yoqing: STORAGE_CHAT_ID=%d", event.chat.title, event.chat.id)
