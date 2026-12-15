"""Barcha tugmalar shu yerda."""

from __future__ import annotations


from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove, WebAppInfo,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.services.links import google_search_url, youtube_search_url
from bot.texts import t


class LangCb(CallbackData, prefix="lang"):
    code: str


class NavCb(CallbackData, prefix="nav"):
    action: str  # "lang" — tilni o'zgartirish, "close" — oynani yopish


class AdminCb(CallbackData, prefix="adm"):
    action: str  # "stats" | "admins" | "add" | "del"
    user_id: int = 0


class SongCb(CallbackData, prefix="song"):
    """"🎵 Qo'shiqni yuklab olish": yuklangan video ostida. Qo'shiq topiladi va kartochkasi (1–10) chiqadi."""


class MediaCb(CallbackData, prefix="m"):
    """Foydalanuvchi yuborgan narsa bilan nima qilish. Faylning o'zi tugma javob bergan xabarda turadi."""

    action: str  # "audio" — ovozini ajratish (bot yuborgan video ostida ham), "lyrics" — matndan qidirish, "help"


class TrackCb(CallbackData, prefix="tr"):
    """Ro'yxatdagi qo'shiq. kind: "a" — ovozi (audio), "v" — videosi, "l" — matni (lyrics),
    "q" — avval YouTube'dan topib, ovozi.

    ref: YouTube video ID (11 belgi) yoki "q" uchun qisqa kalit (bot xotirasida).
    """

    kind: str
    ref: str


class PageCb(CallbackData, prefix="pg"):
    """Qidiruv natijalari sahifasi. key — so'rovning qisqa kaliti (bot xotirasida), page — 0 dan boshlab."""

    key: str
    page: int


def video_kb(lang: str | None, bot_username: str | None = None) -> InlineKeyboardMarkup:
    """Yuklangan video ostida: 🎵 qo'shiqning o'zi, 🎧 videoning ovozi, ➕ botni guruhga qo'shish."""
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_find_song"), callback_data=SongCb())
    kb.button(text=t(lang, "btn_get_audio"), callback_data=MediaCb(action="audio"))
    if bot_username:
        kb.button(text=t(lang, "btn_add_group"), url=f"https://t.me/{bot_username}?startgroup=true")
    kb.adjust(1)
    return kb.as_markup()


def _close_row(kb: InlineKeyboardBuilder, lang: str | None) -> None:
    kb.row(InlineKeyboardButton(text=t(lang, "btn_cancel"), callback_data=NavCb(action="close").pack()))


