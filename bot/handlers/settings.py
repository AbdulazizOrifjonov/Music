"""⚙️ Sozlamalar: tilni o'zgartirish."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.db import UserRecord
from bot.keyboards import NavCb, lang_kb, settings_kb
from bot.texts import t, variants

router = Router(name="settings")


@router.message(Command("settings"))
@router.message(F.text.in_(variants("btn_settings")))  # eski menyu tugmasi
async def open_settings(message: Message, user: UserRecord, state: FSMContext) -> None:
    await state.clear()
    text = t(user.lang, "settings_title", lang_name=t(user.lang, "lang_name"))
    await message.answer(text, reply_markup=settings_kb(user.lang))


@router.callback_query(NavCb.filter(F.action == "lang"))
async def ask_lang(callback: CallbackQuery, lang: str | None) -> None:
    await callback.answer()
    if isinstance(callback.message, Message):
        await callback.message.edit_text(t(lang, "choose_lang"), reply_markup=lang_kb(lang, with_back=True))
