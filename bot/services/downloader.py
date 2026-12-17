"""Yuklash: videolar yt-dlp bilan, rasmlar gallery-dl bilan.

Ikkalasi ham alohida jarayonda ishlaydi: bot qotmaydi, vaqt chegarasidan oshsa — jarayon to'xtatiladi.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import html
import importlib
import json
import logging
import re
import shutil
import ssl
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit

import yt_dlp

from bot.services.links import check_link
from bot.services.media import MediaError, extract_audio
from bot.services.process import ProcessTimeout, run_process
from bot.services.snapchat import SNAPCHAT_CDN_HOSTS, SnapchatError, SnapchatItem, fetch_snapchat_post
from bot.services.ydl_pool import YdlPool

logger = logging.getLogger(__name__)

YTDLP = [sys.executable, "-m", "yt_dlp"]
GALLERY_DL = [sys.executable, "-m", "gallery_dl"]
COMMON_ARGS = [
    "--no-playlist",
    "--ies", "default,-generic",  # faqat ma'lum saytlar; "istalgan sahifa" ekstraktori o'chiq
    "--socket-timeout", "10",  # javobsiz ulanish tez aniqlanadi
    "--retries", "3",
]
# YouTube uchun JS (deno) talab qilmaydigan tezkor klient (avval shu sinaladi, bo'lmasa standartga qaytadi).
YOUTUBE_FAST_ARGS = ["--extractor-args", "youtube:player_client=visionos"]
INFO_TIMEOUT = 90  # soniya
INFO_ATTEMPT_TIMEOUT = 60  # soniya: yt-dlp -J ning bitta urinishi (ba'zan 45–50 s olishi mumkin), keyin zaxira
# Sifat tugmalari uchun olingan video ma'lumoti shuncha vaqt saqlanadi: yuklashda saytdan qayta
# so'ralmaydi (YouTube'da ~10 soniya tejaladi). YouTube havolalari bir necha soat amal qiladi.
INFO_TTL = 20 * 60  # soniya
DOWNLOAD_TIMEOUT = 900
AUDIO_TIMEOUT = 30  # soniya: bitta qo'shiqni yuklash (osilib qolsa, tez zaxira klient/variantga o'tadi)
# Bot ichidagi yt-dlp: bitta urinish shuncha kutadi. Tarmoq xatosi yoki vaqt tugasa — yangi ulanish bilan
# yana 1 marta (kompyuter uyqudan turganda eski ulanishlar o'lik bo'ladi: 2026-12-10 da 95 s osilib qolgan).
ATTEMPT_TIMEOUT = 30  # soniya
NETWORK_ERRORS = ("timed out", "timeout", "connection", "unable to download webpage", "remote end closed",
                  "reset by peer", "getaddrinfo failed", "name resolution", "network is unreachable")
CERT_ERRORS = ("certificate verify", "certificate_verify_failed", "certificateverifyerror",
               "unable to get local issuer certificate",
               "self signed certificate", "self-signed certificate", "ssl certificate")
# Oldindan yuklangan qo'shiqlar (qidiruv ro'yxati chiqqanda, fonda).
BEST_RES = 1080  # video sifati: 1080p gacha, 50 MB ga sig'adigan eng yaxshisi (egasining talabi)
PREFETCH_TTL = 30 * 60  # soniya: shuncha saqlanadi
PREFETCH_KEEP = 20  # ko'pi bilan shuncha qo'shiq
PREFETCH_WAIT = 45  # soniya: raqam bosilganda ayni yuklanayotgan qo'shiqni shuncha kutamiz
# 2- va 3-qo'shiq shuncha soniya keyin boshlanadi: 1-qo'shiq (eng ko'p bosiladigani) yakka holda tez tayyor bo'ladi,
# sekin internetda uchtasi bir vaqtda boshlansa hammasining tezligi bo'linib ketardi (o'lchangan: 2.3 s o'rniga 8.2 s).
PREFETCH_STAGGER = 2  # soniya
PREFETCH_FAIL_TTL = 120  # soniya: fonda xato bo'lgan qo'shiq darhol qaytadan yuklanmaydi
# 240 ham bor: uzun videoda 360p H.264 + ovoz 50 MB dan oshib ketadi (masalan, 13:47 lik video: 43+24 MB),
# bot video o'rniga faqat ovoz yuborardi. 240p (~45 MB) sig'adi — video video bo'lib boradi.
STANDARD_RES = (240, 360, 480, 720, 1080)
MAX_ITEMS = 20  # bitta postdan ko'pi bilan nechta fayl (2 ta albom)

PHOTO_EXT = {"jpg", "jpeg", "png", "webp"}
VIDEO_EXT = {"mp4", "mov", "m4v"}
ANIMATION_EXT = {"gif"}
PHOTO_MAX_BYTES = 10_000_000  # Telegram rasm sifatida 10 MB gacha qabul qiladi
URL_VIDEO_MAX = 20_000_000  # Telegram manzildan videoni 20 MB gacha o'zi oladi (rasmiy hujjat)
SOUND_MAX_BYTES = 25_000_000  # qo'shiqni topish uchun saytdan olinadigan ovoz/video (odatda ~0.5 MB)


@dataclass(frozen=True, slots=True)
class DirectSite:
    """Fayl manzili Telegram'ga beriladigan sayt: fayl bizning internetimizdan o'tmaydi (tez)."""

    hosts: tuple[str, ...]  # faqat shu serverlardagi fayllar
    photos: bool  # videosi yo'q postdagi rasmlar ham shu usulda (eng katta nusxasi)
    check_size: bool  # video hajmi oldindan so'raladi: 20 MB dan katta bo'lsa — oddiy yuklash
    # Saytning umumiy fayl serveri. Sayt bizga o'zimizga yaqin serverni beradi (masalan, Toshkentdagi);
    # Telegram esa Yevropada: umumiy manzil bilan u faylni o'ziga yaqin serverdan oladi (tezroq).
    global_host: str | None = None


DIRECT_SITES: dict[str, DirectSite] = {
    "instagram": DirectSite((".fbcdn.net", ".cdninstagram.com"), photos=True, check_size=False,
                            global_host="scontent.cdninstagram.com"),
    # Pinterest videolari 20 MB dan oshishi mumkin; rasmli pinlar avvalgidek (gallery-dl).
    "pinterest": DirectSite((".pinimg.com",), photos=False, check_size=True),
    # Facebook yo'q: uning HD fayli ko'pincha 20 MB dan katta yoki iPhone'da yomon ochiladigan VP9.
}
DIRECT_HOSTS = tuple(sorted({host for site in DIRECT_SITES.values() for host in site.hosts}))


class _YtdlpLog:
    """Bot ichidagi yt-dlp: ekranga yozmaydi (xato matni istisno ichida keladi)."""

    def debug(self, msg: str) -> None:
        pass

    info = debug
    error = debug

    def warning(self, msg: str) -> None:
        logger.debug("yt-dlp: %s", msg)


# Bot ichidagi yt-dlp sozlamalari: COMMON_ARGS bilan bir xil cheklovlar.
DIRECT_OPTS: dict[str, Any] = {
    "quiet": True,
    "noprogress": True,
    "noplaylist": True,
    "allowed_extractors": ["default", "-generic"],  # "istalgan sahifa" ekstraktori o'chiq
    "socket_timeout": 10,  # javobsiz ulanish tez aniqlanadi va qayta urinish boshlanadi
    "ignore_no_formats_error": True,  # rasmli postlar uchun: videosi yo'q bo'lsa ham ma'lumot kerak
    "playlistend": MAX_ITEMS,
    "logger": _YtdlpLog(),
}


# Ro'yxatdagi qo'shiqning ovozi (YouTube). Avval visionos (JS/deno siz: ~5x tezroq va yengilroq),
# bo'lmasa standart klientga qaytadi. M4A (AAC) — Telegram uni musiqa qilib ko'rsatadi.
AUDIO_OPTS: dict[str, Any] = {
    "quiet": True,
    "noprogress": True,
    "noplaylist": True,
    "allowed_extractors": ["default", "-generic"],
    "socket_timeout": 10,
    "retries": 3,
    "format": "ba[ext=m4a]/ba[acodec^=mp4a]/ba",
    "concurrent_fragments": 4,  # DASH bo'laklari bir vaqtda: bitta ulanishdan tezroq yuklanadi
    "extractor_args": {"youtube": {"player_client": ["visionos"]}},
    "logger": _YtdlpLog(),
}
AUDIO_OPTS_FALLBACK: dict[str, Any] = {k: v for k, v in AUDIO_OPTS.items() if k != "extractor_args"}
WARM_VIDEO = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # YouTube'ning eng birinchi videosi: doim ochiq
MAX_AUDIO_SECONDS = 50 * 60  # 50 daqiqa: 128 kbit/s da ~48 MB — Telegram limitiga sig'adi
AUDIO_EXT = {".m4a", ".mp3", ".webm", ".opus", ".ogg", ".aac"}
THUMB_URL = "https://i.ytimg.com/vi/{id}/mqdefault.jpg"  # 320x180 JPEG — Telegram muqova talabiga mos
THUMB_MAX_BYTES = 200_000  # Telegram muqovasi 200 KB gacha

# pin.it qisqa linklari: yt-dlp ularni tanimaydi, shuning uchun bot linkni o'zi ochadi.
SHORT_HOSTS = ("pin.it", "www.pin.it")
# Instagram akkauntsiz bermagan post (faqat akkaunt bilan ko'rinadi, "login required", vaqtincha cheklov):
# bot akkaunti sozlangan bo'lsa (INSTAGRAM_COOKIES), u bilan yana bir marta urinadi.
ACCOUNT_KINDS = ("hidden", "private", "blocked")
REDIRECT_HOPS = 5
EXPAND_TIMEOUT = 8
PIN_PHOTO_TIMEOUT = 20  # soniya: rasmli pin ro'yxatini shuncha kutamiz, bo'lmasa fondagi yt-dlp javobi ishlatiladi
_PIN_PATH = re.compile(r"^/pin/(\d+)")


# Sayt bilan shifrlangan ulanish tekshiruvi. Provayder yopgan sayt (masalan, TikTok O'zbekistonda) ulanish
# bosqichida javobsiz qoladi va yt-dlp ~45 s kutadi (2026-12-10 da tekshirilgan). Tekshiruv yuklash bilan
# bir vaqtda ishlaydi: ochiq saytga hech qanday kechikish qo'shmaydi.
REACH_TIMEOUT = 6  # soniya: ochiq sayt bilan TLS ulanish odatda 0.1–0.6 s
REACH_TTL = 300  # soniya: natija shuncha vaqt eslab qolinadi
YT_AUTH_TTL = 600  # soniya: YouTube "not a bot" desa, shu muddat cookie bilan ishlaydi


class DownloadError(Exception):
    """kind: private, blocked, unreachable, not_found, no_video, no_media, live, playlist, too_big, timeout, failed."""

    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(kind)
        self.kind = kind
        self.detail = detail


# Tartib muhim: birinchi mos kelgan qoida ishlaydi.
_ERROR_RULES: list[tuple[str, tuple[str, ...]]] = [
    # Saytning SSL sertifikati mos kelmadi: tarmoq filtri (masalan, DNS) sayt o'rniga o'z to'siq sahifasini
    # bergan (2026-12-10: kompyuterdagi OpenDNS instagram.com ni 146.112.61.104 ga yuborgan). Qayta urinish
    # foydasiz. Bu qoida birinchi: xato matnida "unable to download webpage" ham bor.
    ("unreachable", CERT_ERRORS),
    # Sayt robotlarni to'xtatdi yoki anonim so'rovlarni cheklab qo'ydi.
    ("blocked", ("not a bot", "rate-limit", "http error 429", "too many requests")),
    # Instagram postni akkauntsiz bermadi: yopiq, faqat akkaunt bilan ko'rinadi yoki o'chirilgan
    # (brauzerda akkauntsiz ochilganda "Post isn't available" — 2026-12-09 da tekshirilgan).
    ("hidden", ("empty media response",)),
    ("private", ("private", "login required", "requires login", "sign in to confirm your age",
                 "inappropriate for some users", "members-only", "log in to")),
    ("no_video", ("no video in this post", "no video formats found", "no video found")),
    ("live", ("is live", "live event")),
    ("not_found", ("video unavailable", "http error 404", "not available", "has been removed",
                   "does not exist", "unable to extract", "unsupported url")),
    ("too_big", ("max-filesize",)),
    # Sayt ochilmadi yoki rad etdi (masalan, internet tarmog'ida yopiq).
    ("blocked", ("http error 403", "blocked", "forbidden", "timed out", "unable to download webpage",
                 "connection")),
]


def is_network_error(text: str) -> bool:
    """Tarmoq uzilishi yoki javobsiz ulanish (qayta urinsa o'tishi mumkin). Sayt bloki bunga kirmaydi."""
    text = text.lower()
    if any(block in text for block in ("not a bot", "http error 429", "http error 403", "too many requests")):
        return False
    if any(cert in text for cert in CERT_ERRORS):  # tarmoq filtri: yangi ulanish ham xuddi shunday bo'ladi
        return False
    return any(needle in text for needle in NETWORK_ERRORS)


def _need_audio_fallback(exc: Exception) -> bool:
    """visionos ishlamaganda yoki tarmoq uzilganda standart YouTube klienti bilan qayta urinish kerakmi."""
    if isinstance(exc, asyncio.TimeoutError):
        return True
    text = str(exc).lower()
    if is_network_error(text):
        return True
    return any(needle in text for needle in (
        "requested format", "no video formats", "not a bot", "http error 403", "forbidden", "unable to extract",
    ))


def _yt_args(url: str, fallback: bool = False, cookies: Path | None = None) -> list[str]:
    return [] if fallback or cookies is not None or check_link(url).site != "youtube" else YOUTUBE_FAST_ARGS


def classify_error(stderr: str) -> str:
    text = stderr.lower()
    for kind, needles in _ERROR_RULES:
        if any(n in text for n in needles):
            return kind
    return "failed"


@dataclass(slots=True)
class VideoInfo:
    title: str
    duration: float | None
    formats: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class QualityOption:
    res: int  # 360, 480, 720, 1080 (videoning kichik tomoni)
    size: int | None  # taxminiy hajm, bayt; None — noma'lum


@dataclass(slots=True)
class MediaFile:
    """Yuklangan bitta fayl."""

    path: Path
    kind: str  # "video" | "photo" | "animation" | "document"
    duration: int | None = None
    width: int | None = None
    height: int | None = None


@dataclass(slots=True)
class RemoteFile:
    """Saytdagi tayyor fayl manzili. Telegram uni o'zi yuklab oladi."""

    url: str
    kind: str  # "video" | "photo"
    duration: int | None = None
    width: int | None = None
    height: int | None = None
    # Sayt bergan asl manzil: Telegram ololmasa, fayl shu yerdan yuklanadi (bizga eng yaqin server).
    local_url: str | None = None


@dataclass(slots=True)
class AudioFile:
    path: Path
    title: str  # video nomi, masalan "ANDROMEDA - MONTAGEM COMA (Super Slowed)"
    channel: str
    duration: int | None = None
    thumb: Path | None = None  # muqova (JPEG); olinmasa — None


@dataclass(slots=True)
class FetchResult:
    files: list[MediaFile | RemoteFile]
    title: str
    song: tuple[str, str] | None = None  # (ijrochi, nomi): sayt videodagi qo'shiqni aytgan bo'lsa (TikTok, YouTube)
    # Bitta videoli Instagram/Pinterest posti: qo'shiqni topish uchun ovoz shu manzildan olinadi (Telegram'dan emas).
    sound_url: str | None = None


# "original sound - user" — muallifning o'z ovozi, qo'shiq nomi emas.
_ORIGINAL_SOUND = re.compile(r"original (sound|audio)|оригинальный звук|son original|sonido original|suono originale",
                             re.IGNORECASE)


def song_hint(info: dict[str, Any]) -> tuple[str, str] | None:
    """Video ma'lumotidagi qo'shiq (yt-dlp: track va artists/artist). Yo'q bo'lsa — None."""
    track = str(info.get("track") or "").strip()
    artists = info.get("artists") or ([info["artist"]] if info.get("artist") else [])
    artist = ", ".join(str(a).strip() for a in artists if a).strip()
    if not track or not artist or _ORIGINAL_SOUND.search(track):
        return None
    return artist, track


def _cdn_url(url: Any, hosts: tuple[str, ...] = DIRECT_HOSTS) -> bool:
    parts = urlsplit(url) if isinstance(url, str) else None
    return bool(parts and parts.scheme == "https" and (parts.hostname or "").endswith(hosts))


def _for_telegram(url: str, site: DirectSite) -> tuple[str, str | None]:
    """(Telegram uchun manzil, asl manzil). Fayl o'sha, imzosi o'sha — faqat server nomi umumiysi."""
    if site.global_host is None:
        return url, None
    parts = urlsplit(url)
    if parts.hostname == site.global_host:
        return url, None
    return parts._replace(netloc=site.global_host).geturl(), url


def _remote(url: str, site: DirectSite, kind: str, duration: int | None = None,
            width: int | None = None, height: int | None = None) -> RemoteFile:
    telegram_url, local_url = _for_telegram(url, site)
    return RemoteFile(telegram_url, kind, duration, width, height, local_url)


def _direct_item(entry: dict[str, Any], site: DirectSite) -> RemoteFile | None:
    """Postdagi bitta fayl: video bo'lsa — tayyor MP4 (ovozi bilan), rasm bo'lsa — eng katta nusxasi."""
    formats = entry.get("formats") or []
    if formats:
        # Bitta tayyor fayl kerak: DASH/HLS qismlari (alohida video yoki ovoz, bo'laklar) emas.
        # acodec "none" — ovozsiz qism; None — noma'lum (tayyor fayllarda shunday, ovozi bor).
        ready = [f for f in formats if f.get("ext") == "mp4" and f.get("protocol") == "https"
                 and f.get("vcodec") != "none" and f.get("acodec") != "none"
                 and not str(f.get("format_id", "")).startswith("dash")
                 and _cdn_url(f.get("url"), site.hosts)]
        if not ready:
            return None
        # Eng tiniq tayyor nusxa: o'lcham (piksel) bo'yicha, teng bo'lsa bitrate bo'yicha.
        # (Avval ro'yxat oxirgisi olinardi — yt-dlp tartibiga ishonch edi.)
        best = max(ready, key=lambda f: ((f.get("width") or 0) * (f.get("height") or 0),
                                        f.get("tbr") or 0, f.get("filesize") or 0))
        duration = entry.get("duration")
        return _remote(best["url"], site, "video", int(duration) if duration else None,
                       best.get("width"), best.get("height"))
    if not site.photos:
        return None
    thumbs = [th for th in entry.get("thumbnails") or [] if _cdn_url(th.get("url"), site.hosts)]
    if not thumbs:
        return None
    sized = [th for th in thumbs if th.get("width") and th.get("height")]
    best_thumb = max(sized, key=lambda th: th["width"] * th["height"]) if sized else thumbs[-1]
    return _remote(best_thumb["url"], site, "photo")


def _sound_url(entry: dict[str, Any], site: DirectSite) -> str | None:
    """Qo'shiqni topish uchun eng kichik fayl: postdagi faqat-ovoz qismi (Instagram: ~45 kbit/s, ~0.3 MB/daqiqa).

    Bo'lmasa — eng kichik tayyor MP4 (ovozi bilan). Sayt serveri bo'lmagan manzil olinmaydi.
    """
    formats = [f for f in entry.get("formats") or [] if _cdn_url(f.get("url"), site.hosts)]
    audio = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    if audio:
        return min(audio, key=lambda f: f.get("tbr") or f.get("abr") or 0)["url"]
    ready = [f for f in formats if f.get("ext") == "mp4" and f.get("protocol") == "https"
             and f.get("vcodec") != "none" and f.get("acodec") != "none"
             and not str(f.get("format_id", "")).startswith("dash")]
    return ready[0]["url"] if ready else None  # yt-dlp tartibi: birinchisi — eng kichigi


def _skip_instagram_precheck(ydl: Any) -> None:
    """Instagram'dan post ma'lumotini olishdan oldingi "post ochiqmi?" so'rovini o'tkazib yuborish.

    yt-dlp avval alohida so'rov yuboradi (~0.5–0.8 s), keyin ma'lumotning o'zini so'raydi. Ma'lumot
    so'rovining o'zi faqat ochiq postlarni beradi: yopiq post baribir kelmaydi (sinab ko'rilgan).
    csrftoken cookie hali olinmagan bo'lsa, birinchi marta ruxsat beriladi (GraphQL ishlashi uchun).
    """
    try:
        extractor = ydl.get_info_extractor("Instagram")
    except Exception:  # yt-dlp o'zgargan bo'lsa — oddiy tartib
        logger.debug("Instagram ekstraktori topilmadi", exc_info=True)
        return
    original = extractor._download_json
    get_cookies = getattr(extractor, "_get_cookies", None)

    def download_json(url_or_request: Any, *args: Any, **kwargs: Any) -> Any:
        if "/web/get_ruling_for_content/" in str(getattr(url_or_request, "url", url_or_request)):
            if not callable(get_cookies) or get_cookies("https://www.instagram.com").get("csrftoken"):
                return {"status": "ok"}
            return original(url_or_request, *args, **kwargs) or {"status": "ok"}
        return original(url_or_request, *args, **kwargs)

    extractor._download_json = download_json


def _dig(data: Any, *path: str) -> Any:
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _ig_thumbs(node: Any) -> list[dict[str, Any]]:
    """Instagram media obyektidan rasm variantlari (URL faqat Instagram CDN)."""
    if not isinstance(node, dict):
        return []
    hosts = DIRECT_SITES["instagram"].hosts
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def push(url: Any, w: Any = None, h: Any = None) -> None:
        if isinstance(url, str) and url not in seen and _cdn_url(url, hosts):
            seen.add(url)
            item: dict[str, Any] = {"url": url}
            if isinstance(w, int) and w > 0 and isinstance(h, int) and h > 0:
                item["width"], item["height"] = w, h
            found.append(item)

    for c in _dig(node, "image_versions2", "candidates") or []:
        if isinstance(c, dict):
            push(c.get("url"), c.get("width"), c.get("height"))
    for c in node.get("display_resources") or []:
        if isinstance(c, dict):
            push(c.get("src"), c.get("config_width"), c.get("config_height"))
    for key in ("display_url", "thumbnail_src", "thumbnail_url"):
        push(node.get(key))
    return found


def _ig_video_url(node: Any) -> str | None:
    """Instagram media obyektidan eng tiniq tayyor video manzili."""
    if not isinstance(node, dict):
        return None
    hosts = DIRECT_SITES["instagram"].hosts
    direct = node.get("video_url")
    if isinstance(direct, str) and _cdn_url(direct, hosts):
        return direct
    versions = [v for v in node.get("video_versions") or []
                if isinstance(v, dict) and _cdn_url(v.get("url"), hosts)]
    if not versions:
        return None
    best = max(versions, key=lambda v: (v.get("width") or 0) * (v.get("height") or 0))
    return best["url"]


def _add_instagram_photos(info: Any, product_info: Any) -> None:
    """yt-dlp image_versions2 dan tashqari display_url / display_resources / sidecar rasmlarini ham saqlab qoladi."""
    if isinstance(product_info, list):
        product_info = product_info[0] if product_info else None
    if not isinstance(info, dict) or not isinstance(product_info, dict):
        return
    if info.get("_type") == "playlist":
        for raw, entry in zip(product_info.get("carousel_media") or [], info.get("entries") or []):
            if isinstance(entry, dict) and not entry.get("formats") and not entry.get("thumbnails"):
                if thumbs := _ig_thumbs(raw):
                    entry["thumbnails"] = thumbs
        return
    edges = _dig(product_info, "edge_sidecar_to_children", "edges")
    if isinstance(edges, list) and edges:
        entries: list[dict[str, Any]] = []
        for edge in edges:
            node = edge.get("node") if isinstance(edge, dict) else None
            if not isinstance(node, dict):
                continue
            vurl = _ig_video_url(node) if (node.get("is_video") or node.get("video_url") or node.get("video_versions")) else None
            thumbs = _ig_thumbs(node)
            if vurl:
                entries.append({"formats": [{"url": vurl, "ext": "mp4", "protocol": "https"}], "thumbnails": thumbs})
            elif thumbs:
                entries.append({"formats": [], "thumbnails": thumbs})
        if entries:
            info["_type"], info["entries"] = "playlist", entries
            return
    if not info.get("formats") and not info.get("thumbnails"):
        if thumbs := _ig_thumbs(product_info):
            info["thumbnails"] = thumbs


def instagram_song(product: Any) -> tuple[str, str] | None:
    """Instagram postiga qo'yilgan qo'shiq: (ijrochi, nomi). Instagram uni reel ostida "♫ Ijrochi · Nomi" deb
    ko'rsatadi. Shazam kerak emas, javob darhol.

    Muallifning o'z ovozi ("original audio") qo'shiq nomi emas: None (unga Shazam kerak).
    Maydonlar gallery-dl o'qiydigan joylar bilan bir xil (gallery_dl/extractor/instagram.py, _extract_audio).
    """
    if isinstance(product, list):
        product = product[0] if product else None
    if not isinstance(product, dict):
        return None
    for holder in ("clips_metadata", "music_metadata"):  # reel; musiqali rasmli post
        music = _dig(product, holder, "music_info")
        asset = _dig(music, "music_asset_info")
        if not isinstance(asset, dict):
            continue
        title = str(asset.get("title") or "").strip()
        artist = str(asset.get("display_artist") or _dig(music, "music_consumption_info", "display_artist")
                     or "").strip()
        if not artist:  # bir nechta qo'shiqdan yig'ilgan (mashup)
            parts = asset.get("audio_parts") or []
            artist = ", ".join(str(a).strip() for p in parts if isinstance(p, dict) and (a := p.get("display_artist")))
        if title and artist:
            return artist, title
    attribution = product.get("clips_music_attribution_info")  # eski ko'rinish
    if isinstance(attribution, dict) and not attribution.get("uses_original_audio"):
        title = str(attribution.get("song_name") or "").strip()
        artist = str(attribution.get("artist_name") or "").strip()
        if title and artist:
            return artist, title
    return None


def _music_note(product: Any) -> str:
    """Logga: Instagram javobida qo'shiq haqida nima bor edi (haqiqiy sinovda tekshirish uchun)."""
    if isinstance(product, list):
        product = product[0] if product else None
    if not isinstance(product, dict):
        return "post ma'lumoti yo'q"
    if _dig(product, "clips_metadata", "original_sound_info") or _dig(
            product, "clips_music_attribution_info", "uses_original_audio"):
        return "original ovoz (qo'shiq nomi yo'q, Shazam kerak)"
    if any(key in product for key in ("clips_metadata", "music_metadata", "clips_music_attribution_info")):
        return "musiqa bo'limi bor, lekin qo'shiq nomi yo'q"
    return "musiqa ma'lumoti kelmadi"


def _read_instagram_music(ydl: Any) -> None:
    """yt-dlp Instagram postidagi qo'shiq nomini tashlab yuboradi: uni ma'lumotga track/artists qilib qo'shamiz.

    Keyin song_hint() uni oladi va qo'shiq Shazam'siz topiladi. yt-dlp o'zgarib, metod boshqa nom bilan
    chiqsa — hech narsa buzilmaydi: oddiy tartib (qo'shiq Shazam bilan topiladi).
    """
    try:
        extractor = ydl.get_info_extractor("Instagram")
        original = extractor._extract_product
    except Exception:  # yt-dlp o'zgargan bo'lsa — oddiy tartib
        logger.debug("Instagram ekstraktorida _extract_product topilmadi", exc_info=True)
        return

    def extract_product(product_info: Any, *args: Any, **kwargs: Any) -> Any:
        info = original(product_info, *args, **kwargs)
        try:
            _add_instagram_photos(info, product_info)
        except Exception:  # noqa: BLE001 — rasm to'ldirish buzilsa ham asosiy javob qoladi
            logger.debug("Instagram rasm ma'lumoti to'ldirilmadi", exc_info=True)
        try:
            song = instagram_song(product_info)
            if song is None:
                logger.info("Instagram: %s", _music_note(product_info))
            elif isinstance(info, dict):
                logger.info("Instagram: qo'shiq postning o'zidan: %s — %s", *song)
                for target in (info, *(e for e in info.get("entries") or [] if isinstance(e, dict))):
                    target["track"], target["artists"] = song[1], [song[0]]
        except Exception:  # noqa: BLE001 — qo'shiq nomi o'qilmasa ham video yuboriladi
            logger.debug("Instagram qo'shiq ma'lumoti o'qilmadi", exc_info=True)
        return info

    extractor._extract_product = extract_product


def _open_instagram(ydl: Any) -> None:
    ydl.get_info_extractor("Instagram").initialize()  # sessiya: cookie va kalit (akkauntsiz)


def _setup_direct_ydl(ydl: Any) -> None:
    """Hovuzdagi har bir obyektga: Instagram tekshiruvini o'tkazib yuborish + qo'shiq nomini o'qish."""
    _skip_instagram_precheck(ydl)
    _read_instagram_music(ydl)


def _remote_size(url: str) -> int | None:
    """Fayl hajmi (HEAD so'rovi). Bilib bo'lmasa — None."""
    try:
        request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=10) as resp:
            size = resp.headers.get("Content-Length")
        return int(size) if size and size.isdigit() else None
    except OSError:
        return None


