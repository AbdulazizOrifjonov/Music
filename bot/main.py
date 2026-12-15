"""Botni ishga tushirish: python -m bot.main"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import logging
import os
import shutil
import signal
import sys
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from pydantic import SecretStr

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web

from bot.config import Settings, load_settings
from bot.db import Database
from bot.handlers import get_routers
from bot.handlers.common import public_commands, sync_admin_commands
from bot.logs import setup_logging
from bot.miniapp import register_miniapp_routes
from bot.middlewares.errors import on_error
from bot.middlewares.retry import RetryAfter
from bot.middlewares.user import UserMiddleware
from bot.services.downloader import Downloader
from bot.services.limits import DailyLimit, UserLimits
from bot.services.lyrics import (
    GeminiGuesser, GeniusLyrics, GeniusSearch, ItunesSearch, LrclibLyrics, LrclibSearch, LyricsFinder,
    YoutubeLyrics, YoutubeSearch,
)
from bot.services.prepare import Preparer
from bot.services.queue import JobQueue
from bot.services.recognizer import Recognizer
from bot.services.sounds import SoundStore
from bot.texts import DEFAULT_LANG, LANGS

logger = logging.getLogger("bot")


async def set_commands(bot: Bot, settings: Settings | None = None, db: Database | None = None) -> None:
    """Telegram'dagi "/" menyusi (adminlar uchun shaxsiy chatda /admin ham). Muhim emas: xato chiqsa ham bot ishlaydi."""
    try:
        for lang in LANGS:
            await bot.set_my_commands(
                public_commands(lang), language_code=None if lang == DEFAULT_LANG else lang
            )
        admin_ids: set[int] = set(settings.owner_ids) if settings is not None else set()
        if db is not None:
            admin_ids.update(await db.list_admins())
        for uid in sorted(admin_ids):
            user = await db.get_user(uid) if db is not None else None
            await sync_admin_commands(bot, uid, user.lang if user else None)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Buyruqlar menyusini o'rnatib bo'lmadi: %r", exc)


STOP_WINDOW = 3.0  # soniya: shu vaqt ichida ikkinchi Ctrl+C botni to'xtatadi


