"""Hamma bo'limlar uchun umumiy narsalar: "❌ Bekor qilish" / "⬅️ Orqaga" tugmasi, holat xabarlari, ish hisobi."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from contextlib import suppress

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    BotCommand, BotCommandScopeChat, CallbackQuery, MenuButtonDefault, MenuButtonWebApp, Message, WebAppInfo,
)

from bot.db import Database
from bot.keyboards import NavCb
from bot.services.limits import Turn, UserLimits
from bot.texts import t

logger = logging.getLogger(__name__)

router = Router(name="common")


async def close_window(callback: CallbackQuery) -> None:
    """Tugmali oynani (xabarni) o'chiradi. O'chmasa — tugmalarini olib tashlaydi."""
    if not isinstance(callback.message, Message):
        return
    try:
        await callback.message.delete()
    except TelegramBadRequest:
        # 48 soatdan eski xabarni o'chirib bo'lmaydi.
        with suppress(TelegramBadRequest):
            await callback.message.edit_reply_markup(reply_markup=None)


async def bot_name(bot: Bot) -> str:
    """"@MFounders_bot" — fayllar ostidagi yozuv uchun. Telegram'dan bir marta so'raladi (aiogram eslab qoladi)."""
    me = await bot.me()
    return f"@{me.username}"


async def delete_quietly(message: Message | None) -> None:
    """Holat xabarini o'chiradi (o'chmasa — e'tibor bermaydi)."""
    if message is not None:
        with suppress(TelegramBadRequest):
            await message.delete()


async def take_turn(
    limits: UserLimits, user_id: int, lang: str | None, *,
    message: Message | None = None, callback: CallbackQuery | None = None,
) -> Turn | None:
    """Ishni foydalanuvchi hisobiga yozadi. None — ishlari juda ko'p (odamga aytildi), ishni boshlamang.

    Navbat yo'q: ish darhol boshlanadi, oldingi ishlarni kutmaydi ("2-o'rin" kabi sanoq ham yo'q).
    Qaytgan narsa bilan `async with`. Tugma bosilgan bo'lsa, uning soati darhol to'xtaydi.
    """
    turn = limits.join(user_id)
    if turn is None:
        text = t(lang, "too_many_queued")
        if callback is not None:
            await callback.answer(text, show_alert=True)
        elif message is not None:
            await message.answer(text)
        return None
    if callback is not None:
        try:
            await callback.answer()
        except BaseException:
            turn.leave()
            raise
    return turn


# ---------------------------------------------------------------- ko'p bosish = bitta natija

# Natija kelgandan keyin shuncha soniya ichida qayta bosilsa — yuborilmaydi ("ikki marta tegish").
# Undan keyin so'ralsa — yana yuboriladi (egasining talabi): Telegram'dagi nusxadan, darhol.
RESEND_AFTER = 30


def _sent_key(chat_id: int, what: str, ref: str) -> str:
    return f"sent|{chat_id}|{what}|{ref}"


async def remember_sent(db: Database, chat_id: int, what: str, ref: str | None, message_id: int | None) -> None:
    """Shu chatga nima yuborilganini eslab qoladi (masalan, what="a" — qo'shiq, ref — YouTube ID)."""
    if ref and message_id:
        await db.set_result(_sent_key(chat_id, what, ref), {"m": message_id})


async def sent_recently(db: Database, chat_id: int, what: str, ref: str | None) -> bool:
    """Shu narsa bu chatga hozirgina (RESEND_AFTER soniya ichida) yuborilganmi."""
    if not ref:
        return False
    row = await db.get_result(_sent_key(chat_id, what, ref))
    return row is not None and row[1] < RESEND_AFTER


async def record_usage(db: Database, user_id: int, kind: str, site: str | None = None) -> None:
    """Statistika yozadi; kutilmagan DB xatosi asosiy javobga xalaqit bermasin."""
    try:
        await db.log_event(user_id, kind, site)
    except Exception as exc:  # noqa: BLE001
        logger.debug("Statistika yozilmadi: %r", exc)


def public_commands(lang: str | None) -> list[BotCommand]:
    """Hamma foydalanuvchilar ko'radigan '/' buyruqlar ro'yxati."""
    return [
        BotCommand(command="start", description=t(lang, "cmd_start")),
        BotCommand(command="help", description=t(lang, "cmd_help")),
        BotCommand(command="settings", description=t(lang, "cmd_settings")),
    ]


async def sync_admin_commands(bot: Bot, user_id: int, lang: str | None = None) -> None:
    """Adminning shaxsiy chat menyusiga /admin va Dashboard WebApp tugmasini o'rnatadi."""
    commands = [*public_commands(lang), BotCommand(command="admin", description=t(lang, "cmd_admin"))]
    with suppress(TelegramAPIError):
        await bot.set_my_commands(commands, scope=BotCommandScopeChat(chat_id=user_id))
    if miniapp := miniapp_url():
        with suppress(TelegramAPIError):
            await bot.set_chat_menu_button(
                chat_id=user_id,
                menu_button=MenuButtonWebApp(text=t(lang, "adm_btn_miniapp"), web_app=WebAppInfo(url=miniapp)),
            )


async def clear_admin_commands(bot: Bot, user_id: int) -> None:
    """Adminlikdan olinganda shaxsiy menyudagi /admin va Dashboard tugmasini olib tashlaydi."""
    with suppress(TelegramAPIError):
        await bot.delete_my_commands(scope=BotCommandScopeChat(chat_id=user_id))
    with suppress(TelegramAPIError):
        await bot.set_chat_menu_button(chat_id=user_id, menu_button=MenuButtonDefault())


def miniapp_url(env: Mapping[str, str] | None = None) -> str | None:
    """Telegram Mini App uchun HTTPS manzil (masalan, Render'da) yoki None."""
    source = os.environ if env is None else env
    raw = (source.get("WEBHOOK_URL") or source.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if raw.startswith("https://"):
        return f"{raw}/miniapp"
    return None


@router.callback_query(NavCb.filter(F.action == "close"))
async def on_close(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()  # masalan, "qo'shiq so'zlarini kutyapman" holati bekor bo'ladi
    await callback.answer()
    await close_window(callback)
