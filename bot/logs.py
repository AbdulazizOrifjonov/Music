"""Loglarni sozlash. Token va kalitlar logga hech qachon tushmasin."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


class RedactingFormatter(logging.Formatter):
    """Tayyor log qatoridan (xato izlari bilan birga) maxfiy qiymatlarni *** bilan almashtiradi."""

    def __init__(self, fmt: str, secrets: list[str]) -> None:
        super().__init__(fmt)
        self._secrets = [s for s in secrets if s]

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text


LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def setup_logging(secrets: list[str], log_file: Path | None = None) -> None:
    """Loglar oynaga va (log_file berilsa) faylga yoziladi. Fayl 1 MB dan oshsa, yangisi ochiladi:
    eng ko'pi 4 ta fayl (bot.log, bot.log.1 ... bot.log.3) turadi."""
    formatter = RedactingFormatter(LOG_FORMAT, secrets)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8"))
    for handler in handlers:
        handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)
    # aiohttp so'rov manzillarida token bo'ladi: uning batafsil loglari kerak emas.
    logging.getLogger("aiohttp").setLevel(logging.WARNING)
