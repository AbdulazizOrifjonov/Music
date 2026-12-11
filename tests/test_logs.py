from __future__ import annotations

import logging

from bot.logs import RedactingFormatter

SECRET = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghi"


def test_secret_removed_from_message_and_traceback():
    formatter = RedactingFormatter("%(message)s", [SECRET])
    try:
        raise RuntimeError(f"https://api.telegram.org/bot{SECRET}/getMe")
    except RuntimeError as exc:
        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "token=%s", (SECRET,), (type(exc), exc, exc.__traceback__))
    text = formatter.format(record)
    assert SECRET not in text
    assert "***" in text


def test_log_file_written_without_secret(tmp_path):
    from bot.logs import setup_logging

    log_file = tmp_path / "logs" / "bot.log"
    try:
        setup_logging([SECRET], log_file)
        logging.getLogger("test").warning("token=%s", SECRET)
        for handler in logging.getLogger().handlers:
            handler.flush()
        text = log_file.read_text(encoding="utf-8")
        assert "token=***" in text
        assert SECRET not in text
    finally:
        for handler in logging.getLogger().handlers:
            handler.close()
        logging.basicConfig(level=logging.WARNING, handlers=[logging.StreamHandler()], force=True)
