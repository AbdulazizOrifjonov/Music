"""Sozlamalarni .env faylidan o'qish va tekshirish."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"

# BotFather tokeni shunday ko'rinadi: 123456789:AAH...(30+ belgi)
TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")
# Botning asosiy super-adminlari (ADMIN_IDS yozilmasa shu ID lar amal qiladi)
DEFAULT_SUPER_ADMINS: tuple[int, ...] = (1594150529, 7307638835)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8-sig",  # Bloknot qo'shadigan BOM belgisi ham o'qiladi
        env_ignore_empty=True,  # "ADMIN_ID=" kabi bo'sh qatorlar standart qiymatni oladi
        extra="ignore",
    )

    bot_token: SecretStr
    # AudD (audd.io) musiqa tanish zaxirasi: Shazam band/topilmaganda so'raladi. Kalitsiz — o'chiq.
    audd_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    gemini_model: str = ""
    admin_id: int | None = None
    admin_ids: Annotated[tuple[int, ...], NoDecode] = DEFAULT_SUPER_ADMINS
    # Telegram oddiy Bot API 50 MB bilan cheklangan; Local Bot API (TELEGRAM_API_URL) bilan 2000 MB gacha.
    max_file_mb: int = Field(50, ge=1, le=2000)
    telegram_api_url: str | None = None
    telegram_api_local: bool = False
    max_parallel: int = Field(4, ge=1, le=10)
    # Qo'shiq ro'yxati chiqqanda (yoki video yuborilgach) shuncha qo'shiq fonda yuklab qo'yiladi:
    # raqam bosilganda darhol yuboriladi. 0 — o'chiq.
    prefetch_count: int = Field(3, ge=0, le=5)
    # Yopiq ombor kanali: oldindan yuklangan qo'shiqlar shu yerga yuboriladi, Telegram ularni eslab qoladi
    # va raqam bosilganda ~0.3–1 s da yuboradi. Yozilmasa — kanalsiz ishlaydi.
    storage_chat_id: int | None = None
    # Bot uchun ochilgan alohida Instagram/YouTube akkauntlarining cookie fayli (Netscape formatida)
    # yoki Render kabi serverlar uchun matn ko'rinishidagi qiymati (*_COOKIES_TEXT, oddiy yoki base64).
    # Yozilmasa — faqat akkauntsiz ishlaydi. Qiymatlar botda logga chiqmaydi.
    instagram_cookies: Path | None = None
    instagram_cookies_text: SecretStr | None = None
    youtube_cookies: Path | None = None
    youtube_cookies_text: SecretStr | None = None
    default_tz: str = "Asia/Tashkent"
    db_path: Path = BASE_DIR / "data" / "bot.db"
    log_file: Path = BASE_DIR / "logs" / "bot.log"  # xatolarni keyin o'qish uchun
    tmp_dir: Path = BASE_DIR / "tmp"  # vaqtinchalik fayllar; bot ishga tushganda tozalanadi

    @property
    def owner_ids(self) -> tuple[int, ...]:
        """Barcha super-adminlarning takrorlanmagan ID lari."""
        ids = ([self.admin_id] if self.admin_id is not None else []) + list(self.admin_ids)
        return tuple(dict.fromkeys(ids))

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _parse_admin_ids(cls, value: object) -> tuple[int, ...]:
        if value is None:
            return ()
        if isinstance(value, str):
            raw = value.strip()
            if not raw or raw.lower() in ("none", "-"):
                return ()
            parts = [p for p in re.split(r"[\s,;]+", raw) if p]
        elif isinstance(value, Iterable):
            parts = list(value)
        else:
            raise ValueError("super-admin ID lari vergul bilan ajratilgan raqamlar bo'lishi kerak")
        ids: list[int] = []
        for item in parts:
            if isinstance(item, bool):
                raise ValueError("raqamli ID noto'g'ri")
            text = str(item).strip()
            if not text.isdigit() or int(text) <= 0:
                raise ValueError("super-admin ID lari musbat butun son bo'lishi kerak")
            ids.append(int(text))
        return tuple(dict.fromkeys(ids))

    @field_validator("bot_token")
    @classmethod
    def _check_token(cls, value: SecretStr) -> SecretStr:
        token = value.get_secret_value().strip()
        if not TOKEN_RE.match(token):
            # Tokenning o'zi xato matniga qo'shilmaydi.
            raise ValueError("token ko'rinishi noto'g'ri")
        return SecretStr(token)

    @field_validator("telegram_api_url")
    @classmethod
    def _check_api_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().rstrip("/")
        if not cleaned:
            return None
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("http:// yoki https:// bilan boshlanishi kerak")
        return cleaned

    @model_validator(mode="after")
    def _check_max_file_limit(self) -> Settings:
        if self.max_file_mb > 50 and not self.telegram_api_url:
            raise ValueError("50 MB dan katta MAX_FILE_MB uchun TELEGRAM_API_URL (Local Bot API) kerak")
        return self

    @field_validator("instagram_cookies", "youtube_cookies")
    @classmethod
    def _relative_to_project(cls, value: Path | None) -> Path | None:
        # "data/instagram_cookies.txt" — loyiha papkasiga nisbatan (bot qayerdan yoqilishidan qat'i nazar).
        return value if value is None or value.is_absolute() else BASE_DIR / value


def load_settings() -> Settings:
    """Sozlamalarni o'qiydi. Xato bo'lsa, tushunarli xabar bilan to'xtaydi."""
    try:
        return Settings()
    except ValidationError as exc:
        lines = []
        # include_input=False: kiritilgan qiymat (masalan, token) xabarga tushmaydi.
        for err in exc.errors(include_input=False, include_url=False):
            name = str(err["loc"][0]).upper() if err["loc"] else "?"
            reason = "yozilmagan" if err["type"] == "missing" else err["msg"]
            lines.append(f"  - {name}: {reason}")
        hint = (
            "'.env' fayli topilmadi: '.env.example' dan nusxa olib, '.env' deb saqlang."
            if not ENV_FILE.exists()
            else "'.env' faylini '.env.example' ga qarab to'g'rilang."
        )
        raise SystemExit("❌ Sozlamalarda xato:\n" + "\n".join(lines) + "\n" + hint) from None
