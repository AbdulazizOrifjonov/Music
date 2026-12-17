"""Xabardan link topish va uning ruxsat etilgan saytga tegishliligini tekshirish."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, quote_plus, urlencode, urlsplit, urlunsplit

# Ruxsat etilgan manzillar: sayt nomi -> domenlar. www. va m. variantlari avtomatik qo'shiladi.
SITES: dict[str, tuple[str, ...]] = {
    "youtube": ("youtube.com", "youtu.be"),
    "instagram": ("instagram.com",),
    "tiktok": ("tiktok.com", "vm.tiktok.com", "vt.tiktok.com"),
    "pinterest": ("pinterest.com", "pin.it"),
    "facebook": ("facebook.com", "fb.watch"),
    "snapchat": ("snapchat.com", "t.snapchat.com", "story.snapchat.com"),
}

HOST_TO_SITE: dict[str, str] = {}
for _site, _domains in SITES.items():
    for _domain in _domains:
        for _prefix in ("", "www.", "m."):
            HOST_TO_SITE[_prefix + _domain] = _site

# "https://..." bilan yoki "youtu.be/..." kabi sxemasiz yozilgan linklar.
_URL_RE = re.compile(r"(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?(?:/[^\s<>\"']*)?", re.IGNORECASE)
_TRAILING = ".,!?;:)]}»\"'"


@dataclass(frozen=True, slots=True)
class Link:
    url: str  # tozalangan, https:// bilan
    site: str | None  # None — ruxsat etilmagan sayt


def find_links(text: str | None) -> list[str]:
    """Matndagi linkga o'xshash hamma narsani topadi (hali tekshirilmagan)."""
    if not text:
        return []
    found = []
    for match in _URL_RE.finditer(text):
        candidate = match.group(0).rstrip(_TRAILING)
        # "salom.Qalay" kabi oddiy so'zlarni link deb olmaslik uchun: yo sxema, yo yo'l bo'lsin.
        if "://" in candidate or "/" in candidate:
            found.append(candidate)
    return found


def check_link(raw: str) -> Link:
    """Linkni tekshiradi. site=None bo'lsa — yuklab bo'lmaydi."""
    url = raw if "://" in raw else "https://" + raw
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return Link(url=url, site=None)
    host = (parts.hostname or "").lower().rstrip(".")
    if (
        parts.scheme.lower() not in ("http", "https")
        or parts.username is not None  # https://youtube.com@boshqa.sayt
        or parts.password is not None
        or port not in (None, 80, 443)
    ):
        return Link(url=url, site=None)
    site = HOST_TO_SITE.get(host)  # IP manzillar va boshqa domenlar bu ro'yxatda yo'q
    if site is None:
        return Link(url=url, site=None)
    clean = urlunsplit(("https", host, parts.path or "/", parts.query, ""))
    return Link(url=clean, site=site)


# Kontentni aniqlaydigan so'rov parametrlari. Qolganlari (igsh, si, utm_... — ulashish izlari) tashlanadi.
_KEY_PARAMS = {"v", "fbid", "story_fbid", "id"}
_YT_SHORT = re.compile(r"^/(?:shorts|live|embed)/([^/]+)$")


def cache_key(url: str, res: int) -> str:
    """Kesh kaliti: bir xil kontentning turli ko'rinishdagi linklari bitta kalitga tushadi."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    for prefix in ("www.", "m."):
        host = host.removeprefix(prefix)
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query) if k in _KEY_PARAMS))
    path = parts.path.rstrip("/") or "/"
    # YouTube: youtu.be/ID, /shorts/ID va /watch?v=ID — bitta video.
    short = _YT_SHORT.match(path)
    if host == "youtu.be" or (host == "youtube.com" and short):
        host, path, query = "youtube.com", "/watch", urlencode({"v": short.group(1) if short else path[1:]})
    return f"{host}{path}?{query}|{res}"


# --- Qo'shiqni rasmiy xizmatlarda ochish uchun qidiruv havolalari (fayl yuklanmaydi) ---


def youtube_search_url(title: str, artist: str) -> str:
    return "https://www.youtube.com/results?search_query=" + quote_plus(f"{artist} {title}")


def spotify_search_url(title: str, artist: str) -> str:
    return "https://open.spotify.com/search/" + quote(f"{artist} {title}", safe="")


def apple_search_url(title: str, artist: str) -> str:
    return "https://music.apple.com/search?term=" + quote_plus(f"{artist} {title}")


def google_search_url(query: str) -> str:
    return "https://www.google.com/search?q=" + quote_plus(query)