_IMAGE_MIME = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _image_ext(content_type: str | None) -> str | None:
    if not content_type:
        return None
    mime = content_type.split(";", 1)[0].strip().lower()
    return _IMAGE_MIME.get(mime)


def _save_cdn_url(url: str, target: Path, limit: int, hosts: tuple[str, ...] = DIRECT_HOSTS) -> str | None:
    """Faylni yuklab oladi (limitdan katta bo'lsa to'xtaydi) va Content-Type ni qaytaradi. Xato bo'lsa — DownloadError."""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=30) as resp, target.open("wb") as out:
            if not _cdn_url(resp.geturl(), hosts):
                raise DownloadError("failed", "unexpected redirect")
            total = 0
            while chunk := resp.read(256 * 1024):
                total += len(chunk)
                if total > limit:
                    raise DownloadError("too_big")
                out.write(chunk)
            headers = getattr(resp, "headers", None)
            return headers.get("Content-Type") if headers else None
    except OSError as exc:  # internet xatolari (urllib xatolari ham OSError)
        raise DownloadError(classify_error(str(exc)), str(exc)[-600:]) from None


def _save_url(url: str, target: Path, limit: int) -> None:
    """Faylni yuklab oladi (limitdan katta bo'lsa to'xtaydi). Xato bo'lsa — DownloadError."""
    _save_cdn_url(url, target, limit, DIRECT_HOSTS)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # yo'naltirishga o'zimiz ergashamiz: har bir manzil tekshiriladi


