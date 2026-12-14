"""Barcha matnlar shu papkada. Kodda matn yozilmaydi, faqat t(lang, "kalit")."""

from __future__ import annotations

from bot.texts import en, ru, uz

LANGS: dict[str, dict[str, str]] = {"uz": uz.TEXTS, "ru": ru.TEXTS, "en": en.TEXTS}
DEFAULT_LANG = "uz"


def t(lang: str | None, key: str, **kwargs: object) -> str:
    """Kerakli tildagi matn. Tarjima bo'lmasa, o'zbekchasi qaytadi."""
    table = LANGS.get(lang or DEFAULT_LANG, LANGS[DEFAULT_LANG])
    text = table.get(key) or LANGS[DEFAULT_LANG][key]
    return text.format(**kwargs) if kwargs else text


def variants(key: str) -> frozenset[str]:
    """Tugma matnining barcha tillardagi ko'rinishi (tugmani tanib olish uchun)."""
    return frozenset(table[key] for table in LANGS.values())


