from __future__ import annotations

import pytest

from bot import config
from bot.config import Settings, load_settings
from tests.conftest import TOKEN


@pytest.fixture
def no_env_file(monkeypatch, tmp_path):
    """Haqiqiy .env faylingizga tegmaslik uchun testlar bo'sh joydan o'qiydi."""
    missing = tmp_path / ".env"
    monkeypatch.setitem(Settings.model_config, "env_file", missing)
    monkeypatch.setattr(config, "ENV_FILE", missing)
    for name in ("BOT_TOKEN", "ADMIN_ID", "ADMIN_IDS", "GEMINI_API_KEY", "MAX_FILE_MB", "TELEGRAM_API_URL", "TELEGRAM_API_LOCAL"):
        monkeypatch.delenv(name, raising=False)


def test_reads_values(no_env_file, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.setenv("ADMIN_ID", "")  # bo'sh qator xato emas
    s = load_settings()
    assert s.bot_token.get_secret_value() == TOKEN
    assert s.admin_id is None
    assert s.max_file_mb == 50 and s.max_parallel == 4


def test_missing_token_explains_what_to_do(no_env_file):
    with pytest.raises(SystemExit) as exc:
        load_settings()
    message = str(exc.value)
    assert "BOT_TOKEN: yozilmagan" in message
    assert ".env.example" in message


def test_bad_token_is_not_printed(no_env_file, monkeypatch):
    secret = "98765:SECRETpart"
    monkeypatch.setenv("BOT_TOKEN", secret)
    with pytest.raises(SystemExit) as exc:
        load_settings()
    assert "BOT_TOKEN" in str(exc.value)
    assert "SECRETpart" not in str(exc.value)


def test_token_hidden_in_repr():
    s = Settings(_env_file=None, bot_token=TOKEN)
    assert TOKEN not in repr(s) and TOKEN not in str(s)


def test_cookie_env_fields_resolve_paths_and_hide_secrets(no_env_file, monkeypatch):
    for name in ("INSTAGRAM_COOKIES", "YOUTUBE_COOKIES", "INSTAGRAM_COOKIES_TEXT", "YOUTUBE_COOKIES_TEXT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.setenv("YOUTUBE_COOKIES", "data/yt.txt")
    monkeypatch.setenv("YOUTUBE_COOKIES_TEXT", "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tsecretval")
    s = load_settings()
    assert s.youtube_cookies == config.BASE_DIR / "data" / "yt.txt"
    assert s.youtube_cookies_text is not None
    assert "secretval" not in repr(s) and "secretval" not in str(s)


def test_local_bot_api_allows_2gb_and_requires_url(no_env_file, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    monkeypatch.setenv("MAX_FILE_MB", "500")
    with pytest.raises(SystemExit):
        load_settings()

    monkeypatch.setenv("TELEGRAM_API_URL", "ftp://bad")
    with pytest.raises(SystemExit):
        load_settings()

    monkeypatch.setenv("TELEGRAM_API_URL", "http://telegram-bot-api:8081/")
    monkeypatch.setenv("TELEGRAM_API_LOCAL", "true")
    monkeypatch.setenv("MAX_FILE_MB", "2000")
    s = load_settings()
    assert s.telegram_api_url == "http://telegram-bot-api:8081"
    assert s.telegram_api_local is True
    assert s.max_file_mb == 2000


def test_multiple_super_admins_parsed_and_defaulted(no_env_file, monkeypatch):
    monkeypatch.setenv("BOT_TOKEN", TOKEN)
    s = load_settings()
    assert s.owner_ids == (1594150529, 7307638835)

    monkeypatch.setenv("ADMIN_ID", "111")
    monkeypatch.setenv("ADMIN_IDS", "222, 111; 333")
    s2 = load_settings()
    assert s2.owner_ids == (111, 222, 333)

    monkeypatch.setenv("ADMIN_ID", "")
    monkeypatch.setenv("ADMIN_IDS", "none")
    s3 = load_settings()
    assert s3.owner_ids == ()