async def _tls_reachable(host: str) -> bool:
    """Sayt bilan shifrlangan (TLS) ulanish o'rnatiladimi (sahifa so'ralmaydi)."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, 443, ssl=ssl.create_default_context(), server_hostname=host),
            REACH_TIMEOUT)
    except (OSError, asyncio.TimeoutError):  # ssl xatolari ham OSError
        return False
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return True


def _redirect_of(url: str) -> tuple[int, str | None]:
    """Bitta so'rov, yo'naltirishga ergashmasdan: (javob kodi, Location)."""
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with opener.open(request, timeout=EXPAND_TIMEOUT) as response:
            return response.status, None
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers.get("Location")


def _pinterest_host(host: str) -> bool:
    return host in SHORT_HOSTS or host == "pinterest.com" or host.endswith(".pinterest.com")


def expand_pin_it(url: str, redirect_of: Any = _redirect_of) -> str:
    """pin.it/ABC -> https://www.pinterest.com/pin/123/.

    pin.it avval api.pinterest.com ga, u pin sahifasiga yo'naltiradi (2026-12-09 da tekshirilgan).
    Har bir qadamda manzil tekshiriladi: faqat pin.it va *.pinterest.com, faqat https.
    """
    current = url
    for _ in range(REDIRECT_HOPS):
        parts = urlsplit(current)
        try:
            port = parts.port
        except ValueError:
            port = -1
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or port not in (None, 443) or parts.username or not _pinterest_host(host):
            raise DownloadError("not_found", f"pin.it boshqa manzilga yo'naltirdi: {host}")
        pin = _PIN_PATH.match(parts.path)
        if pin and host not in SHORT_HOSTS:
            return f"https://www.pinterest.com/pin/{pin.group(1)}/"
        try:
            status, location = redirect_of(current)
        except OSError as exc:  # internet xatolari (urllib xatolari ham OSError)
            raise DownloadError(classify_error(str(exc)), str(exc)[-300:]) from None
        if status not in (301, 302, 303, 307, 308) or not location:
            raise DownloadError("not_found", f"pin.it: javob {status}, pin sahifasi emas")
        current = urljoin(current, location)
    raise DownloadError("not_found", "pin.it: yo'naltirishlar juda ko'p")


def _enable_player_cache() -> bool:
    """YouTube pleyerining tayyorlangan kodi keshda saqlanadi: qo'shiq ma'lumoti 6.6–8.7 s o'rniga 2.8–3.0 s.

    Bu yt-dlp ning hujjatlashtirilmagan ichki sozlamasi (mualliflar uni fayllar katta va eskilari
    o'chirilmagani uchun o'chirib qo'ygan). Bizda kesh botning vaqtinchalik papkasida: bot har yoqilganda
    tozalanadi. yt-dlp yangilanib sozlama yo'qolsa — hech narsa buzilmaydi, faqat sekinroq (2026-12-10).
    """
    try:
        from yt_dlp.extractor.youtube.jsc._builtin import ejs
    except ImportError:
        return False
    base = getattr(ejs, "EJSBaseJCP", None)
    if base is None or not hasattr(base, "_ENABLE_PREPROCESSED_PLAYER_CACHE"):
        return False
    base._ENABLE_PREPROCESSED_PLAYER_CACHE = True
    return True


def _extract_audio_ydl(ydl: yt_dlp.YoutubeDL, url: str, workdir: Path) -> dict[str, Any]:
    # Qayta tayinlash (lug'atni o'zgartirmaslik): params boshqa obyektlar bilan bo'lingan bo'lishi mumkin.
    ydl.params = {**ydl.params, "outtmpl": {"default": str(workdir / "audio.%(ext)s")}}
    info = ydl.extract_info(url, download=False)
    if info.get("_type") == "playlist":
        raise DownloadError("playlist")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise DownloadError("live")
    if (info.get("duration") or 0) > MAX_AUDIO_SECONDS:
        raise DownloadError("too_big")
    return ydl.process_ie_result(info, download=True)


def _download_audio(url: str, workdir: Path, pool: YdlPool) -> dict[str, Any]:
    """YouTube videosining ovozini yuklaydi (alohida oqimda ishlaydi). Jonli efir va juda uzunlari olinmaydi."""
    with pool.get() as ydl:
        return _extract_audio_ydl(ydl, url, workdir)


def _download_audio_cookies(
    url: str, workdir: Path, cookiefile: Path, max_bytes: int, cachedir: Path,
) -> dict[str, Any]:
    """YouTube ovozini cookie bilan yuklaydi (visionos cookies'ni qo'llamaydi, standart klient ishlatiladi)."""
    opts = {
        **AUDIO_OPTS_FALLBACK,
        "max_filesize": max_bytes,
        "cachedir": str(cachedir),
        "cookiefile": str(cookiefile),
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        return _extract_audio_ydl(ydl, url, workdir)


_IG_POST = re.compile(r"^https?://(?:www\.)?instagram\.com(?:/(?!share/)[^/?#]+)?/(?:p|tv|reels?)/([A-Za-z0-9_-]+)", re.IGNORECASE)
_IG_CONTEXT_RE = re.compile(r'"contextJSON"\s*:\s*"((?:\\.|[^"\\])*)"')
_IG_SCRIPT_JSON_RE = re.compile(r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE)
_IG_IMG_TAG_RE = re.compile(r"<img\b[^>]+>", re.DOTALL | re.IGNORECASE)
_IG_VIDEO_SRC_RE = re.compile(r'<video\b[^>]*\bsrc=(["\'])(.*?)\1', re.DOTALL | re.IGNORECASE)
_IG_SRC_ATTR_RE = re.compile(r'\bsrc=(["\'])(.*?)\1', re.DOTALL | re.IGNORECASE)
_IG_SRCSET_ATTR_RE = re.compile(r'\bsrcset=(["\'])(.*?)\1', re.DOTALL | re.IGNORECASE)
_IG_OG_IMAGE_RE = re.compile(
    r'<meta\b(?=[^>]*\bproperty=(["\'])og:image\1)[^>]*\bcontent=(["\'])(.*?)\2',
    re.DOTALL | re.IGNORECASE,
)


def _walk_ig_media(obj: Any) -> list[dict[str, Any]]:
    """JSON ichidan Instagram media tugunlarini (karusel yoki yakka post) topadi."""
    found: list[dict[str, Any]] = []
    stack: list[tuple[Any, int]] = [(obj, 0)]
    while stack:
        cur, depth = stack.pop()
        if depth > 14:
            continue
        if isinstance(cur, dict):
            if "shortcode_media" in cur and isinstance(cur["shortcode_media"], dict):
                found.append(cur["shortcode_media"])
                continue
            if "xig_polaris_media" in cur and isinstance(cur["xig_polaris_media"], dict):
                gated = cur["xig_polaris_media"].get("if_not_gated_logged_out")
                if isinstance(gated, dict):
                    found.append(gated)
                    continue
            if any(k in cur for k in ("carousel_media", "edge_sidecar_to_children", "image_versions2", "display_resources", "display_url")):
                found.append(cur)
                continue
            for v in cur.values():
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
        elif isinstance(cur, list):
            for v in cur:
                if isinstance(v, (dict, list)):
                    stack.append((v, depth + 1))
    return found


def _extract_embed_node_items(node: dict[str, Any]) -> list[tuple[str, str]]:
    """Instagram media tugunidan [("photo"|"video", url), ...] ro'yxatini chiqaradi."""
    children: list[dict[str, Any]] = []
    if isinstance(cm := node.get("carousel_media"), list):
        children = [c for c in cm if isinstance(c, dict)]
    elif isinstance(edges := _dig(node, "edge_sidecar_to_children", "edges"), list):
        children = [e["node"] for e in edges if isinstance(e, dict) and isinstance(e.get("node"), dict)]
    else:
        children = [node]

    items: list[tuple[str, str]] = []
    for child in children:
        if child.get("is_video") or child.get("video_url") or child.get("video_versions"):
            if vurl := _ig_video_url(child):
                items.append(("video", vurl))
            continue
        thumbs = _ig_thumbs(child)
        if thumbs:
            sized = [th for th in thumbs if th.get("width") and th.get("height")]
            best = max(sized, key=lambda th: th["width"] * th["height"]) if sized else thumbs[0]
            items.append(("photo", best["url"]))
    return items


def _dedupe_media_items(items: list[tuple[str, str]]) -> list[tuple[str, str]]:
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str]] = []
    for kind, url in items:
        key = (kind, url.split("?", 1)[0])
        if key in seen:
            continue
        seen.add(key)
        out.append((kind, url))
        if len(out) >= MAX_ITEMS:
            break
    return out


