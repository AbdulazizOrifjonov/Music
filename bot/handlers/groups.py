"""Guruh: bot guruhga qo'shilganda nima qila olishini aytadi.

Guruhda bot faqat Instagram, YouTube, TikTok, Pinterest, Facebook linklariga javob beradi (middlewares/user.py).
Buning uchun bot guruhdagi xabarlarni ko'rishi kerak: BotFather'da Group Privacy o'chirilgan bo'lsin
yoki bot guruhda admin bo'lsin. Ko'ra olmasa — salomida shuni aytadi.
"""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import ChatMemberUpdated

from bot.db import Database
from bot.texts import t

logger = logging.getLogger(__name__)
router = Router(name="groups")

INSIDE = ("member", "administrator")


@router.my_chat_member(F.chat.type.in_({"group", "supergroup"}))
async def on_added_to_group(event: ChatMemberUpdated, bot: Bot, db: Database) -> None:
    old, new = event.old_chat_member.status, event.new_chat_member.status
    if new not in INSIDE or old in INSIDE:  # faqat endi qo'shilganda (admin qilinganda qayta salomlashmaydi)
        return
    adder = await db.get_user(event.from_user.id) if event.from_user else None
    lang = adder.lang if adder else None
    me = await bot.me()
    text = t(lang, "group_hello")
    if not me.can_read_all_group_messages and new != "administrator":
        text = f"{text}\n\n{t(lang, 'group_need_admin')}"
    logger.info("Bot guruhga qo'shildi (id %d), linklarni ko'ra oladimi: %s", event.chat.id,
                "ha" if me.can_read_all_group_messages or new == "administrator" else "yo'q (admin qilinmagan)")
    try:
        await bot.send_message(event.chat.id, text)
    except TelegramAPIError as exc:
        logger.info("Guruhga salom yuborilmadi: %r", exc)