class CtrlCGuard:
    """Windows terminali: bitta Ctrl+C botni to'xtatmaydi, 3 soniya ichida ikkinchisi — to'xtatadi.

    Masalan, logni nusxalash uchun bot oynasida tasodifan Ctrl+C bosilsa, bot ishlashda davom etadi.
    Signal kelgan zahoti faqat navbat beriladi (loop.call_soon_threadsafe): qolgan ish botning o'z oqimida.
    """

    def __init__(self, dp: Dispatcher, loop: asyncio.AbstractEventLoop, main_task: asyncio.Task | None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.dp, self.loop, self.main_task, self.clock = dp, loop, main_task, clock
        self.first: float | None = None
        self.stopping: asyncio.Future[None] | None = None

    def install(self) -> None:
        signal.signal(signal.SIGINT, self.on_signal)

    def on_signal(self, signum: int, frame: object) -> None:
        try:
            self.loop.call_soon_threadsafe(self.pressed)
        except RuntimeError:  # loop yopilgan: bot allaqachon to'xtayapti
            pass

    def pressed(self) -> None:
        if self.stopping is not None:
            return
        now = self.clock()
        if self.first is None or now - self.first > STOP_WINDOW:
            self.first = now
            logger.warning("Ctrl+C bosildi: bot ishlashda davom etadi. To'xtatish uchun %d soniya ichida "
                           "yana Ctrl+C bosing.", STOP_WINDOW)
            return
        logger.info("Bot to'xtatilmoqda...")
        self.stopping = asyncio.ensure_future(self._stop())

    async def _stop(self) -> None:
        try:
            await self.dp.stop_polling()
        except RuntimeError:  # polling hali boshlanmagan (bot endi yoqilyapti): butun ish bekor qilinadi
            if self.main_task is not None:
                self.main_task.cancel()


def check_tools() -> None:
    """Kerakli dasturlar o'rnatilganmi? Yo'q bo'lsa — logda ogohlantirish (bot baribir ishlaydi)."""
    needed = {
        "ffmpeg": "video va ovoz bilan ishlash",
        "ffprobe": "video uzunligini aniqlash",
        "deno": "YouTube'dan yuklash",
    }
    for tool, purpose in needed.items():
        if shutil.which(tool) is None:
            logger.warning("%s topilmadi (%s uchun kerak). README'dagi 1-qadamni bajaring.", tool, purpose)


# Bepul tarif limiti bitta odamga tugab qolmasin: kuniga shuncha Gemini so'rovi.
GEMINI_PER_USER_PER_DAY = 20  # qo'shiq so'zlaridan taxmin


YOUTUBE = YoutubeSearch()  # matndan qidiruv va topilgan qo'shiq variantlari uchun bitta
WEBHOOK_PATH = "/webhook"


def webhook_secret(token: str) -> str:
    """Telegram webhook so'rovlarini tekshirish uchun maxfiy belgi (tokendan chiqariladi, tokenni oshkor qilmaydi)."""
    return hashlib.sha256(f"musicfinder-webhook:{token}".encode()).hexdigest()


def resolve_web_config(env: Mapping[str, str] | None = None) -> tuple[int | None, str | None]:
    """Render va boshqa bulutli muhitlar uchun (port, webhook_base_url) ni aniqlaydi.

    PORT berilmasa — oddiy polling. PORT + RENDER_EXTERNAL_URL (yoki WEBHOOK_URL) bo'lsa — webhook.
    PORT bo'lib URL bo'lmasa (yoki USE_POLLING=1) — polling bilan birga sog'liqni tekshirish HTTP serveri.
    """
    source = os.environ if env is None else env
    raw_port = source.get("PORT", "").strip()
    if not raw_port:
        return None, None
    try:
        port = int(raw_port)
    except ValueError:
        logger.warning("PORT noto'g'ri (%r): oddiy polling ishga tushadi", raw_port)
        return None, None
    if not 1 <= port <= 65535:
        logger.warning("PORT diapazondan tashqarida (%d): oddiy polling ishga tushadi", port)
        return None, None
    if source.get("USE_POLLING", "").strip().lower() in {"1", "true", "yes"}:
        return port, None
    raw_url = (source.get("WEBHOOK_URL") or source.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if raw_url and not raw_url.startswith(("http://", "https://")):
        logger.warning("Webhook manzili http/https bilan boshlanmaydi: oddiy polling ishlatiladi")
        return port, None
    return port, (raw_url or None)


async def _health_response(_request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


def create_web_app(
    dp: Dispatcher | None = None,
    bot: Bot | None = None,
    secret_token: str | None = None,
    settings: Settings | None = None,
    db: Database | None = None,
    downloader: Downloader | None = None,
) -> tuple[web.Application, SimpleRequestHandler | None]:
    """Render Web Service uchun HTTP server: /health, Telegram webhook va admin Mini App."""
    app = web.Application()
    app.router.add_get("/", _health_response)
    app.router.add_get("/health", _health_response)
    if settings is not None and db is not None and bot is not None:
        register_miniapp_routes(app, settings, db, bot, downloader)
    handler: SimpleRequestHandler | None = None
    if dp is not None and bot is not None:
        handler = SimpleRequestHandler(
            dispatcher=dp,
            bot=bot,
            handle_in_background=True,
            secret_token=secret_token,
        )
        handler.register(app, path=WEBHOOK_PATH)
        setup_application(app, dp, bot=bot)
    return app, handler


async def _clear_webhook(bot: Bot) -> None:
    """Avval webhook yoqilgan bo'lsa (masalan, Render'da), polling uchun uni o'chiradi."""
    try:
        info = await bot.get_webhook_info()
        if info.url:
            await bot.delete_webhook(drop_pending_updates=False)
            logger.info("Oldingi webhook o'chirildi: polling ishga tushmoqda")
    except TelegramUnauthorizedError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.debug("Webhook holatini tekshirib bo'lmadi: %r", exc)


def _start_warm_up(
    bot: Bot,
    downloader: Downloader,
    preparer: Preparer,
) -> asyncio.Task[object]:
    """Aloqalarni va ombor kanalini fonda tayyorlaydi (port ochilishini ushlab turmaydi)."""

    async def _warm() -> object:
        return await asyncio.gather(
            log_group_privacy(bot),
            downloader.warm_up(),
            downloader.warm_up_youtube(),
            downloader.warm_up_pinterest(),
            YOUTUBE.warm_up(),
            preparer.check_storage(),
            return_exceptions=True,
        )

    return asyncio.create_task(_warm())


async def _start_http(app: web.Application, port: int) -> web.AppRunner:
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    return runner


async def _finish_run(
    warm_up: asyncio.Task[object] | None,
    runner: web.AppRunner | None,
    preparer: Preparer,
    recognizer: Recognizer,
    db: Database,
    handler: SimpleRequestHandler | None = None,
    bot: Bot | None = None,
) -> None:
    if warm_up is not None and not warm_up.done():
        warm_up.cancel()
        with suppress(asyncio.CancelledError):
            await warm_up
    if handler is not None and handler._background_feed_update_tasks:
        tasks = list(handler._background_feed_update_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    if runner is not None:
        await runner.cleanup()
    if preparer.pending_later:
        logger.warning("Shazam'ni kutayotgan %d ta so'rov bekor bo'ldi (bot to'xtatildi)", preparer.pending_later)
    await recognizer.close()
    await db.close()
    if bot is not None:
        await bot.session.close()


async def _wait_stop_signal() -> None:
    """SIGTERM / SIGINT kelguncha kutadi (Render Web Service uchun)."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed: list[signal.Signals] = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
            installed.append(sig)
        except NotImplementedError:
            pass
    try:
        await stop.wait()
    finally:
        for sig in installed:
            loop.remove_signal_handler(sig)


def make_lyrics_finder(settings: Settings, youtube: YoutubeSearch = YOUTUBE) -> LyricsFinder:
    gemini = None
    if settings.gemini_api_key and settings.gemini_model:
        gemini = GeminiGuesser(settings.gemini_api_key.get_secret_value(), settings.gemini_model)
    else:
        logger.warning("GEMINI_API_KEY yoki GEMINI_MODEL yozilmagan: qo'shiq so'zlaridan qidirishda Gemini taxmini o'chiq.")
    # YouTube'da topilmaganda zaxira. Tartib: teng ballda oldingisi yuqorida.
    searches = [GeniusSearch(), LrclibSearch(), ItunesSearch()]
    return LyricsFinder(
        searches, gemini, DailyLimit(GEMINI_PER_USER_PER_DAY),
        [LrclibLyrics(), GeniusLyrics(), YoutubeLyrics(youtube)],
    )


def build_dispatcher(
    settings: Settings,
    db: Database,
    downloader: Downloader | None = None,
    recognizer: Recognizer | None = None,
    lyrics_finder: LyricsFinder | None = None,
    youtube: YoutubeSearch | None = None,
    queue: JobQueue | None = None,
    preparer: Preparer | None = None,
) -> Dispatcher:
    # Bu narsalar har bir handlerga avtomatik uzatiladi.
    dp = Dispatcher(
        settings=settings,
        db=db,
        downloader=downloader,
        recognizer=recognizer,
        lyrics_finder=lyrics_finder,
        youtube=youtube,
        queue=queue or (JobQueue(settings.max_parallel) if settings else None),
        preparer=preparer,
        limits=UserLimits(),
    )
    user_mw = UserMiddleware()
    dp.message.outer_middleware(user_mw)
    dp.callback_query.outer_middleware(user_mw)
    dp.errors.register(on_error)
    dp.include_routers(*get_routers())
    dp.startup.register(set_commands)
    return dp


def _decode_cookies_text(secret: SecretStr) -> str:
    """Netscape cookie matnini (yoki base64 / bir qatorli \\n formatini) tayyorlaydi."""
    raw = secret.get_secret_value().strip()
    if raw.startswith("base64:"):
        payload = "".join(raw[7:].split())
        data = base64.b64decode(payload, validate=True)
        text = data.decode("utf-8", "replace")
    elif "\n" not in raw and "\\n" in raw:
        text = raw.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", "\t")
    elif "\n" not in raw and "\t" not in raw:
        try:
            decoded = base64.b64decode("".join(raw.split()), validate=True).decode("utf-8", "strict")
        except (binascii.Error, UnicodeDecodeError):
            text = raw
        else:
            text = decoded if ("\t" in decoded or "HTTP Cookie File" in decoded or "Netscape" in decoded) else raw
    else:
        text = raw
    return text.replace("\r\n", "\n").rstrip("\n") + "\n"


def _prepare_cookie_file(
    path: Path | None, text: SecretStr | None, target: Path, env_name: str, site: str,
) -> Path | None:
    """Cookie fayli yoki *_COOKIES_TEXT env o'zgaruvchisidan vaqtinchalik cookie faylini tayyorlaydi."""
    if path is not None:
        if path.is_file():
            return path
        if text is None:
            logger.warning("%s dagi fayl topilmadi (%s): %s faqat akkauntsiz ishlaydi", env_name, path.name, site)
            return None
    if text is None or not text.get_secret_value().strip():
        return None
    try:
        content = _decode_cookies_text(text)
    except (binascii.Error, ValueError):
        logger.warning("%s_TEXT noto'g'ri formatda: %s cookie ulanmadi", env_name, site)
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    if os.name != "nt":
        target.chmod(0o600)
    return target


def make_bot(settings: Settings) -> Bot:
    """Bot obyektini yaratadi (TELEGRAM_API_URL berilsa — Local Telegram Bot API serveri orqali)."""
    session: AiohttpSession | None = None
    if settings.telegram_api_url:
        api = TelegramAPIServer.from_base(settings.telegram_api_url, is_local=settings.telegram_api_local)
        session = AiohttpSession(api=api)
    bot = Bot(
        token=settings.bot_token.get_secret_value(),
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    bot.session.middleware(RetryAfter())  # Telegram "sekinroq" desa: kutib, qayta yuboradi
    return bot


async def run() -> None:
    settings = load_settings()
    secrets = [settings.bot_token.get_secret_value()]
    if settings.gemini_api_key:
        secrets.append(settings.gemini_api_key.get_secret_value())
    setup_logging(secrets, settings.log_file)

    check_tools()
    db = Database(settings.db_path)
    await db.connect()
    downloader = Downloader(settings.tmp_dir, settings.max_file_mb * 1_000_000, settings.prefetch_count)
    downloader.clean_tmp()  # oldingi ishdan qolgan vaqtinchalik fayllar
    downloader.instagram_cookies = _prepare_cookie_file(
        settings.instagram_cookies,
        settings.instagram_cookies_text,
        settings.tmp_dir / "instagram_cookies.txt",
        "INSTAGRAM_COOKIES",
        "Instagram",
    )
    if downloader.instagram_cookies is not None:
        logger.info("Instagram akkaunti ulangan: post akkauntsiz ochilmasa, akkaunt bilan urinaman")
    downloader.youtube_cookies = _prepare_cookie_file(
        settings.youtube_cookies,
        settings.youtube_cookies_text,
        settings.tmp_dir / "youtube_cookies.txt",
        "YOUTUBE_COOKIES",
        "YouTube",
    )
    if downloader.youtube_cookies is not None:
        logger.info("YouTube cookie ulangan: cheklov bo'lsa, cookie bilan yuklayman")
    YOUTUBE.cookies = downloader.youtube_cookies  # server IP to'xtatilsa, qidiruv ham cookie bilan urinadi
    bot = make_bot(settings)
    if settings.telegram_api_url:
        logger.info("Local Bot API ulangan: %s (limit: %d MB)", settings.telegram_api_url, settings.max_file_mb)
    recognizer = Recognizer(settings.audd_api_key.get_secret_value() if settings.audd_api_key else None)
    queue = JobQueue(settings.max_parallel)
    YOUTUBE.store = db  # qidiruv natijalari bot qayta yoqilgandan keyin ham turadi
    sounds = SoundStore(settings.db_path.parent / "sounds")  # videolar ovozi: Shazam uchun Telegram'dan olinmaydi
    sounds.prune()
    preparer = Preparer(bot, db, downloader, recognizer, YOUTUBE, queue, settings.storage_chat_id, sounds=sounds)
    dp = build_dispatcher(
        settings, db, downloader, recognizer, make_lyrics_finder(settings), YOUTUBE, queue, preparer
    )
    port, webhook_base = resolve_web_config()
    if port is not None and webhook_base is not None:
        secret = webhook_secret(settings.bot_token.get_secret_value())
        app, handler = create_web_app(dp, bot, secret, settings=settings, db=db, downloader=downloader)
        runner: web.AppRunner | None = None
        warm_up: asyncio.Task[object] | None = None
        try:
            runner = await _start_http(app, port)
            webhook_url = f"{webhook_base}{WEBHOOK_PATH}"
            await bot.set_webhook(
                webhook_url,
                secret_token=secret,
                allowed_updates=dp.resolve_used_update_types(),
                drop_pending_updates=False,
            )
            logger.info("Bot webhook rejimida ishga tushdi: port %d -> %s", port, webhook_url)
            warm_up = _start_warm_up(bot, downloader, preparer)
            await _wait_stop_signal()
        finally:
            await _finish_run(warm_up, runner, preparer, recognizer, db, handler, bot)
        return

    if os.name == "nt":  # serverda (Linux) tizim yuborgan to'xtatish signali darhol ishlaydi
        CtrlCGuard(dp, asyncio.get_running_loop(), asyncio.current_task()).install()
        logger.info("Bot ishga tushmoqda... To'xtatish uchun Ctrl+C ni 2 marta bosing.")
    else:
        logger.info("Bot ishga tushmoqda... To'xtatish uchun Ctrl+C bosing.")
    health_runner: web.AppRunner | None = None
    warm_up = None
    try:
        if port is not None:
            health_app, _ = create_web_app(bot=bot, settings=settings, db=db, downloader=downloader)
            health_runner = await _start_http(health_app, port)
            logger.info("Sog'liqni tekshirish serveri ochildi: port %d", port)
        await _clear_webhook(bot)
        # Instagram, YouTube qidiruvi va qo'shiq yuklash uchun aloqalar oldindan ochiladi: birinchi so'rov ham tez.
        warm_up = _start_warm_up(bot, downloader, preparer)
        await dp.start_polling(bot)
    finally:
        await _finish_run(warm_up, health_runner, preparer, recognizer, db, bot=bot)


async def log_group_privacy(bot: Bot) -> None:
    """Guruhlarda ishlash uchun bot guruhdagi xabarlarni ko'rishi kerak (BotFather'dagi Group Privacy)."""
    try:
        me = await bot.me()
    except Exception as exc:  # noqa: BLE001 — tekshirib bo'lmasa ham bot ishlayveradi
        logger.debug("Guruh sozlamasini tekshirib bo'lmadi: %r", exc)
        return
    if me.can_read_all_group_messages:
        logger.info("Guruhlar: bot guruhdagi linklarni ko'radi (Group Privacy o'chiq)")
    else:
        logger.warning("Guruhlar: Group Privacy yoqilgan — bot guruhdagi linklarni faqat admin bo'lsa ko'radi. "
                       "O'chirish: @BotFather -> /mybots -> botingiz -> Bot Settings -> Group Privacy -> Turn off, "
                       "keyin botni guruhdan chiqarib, qayta qo'shing.")


def main() -> None:
    try:
        asyncio.run(run())
    except TelegramUnauthorizedError:
        logger.error("BOT_TOKEN noto'g'ri yoki bekor qilingan. @BotFather'dan yangisini olib, .env ga yozing.")
        sys.exit(1)
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        signal.signal(signal.SIGINT, signal.default_int_handler)
    logger.info("Bot to'xtatildi.")


if __name__ == "__main__":
    main()