def _best_srcset_url(tag: str, hosts: tuple[str, ...]) -> str | None:
    if m := _IG_SRCSET_ATTR_RE.search(tag):
        best_url, best_w = None, -1
        for part in html.unescape(m.group(2)).split(","):
            pieces = part.strip().split()
            if not pieces or not _cdn_url(pieces[0], hosts):
                continue
            w = int(pieces[1][:-1]) if len(pieces) > 1 and pieces[1].endswith("w") and pieces[1][:-1].isdigit() else 0
            if w >= best_w:
                best_url, best_w = pieces[0], w
        if best_url:
            return best_url
    if m := _IG_SRC_ATTR_RE.search(tag):
        candidate = html.unescape(m.group(2)).strip()
        if _cdn_url(candidate, hosts):
            return candidate
    return None


def _parse_instagram_embed(page: str) -> list[tuple[str, str]]:
    """Instagram /embed/captioned/ HTML sahifasidan ochiq rasm/video manzillarini ajratib oladi."""
    if not page or "/accounts/login/" in page[:4000]:
        return []
    hosts = DIRECT_SITES["instagram"].hosts

    # 1. Ichki JSON (contextJSON / gql_data / data-sjs): karuselning hamma rasmlarini ham beradi.
    payloads: list[Any] = []
    for m in _IG_CONTEXT_RE.finditer(page):
        with contextlib.suppress(ValueError, TypeError):
            unquoted = json.loads(f'"{m.group(1)}"')
            payloads.append(json.loads(unquoted))
    for m in _IG_SCRIPT_JSON_RE.finditer(page):
        raw = m.group(1).strip()
        if any(k in raw for k in ("shortcode_media", "xig_polaris_media", "carousel_media", "display_url", "image_versions2")):
            with contextlib.suppress(ValueError, TypeError):
                payloads.append(json.loads(raw))
    for payload in payloads:
        for node in _walk_ig_media(payload):
            if items := _dedupe_media_items(_extract_embed_node_items(node)):
                return items

    # 2. DOM zaxirasi: EmbeddedMediaImage / <video src> / og:image.
    dom_items: list[tuple[str, str]] = []
    for m in _IG_VIDEO_SRC_RE.finditer(page):
        vurl = html.unescape(m.group(2)).strip()
        if _cdn_url(vurl, hosts):
            dom_items.append(("video", vurl))
    for m in _IG_IMG_TAG_RE.finditer(page):
        tag = m.group(0)
        if "EmbeddedMediaImage" in tag:
            if u := _best_srcset_url(tag, hosts):
                dom_items.append(("photo", u))
    if not dom_items:
        for m in _IG_IMG_TAG_RE.finditer(page):
            tag = m.group(0)
            if "EmbeddedAvatar" in tag:
                continue
            if (u := _best_srcset_url(tag, hosts)) and "t51.2885-19" not in u and "/s150x150/" not in u:
                dom_items.append(("photo", u))
    if not dom_items:
        for m in _IG_OG_IMAGE_RE.finditer(page):
            u = html.unescape(m.group(3)).strip()
            if _cdn_url(u, hosts) and "t51.2885-19" not in u:
                dom_items.append(("photo", u))
    return _dedupe_media_items(dom_items)


def _fetch_embed_html(url: str) -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.instagram.com/",
    }
    try:
        from curl_cffi import requests as cf_requests  # Chrome TLS barmoq izi: Instagram embed tekshiruvidan o'tadi
        resp = cf_requests.get(url, impersonate="chrome", headers=headers, timeout=10, allow_redirects=True)
        if resp.status_code != 200 or "/accounts/login/" in str(resp.url):
            return ""
        return resp.text or ""
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001 — tarmoq/SSL/impersonate xatosi asosiy oqimni to'xtatmasin
        logger.debug("Instagram embed olinmadi (%s): %r", url, exc)
        return ""
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status != 200 or "/accounts/login/" in resp.geturl():
                return ""
            return resp.read(2_000_000).decode("utf-8", errors="ignore")
    except OSError as exc:
        logger.debug("Instagram embed urllib xatosi (%s): %r", url, exc)
        return ""


def _instagram_photos(url: str) -> list[tuple[str, str]]:
    """Instagram ochiq posti (/embed/captioned/) dan rasmlar/video manzillari (akkauntsiz zaxira)."""
    match = _IG_POST.match(url.strip())
    if not match:
        return []
    shortcode = match.group(1)
    base = f"https://www.instagram.com/p/{shortcode}/embed/captioned/"
    items = _parse_instagram_embed(_fetch_embed_html(base))
    raw_idx = parse_qs(urlsplit(url).query).get("img_index", [""])[0]
    if len(items) <= 1 and raw_idx.isdigit() and int(raw_idx) > 1:
        indexed = _parse_instagram_embed(_fetch_embed_html(f"{base}?img_index={int(raw_idx)}"))
        if indexed and (not items or indexed[0][1].split("?", 1)[0] != items[0][1].split("?", 1)[0]):
            return indexed
    return items


def _has_unsafe_url(entries: list[dict[str, Any]], hosts: tuple[str, ...]) -> bool:
    for entry in entries:
        for fmt in entry.get("formats") or []:
            if isinstance(u := fmt.get("url"), str) and not _cdn_url(u, hosts):
                return True
        for th in entry.get("thumbnails") or []:
            if isinstance(u := th.get("url"), str) and not _cdn_url(u, hosts):
                return True
    return False


PIN_PHOTO_EXT = {"jpg", "jpeg", "png", "webp"}


def _pin_photos(url: str) -> list[str]:
    """Pinterest pinidagi rasmlarning manzillari (gallery-dl, yuklamasdan). Bot ichida: ~2 s.

    Rasmdan boshqa narsa (video, GIF) bo'lsa — bo'sh ro'yxat: oddiy yuklash ishlatiladi.
    """
    from gallery_dl.extractor.message import Message
    from gallery_dl.extractor.pinterest import PinterestPinExtractor

    # To'g'ridan-to'g'ri pin extractori: extractor.find() boshqa saytlarning yuzlab modulini ham
    # yuklab chiqadi (~2 s, 2026-12-10 da o'lchangan).
    found = PinterestPinExtractor.from_url(url)
    if found is None:
        return []
    urls = []
    for msg in found:
        if msg[0] != Message.Url:
            continue
        link, data = msg[1], msg[2]
        ext = str(data.get("extension") or "").lower()
        if ext not in PIN_PHOTO_EXT or not _cdn_url(link, DIRECT_SITES["pinterest"].hosts):
            return []
        urls.append(link)
        if len(urls) >= MAX_ITEMS:
            break
    return urls


