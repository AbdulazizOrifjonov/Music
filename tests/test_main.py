"""Ctrl+C himoyasi: bitta bosish botni to'xtatmaydi, 3 soniya ichida ikkinchisi — to'xtatadi."""

from __future__ import annotations

import asyncio
import base64
import subprocess
import sys
import textwrap
from pathlib import Path

from aiogram import Dispatcher
from aiohttp.test_utils import TestClient, TestServer
from pydantic import SecretStr

from bot.config import Settings
from bot.main import (
    CtrlCGuard, WEBHOOK_PATH, YOUTUBE, _decode_cookies_text, _finish_run, _prepare_cookie_file, _start_http,
    _start_warm_up, create_web_app, make_bot, resolve_web_config, webhook_secret,
)
from tests.conftest import TOKEN


class FakeDispatcher:
    def __init__(self, started: bool = True) -> None:
        self.started = started
        self.stopped = 0

    async def stop_polling(self) -> None:
        if not self.started:
            raise RuntimeError("Polling is not started")
        self.stopped += 1


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


async def test_one_ctrl_c_does_not_stop_the_bot(caplog) -> None:
    dp, clock = FakeDispatcher(), Clock()
    guard = CtrlCGuard(dp, asyncio.get_running_loop(), None, clock)  # type: ignore[arg-type]
    guard.pressed()
    await asyncio.sleep(0)
    assert dp.stopped == 0 and guard.stopping is None
    assert "yana Ctrl+C bosing" in caplog.text


async def test_second_ctrl_c_within_three_seconds_stops() -> None:
    dp, clock = FakeDispatcher(), Clock()
    guard = CtrlCGuard(dp, asyncio.get_running_loop(), None, clock)  # type: ignore[arg-type]
    guard.pressed()
    clock.now += 2.5
    guard.pressed()
    await guard.stopping
    assert dp.stopped == 1
    guard.pressed()  # to'xtash paytidagi 3-bosish hech narsa qilmaydi
    await asyncio.sleep(0)
    assert dp.stopped == 1


async def test_presses_far_apart_never_stop() -> None:
    dp, clock = FakeDispatcher(), Clock()
    guard = CtrlCGuard(dp, asyncio.get_running_loop(), None, clock)  # type: ignore[arg-type]
    for _ in range(5):
        guard.pressed()
        clock.now += 10
    await asyncio.sleep(0)
    assert dp.stopped == 0 and guard.stopping is None


async def test_double_press_while_starting_cancels_the_whole_run() -> None:
    dp, clock = FakeDispatcher(started=False), Clock()
    main_task = asyncio.ensure_future(asyncio.sleep(60))
    guard = CtrlCGuard(dp, asyncio.get_running_loop(), main_task, clock)  # type: ignore[arg-type]
    guard.pressed()
    guard.pressed()
    await guard.stopping
    await asyncio.sleep(0)
    assert main_task.cancelled()


SCRIPT = textwrap.dedent("""
    import asyncio, signal, sys
    sys.path.insert(0, sys.argv[1])
    from bot.main import CtrlCGuard

    class Dp:
        def __init__(self):
            self.stop = asyncio.Event()
        async def stop_polling(self):
            self.stop.set()

    async def main():
        dp = Dp()
        CtrlCGuard(dp, asyncio.get_running_loop(), asyncio.current_task()).install()
        signal.raise_signal(signal.SIGINT)  # haqiqiy signal, xuddi klaviaturadagi Ctrl+C kabi
        await asyncio.sleep(0.5)
        print("tirik" if not dp.stop.is_set() else "toxtadi", flush=True)
        signal.raise_signal(signal.SIGINT)
        await asyncio.wait_for(dp.stop.wait(), 5)
        print("toxtadi", flush=True)

    asyncio.run(main())
""")


def test_real_sigint_once_keeps_running_twice_stops() -> None:
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-c", SCRIPT, str(root)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["tirik", "toxtadi"]


def test_resolve_web_config_modes() -> None:
    assert resolve_web_config({}) == (None, None)
    assert resolve_web_config({"PORT": "10000", "RENDER_EXTERNAL_URL": "https://bot.onrender.com/"}) == (
        10000,
        "https://bot.onrender.com",
    )
    assert resolve_web_config({"PORT": "10000", "WEBHOOK_URL": "https://x.example", "USE_POLLING": "1"}) == (
        10000,
        None,
    )
    assert resolve_web_config({"PORT": "8080"}) == (8080, None)
    assert resolve_web_config({"PORT": "bad"}) == (None, None)
    assert resolve_web_config({"PORT": "99999"}) == (None, None)