def cancel_kb(lang: str | None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    _close_row(kb, lang)
    return kb.as_markup()


def tracks_kb(
    lang: str | None, tracks: list[TrackCb], video: str | None = None, lyrics: str | None = None,
) -> InlineKeyboardMarkup:
    """🎬 Video, 📄 Matni (birinchi variant yonida) va 1–10 — ro'yxatdagi qo'shiqning o'zi (audio), 5 tadan qatorda."""
    kb = InlineKeyboardBuilder()
    top = 0
    if video:
        kb.button(text=t(lang, "btn_video"), callback_data=TrackCb(kind="v", ref=video))
        top += 1
    if lyrics:
        kb.button(text=t(lang, "btn_lyrics"), callback_data=TrackCb(kind="l", ref=lyrics))
        top += 1
    for n, track in enumerate(tracks, start=1):
        kb.button(text=str(n), callback_data=track)
    kb.adjust(*([top] if top else []), 5)
    return kb.as_markup()


def results_kb(lang: str | None, tracks: list[TrackCb], key: str, page: int, first: int) -> InlineKeyboardMarkup:
    """Matndan qidiruv (@Instagrambot kabi): raqamlar 5 tadan qatorda, oxirida ⬅️ ❌ ➡️."""
    kb = InlineKeyboardBuilder()
    for n, track in enumerate(tracks, start=first):
        kb.button(text=str(n), callback_data=track)
    kb.button(text=t(lang, "btn_prev"), callback_data=PageCb(key=key, page=page - 1))
    kb.button(text=t(lang, "btn_close"), callback_data=NavCb(action="close"))
    kb.button(text=t(lang, "btn_next"), callback_data=PageCb(key=key, page=page + 1))
    full, rest = divmod(len(tracks), 5)
    kb.adjust(*([5] * full), *([rest] if rest else []), 3)
    return kb.as_markup()


def youtube_kb(lang: str | None, title: str, artist: str) -> InlineKeyboardMarkup:
    """YouTube ro'yxati olinmasa: bitta "▶️ YouTube'da" tugmasi (qidiruv sahifasi)."""
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_youtube"), url=youtube_search_url(title, artist))
    return kb.as_markup()


def google_kb(lang: str | None, query: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_google"), url=google_search_url(query))
    return kb.as_markup()


def lang_kb(lang: str | None = None, with_back: bool = False) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🇺🇿 O'zbekcha", callback_data=LangCb(code="uz"))
    kb.button(text="🇷🇺 Русский", callback_data=LangCb(code="ru"))
    kb.button(text="🇬🇧 English", callback_data=LangCb(code="en"))
    if with_back:
        kb.button(text=t(lang, "btn_back"), callback_data=NavCb(action="close"))
    kb.adjust(2, 1, 1)
    return kb.as_markup()


# Pastki menyu o'zgarsa, raqamni oshiring: bot har bir foydalanuvchiga o'zgarishni o'zi bir marta yuboradi.
# 2 — eslatmalar olib tashlangan menyu; 3 — pastki menyu butunlay olib tashlangan (2026-12-09).
MENU_VERSION = 3


def no_menu() -> ReplyKeyboardRemove:
    """Pastki menyu yo'q: bot hamma narsani xabarning o'zidan tushunadi (link, ovoz, video, matn)."""
    return ReplyKeyboardRemove(remove_keyboard=True)


def settings_kb(lang: str | None, is_admin: bool = False, miniapp: str | None = None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_change_lang"), callback_data=NavCb(action="lang"))
    if is_admin:
        if miniapp:
            kb.button(text=t(lang, "adm_btn_miniapp"), web_app=WebAppInfo(url=miniapp))
        else:
            kb.button(text=t(lang, "adm_btn_open"), callback_data=AdminCb(action="stats"))
    kb.button(text=t(lang, "btn_back"), callback_data=NavCb(action="close"))
    kb.adjust(1)
    return kb.as_markup()


def admin_reply_kb(lang: str | None, miniapp: str) -> ReplyKeyboardMarkup:
    """Adminlar uchun chat pastida doimiy Dashboard tugmasi va klaviatura ikonkasi."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t(lang, "adm_btn_miniapp"), web_app=WebAppInfo(url=miniapp))]],
        resize_keyboard=True,
        is_persistent=False,
    )


def admin_shortcut_kb(lang: str | None, miniapp: str | None = None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if miniapp:
        kb.button(text=t(lang, "adm_btn_miniapp"), web_app=WebAppInfo(url=miniapp))
    else:
        kb.button(text=t(lang, "adm_btn_open"), callback_data=AdminCb(action="stats"))
    kb.adjust(1)
    return kb.as_markup()


def admin_panel_kb(lang: str | None, is_owner: bool, miniapp: str | None = None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "adm_btn_refresh"), callback_data=AdminCb(action="stats"))
    if is_owner:
        kb.button(text=t(lang, "adm_btn_admins"), callback_data=AdminCb(action="admins"))
    if miniapp:
        kb.button(text=t(lang, "adm_btn_miniapp"), web_app=WebAppInfo(url=miniapp))
    kb.button(text=t(lang, "btn_close"), callback_data=NavCb(action="close"))
    rows = [2 if is_owner else 1, *( [1] if miniapp else [] ), 1]
    kb.adjust(*rows)
    return kb.as_markup()


def admin_list_kb(lang: str | None, admins: list[int]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "adm_btn_add"), callback_data=AdminCb(action="add"))
    for uid in admins:
        kb.button(text=t(lang, "adm_btn_del", uid=uid), callback_data=AdminCb(action="del", user_id=uid))
    kb.button(text=t(lang, "btn_back"), callback_data=AdminCb(action="stats"))
    kb.adjust(1)
    return kb.as_markup()


def admin_add_kb(lang: str | None) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_back"), callback_data=AdminCb(action="admins"))
    kb.adjust(1)
    return kb.as_markup()
