"""🛡 Admin panel: foydalanuvchilar/ilovalar statistikasi va adminlar boshqaruvi."""

from __future__ import annotations

import logging
from contextlib import suppress

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, LinkPreviewOptions, Message, MessageOriginUser

from bot.config import Settings
from bot.db import AdminStats, Database, UserRecord
from bot.handlers.common import clear_admin_commands, miniapp_url, sync_admin_commands
from bot.keyboards import AdminCb, admin_add_kb, admin_list_kb, admin_panel_kb, admin_reply_kb
from bot.texts import t

logger = logging.getLogger(__name__)
router = Router(name="admin")

SITE_LABELS: dict[str, str] = {
    "instagram": "📸 Instagram",
    "youtube": "▶️ YouTube",
    "tiktok": "🎵 TikTok",
    "pinterest": "📌 Pinterest",
    "facebook": "📘 Facebook",
    "snapchat": "👻 Snapchat",
}


class AdminStates(StatesGroup):
    adding = State()  # Bosh admin yangi admin ID sini yuborishini kutish


def _is_owner(user_id: int, settings: Settings) -> bool:
    return user_id in settings.owner_ids


def _user_link(user_id: int | None) -> str:
    if user_id is None:
        return "—"
    return f'<a href="tg://user?id={user_id}"><code>{user_id}</code></a>'


def _site_label(site: str) -> str:
    return SITE_LABELS.get(site, site.title())


def _format_stats(stats: AdminStats, lang: str | None, owner_ids: tuple[int, ...]) -> str:
    langs = stats.langs
    other = sum(v for k, v in langs.items() if k not in ("uz", "ru", "en"))
    users_block = t(
        lang, "adm_users",
        total=stats.total_users,
        new24=stats.new_24h,
        a24=stats.active_24h,
        a7=stats.active_7d,
        uz=langs.get("uz", 0),
        ru=langs.get("ru", 0),
        en=langs.get("en", 0),
        other=other,
    )
    apps = [t(lang, "adm_apps_head", total=stats.total_downloads, d24=stats.downloads_24h)]
    if stats.by_site:
        for site, cnt in stats.by_site:
            pct = round(cnt * 100 / stats.total_downloads) if stats.total_downloads else 0
            d24 = stats.by_site_24h.get(site, 0)
            apps.append(f"• {_site_label(site)}: <b>{cnt}</b> ({pct}% · 24h: {d24})")
    else:
        apps.append(t(lang, "adm_apps_empty"))

    mc = stats.music_counts
    music_block = t(
        lang, "adm_music",
        m24=stats.music_24h,
        recognize=mc.get("recognize", 0),
        audio=mc.get("audio", 0),
        extract=mc.get("extract_audio", 0),
        search=mc.get("search", 0),
        lyrics=mc.get("lyrics", 0),
    )
    admins_block = t(lang, "adm_count", count=len(owner_ids) + stats.extra_admins)
    return "\n\n".join([t(lang, "adm_title"), users_block, "\n".join(apps), music_block, admins_block])


def _format_admins(lang: str | None, owner_ids: tuple[int, ...], admins: list[int]) -> str:
    owners = ", ".join(_user_link(uid) for uid in owner_ids) or "—"
    items = "\n".join(f"• {_user_link(uid)}" for uid in admins) or t(lang, "adm_admins_none")
    return t(lang, "adm_admins_title", owner=owners, items=items)


def _extra_admins(admins: list[int], owner_ids: tuple[int, ...]) -> list[int]:
    owners = set(owner_ids)
    return [uid for uid in admins if uid not in owners]


def _extract_target_id(message: Message) -> int | None:
    origin = message.forward_origin
    if isinstance(origin, MessageOriginUser):
        return None if origin.sender_user.is_bot else origin.sender_user.id
    raw = (message.text or "").strip()
    if raw.isdigit():
        uid = int(raw)
        return uid if uid > 0 else None
    return None


