"""Snapchat (Spotlight, Highlight, Story va qisqa /t/ linklari) uchun ochiq sahifadan media olish."""

from __future__ import annotations

import html as html_lib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit

SNAPCHAT_CDN_HOSTS = (".sc-cdn.net",)
SNAPCHAT_MAX_ITEMS = 20
SNAPCHAT_REDIRECT_HOPS = 8
SNAPCHAT_TIMEOUT = 15

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_NEXT_F_RE = re.compile(r'self\.__next_f\.push\(\[1,"((?:\\.|[^"\\])*)"\]\)')
_FLIGHT_REC_RE = re.compile(r"(?:^|[\n,])([0-9a-fA-F]{1,8}):(?=[\{\[])")
_LD_JSON_RE = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.DOTALL | re.IGNORECASE)
_META_RE = re.compile(r"<meta\b[^>]+>", re.IGNORECASE)
_ATTR_RE = re.compile(r'(\b[\w:-]+)=(["\'])(.*?)\2', re.DOTALL)
_ISO_DUR_RE = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?")

_SPOTLIGHT_RE = re.compile(r"^/(?:@[^/]+/|add/[^/]+/)?spotlight/([^/]+)$")
_HIGHLIGHT_RE = re.compile(r"^/@[^/]+/highlight/([^/]+)(?:/embed)?$")
_USER_SNAP_RE = re.compile(r"^/@([^/]+)/([^/]+)$")
_PROFILE_RE = re.compile(r"^/(?:@|add/)([^/]+)(?:/(?:stories|highlights|spotlights))?$")
_RESERVED_SUBPATHS = {"spotlight", "highlight", "stories", "highlights", "spotlights", "avatar"}


class SnapchatError(Exception):
    """kind: not_found, private, blocked, unreachable, timeout, failed."""

    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(kind)
        self.kind = kind
        self.detail = detail


@dataclass(frozen=True, slots=True)
class SnapchatItem:
    kind: str  # "video" | "photo"
    url: str
    width: int | None = None
    height: int | None = None
    duration: int | None = None


@dataclass(frozen=True, slots=True)
class SnapchatPost:
    items: list[SnapchatItem]
    title: str = ""


def is_sc_cdn_url(url: Any) -> bool:
    """Faqat HTTPS va Snapchat CDN (*.sc-cdn.net) manzillari ruxsat etiladi."""
    parts = urlsplit(url) if isinstance(url, str) else None
    return bool(parts and parts.scheme == "https" and (parts.hostname or "").lower().endswith(SNAPCHAT_CDN_HOSTS))


def _is_snapchat_host(host: str) -> bool:
    return host == "snapchat.com" or host.endswith(".snapchat.com")


def validate_snapchat_url(url: str) -> str:
    """Har bir yo'naltirish qadamida manzilni tekshiradi: faqat https va *.snapchat.com."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise SnapchatError("failed", "invalid snapchat url") from None
    host = (parts.hostname or "").lower().rstrip(".")
    if (
        parts.scheme != "https"
        or port not in (None, 443)
        or parts.username is not None
        or parts.password is not None
        or not _is_snapchat_host(host)
    ):
        raise SnapchatError("failed", f"unexpected snapchat redirect host: {host}")
    if host == "accounts.snapchat.com" or parts.path.startswith("/accounts/login"):
        raise SnapchatError("private", "login required")
    return parts._replace(netloc=host).geturl() if port == 443 else url


def _classify_request_error(exc: Exception) -> SnapchatError:
    msg = str(exc)
    low = msg.lower()
    if type(exc).__name__ == "Timeout" or "timed out" in low or "timeout" in low:
        return SnapchatError("timeout", msg[-300:])
    if type(exc).__name__ == "SSLError" or any(
        needle in low for needle in ("certificate", "ssl", "unable to get local issuer")
    ):
        return SnapchatError("unreachable", msg[-300:])
    return SnapchatError("blocked", msg[-300:])


def fetch_snapchat_page(url: str) -> tuple[int, str, str]:
    """Snapchat sahifasini brauzer TLS imzosi (curl_cffi) bilan oladi, har bir redirectni tekshiradi."""
    from curl_cffi import requests as cf_requests

    current = validate_snapchat_url(url)
    try:
        with cf_requests.Session(impersonate="chrome") as session:
            for _ in range(SNAPCHAT_REDIRECT_HOPS):
                resp = session.get(current, headers=_HEADERS, timeout=SNAPCHAT_TIMEOUT, allow_redirects=False)
                location = resp.headers.get("location")
                if resp.status_code in (301, 302, 303, 307, 308) and location:
                    current = validate_snapchat_url(urljoin(current, location))
                    continue
                return resp.status_code, current, resp.text or ""
    except SnapchatError:
        raise
    except OSError as exc:  # curl_cffi.requests.exceptions.RequestException ham OSError vorisi
        raise _classify_request_error(exc) from None
    raise SnapchatError("not_found", "too many snapchat redirects")


def _iso_seconds(raw: Any) -> int | None:
    if not isinstance(raw, str):
        return None
    m = _ISO_DUR_RE.fullmatch(raw.strip())
    if not m or not any(m.groups()):
        return None
    hours, mins, secs = m.groups()
    total = int(hours or 0) * 3600 + int(mins or 0) * 60 + float(secs or 0)
    return round(total) if total > 0 else None


def _flight_objects(page: str) -> list[Any]:
    """Next.js App Router sahifasidagi self.__next_f.push(...) JSON yozuvlarini o'qiydi."""
    chunks: list[str] = []
    for match in _NEXT_F_RE.finditer(page):
        try:
            chunks.append(json.loads(f'"{match.group(1)}"'))
        except ValueError:
            continue
    payload = "".join(chunks)
    if not payload:
        return []
    decoder = json.JSONDecoder()
    objs: list[Any] = []
    pos = 0
    for match in _FLIGHT_REC_RE.finditer(payload):
        start = match.end()
        if start < pos:
            continue
        try:
            obj, end = decoder.raw_decode(payload, start)
            objs.append(obj)
            pos = end
        except ValueError:
            continue
    return objs


