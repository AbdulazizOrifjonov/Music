"""Admin Telegram Mini App serveri (/miniapp)."""

from bot.miniapp.routes import MINIAPP_PATH, register_miniapp_routes, verify_init_data

__all__ = ["MINIAPP_PATH", "register_miniapp_routes", "verify_init_data"]
