from __future__ import annotations

from aiogram import Router

from bot.handlers import admin, common, download, fallback, groups, music, settings, start, storage


def get_routers() -> list[Router]:
    # Tartib muhim: yuqoridagilar birinchi tekshiriladi, fallback doim oxirida.
    return [
        storage.router,
        groups.router,
        start.router,
        common.router,
        settings.router,
        admin.router,
        download.router,
        music.router,
        fallback.router,
    ]