def _walk_dicts(root: Any) -> Iterator[dict[str, Any]]:
    stack = [root]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)


def _meta_props(page: str) -> dict[str, str]:
    props: dict[str, str] = {}
    for tag_m in _META_RE.finditer(page):
        attrs = {k.lower(): html_lib.unescape(v) for k, _, v in _ATTR_RE.findall(tag_m.group(0))}
        key = attrs.get("property") or attrs.get("name")
        val = attrs.get("content")
        if key and val and key not in props:
            props[key] = val
    return props


def _ld_videos(page: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for match in _LD_JSON_RE.finditer(page):
        try:
            obj = json.loads(html_lib.unescape(match.group(1)))
        except ValueError:
            continue
        if isinstance(obj, dict) and obj.get("@type") == "VideoObject":
            found.append(obj)
    return found


def _int_or_none(val: Any) -> int | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, int) and val > 0:
        return val
    if isinstance(val, str) and val.isdigit() and int(val) > 0:
        return int(val)
    return None


def _seq_items(raw_items: list[Any], limit: int = SNAPCHAT_MAX_ITEMS) -> list[SnapchatItem]:
    items: list[SnapchatItem] = []
    seen: set[str] = set()
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        raw_kind = raw.get("kind")
        kind = "video" if raw_kind == "video" else "photo" if raw_kind == "image" else None
        src = raw.get("src")
        if kind and is_sc_cdn_url(src) and src not in seen:
            seen.add(src)
            items.append(SnapchatItem(kind=kind, url=src))
            if len(items) >= limit:
                break
    return items


def _parse_spotlight(status: int, video_id: str, page: str, objs: list[Any], meta: dict[str, str]) -> SnapchatPost:
    if status == 404 or 'data-resolved="unavailable"' in page:
        raise SnapchatError("not_found", "spotlight unavailable on web")

    video_url: str | None = None
    title = ""
    for obj in objs:
        for node in _walk_dicts(obj):
            if node.get("videoNotFound") is True:
                raise SnapchatError("not_found", "spotlight not found")
            if node.get("videoId") == video_id and isinstance(node.get("video"), dict):
                video = node["video"]
                if is_sc_cdn_url(video.get("videoUrl")):
                    video_url = video["videoUrl"]
                cap = video.get("caption")
                if isinstance(cap, str) and cap and cap != "$undefined":
                    title = cap
            elif (node.get("rawSnapId") == video_id or node.get("id") == video_id) and is_sc_cdn_url(node.get("videoUrl")):
                video_url = video_url or node["videoUrl"]

    ld = next(
        (
            v for v in _ld_videos(page)
            if video_id in str(v.get("url") or "")
            or video_id in str((v.get("mainEntityOfPage") or {}).get("@id") or "")
        ),
        None,
    )
    width = height = duration = None
    if ld is not None:
        if not video_url and is_sc_cdn_url(ld.get("contentUrl")):
            video_url = ld["contentUrl"]
        width = _int_or_none(ld.get("width"))
        height = _int_or_none(ld.get("height"))
        duration = _iso_seconds(ld.get("duration"))
        if not title and isinstance(ld.get("name"), str):
            title = ld["name"]

    if not video_url and is_sc_cdn_url(meta.get("og:video")):
        video_url = meta["og:video"]
    if width is None:
        width = _int_or_none(meta.get("og:video:width"))
    if height is None:
        height = _int_or_none(meta.get("og:video:height"))
    if not title and (og_title := meta.get("og:title")) and og_title != "Snapchat":
        title = og_title

    if not video_url:
        raise SnapchatError("not_found", "spotlight video url not found")
    return SnapchatPost(
        items=[SnapchatItem(kind="video", url=video_url, width=width, height=height, duration=duration)],
        title=title.strip(),
    )