def test_webhook_secret_hides_token() -> None:
    sec = webhook_secret(TOKEN)
    assert sec == webhook_secret(TOKEN)
    assert TOKEN not in sec
    assert len(sec) == 64


async def test_web_app_health_and_webhook_secret(tg) -> None:
    health_app, none_handler = create_web_app()
    assert none_handler is None
    async with TestClient(TestServer(health_app)) as client:
        resp = await client.get("/health")
        assert resp.status == 200
        assert await resp.json() == {"status": "ok"}

    dp = Dispatcher()
    secret = webhook_secret(TOKEN)
    app, handler = create_web_app(dp, tg.bot, secret)
    assert handler is not None
    async with TestClient(TestServer(app)) as client:
        for path in ("/", "/health"):
            resp = await client.get(path)
            assert resp.status == 200
            assert await resp.json() == {"status": "ok"}
        denied = await client.post(WEBHOOK_PATH, json={"update_id": 1})
        assert denied.status == 401
        bad = await client.post(
            WEBHOOK_PATH,
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
        )
        assert bad.status == 401
        ok = await client.post(
            WEBHOOK_PATH,
            json={"update_id": 1, "message": {"message_id": 1, "date": 1, "chat": {"id": 1, "type": "private"}}},
            headers={"X-Telegram-Bot-Api-Secret-Token": secret},
        )
        assert ok.status == 200


async def test_start_warm_up_and_http_cleanup(tg, db, monkeypatch) -> None:
    async def ok(*_a, **_kw) -> None:
        return None

    monkeypatch.setattr(tg.downloader, "warm_up", ok)
    monkeypatch.setattr(tg.downloader, "warm_up_youtube", ok)
    monkeypatch.setattr(tg.downloader, "warm_up_pinterest", ok)
    monkeypatch.setattr(YOUTUBE, "warm_up", ok)
    monkeypatch.setattr(tg.preparer, "check_storage", ok)
    monkeypatch.setattr(tg.recognizer, "close", ok, raising=False)

    app, _ = create_web_app()
    runner = await _start_http(app, 0)
    warm_up = _start_warm_up(tg.bot, tg.downloader, tg.preparer)
    await warm_up
    await _finish_run(warm_up, runner, tg.preparer, tg.recognizer, db)  # type: ignore[arg-type]


def test_prepare_cookie_file_decodes_text_and_base64(tmp_path) -> None:
    sample = "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tabc\n"
    encoded = "base64:" + base64.b64encode(sample.encode()).decode()
    assert _decode_cookies_text(SecretStr(encoded)) == sample

    escaped = "# Netscape HTTP Cookie File\\n.youtube.com\\tTRUE\\t/\\tTRUE\\t0\\tSID\\tabc"
    assert _decode_cookies_text(SecretStr(escaped)) == sample

    raw_b64 = base64.b64encode(sample.encode()).decode()
    out = _prepare_cookie_file(None, SecretStr(raw_b64), tmp_path / "yt.txt", "YOUTUBE_COOKIES", "YouTube")
    assert out == tmp_path / "yt.txt" and out.read_text(encoding="utf-8") == sample

    missing = _prepare_cookie_file(tmp_path / "missing.txt", None, tmp_path / "m.txt", "YOUTUBE_COOKIES", "YouTube")
    assert missing is None


async def test_make_bot_uses_local_bot_api_when_configured() -> None:
    default_bot = make_bot(Settings(_env_file=None, bot_token=TOKEN))
    try:
        assert not default_bot.session.api.is_local
        assert "api.telegram.org" in default_bot.session.api.base
    finally:
        await default_bot.session.close()

    local_bot = make_bot(Settings(
        _env_file=None,
        bot_token=TOKEN,
        max_file_mb=2000,
        telegram_api_url="http://telegram-bot-api:8081",
        telegram_api_local=True,
    ))
    try:
        assert local_bot.session.api.is_local is True
        assert local_bot.session.api.base == "http://telegram-bot-api:8081/bot{token}/{method}"
    finally:
        await local_bot.session.close()