def _save_thumbnail(vid: str, target: Path) -> bool:
    """Qo'shiq muqovasi (YouTube rasmi). Olinmasa — False: qo'shiq muqovasiz yuboriladi."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
        return False
    try:
        request = urllib.request.Request(THUMB_URL.format(id=vid), headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=10) as resp:
            data = resp.read(THUMB_MAX_BYTES + 1)
    except OSError as exc:
        logger.info("Muqova olinmadi: %r", exc)
        return False
    if not data or len(data) > THUMB_MAX_BYTES:
        return False
    target.write_bytes(data)
    return True


def _size(fmt: dict[str, Any], duration: float | None) -> int | None:
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if not size and fmt.get("tbr") and duration:
        size = fmt["tbr"] * 1000 / 8 * duration  # tbr — kbit/s
    return int(size) if size else None


def _has_size(fmt: dict[str, Any]) -> bool:
    return bool(fmt.get("filesize") or fmt.get("filesize_approx"))


def _is_hls(fmt: dict[str, Any]) -> bool:
    return "m3u8" in str(fmt.get("protocol") or "").lower()


def quality_options(info: VideoInfo, max_bytes: int) -> list[QualityOption]:
    """YouTube sifatlari: 240/360/480/720/1080 dan bori, hajmi limitga sig'adiganlari."""
    audio = [f for f in info.formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")]
    best_audio = max(
        audio,
        key=lambda f: (str(f.get("acodec")).startswith("mp4a"), not _is_hls(f), _has_size(f), f.get("tbr") or 0),
        default=None,
    )
    audio_size = (_size(best_audio, info.duration) or 0) if best_audio else 0

    by_res: dict[int, dict[str, Any]] = {}
    for f in info.formats:
        if f.get("vcodec") in (None, "none") or not f.get("width") or not f.get("height"):
            continue
        res = min(f["width"], f["height"])  # tik video uchun ham 1080x1920 -> 1080p
        best = by_res.get(res)
        # m3u8 (HLS) formatlarda filesize yo'q, tbr esa sun'iy katta chiqib videoni "50 MB dan katta" qilib ko'rsatadi.
        rank = (str(f.get("vcodec")).startswith("avc1"), not _is_hls(f), _has_size(f), f.get("tbr") or 0)
        if best is None or rank > (
            str(best.get("vcodec")).startswith("avc1"), not _is_hls(best), _has_size(best), best.get("tbr") or 0,
        ):
            by_res[res] = f

    targets = [r for r in STANDARD_RES if r in by_res]
    if not targets:  # juda eski/kichik video: borining eng yaxshisi
        small = [r for r in by_res if r <= max(STANDARD_RES)]
        targets = [max(small)] if small else []

    options = []
    for res in targets:
        fmt = by_res[res]
        video_size = _size(fmt, info.duration)
        has_audio = fmt.get("acodec") not in (None, "none")
        total = None if video_size is None else video_size + (0 if has_audio else audio_size)
        if total is not None and total > max_bytes:
            continue
        options.append(QualityOption(res=res, size=total))
    return options


def _chosen_res(stdout: str) -> int | None:
    """"RES 1280 720" qatoridan videoning kichik tomonini oladi (720). Bir nechta bo'lsa — birinchisi."""
    for line in stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[0] == "RES" and parts[1].isdigit() and parts[2].isdigit():
            return min(int(parts[1]), int(parts[2]))
    return None


def kind_of(path: Path) -> str | None:
    """Fayl turini kengaytmasi va hajmidan aniqlaydi. None — yuborilmaydi."""
    ext = path.suffix.lower().lstrip(".")
    if ext in VIDEO_EXT:
        return "video"
    if ext in ANIMATION_EXT:
        return "animation"
    if ext in PHOTO_EXT:
        return "photo" if path.stat().st_size <= PHOTO_MAX_BYTES else "document"
    return None


async def probe_video(path: Path) -> tuple[int | None, int | None, int | None]:
    """ffprobe bilan (uzunlik soniyada, eni, bo'yi). Aniqlab bo'lmasa — None."""
    if shutil.which("ffprobe") is None:
        return None, None, None
    proc = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height:format=duration", "-of", "json", str(path),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 30)
        data = json.loads(out or b"{}")
    except (asyncio.TimeoutError, ValueError):
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        return None, None, None
    stream = (data.get("streams") or [{}])[0]
    duration = data.get("format", {}).get("duration")
    return (round(float(duration)) if duration else None, stream.get("width"), stream.get("height"))


async def run_tool(cmd: list[str], args: list[str], timeout: float, check: bool = True) -> tuple[str, str]:
    """Dasturni ishga tushiradi. Qaytaradi: (stdout, stderr). check=True va xato bo'lsa — DownloadError."""
    try:
        code, stdout, stderr = await run_process([*cmd, *args], timeout)
    except ProcessTimeout:
        raise DownloadError("timeout") from None
    if check and code != 0:
        kind = classify_error(stderr)
        logger.warning("%s xatosi (%s): %s", cmd[-1], kind, stderr.strip()[-600:])
        raise DownloadError(kind, stderr[-600:])
    return stdout, stderr


class Downloader:
    def __init__(self, tmp_dir: Path, max_bytes: int, prefetch_count: int = 0) -> None:
        self.tmp_dir = tmp_dir
        self.max_bytes = max_bytes
        self.prefetch_count = prefetch_count  # ro'yxat chiqqanda nechta qo'shiq fonda yuklab qo'yiladi
        self._ready: OrderedDict[str, tuple[AudioFile, float]] = OrderedDict()  # video ID -> (fayl, qachon)
        self._prefetch_tasks: dict[str, asyncio.Future[None]] = {}
        self._prefetch_active: set[str] = set()  # ayni paytda yuklanayotganlar
        # Bir vaqtda prefetch_count ta (standart 3): 1, 2, 3-qo'shiq navbatda emas, parallel yuklanadi —
        # raqam bosilganda uchtasi ham tayyor bo'lishi ancha tezroq (har biri ~5–20 s bo'lsa ham, jami ~20 s).
        self._prefetch_sem = asyncio.Semaphore(max(1, min(5, prefetch_count)))
        self._prefetch_failed: dict[str, tuple[str, float]] = {}  # vid -> (kind, qachon)
        # Instagram/Pinterest ma'lumoti bot ichida, hovuzdagi sessiyalar bilan olinadi: har safar dasturni
        # qayta ishga tushirish (~3.5 s) va Instagram'ga qayta ulanish (~1 s) kerak bo'lmaydi. Bitta umumiy
        # obyekt + qulf o'rniga hovuz: ikkinchi odam birinchi postning javobini kutmaydi (osilib qolsa ham).
        self._direct_pool = YdlPool(DIRECT_OPTS, keep=4, setup=_setup_direct_ydl)
        self._expanded: dict[str, str] = {}  # pin.it/ABC -> pin linki (qayta ochmaslik uchun)
        self.instagram_cookies: Path | None = None  # bot uchun alohida Instagram akkauntining cookie fayli
        self.youtube_cookies: Path | None = None    # Render kabi serverlarda YouTube "not a bot" dan o'tish uchun
        self._yt_auth_until = 0.0                   # anonim so'rov rad etilganda keyingi ishlar cookie ga o'tadi
        self._account_lock = asyncio.Lock()
        # direct() da videosi yo'q chiqqan postlar: fetch() yt-dlp ni qayta ishga tushirmay, darhol rasmlarni
        # oladi (Pinterest rasmli pinida ~8 s tejaladi).
        self._no_video: set[str] = set()
        self._reach: dict[str, tuple[bool, float]] = {}  # sayt -> (ochiqmi, qachon tekshirilgan)
        # Pleyer keshi vaqtinchalik papkada: bot har yoqilganda tozalanadi (eski fayllar to'planmaydi).
        self._audio_pool = YdlPool({**AUDIO_OPTS, "max_filesize": max_bytes, "cachedir": str(tmp_dir / "yt-cache")})
        self._audio_fallback_pool = YdlPool(
            {**AUDIO_OPTS_FALLBACK, "max_filesize": max_bytes, "cachedir": str(tmp_dir / "yt-cache")}
        )
        if not _enable_player_cache():
            logger.warning("yt-dlp pleyer keshi topilmadi: qo'shiq yuklash sekinroq bo'ladi (~4 s)")

    async def expand(self, url: str) -> str:
        """Qisqa pin.it linki -> oddiy pin linki (yt-dlp qisqa linkni tanimaydi). Boshqa linklar o'zgarmaydi."""
        if (urlsplit(url).hostname or "").lower() not in SHORT_HOSTS:
            return url
        if url not in self._expanded:
            full = await asyncio.to_thread(expand_pin_it, url)
            self._expanded[url] = full
            if len(self._expanded) > 1000:
                self._expanded.pop(next(iter(self._expanded)))
        return self._expanded[url]

    async def audio(self, url: str, workdir: Path) -> AudioFile:
        """Videoning ovozi (M4A). YouTube'da muqovasi ham, bir vaqtda yuklanadi.

        Boshqa saytlarda ham ishlaydi (Instagram, Facebook...: ovoz alohida oqim bo'lsa), muqovasiz.
        """
        workdir.mkdir(parents=True, exist_ok=True)
        vid = re.search(r"[?&]v=([A-Za-z0-9_-]{11})", url)
        thumb_path = workdir / "cover.jpg"
        if vid:
            thumb = asyncio.ensure_future(asyncio.to_thread(_save_thumbnail, vid.group(1), thumb_path))
        else:
            thumb = asyncio.get_running_loop().create_future()
            thumb.set_result(False)
        # Muqova oqimi fonda: yuklash xato bo'lsa, uning tugashini (10 s gacha) kutmaymiz — bekor qilamiz.
        thumb.add_done_callback(lambda task: None if task.cancelled() else task.exception())
        try:
            info = await self._download_audio_retrying(url, workdir)
        except asyncio.TimeoutError:
            thumb.cancel()
            raise DownloadError("timeout") from None
        except yt_dlp.utils.DownloadError as exc:
            thumb.cancel()
            kind = classify_error(str(exc))
            logger.warning("Qo'shiq yuklanmadi (%s): %s", kind, str(exc)[-600:])
            raise DownloadError(kind, str(exc)[-600:]) from None
        except BaseException:
            thumb.cancel()
            raise
        has_thumb = await thumb
        files = [p for p in sorted(workdir.glob("audio.*")) if p.suffix.lower() in AUDIO_EXT]
        if not files or files[0].stat().st_size > self.max_bytes:
            raise DownloadError("too_big")  # yt-dlp katta faylni jim o'tkazib yuboradi
        path = files[0]
        if path.suffix.lower() not in (".m4a", ".mp3"):  # Telegram musiqa sifatida faqat MP3 va M4A ni oladi
            converted = workdir / "song.m4a"
            try:
                await extract_audio(path, converted)
            except MediaError as exc:
                raise DownloadError("failed", f"ffmpeg: {exc.kind}") from None
            path = converted
        return AudioFile(
            path=path,
            title=info.get("title") or "",
            channel=info.get("channel") or info.get("uploader") or "",
            duration=int(info["duration"]) if isinstance(info.get("duration"), (int, float)) else None,
            thumb=thumb_path if has_thumb else None,
        )

    def _yt_cookie(self, url: str) -> Path | None:
        return self.cookies_for(url) if check_link(url).site == "youtube" else None

    def _use_yt_cookies(self, url: str) -> Path | None:
        cookies = self._yt_cookie(url)
        return cookies if cookies is not None and time.monotonic() < self._yt_auth_until else None

    def _mark_yt_auth(self) -> None:
        self._yt_auth_until = time.monotonic() + YT_AUTH_TTL

    async def _download_audio_authed(self, url: str, workdir: Path, cookies: Path) -> dict[str, Any]:
        for attempt in (1, 2):
            try:
                with self._cookie_copy(cookies) as args:
                    copy = Path(args[1])
                    return await asyncio.wait_for(
                        asyncio.to_thread(
                            _download_audio_cookies, url, workdir, copy, self.max_bytes, self.tmp_dir / "yt-cache",
                        ),
                        AUDIO_TIMEOUT,
                    )
            except (asyncio.TimeoutError, yt_dlp.utils.DownloadError) as exc:
                if attempt == 2 or not (isinstance(exc, asyncio.TimeoutError) or is_network_error(str(exc))):
                    raise
                for leftover in workdir.glob("audio.*"):
                    leftover.unlink(missing_ok=True)
                logger.info("Qo'shiq (cookie): tarmoq xatosi, qayta urinaman (%s)", str(exc)[-200:])
        raise AssertionError("unreachable")

    async def _download_audio_retrying(self, url: str, workdir: Path) -> dict[str, Any]:
        """Avval tezkor visionos klientida, xato/tarmoq uzilishida standart klient yoki cookie bilan urinadi."""
        if (yt_cookie := self._use_yt_cookies(url)) is not None:
            return await self._download_audio_authed(url, workdir, yt_cookie)
        for attempt, pool in ((1, self._audio_pool), (2, self._audio_fallback_pool)):
            try:
                return await asyncio.wait_for(asyncio.to_thread(_download_audio, url, workdir, pool), AUDIO_TIMEOUT)
            except (asyncio.TimeoutError, yt_dlp.utils.DownloadError) as exc:
                if attempt == 2 or not _need_audio_fallback(exc):
                    raise
                for leftover in workdir.glob("audio.*"):
                    leftover.unlink(missing_ok=True)
                if (fallback_cookie := self._yt_cookie(url)) is not None:
                    if isinstance(exc, asyncio.TimeoutError) or classify_error(str(exc)) in (*ACCOUNT_KINDS, "failed"):
                        self._mark_yt_auth()
                    logger.info("Qo'shiq: YouTube cookie bilan qayta urinaman (%s)", str(exc)[-200:])
                    return await self._download_audio_authed(url, workdir, fallback_cookie)
                logger.info("Qo'shiq: zaxira klient bilan qayta urinaman (%s)", str(exc)[-200:])
        raise AssertionError("unreachable")

    # ------------------------------------------------------------ oldindan yuklash

    def prefetch(self, vids: list[str]) -> None:
        """Qo'shiqlarni fonda yuklab qo'yadi (birinchi darhol, qolgani PREFETCH_STAGGER dan keyin parallel).

        Natija kutilmaydi.
        """
        for n, vid in enumerate(vids):
            if vid in self._ready or vid in self._prefetch_tasks:
                continue
            task = asyncio.ensure_future(self._prefetch_one(vid, first=n == 0))
            self._prefetch_tasks[vid] = task
            task.add_done_callback(lambda _, vid=vid: self._prefetch_tasks.pop(vid, None))

    def _prefetch_dir(self, vid: str) -> Path:
        return self.tmp_dir / "audio-cache" / vid

    async def _prefetch_one(self, vid: str, first: bool = False) -> None:
        if not first:
            await asyncio.sleep(PREFETCH_STAGGER)
        async with self._prefetch_sem:  # navbat joyini olmaydi: odamlarning ishlari uni kutmaydi
            self._prefetch_active.add(vid)
            folder = self._prefetch_dir(vid)
            started = time.monotonic()
            try:
                folder.mkdir(parents=True, exist_ok=True)
                song = await self.audio(f"https://www.youtube.com/watch?v={vid}", folder)
            except Exception as exc:  # noqa: BLE001 — fonda: xato bo'lsa, raqam bosilganda oddiy yuklanadi
                kind = getattr(exc, "kind", type(exc).__name__)
                self._prefetch_failed[vid] = (str(kind), time.monotonic())
                logger.info("Oldindan yuklanmadi (%s): %s", vid, kind)
                shutil.rmtree(folder, ignore_errors=True)
                return
            finally:
                self._prefetch_active.discard(vid)
            self._prefetch_failed.pop(vid, None)
            self._ready[vid] = (song, time.monotonic())
            logger.info("Oldindan yuklandi: %s, %.1f s", vid, time.monotonic() - started)
            self._forget_old()

    def recent_prefetch_error(self, vid: str) -> str | None:
        """Shu qo'shiq yaqinda fonda yuklanmay qolgan bo'lsa — xato turi, aks holda None."""
        failed = self._prefetch_failed.get(vid)
        if failed is None:
            return None
        kind, at = failed
        if time.monotonic() - at > PREFETCH_FAIL_TTL:
            self._prefetch_failed.pop(vid, None)
            return None
        return kind

    def _forget_old(self) -> None:
        now = time.monotonic()
        while self._ready:
            vid, (_, at) = next(iter(self._ready.items()))
            if len(self._ready) <= PREFETCH_KEEP and now - at < PREFETCH_TTL:
                break
            del self._ready[vid]
            shutil.rmtree(self._prefetch_dir(vid), ignore_errors=True)

    async def ready_audio(self, vid: str) -> AudioFile | None:
        """Oldindan yuklangan qo'shiq yoki None.

        Ayni paytda yuklanayotgan bo'lsa — tugashini kutadi (qaytadan boshlagandan tezroq).
        Navbatda turgan bo'lsa — bekor qilinadi: oddiy yuklash darhol boshlanadi.
        """
        task = self._prefetch_tasks.get(vid)
        if task is not None:
            if vid in self._prefetch_active:
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(asyncio.shield(task), PREFETCH_WAIT)
            else:
                task.cancel()
        self._forget_old()
        item = self._ready.get(vid)
        if item is None or not item[0].path.exists():
            return None
        return item[0]

    async def prefetched(self, vid: str) -> AudioFile | None:
        """Fonda yuklanayotgan qo'shiq tugashini kutadi (bekor qilmaydi). Yuklanmagan bo'lsa — None."""
        task = self._prefetch_tasks.get(vid)
        if task is not None:
            await asyncio.wait({task})  # bekor qilingan bo'lsa ham xato chiqarmaydi
        item = self._ready.get(vid)
        return item[0] if item is not None and item[0].path.exists() else None

    def forget(self, vid: str) -> None:
        """Oldindan yuklangan faylni o'chiradi (masalan, Telegram'ga saqlangandan keyin kerak emas)."""
        if self._ready.pop(vid, None) is not None:
            shutil.rmtree(self._prefetch_dir(vid), ignore_errors=True)

    def clean_tmp(self) -> None:
        """Bot qayta ishga tushganda: oldingi ishlardan qolgan papkalarni o'chirish."""
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

    @asynccontextmanager
    async def job_dir(self) -> AsyncIterator[Path]:
        """Har bir ish uchun alohida papka. Ish tugagach (xato bo'lsa ham) o'chiriladi."""
        path = self.tmp_dir / uuid.uuid4().hex
        path.mkdir(parents=True)
        try:
            yield path
        finally:
            shutil.rmtree(path, ignore_errors=True)

    async def info(self, url: str) -> VideoInfo:
        out = await self._info_json(url)
        data = json.loads(out)
        if data.get("_type") == "playlist":
            raise DownloadError("playlist")
        if data.get("is_live") or data.get("live_status") in ("is_live", "is_upcoming"):
            raise DownloadError("live")
        info = VideoInfo(title=data.get("title") or "", duration=data.get("duration"),
                         formats=data.get("formats") or [])
        self._save_info(url, out)
        return info

    async def _info_json(self, url: str) -> str:
        """yt-dlp -J. YouTube'da avval visionos (deno siz), bo'lmasa standart klient/cookie bilan urinamiz."""
        is_yt = check_link(url).site == "youtube"
        cookies = self._use_yt_cookies(url) if is_yt else None
        for attempt in (1, 2):
            args = [*COMMON_ARGS, *_yt_args(url, fallback=(attempt == 2), cookies=cookies), "-J", url]
            try:
                with self._cookie_copy(cookies) as account:
                    out, _ = await run_tool(YTDLP, [*account, *args], INFO_ATTEMPT_TIMEOUT)
                return out
            except DownloadError as exc:
                yt_cookie = self._yt_cookie(url) if is_yt and cookies is None else None
                can_cookie = yt_cookie is not None and exc.kind in (*ACCOUNT_KINDS, "failed", "not_found")
                retry_yt = is_yt and exc.kind in ("blocked", "failed", "not_found")
                if attempt == 2 or not (exc.kind == "timeout" or is_network_error(exc.detail) or retry_yt or can_cookie):
                    raise
                if can_cookie and yt_cookie is not None:
                    self._mark_yt_auth()
                    cookies = yt_cookie
                logger.warning("Video ma'lumoti olinmadi (%s), qayta urinaman", exc.kind)
        raise AssertionError("unreachable")

    def _info_file(self, url: str) -> Path:
        return self.tmp_dir / "info" / f"{hashlib.sha256(url.encode()).hexdigest()[:32]}.json"

    def _save_info(self, url: str, raw: str) -> None:
        folder = self._info_file(url).parent
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.json"):  # eskilarini tozalaymiz
            if time.time() - old.stat().st_mtime > INFO_TTL:
                old.unlink(missing_ok=True)
        self._info_file(url).write_text(raw, encoding="utf-8")

    def _fresh_info(self, url: str) -> Path | None:
        path = self._info_file(url)
        try:
            if time.time() - path.stat().st_mtime < INFO_TTL:
                return path
        except FileNotFoundError:
            return None
        path.unlink(missing_ok=True)
        return None

    async def best_res(self, url: str, max_res: int) -> int:
        """YouTube: sahifani bir marta o'qib, limitga sig'adigan eng yaxshi sifatni tanlaydi.

        O'qilgan ma'lumot saqlanadi, shuning uchun yuklashda sayt qayta so'ralmaydi.
        """
        info = await self.info(url)
        fitting = [o.res for o in quality_options(info, self.max_bytes) if o.res <= max_res]
        if fitting:
            return max(fitting)
        if quality_options(info, max_bytes=10**15):  # sifatlar bor, lekin hammasi limitdan katta
            raise DownloadError("too_big")
        return max_res  # hajmlar noma'lum: yuklashning o'zi tekshiradi

    async def direct(self, url: str) -> FetchResult | None:
        """Instagram va Pinterest: fayllarning manzillari (akkauntsiz). Telegram fayllarni o'zi oladi.

        None — bu sayt uchun bu usul yo'q yoki tayyor fayl topilmadi: oddiy yuklash ishlatiladi.
        """
        site = DIRECT_SITES.get(check_link(url).site or "")
        if site is None:
            return None
        url = await self.expand(url)
        extract = asyncio.ensure_future(self._extract(url))
        if site is DIRECT_SITES["pinterest"]:
            # Rasmli pin: rasmlar manzili (~2–3 s) Telegram'ga beriladi, yt-dlp javobi kutilmaydi
            # (avval rasmlar ketma-ket yuklanardi: ~19 s). Video bo'lsa — ro'yxat bo'sh, yt-dlp ishlaydi.
            result = await self._photo_pin(asyncio.ensure_future(asyncio.to_thread(_pin_photos, url)))
            if result is not None:
                extract.add_done_callback(lambda task: task.cancelled() or task.exception())  # fonda tugaydi
                return result
        try:
            data = await extract
        except DownloadError as exc:
            if exc.kind in ACCOUNT_KINDS and self.cookies_for(url):
                try:
                    data = await self._extract_with_account(url, exc)  # Instagram akkauntsiz bermadi
                except DownloadError:
                    if result := await self._instagram_embed_direct(url, site):
                        return result
                    raise
            else:
                if exc.kind in ("no_video", "not_found", "hidden", "private", "blocked"):
                    if result := await self._instagram_embed_direct(url, site):
                        return result
                if exc.kind in ("no_video", "not_found"):  # oddiy yuklash rasmlarni gallery-dl bilan sinaydi
                    if exc.kind == "no_video":
                        if len(self._no_video) > 1000:
                            self._no_video.clear()
                        self._no_video.add(url)
                    return None
                raise
        raw_entries = (data.get("entries") or []) if data.get("_type") == "playlist" else [data]
        entries = [e for e in raw_entries[:MAX_ITEMS] if e]
        files = [_direct_item(e, site) for e in entries]
        if not files or None in files:
            if not _has_unsafe_url(entries, site.hosts):
                if result := await self._instagram_embed_direct(url, site):
                    return result
            logger.info("Tayyor fayl manzili topilmadi, oddiy yuklashga o'taman")
            return None
        if site.check_size:
            videos = [f.url for f in files if f.kind == "video"]
            sizes = await asyncio.gather(*(asyncio.to_thread(_remote_size, u) for u in videos))
            if any(size is None or size > URL_VIDEO_MAX for size in sizes):
                logger.info("Video 20 MB dan katta yoki hajmi noma'lum, oddiy yuklashga o'taman")
                return None
        sound = _sound_url(entries[0], site) if len(files) == 1 and files[0].kind == "video" else None
        return FetchResult(files=files, title=data.get("title") or "", song=song_hint(data), sound_url=sound)

    async def save_sound(self, url: str, path: Path) -> None:
        """Qo'shiqni topish uchun ovoz (yoki kichik video) saytning o'zidan. Xato bo'lsa — DownloadError."""
        await asyncio.to_thread(_save_url, url, path, SOUND_MAX_BYTES)

    @staticmethod
    async def _instagram_embed_direct(url: str, site: DirectSite) -> FetchResult | None:
        if site is not DIRECT_SITES["instagram"]:
            return None
        embed = await asyncio.to_thread(_instagram_photos, url)
        if not embed:
            return None
        logger.info("Instagram: embed sahifadan %d ta fayl olindi", len(embed))
        return FetchResult(files=[_remote(u, site, k) for k, u in embed], title="")

    @staticmethod
    async def _photo_pin(photos: asyncio.Future[list[str]]) -> FetchResult | None:
        try:
            urls = await asyncio.wait_for(photos, PIN_PHOTO_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 — ro'yxat olinmasa, oddiy yuklash ishlaydi
            logger.info("Pinterest rasmlari ro'yxati olinmadi: %r", exc)
            return None
        if not urls:
            return None
        return FetchResult(files=[RemoteFile(url=u, kind="photo") for u in urls], title="")

    async def warm_up_pinterest(self) -> None:
        """gallery-dl ning Pinterest qismini oldindan yuklaydi (~1.3 s): birinchi rasmli pin ham tez keladi."""
        try:
            await asyncio.to_thread(importlib.import_module, "gallery_dl.extractor.pinterest")
        except Exception as exc:  # noqa: BLE001 — yuklanmasa, birinchi pin o'zi yuklaydi
            logger.info("Pinterest oldindan tayyorlanmadi (%s)", type(exc).__name__)

    async def warm_up_youtube(self) -> None:
        """Qo'shiq yuklash uchun YouTube bilan aloqani va pleyer kodini oldindan tayyorlaydi (~2–3 s tejaladi)."""
        started = time.monotonic()

        def touch() -> None:
            with self._audio_pool.get() as ydl:
                ydl.extract_info(WARM_VIDEO, download=False, process=False)

        try:
            await asyncio.wait_for(asyncio.to_thread(touch), INFO_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 — tayyorlanmasa, birinchi qo'shiq o'zi ochadi
            if self.youtube_cookies is not None and self.youtube_cookies.is_file() and classify_error(str(exc)) == "blocked":
                self._mark_yt_auth()
                logger.info("YouTube: anonim kirish cheklangan, cookie bilan ishlayman")
                return
            logger.info("YouTube oldindan tayyorlanmadi (%s)", type(exc).__name__)
            return
        logger.info("YouTube bilan aloqa tayyor (%.1f s)", time.monotonic() - started)

    async def warm_up(self) -> None:
        """Bot yoqilganda Instagram bilan aloqani oldindan ochadi: birinchi link ham ~2 s tezroq keladi.

        Ochilmasa (internet yo'q va h.k.) — hech narsa buzilmaydi: birinchi link aloqani o'zi ochadi.
        """
        started = time.monotonic()

        def touch() -> None:
            with self._direct_pool.get() as ydl:
                _open_instagram(ydl)

        try:
            await asyncio.wait_for(asyncio.to_thread(touch), INFO_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 — tayyorlanmasa, birinchi link o'zi ochadi
            logger.info("Instagram oldindan tayyorlanmadi (%s), birinchi link o'zi ochadi", type(exc).__name__)
            return
        logger.info("Instagram bilan aloqa tayyor (%.1f s)", time.monotonic() - started)

    async def _extract(self, url: str) -> dict[str, Any]:
        """Sahifa ma'lumoti (yuklamasdan). Hovuzdan obyekt olinadi: parallel so'rovlar bir-birini kutmaydi.

        Javob kelmasa yoki tarmoq xatosi bo'lsa — yangi ulanish bilan yana 1 marta (jami ~60 s gacha).
        Vaqt tugaganda oqim orqada qolishi mumkin: uning sessiyasi hovuzga qaytarilmaydi (discard).
        """
        host = urlsplit(url).hostname or "?"
        for attempt in (1, 2):
            drop = {"drop": False}

            def run() -> dict[str, Any]:
                with self._direct_pool.get(discard=lambda: drop["drop"]) as ydl:
                    return ydl.extract_info(url, download=False)

            try:
                return await asyncio.wait_for(asyncio.to_thread(run), ATTEMPT_TIMEOUT)
            except asyncio.TimeoutError:
                drop["drop"] = True  # osilib qolgan sessiya tashlanadi, keyingisi yangi ulanish ochadi
                logger.warning("%s: %d s da javob kelmadi (%d-urinish)", host, ATTEMPT_TIMEOUT, attempt)
                if attempt == 2:
                    raise DownloadError("timeout") from None
            except yt_dlp.utils.DownloadError as exc:
                text = str(exc)
                if attempt == 1 and is_network_error(text):
                    logger.warning("%s: tarmoq xatosi, yangi ulanish bilan qayta urinaman: %s", host, text[-300:])
                    continue
                kind = classify_error(text)
                if kind == "unreachable":
                    logger.warning("%s: SSL sertifikati mos kelmadi — tarmoq filtri (masalan, DNS) saytni "
                                   "to'sgan bo'lishi mumkin. Qayta urinilmaydi", host)
                else:
                    logger.warning("yt_dlp xatosi (%s): %s", kind, text[-600:])
                raise DownloadError(kind, text[-600:]) from None
        raise DownloadError("timeout")

    def cookies_for(self, url: str) -> Path | None:
        """Sayt uchun sozlangan cookie fayli (Instagram yoki YouTube), mavjud bo'lsa."""
        site = check_link(url).site
        cookies = {"instagram": self.instagram_cookies, "youtube": self.youtube_cookies}.get(site)
        if cookies is None or not cookies.is_file():
            return None
        return cookies

    async def _extract_with_account(self, url: str, anonymous: DownloadError) -> dict[str, Any]:
        """Instagram postni akkauntsiz bermadi: bot akkaunti bilan bir marta. Bo'lmasa — avvalgi xato qoladi.

        Yopiq (private) akkauntlarning postlari baribir ochilmaydi: bot akkaunti hech kimga obuna emas.
        """
        opts = {**DIRECT_OPTS, "cookiefile": str(self.instagram_cookies)}

        def run() -> dict[str, Any]:
            with yt_dlp.YoutubeDL(opts) as ydl:  # yopilganda yangilangan cookie faylga qaytib yoziladi
                _read_instagram_music(ydl)
                return ydl.extract_info(url, download=False)

        started = time.monotonic()
        async with self._account_lock:  # cookie fayliga bir vaqtda bittasi yozsin
            try:
                data = await asyncio.wait_for(asyncio.to_thread(run), ATTEMPT_TIMEOUT)
            except asyncio.TimeoutError:
                logger.warning("Instagram (akkaunt bilan): %d s da javob kelmadi", ATTEMPT_TIMEOUT)
                raise anonymous from None
            except yt_dlp.utils.DownloadError as exc:
                logger.warning("Instagram akkaunt bilan ham bermadi (%s): %s", classify_error(str(exc)),
                               str(exc)[-300:])
                raise anonymous from None
        logger.info("Instagram: post akkaunt bilan olindi (%.1f s)", time.monotonic() - started)
        return data

    @contextlib.contextmanager
    def _cookie_copy(self, cookies: Path | None) -> Iterator[list[str]]:
        """yt-dlp/gallery-dl dasturlari uchun cookie faylining nusxasi (asl faylga bir vaqtda ikki dastur yozmasin)."""
        if cookies is None:
            yield []
            return
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        copy = self.tmp_dir / f"cookies-{uuid.uuid4().hex}.txt"
        try:
            shutil.copyfile(cookies, copy)
            yield ["--cookies", str(copy)]
        finally:
            with contextlib.suppress(OSError):
                copy.unlink(missing_ok=True)

    async def save_remote(self, items: list[Any], workdir: Path) -> list[Any]:
        """Telegram manzildan faylni ololmasa: fayllarni o'zimiz yuklab olamiz (keyin oddiy yuboriladi).

        Fayllar bir vaqtda yuklanadi (4 tagacha): 10 ta rasmli albomda ketma-ketdan ~4 baravar tez.
        """
        sem = asyncio.Semaphore(4)

        async def one(n: int, item: Any) -> Any:
            if not isinstance(item, RemoteFile):
                return item
            path = workdir / f"remote-{n:02}.{'mp4' if item.kind == 'video' else 'jpg'}"
            async with sem:
                await asyncio.to_thread(_save_url, item.local_url or item.url, path, self.max_bytes)
                local = MediaFile(path, item.kind, item.duration, item.width, item.height)
                if item.kind == "video":
                    duration, width, height = await probe_video(path)
                    local.duration, local.width, local.height = (
                        duration or item.duration, width or item.width, height or item.height)
                return local

        return list(await asyncio.gather(*(one(n, item) for n, item in enumerate(items, start=1))))

    async def reachable(self, url: str) -> bool:
        """Sayt botning internetida ochiladimi. Natija 5 daqiqa eslab qolinadi."""
        host = (urlsplit(url).hostname or "").lower()
        known = self._reach.get(host)
        if known and time.monotonic() - known[1] < REACH_TTL:
            return known[0]
        try:
            ok = await _tls_reachable(host)
        except Exception:  # noqa: BLE001 — tekshiruvning o'zi buzilsa, yuklashga xalaqit bermasin
            return True
        self._reach[host] = (ok, time.monotonic())
        if not ok:
            logger.warning("%s bilan ulanib bo'lmadi (TLS javobsiz): tarmoqda yopiq bo'lishi mumkin", host)
        return ok

    async def fetch(self, url: str, workdir: Path, max_res: int) -> FetchResult:
        """Yuklash. Sayt botning internetida yopiq bo'lsa — ~6 s da DownloadError("unreachable").

        Tekshiruv yuklash bilan bir vaqtda ishlaydi: ochiq saytda kechikish yo'q, yopiq saytda yt-dlp ~45 s
        kutib o'tirmaydi (jarayoni to'xtatiladi).
        """
        work = asyncio.ensure_future(self._fetch(url, workdir, max_res))
        probe = asyncio.ensure_future(self.reachable(url))
        try:
            done, _ = await asyncio.wait({work, probe}, return_when=asyncio.FIRST_COMPLETED)
        except BaseException:
            work.cancel()
            raise
        if work not in done and not probe.result():
            work.cancel()
            with contextlib.suppress(asyncio.CancelledError, DownloadError):
                await work
            raise DownloadError("unreachable")
        return await work

    async def _fetch(self, url: str, workdir: Path, max_res: int) -> FetchResult:
        """Avval video (yt-dlp). Postda video bo'lmasa — rasmlar (gallery-dl).

        YouTube'da savol berilmaydi: 1080p gacha, limitga sig'adigan eng yaxshi sifat olinadi.
        """
        url = await self.expand(url)
        if check_link(url).site == "snapchat":
            return await self._fetch_snapchat(url, workdir)
        if url in self._no_video:  # direct() videosi yo'qligini allaqachon bildi: darhol rasmlar
            self._no_video.discard(url)
            files = await self.gallery(url, workdir, self.cookies_for(url))
            if not files:
                raise DownloadError("no_media")
            return FetchResult(files=files, title="")
        if check_link(url).site == "youtube":
            max_res = await self.best_res(url, max_res)
        try:
            return await self.download(url, workdir, max_res)
        except DownloadError as exc:
            already_yt_authed = check_link(url).site == "youtube" and self._use_yt_cookies(url) is not None
            account = self.cookies_for(url) if exc.kind in ACCOUNT_KINDS and not already_yt_authed else None
            if account is not None:  # Instagram (yoki YouTube) akkauntsiz bermadi: cookie bilan bir marta
                self._empty(workdir)
                try:
                    result = await self.download(url, workdir, max_res, account)
                except DownloadError as again:
                    logger.warning("%s cookie bilan ham yuklanmadi (%s)", check_link(url).site, again.kind)
                    raise exc from None
                logger.info("%s: post cookie bilan yuklandi", check_link(url).site)
                return result
            if exc.kind not in ("no_video", "not_found"):
                raise
            self._empty(workdir)
            files = await self.gallery(url, workdir, self.cookies_for(url))
            if not files:
                # Video yo'q va rasmlarni ham olib bo'lmadi (masalan, Instagram rasmlari akkauntsiz ochilmaydi).
                raise DownloadError("no_media" if exc.kind == "no_video" else exc.kind, exc.detail) from None
            return FetchResult(files=files, title="")

    async def download(self, url: str, workdir: Path, max_res: int, cookies: Path | None = None) -> FetchResult:
        """Video(lar)ni yuklaydi. Bitta video limitdan katta bo'lsa — pastroq sifatni sinaydi.

        Bir nechta videoli post (karusel) bo'lsa — 10 tagacha, limitga sig'adiganlari qaytadi.
        """
        is_yt = check_link(url).site == "youtube"
        if cookies is None and is_yt:
            cookies = self._use_yt_cookies(url)
        res = max_res
        saved_info = self._fresh_info(url)
        fallback_client = cookies is not None
        while True:
            source = ["--load-info-json", str(saved_info)] if saved_info else [url]
            args = [
                *COMMON_ARGS,
                *_yt_args(url, fallback=fallback_client, cookies=cookies),
                "--playlist-items", "1:10",
                "-f", "bv*+ba/b",
                # Sifat, H.264 + AAC, to'g'ridan-to'g'ri HTTPS (HLS bo'laklaridan ancha tez), MP4 afzal.
                "-S", f"res:{res},vcodec:h264,acodec:aac,proto:https,ext:mp4:m4a",
                "--merge-output-format", "mp4",
                "--remux-video", "mp4",
                "--concurrent-fragments", "4",  # DASH bo'laklari parallel: katta videoda sezilarli tezroq
                # Hajmi oldindan ma'lum bo'lsa, katta fayl umuman yuklanmaydi (yt-dlp jim o'tkazib yuboradi).
                "--max-filesize", str(self.max_bytes),
                "-o", str(workdir / "%(autonumber)02d.%(ext)s"),
                "--print", "video:RES %(width)s %(height)s",  # qaysi sifat tanlangani
                "--print", "after_move:%()j",  # tayyor fayl haqida ma'lumot
                *source,
            ]
            try:
                with self._cookie_copy(cookies) as account:
                    out, err = await run_tool(YTDLP, [*account, *args], DOWNLOAD_TIMEOUT)
            except DownloadError as exc:
                if saved_info is not None and exc.kind != "timeout":
                    # Saqlangan ma'lumot eskirgan bo'lishi mumkin: linkning o'zidan qayta urinamiz.
                    logger.info("Saqlangan video ma'lumoti ishlamadi (%s), linkdan qayta yuklayman", exc.kind)
                    saved_info.unlink(missing_ok=True)
                    saved_info = None
                    self._empty(workdir)
                    continue
                if not fallback_client and is_yt and exc.kind in (*ACCOUNT_KINDS, "failed", "not_found"):
                    if cookies is None and (yt_cookie := self._yt_cookie(url)) is not None:
                        self._mark_yt_auth()
                        cookies = yt_cookie
                    logger.info("YouTube video: zaxira klient bilan qayta urinaman (%s)", exc.kind)
                    fallback_client = True
                    self._empty(workdir)
                    continue
                raise
            entries = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
            selected = sum(1 for line in out.splitlines() if line.startswith("RES "))
            chosen = _chosen_res(out)

            title = next((e.get("title") for e in entries if e.get("title")), "")
            pairs: list[tuple[dict[str, Any], Path]] = []
            for data in entries:
                path = Path(data["filepath"])
                if path.stat().st_size > self.max_bytes:
                    path.unlink(missing_ok=True)
                    continue
                pairs.append((data, path))
            # Ma'lumot JSON da to'liq bo'lsa ffprobe shart emas (har faylga jarayon ~0.1–0.3 s).
            # Yetishmayotganlari (ba'zi saytlar uzunlik/eni bermaydi) bir vaqtda o'qiladi.
            missing = [i for i, (data, _) in enumerate(pairs)
                       if not (data.get("duration") and data.get("width") and data.get("height"))]
            probed = await asyncio.gather(*(probe_video(pairs[i][1]) for i in missing)) if missing else []
            by_index = dict(zip(missing, probed))
            files = []
            for i, (data, path) in enumerate(pairs):
                duration, width, height = by_index.get(i, (None, None, None))
                files.append(MediaFile(
                    path=path,
                    kind="video",
                    duration=(int(data["duration"]) if data.get("duration") else None) or duration,
                    width=data.get("width") or width,
                    height=data.get("height") or height,
                ))
            if files:
                return FetchResult(files=files, title=title, song=song_hint(entries[0]) if len(entries) == 1 else None)
            if selected == 0:
                raise DownloadError("failed", err[-600:])
            if selected > 1:  # karuselning hech bir videosi sig'madi
                raise DownloadError("too_big")
            # Bitta video katta chiqdi: tanlangan sifatdan pastrog'ini sinaymiz.
            self._empty(workdir)
            ceiling = min(res, chosen) if chosen else res
            lower = [r for r in STANDARD_RES if r < ceiling]
            if not lower:
                raise DownloadError("too_big")
            res = max(lower)

    async def gallery(self, url: str, workdir: Path, cookies: Path | None = None) -> list[MediaFile]:
        """Rasmli postlar (gallery-dl). Fayllar yuklangan tartibda qaytadi. cookies — Instagram bot akkaunti."""
        exts = ", ".join(repr(e) for e in sorted(PHOTO_EXT | VIDEO_EXT | ANIMATION_EXT))
        args = [
            "-D", str(workdir),
            "--range", f"1-{MAX_ITEMS}",
            "--filesize-max", str(self.max_bytes),
            "--http-timeout", "20",
            "--retries", "3",
            "--no-mtime",
            "--no-part",
            "--filter", f"extension in ({exts})",
            url,
        ]
        with self._cookie_copy(cookies) as account:
            out, err = await run_tool(GALLERY_DL, [*account, *args], DOWNLOAD_TIMEOUT, check=False)
        found: list[MediaFile] = []
        for line in out.splitlines():
            path = Path(line.strip())
            if not line.strip() or line.startswith("#") or not path.is_file() or workdir not in path.parents:
                continue
            kind = kind_of(path)
            if kind is None:
                continue
            found.append(MediaFile(path=path, kind=kind))
        if not found and check_link(url).site == "instagram":
            if embed := await asyncio.to_thread(_instagram_photos, url):
                saved = await self._save_embed_files(embed, workdir)
                if saved:
                    logger.info("Instagram: rasmlar embed sahifadan yuklandi (%d ta)", len(saved))
                    found = saved
        videos = [i for i, item in enumerate(found) if item.kind == "video"]
        for i, meta in zip(videos, await asyncio.gather(*(probe_video(found[i].path) for i in videos))):
            found[i].duration, found[i].width, found[i].height = meta
        files = found
        if not files and err.strip():
            logger.warning("gallery-dl hech narsa yuklamadi: %s", err.strip()[-600:])
        return files

    async def _save_embed_files(self, items: list[tuple[str, str]], workdir: Path) -> list[MediaFile]:
        """Instagram embed sahifasidan olingan fayllarni workdir ga parallel yuklaydi."""
        sem = asyncio.Semaphore(4)

        async def one(n: int, kind: str, media_url: str) -> MediaFile | None:
            path = workdir / f"ig-{n:02}.{'mp4' if kind == 'video' else 'jpg'}"
            async with sem:
                try:
                    await asyncio.to_thread(_save_url, media_url, path, self.max_bytes)
                except DownloadError as exc:
                    logger.info("Instagram embed fayli yuklanmadi (%s): %s", exc.kind, exc.detail[-120:])
                    return None
                return MediaFile(path=path, kind=kind)

        got = await asyncio.gather(*(one(n, kind, u) for n, (kind, u) in enumerate(items, start=1)))
        return [item for item in got if item is not None]

    async def _fetch_snapchat(self, url: str, workdir: Path) -> FetchResult:
        """Snapchat: sahifadan media manzillarini oladi va workdir ga parallel yuklaydi."""
        try:
            post = await asyncio.to_thread(fetch_snapchat_post, url)
        except SnapchatError as exc:
            raise DownloadError(exc.kind, exc.detail) from None

        sem = asyncio.Semaphore(4)
        single = len(post.items) == 1
        saw_too_big = False

        async def one(n: int, item: SnapchatItem) -> MediaFile | None:
            nonlocal saw_too_big
            path = workdir / f"snap-{n:02}.{'mp4' if item.kind == 'video' else 'jpg'}"
            async with sem:
                try:
                    ctype = await asyncio.to_thread(
                        _save_cdn_url, item.url, path, self.max_bytes, SNAPCHAT_CDN_HOSTS,
                    )
                except DownloadError as exc:
                    if single:
                        raise
                    if exc.kind == "too_big":
                        saw_too_big = True
                    logger.info("Snapchat fayli yuklanmadi (%s): %s", exc.kind, exc.detail[-120:])
                    return None
                if item.kind == "photo":
                    if ext := _image_ext(ctype):
                        new_path = path.with_suffix(ext)
                        if new_path != path:
                            path.rename(new_path)
                            path = new_path
                    return MediaFile(path=path, kind=kind_of(path) or "photo")
                duration, width, height = item.duration, item.width, item.height
                if not (duration and width and height):
                    p_dur, p_w, p_h = await probe_video(path)
                    duration = duration or p_dur
                    width = width or p_w
                    height = height or p_h
                return MediaFile(path=path, kind="video", duration=duration, width=width, height=height)

        got = await asyncio.gather(*(one(n, item) for n, item in enumerate(post.items, start=1)))
        files = [item for item in got if item is not None]
        if not files:
            raise DownloadError("too_big" if saw_too_big else "failed", "snapchat media download failed")
        return FetchResult(files=files, title=post.title)

    @staticmethod
    def _empty(workdir: Path) -> None:
        for item in workdir.iterdir():
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                item.unlink(missing_ok=True)