def _parse_highlight(status: int, highlight_id: str, objs: list[Any], meta: dict[str, str]) -> SnapchatPost:
    if status == 404:
        raise SnapchatError("not_found", "highlight not found")

    seq_items: list[Any] | None = None
    fallback_items: list[Any] | None = None
    for obj in objs:
        for node in _walk_dicts(obj):
            seq = node.get("sequence")
            if not isinstance(seq, dict) or not isinstance(seq.get("items"), list):
                continue
            if node.get("storyId") == highlight_id:
                seq_items = seq["items"]
                break
            if fallback_items is None and node.get("surface") == "highlight_page":
                fallback_items = seq["items"]
        if seq_items is not None:
            break

    raw_items = seq_items if seq_items is not None else fallback_items
    items = _seq_items(raw_items) if raw_items else []
    if not items:
        raise SnapchatError("not_found", "highlight media not found")
    title = meta.get("og:title", "").strip()
    if title == "Snapchat" or title.endswith(" | Highlight on Snapchat"):
        title = ""
    return SnapchatPost(items=items, title=title)


def _parse_story(status: int, snap_id: str | None, objs: list[Any]) -> SnapchatPost:
    if status == 404:
        raise SnapchatError("not_found", "story not found")

    for obj in objs:
        for node in _walk_dicts(obj):
            entry = node.get("entry")
            if not isinstance(entry, dict):
                continue
            playback = entry.get("playback")
            if not isinstance(playback, dict) or playback.get("kind") != "story":
                continue
            seq = playback.get("sequence")
            raw_items = seq.get("items") if isinstance(seq, dict) else None
            if not isinstance(raw_items, list) or not raw_items:
                continue
            if snap_id and snap_id != "story":
                ids = [it.get("id") if isinstance(it, dict) else None for it in raw_items]
                if entry.get("id") != snap_id:
                    if snap_id not in ids:
                        raise SnapchatError("not_found", "snap not found in story")
                    raw_items = raw_items[ids.index(snap_id):]
            items = _seq_items(raw_items)
            if not items:
                raise SnapchatError("not_found", "story media not found")
            title = entry.get("title") if isinstance(entry.get("title"), str) else ""
            return SnapchatPost(items=items, title=title.strip())

    raise SnapchatError("not_found", "no active story found")


def parse_snapchat_page(status: int, final_url: str, page: str) -> SnapchatPost:
    """Yuklangan Snapchat HTML sahifasidan video yoki rasmlar ro'yxatini ajratib oladi."""
    if status in (401, 403, 429):
        raise SnapchatError("blocked", f"http {status}")
    if status >= 500:
        raise SnapchatError("failed", f"http {status}")

    parts = urlsplit(final_url)
    host = (parts.hostname or "").lower().rstrip(".")
    if host == "accounts.snapchat.com" or parts.path.startswith("/accounts/login"):
        raise SnapchatError("private", "login required")
    path = parts.path.rstrip("/") or "/"
    if path in ("/", "/download", "/discover"):
        raise SnapchatError("not_found", f"redirected to {path}")

    meta = _meta_props(page)
    objs = _flight_objects(page)

    if match := _SPOTLIGHT_RE.match(path):
        return _parse_spotlight(status, match.group(1), page, objs, meta)
    if match := _HIGHLIGHT_RE.match(path):
        return _parse_highlight(status, match.group(1), objs, meta)

    snap_match = _USER_SNAP_RE.match(path)
    if snap_match and snap_match.group(2) not in _RESERVED_SUBPATHS:
        return _parse_story(status, snap_match.group(2), objs)
    if _PROFILE_RE.match(path):
        return _parse_story(status, None, objs)

    if status == 404:
        raise SnapchatError("not_found", "http 404")
    if is_sc_cdn_url(meta.get("og:video")):
        title = meta.get("og:title", "")
        return SnapchatPost(
            items=[SnapchatItem(
                kind="video",
                url=meta["og:video"],
                width=_int_or_none(meta.get("og:video:width")),
                height=_int_or_none(meta.get("og:video:height")),
            )],
            title="" if title == "Snapchat" else title.strip(),
        )
    raise SnapchatError("not_found", f"unsupported snapchat path: {path}")


def fetch_snapchat_post(url: str) -> SnapchatPost:
    """Snapchat linkini ochib, media manzillarini qaytaradi."""
    status, final_url, page = fetch_snapchat_page(url)
    return parse_snapchat_page(status, final_url, page)
