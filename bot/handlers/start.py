"""/start, til tanlash, yordam va /id."""

from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Settings
from bot.db import Database, UserRecord
from bot.handlers.common import close_window, miniapp_url, sync_admin_commands
from bot.keyboards import LangCb, admin_reply_kb, admin_shortcut_kb, lang_kb, no_menu
from bot.texts import DEFAULT_LANG, LANGS, t, variants

router = Router(name="start")


@router.message(CommandStart())
async def cmd_start(
    message: Message, user: UserRecord, lang: str | None, db: Database, settings: Settings, bot: Bot, state: FSMContext,
) -> None:
    await state.clear()  # boshlangan har qanday ish bekor qilinadi
    if lang is None:
        await message.answer(t(None, "choose_lang"), reply_markup=lang_kb())
        return
    await message.answer(t(lang, "welcome"), reply_markup=no_menu())
    if await db.is_admin(user.id, settings.owner_ids):
        await sync_admin_commands(bot, user.id, lang)
        if miniapp := miniapp_url():
            await message.answer(t(lang, "adm_dash_card"), reply_markup=admin_reply_kb(lang, miniapp))
        else:
            await message.answer(t(lang, "adm_btn_open"), reply_markup=admin_shortcut_kb(lang))


@router.callback_query(LangCb.filter())
async def on_lang_chosen(
    callback: CallbackQuery, callback_data: LangCb, user: UserRecord, db: Database, settings: Settings, bot: Bot
) -> None:
    code = callback_data.code if callback_data.code in LANGS else DEFAULT_LANG
    first_time = user.lang is None
    await db.set_lang(user.id, code)
    await callback.answer()
    await close_window(callback)
    text = t(code, "welcome") if first_time else t(code, "lang_changed")
    await bot.send_message(user.id, text, reply_markup=no_menu())
    if await db.is_admin(user.id, settings.owner_ids):
        await sync_admin_commands(bot, user.id, code)
        if miniapp := miniapp_url():
            await bot.send_message(user.id, t(code, "adm_dash_card"), reply_markup=admin_reply_kb(code, miniapp))
        else:
            await bot.send_message(user.id, t(code, "adm_btn_open"), reply_markup=admin_shortcut_kb(code))


@router.message(F.text.in_(variants("old_btn_reminders")))
async def old_menu_button(message: Message, lang: str | None, state: FSMContext) -> None:
    """Eski menyudagi "⏰ Eslatmalarim" bosildi: eslatmalar ham, pastki menyu ham yo'q."""
    await state.clear()
    await message.answer(t(lang, "menu_updated"), reply_markup=no_menu())


@router.message(Command("help"))
@router.message(F.text.in_(variants("btn_help")))
async def show_help(message: Message, lang: str | None, state: FSMContext) -> None:
    await state.clear()
    await message.answer(t(lang, "help"), reply_markup=no_menu())


@router.message(Command("id"))
async def show_id(message: Message, user: UserRecord, lang: str | None) -> None:
    await message.answer(t(lang, "your_id", id=user.id))