@router.message(Command("admin"))
async def cmd_admin(
    message: Message, user: UserRecord, lang: str | None, db: Database, settings: Settings, bot: Bot,
    state: FSMContext,
) -> None:
    if not await db.is_admin(user.id, settings.owner_ids):
        await message.answer(t(lang, "unknown"))
        return
    await state.clear()
    await sync_admin_commands(bot, user.id, lang)
    if miniapp := miniapp_url():
        await message.answer(t(lang, "adm_dash_card"), reply_markup=admin_reply_kb(lang, miniapp))
        return
    stats = await db.get_stats()
    await message.answer(
        _format_stats(stats, lang, settings.owner_ids),
        reply_markup=admin_panel_kb(lang, _is_owner(user.id, settings)),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


@router.message(StateFilter(AdminStates.adding))
async def on_admin_id_input(
    message: Message, user: UserRecord, lang: str | None, db: Database, settings: Settings, bot: Bot,
    state: FSMContext,
) -> None:
    if not _is_owner(user.id, settings):
        await state.clear()
        return
    target_id = _extract_target_id(message)
    if target_id is None:
        await message.answer(t(lang, "adm_bad_id"), reply_markup=admin_add_kb(lang))
        return
    await state.clear()
    if target_id in settings.owner_ids:
        notice = t(lang, "adm_exists", user=_user_link(target_id))
    elif await db.add_admin(target_id, user.id):
        notice = t(lang, "adm_added", user=_user_link(target_id))
        target_user = await db.get_user(target_id)
        target_lang = target_user.lang if target_user else None
        await sync_admin_commands(bot, target_id, target_lang)
        mini = miniapp_url()
        with suppress(TelegramAPIError):
            await bot.send_message(
                target_id, t(target_lang, "adm_granted"),
                reply_markup=admin_reply_kb(target_lang, mini) if mini else None,
            )
    else:
        notice = t(lang, "adm_exists", user=_user_link(target_id))

    admins = _extra_admins(await db.list_admins(), settings.owner_ids)
    await message.answer(
        f"{notice}\n\n{_format_admins(lang, settings.owner_ids, admins)}",
        reply_markup=admin_list_kb(lang, admins),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


@router.callback_query(AdminCb.filter())
async def on_admin_action(
    callback: CallbackQuery, callback_data: AdminCb, user: UserRecord, lang: str | None,
    db: Database, settings: Settings, bot: Bot, state: FSMContext,
) -> None:
    if not await db.is_admin(user.id, settings.owner_ids):
        await callback.answer(t(lang, "button_expired"), show_alert=True)
        return
    msg = callback.message if isinstance(callback.message, Message) else None
    if msg is None:
        await callback.answer()
        return
    action = callback_data.action
    is_owner = _is_owner(user.id, settings)

    if action == "stats":
        await state.clear()
        stats = await db.get_stats()
        with suppress(TelegramBadRequest):
            await msg.edit_text(
                _format_stats(stats, lang, settings.owner_ids),
                reply_markup=admin_panel_kb(lang, is_owner, miniapp_url()),
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        await callback.answer()
        return

    if not is_owner:
        await callback.answer(t(lang, "adm_only_owner"), show_alert=True)
        return

    if action == "admins":
        await state.clear()
        admins = _extra_admins(await db.list_admins(), settings.owner_ids)
        with suppress(TelegramBadRequest):
            await msg.edit_text(
                _format_admins(lang, settings.owner_ids, admins),
                reply_markup=admin_list_kb(lang, admins),
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        await callback.answer()
    elif action == "add":
        await state.set_state(AdminStates.adding)
        await msg.edit_text(t(lang, "adm_ask_id"), reply_markup=admin_add_kb(lang))
        await callback.answer()
    elif action == "del":
        await state.clear()
        uid = callback_data.user_id
        if uid and uid not in settings.owner_ids:
            if await db.remove_admin(uid):
                await clear_admin_commands(bot, uid)
        admins = _extra_admins(await db.list_admins(), settings.owner_ids)
        with suppress(TelegramBadRequest):
            await msg.edit_text(
                _format_admins(lang, settings.owner_ids, admins),
                reply_markup=admin_list_kb(lang, admins),
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        await callback.answer(f"🗑 {uid}" if uid else None)
