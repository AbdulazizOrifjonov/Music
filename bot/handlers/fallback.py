"""Hech bir bo'limga tushmagan xabar va tugmalar. Bu router DOIM eng oxirida turadi."""

from __future__ import annotations

from aiogram import Router
from aiogram.types import CallbackQuery, Message

from bot.keyboards import lang_kb, no_menu
from bot.texts import t

router = Router(name="fallback")


@router.message()
async def unknown_message(message: Message, lang: str | None) -> None:
    if lang is None:
        await message.answer(t(None, "choose_lang"), reply_markup=lang_kb())
        return
    await message.answer(t(lang, "unknown"), reply_markup=no_menu())


@router.callback_query()
async def stale_button(callback: CallbackQuery, lang: str | None) -> None:
    # Tugma bosilganda doim javob qaytadi, aks holda Telegram'da soat belgisi aylanib turadi.
    await callback.answer(t(lang, "button_expired"), show_alert=True)
