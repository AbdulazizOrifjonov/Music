"""Matndan qo'shiq topish.

Asosiy yo'l — YouTube qidiruvi (yt-dlp, kalit kerak emas): bitta so'z ham bo'ladi, o'zbekcha qo'shiqlarni
ham topadi, natija ~1 s. Faqat qo'shiq uzunligidagi videolar olinadi; natija 1 soat eslab qolinadi.
YouTube hech narsa topmasa — zaxira: Genius (qo'shiq so'zlari) va iTunes bir vaqtda, keyin Gemini taxmini
(kalit bo'lsa). Qo'shiqning matni chiqarilmaydi: faqat nomi, ijrochi va havolalar.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import time
import unicodedata
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol
from urllib.parse import urlencode

import yt_dlp
from bs4 import BeautifulSoup, NavigableString
from lyricsgenius import PublicAPI
from pydantic import BaseModel

from bot.services.limits import DailyLimit
from bot.services.ydl_pool import YdlPool

logger = logging.getLogger(__name__)

MAX_RESULTS = 10  # qo'shiq variantlari va matndan topilgan qo'shiqlar
MAX_GUESSES = 3
MIN_MATCH = 0.6  # qidirilgan so'zlarning kamida 60% i qo'shiqda topilgan bo'lsin
SEARCH_TIMEOUT = 8  # soniya, har bir manba uchun (odatda 1–2 s)
YT_DESC_TIMEOUT = 4  # soniya: YouTube video izohini o'qish (tezroq uziladi)
YT_SEARCH_TIMEOUT = 15  # soniya: YouTube qidiruvi sekin internetda ~8–12 s olishi mumkin
FAST_ANSWER = 2.0  # soniya: shu vaqtda natija bo'lsa, sekin manba (odatda Genius, ~1.8 s) kutilmaydi
GEMINI_TIMEOUT_MS = 30_000
PAGE_SIZE = 10  # qidiruv natijalarining bir sahifasi
SEARCH_BATCH = 20  # YouTube bitta so'rovda ~20 ta natija beradi
MAX_SEARCH = 60  # bitta so'rov uchun ko'pi bilan shuncha natija (6 sahifa)
SONG_SECONDS = (30, 15 * 60)  # qo'shiq uzunligi: soatlik videolar va jonli efirlar ro'yxatga chiqmaydi
ANY_MAX_SECONDS = 50 * 60  # qo'shiq uzunligidagi natija bo'lmasa: shundan qisqa videolar (ovozi 50 MB ga sig'adi)
SEARCH_TTL = 24 * 3600  # soniya: qidiruv natijasi shuncha eslab qolinadi (bazada ham)
SEARCH_CACHE = 500  # ko'pi bilan shuncha so'rov eslab qolinadi


@dataclass(slots=True)
class SongHit:
    title: str
    artist: str
    url: str | None = None  # qo'shiq so'zlari sahifasi (Genius)
    guess: bool = False  # True — Gemini taxmini, aniq emas
    listen_url: str | None = None  # aniq video (YouTube); bo'lmasa — YouTube qidiruvi havolasi
    duration: int | None = None  # soniya (YouTube videosi)


@dataclass(slots=True)
class YoutubeVideo:
    title: str  # videoning o'z nomi, masalan "ANDROMEDA - MONTAGEM COMA (Super Slowed)"
    url: str
    duration: int | None = None  # soniya


_APOSTROPHES = str.maketrans("", "", "'’ʻʼ`‘")


def words(text: str) -> list[str]:
    """Kichik harfli so'zlar. O'zbekcha o', g' dagi belgi olib tashlanadi: ko'z -> koz."""
    return re.findall(r"\w+", text.lower().translate(_APOSTROPHES))


def _match_ratio(query_words: set[str], hit: dict[str, Any]) -> float:
    """Genius qaysi so'zlarni qo'shiqdan topganini ko'rsatadi: shundan moslik ulushi."""
    found: set[str] = set()
    for highlight in hit.get("highlights") or []:
        value = highlight.get("value") or ""
        for rng in highlight.get("ranges") or []:
            found.update(words(value[rng.get("start", 0):rng.get("end", 0)]))
    return len(query_words & found) / len(query_words) if query_words else 0.0


def parse_genius(data: dict[str, Any], query: str) -> list[SongHit]:
    query_words = set(words(query))
    result: list[SongHit] = []
    seen: set[str] = set()
    for section in data.get("sections") or []:
        for hit in section.get("hits") or []:
            song = hit.get("result") or {}
            if hit.get("type") != "song" or _match_ratio(query_words, hit) < MIN_MATCH:
                continue
            title = (song.get("title") or "").strip()
            artist = (song.get("artist_names") or (song.get("primary_artist") or {}).get("name") or "").strip()
            # Bitta qo'shiqning ko'p coverlari bo'ladi: har bir nom bir marta (birinchisi — eng mosi).
            key = re.sub(r"\s*[(\[].*$", "", title.lower())
            if title and artist and key not in seen:
                seen.add(key)
                result.append(SongHit(title=title, artist=artist, url=song.get("url")))
    return result[:MAX_RESULTS]


class Search(Protocol):
    async def search(self, query: str) -> list[SongHit]: ...


class TextSource(Protocol):
    async def lyrics(self, artist: str, title: str) -> str | None: ...


async def _safely(name: str, fetch: Any, *args: Any, timeout: float = SEARCH_TIMEOUT) -> Any:
    """Manbani alohida oqimda, vaqt chegarasi bilan so'raydi. Ishlamasa — None: boshqalari baribir javob beradi."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(fetch, *args), timeout)
    except Exception as exc:  # noqa: BLE001 — tekin, norasmiy manbalar: bittasi yiqilsa ham bot ishlayveradi
        logger.warning("%s qidiruvi ishlamadi: %r", name, exc)
        return None


class GeniusSearch:
    def _search(self, query: str) -> dict[str, Any]:
        return PublicAPI(timeout=SEARCH_TIMEOUT).search_lyrics(query, per_page=MAX_RESULTS)

    async def search(self, query: str) -> list[SongHit]:
        data = await _safely("Genius", self._search, query)
        return parse_genius(data, query) if data else []


def parse_itunes(data: dict[str, Any]) -> list[SongHit]:
    hits = []
    for item in data.get("results") or []:
        title, artist = (item.get("trackName") or "").strip(), (item.get("artistName") or "").strip()
        if title and artist:
            hits.append(SongHit(title=title, artist=artist))
    return hits[:MAX_RESULTS]


class ItunesSearch:
    """Apple'ning ochiq qidiruvi (iTunes Search API): kalit kerak emas, javob ~0.7 s."""

    URL = "https://itunes.apple.com/search"

    def _search(self, query: str) -> dict[str, Any]:
        params = urlencode({"term": query, "media": "music", "entity": "song", "limit": MAX_RESULTS})
        with urllib.request.urlopen(f"{self.URL}?{params}", timeout=SEARCH_TIMEOUT) as resp:
            return json.load(resp)

    async def search(self, query: str) -> list[SongHit]:
        data = await _safely("iTunes", self._search, query)
        return parse_itunes(data) if data else []


# Video nomidagi ortiqcha qismlar: "(Official Video)", "[Lyrics]", "(Премьера клипа 2024)" va h.k.
_YT_NOISE = re.compile(
    r"\s*[(\[][^)\]]*(official|video|audio|lyric|clip|klip|music|mv|hd|4k|премьер|клип|remaster)[^)\]]*[)\]]", re.I)


def split_title(video_title: str, channel: str = "") -> tuple[str, str]:
    """ "Ijrochi - Nomi (Official Video)" -> ("Ijrochi", "Nomi"). Ajratib bo'lmasa — ijrochi o'rniga kanal nomi.

    "(Super Slowed)", "(Remix)" kabi variant nomlari qoladi: faqat "Official Video" kabi shovqin olib tashlanadi.
    """
    raw = _YT_NOISE.sub("", video_title.split(" | ")[0]).strip()
    channel = re.sub(r"\s*-\s*Topic$", "", channel).strip()
    parts = re.split(r"\s+[-–—]\s+", raw, maxsplit=1)
    artist, title = (parts[0], parts[1]) if len(parts) == 2 else (channel, raw)
    return artist.strip(), title.strip()


_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


def is_video_id(value: str | None) -> bool:
    return bool(value and _VIDEO_ID.fullmatch(value))


def video_id(url: str | None) -> str | None:
    """https://www.youtube.com/watch?v=ID -> ID (boshqa narsa bo'lsa — None)."""
    match = re.search(r"[?&]v=([A-Za-z0-9_-]{11})(?:&|$)", url or "")
    return match.group(1) if match else None


def watch_url(vid: str) -> str:
    return f"https://www.youtube.com/watch?v={vid}"


def _seconds(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and value > 0 else None


def is_song_length(seconds: int | None) -> bool:
    return seconds is not None and SONG_SECONDS[0] <= seconds <= SONG_SECONDS[1]


def parse_videos(data: dict[str, Any], limit: int = MAX_RESULTS) -> list[YoutubeVideo]:
    """YouTube qidiruvi -> qo'shiq uzunligidagi videolar (kanallar, efirlar va soatlik videolar tashlanadi).

    Birortasi ham qo'shiq uzunligida bo'lmasa (masalan, faqat qisqa parchalar yoki uzun mikslar) — "topilmadi"
    o'rniga yuklab bo'ladigan hamma videolar (efirsiz, ANY_MAX_SECONDS gacha).
    """
    entries = []
    for entry in data.get("entries") or []:
        title, vid = (entry.get("title") or "").strip(), entry.get("id")
        if title and is_video_id(vid):
            entries.append(YoutubeVideo(title, watch_url(vid), _seconds(entry.get("duration"))))
    videos = [v for v in entries if is_song_length(v.duration)]
    if not videos:
        videos = [v for v in entries if v.duration is not None and v.duration <= ANY_MAX_SECONDS]
    return videos[:limit]


YOUTUBE_OPTS = {
    "quiet": True,
    "no_warnings": True,
    "extract_flat": True,  # faqat ro'yxat: videolarning o'zi ochilmaydi (tez)
    "skip_download": True,
    "socket_timeout": 10,  # javobsiz ulanish tez aniqlanadi: oqim hovuzda osilib qolmaydi
    "retries": 1,
    "allowed_extractors": ["youtube:search"],  # faqat YouTube qidiruvi
}


@dataclass(slots=True)
class _Found:
    at: float  # qachon so'ralgan
    asked: int  # YouTube'dan nechta natija so'ralgan
    total: int  # YouTube nechta qaytargan (asked dan kam bo'lsa — boshqa natija yo'q)
    videos: list[YoutubeVideo]


class YoutubeSearch:
    """YouTube qidiruvi (yt-dlp, kalit kerak emas): o'zbekcha qo'shiqlarni ham topadi. Hech narsa yuklanmaydi.

    yt-dlp obyektlari ochiq saqlanadi (qidiruv ~1 s). Natija 24 soat eslab qolinadi (bazada): sahifa almashtirish va
    bir xil so'rov darhol javob beradi.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._pool = YdlPool(YOUTUBE_OPTS)
        self._clock = clock
        self._found: OrderedDict[str, _Found] = OrderedDict()
        self._inflight: dict[tuple[str, int], asyncio.Future[dict[str, Any] | None]] = {}
        # Server IP sini YouTube "bot" deb to‘xtatsa (Render/Oracle), qidiruv shu cookie bilan takrorlanadi.
        self.cookies: Path | None = None
        # Baza (get_result/set_result): natija bot qayta yoqilgandan keyin ham turadi. None — faqat xotirada.
        self.store: Any = None

    def _search(self, query: str, count: int = SEARCH_BATCH) -> dict[str, Any]:
        with self._pool.get() as ydl:
            return ydl.extract_info(f"ytsearch{count}:{query}", download=False) or {}

    def _search_cookies(self, query: str, count: int = SEARCH_BATCH) -> dict[str, Any]:
        """Cookie bilan qidiruv (har safar yangi obyekt + cookie nusxasi: fayl bir vaqtda yozilmaydi)."""
        if self.cookies is None:
            return {}
        copy = self.cookies.with_name(f"yt-search-{uuid.uuid4().hex}.txt")
        try:
            shutil.copyfile(self.cookies, copy)
            with yt_dlp.YoutubeDL({**YOUTUBE_OPTS, "cookiefile": str(copy)}) as ydl:
                return ydl.extract_info(f"ytsearch{count}:{query}", download=False) or {}
        finally:
            copy.unlink(missing_ok=True)

    async def _fetch_search(self, query: str, asked: int) -> dict[str, Any] | None:
        data = await _safely("YouTube", self._search, query, asked, timeout=YT_SEARCH_TIMEOUT)
        if data is None and self.cookies is not None and self.cookies.is_file():
            logger.info("YouTube qidiruvi ishlamadi: cookie bilan qayta urinaman")
            data = await _safely("YouTube (cookie)", self._search_cookies, query, asked,
                                 timeout=YT_SEARCH_TIMEOUT)
        return data

    async def _search_shared(self, key: str, asked: int, query: str) -> dict[str, Any] | None:
        """Bir xil so'rov bir vaqtda bitta: ikkinchi odam tugagan qidiruvni kutadi, qayta so'ramaydi."""
        flight = (key, asked)
        task = self._inflight.get(flight)
        if task is None:
            task = asyncio.ensure_future(self._fetch_search(query, asked))
            self._inflight[flight] = task
            task.add_done_callback(lambda _: self._inflight.pop(flight, None))
        return await asyncio.shield(task)

    async def warm_up(self) -> None:
        """Bot yoqilganda YouTube bilan aloqani oldindan ochadi: birinchi qidiruv ham tez bo'ladi."""
        await _safely("YouTube (tayyorlash)", self._search, "music")

    async def results(self, query: str, need: int = PAGE_SIZE) -> list[YoutubeVideo]:
        """Qo'shiq uzunligidagi videolar: kamida `need` ta (YouTube'da shuncha bo'lsa), ko'pi bilan MAX_SEARCH."""
        key = " ".join(query.lower().split())
        found = self._found.get(key) or await self._load(key)
        if found is not None and self._clock() - found.at > SEARCH_TTL:
            found = None
        if found is not None and (len(found.videos) >= need or found.total < found.asked
                                  or found.asked >= MAX_SEARCH):
            self._found.move_to_end(key)
            return found.videos
        asked = min(MAX_SEARCH, found.asked + SEARCH_BATCH if found else SEARCH_BATCH)
        data = await self._search_shared(key, asked, query)
        if not data:  # tarmoq xatosi: eslab qolinmaydi, keyingi safar qayta so'raladi
            return found.videos if found else []
        videos = parse_videos(data, limit=MAX_SEARCH)
        self._keep(key, _Found(self._clock(), asked, len(data.get("entries") or []), videos))
        if self.store is not None:
            await self.store.set_result(f"search|{key}", {
                "asked": asked, "total": self._found[key].total,
                "videos": [[v.title, v.url, v.duration] for v in videos],
            })
        return videos

    def _keep(self, key: str, found: _Found) -> None:
        self._found[key] = found
        self._found.move_to_end(key)
        while len(self._found) > SEARCH_CACHE:
            self._found.popitem(last=False)

    async def _load(self, key: str) -> _Found | None:
        """Xotirada yo'q bo'lsa — bazadan (masalan, bot qayta yoqilgandan keyin)."""
        row = await self.store.get_result(f"search|{key}") if self.store is not None else None
        if row is None or row[1] > SEARCH_TTL:
            return None
        data, age = row
        found = _Found(self._clock() - age, data["asked"], data["total"],
                       [YoutubeVideo(title, url, duration) for title, url, duration in data["videos"]])
        self._keep(key, found)
        return found

    async def videos(self, query: str) -> list[YoutubeVideo]:
        """Topilgan qo'shiqning YouTube'dagi variantlari (asl, sekinlashtirilgan, uzaytirilgan...).

        Bo'sh bo'lsa — yana bir marta: birinchi qidiruv tarmoqda uzilgan bo'lishi mumkin
        (xato eslab qolinmaydi, ikkinchisi odatda ~1 s da tugaydi).
        """
        found = (await self.results(query, MAX_RESULTS))[:MAX_RESULTS]
        if not found:
            found = (await self.results(query, MAX_RESULTS))[:MAX_RESULTS]
        return found


def _song_key(hit: SongHit) -> tuple[str, str]:
    """Bitta qo'shiqni turli manbalarda tanish uchun: nomi (qavslarsiz) va ijrochining birinchi so'zi."""
    title = " ".join(words(re.sub(r"\s*[(\[].*$", "", hit.title)))
    artist = words(hit.artist)
    return title, artist[0] if artist else ""


def merge(*sources: list[SongHit]) -> list[SongHit]:
    """Manbalar natijalarini birlashtiradi. Ball: har bir manbada 1, 1/2, 1/3... (o'rniga qarab).

    Bir nechta manbada chiqqan qo'shiq yuqoriga chiqadi. Teng ballda — oldingi manba (Genius, iTunes, YouTube).
    Bir qo'shiq birlashganda havolalar to'ldiriladi: Genius sahifasi va YouTube videosi.
    """
    scores: dict[tuple[str, str], float] = {}
    best: dict[tuple[str, str], SongHit] = {}
    for hits in sources:
        for rank, hit in enumerate(hits):
            key = _song_key(hit)
            if not key[0]:
                continue
            scores[key] = scores.get(key, 0.0) + 1 / (rank + 1)
            known = best.get(key)
            best[key] = replace(hit) if known is None else replace(
                known, url=known.url or hit.url, listen_url=known.listen_url or hit.listen_url)
    order = sorted(best, key=lambda key: -scores[key])  # sorted barqaror: teng ballda tartib saqlanadi
    return [best[key] for key in order][:MAX_RESULTS]


class _Guess(BaseModel):
    title: str
    artist: str


GEMINI_PROMPT = """A user remembers a few words from the lyrics of a song. The words may contain typos and
may be in Uzbek, Russian, English or another language.

Words: <<<{query}>>>

Which real, published songs contain these words in their lyrics? Return at most {limit} songs,
most likely first. Include a song only if you are confident its lyrics really contain these words.
If you are not sure, return an empty list. Never invent songs or artists. Do not quote any lyrics."""


class GeminiGuesser:
    def __init__(self, api_key: str, model: str) -> None:
        from google import genai  # faqat kalit bo'lsa yuklanadi
        from google.genai import types

        self._types = types
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))
        self.model = model

    async def _ask(self, query: str) -> list[_Guess]:
        response = await self._client.aio.models.generate_content(
            model=self.model,
            contents=GEMINI_PROMPT.format(query=query, limit=MAX_GUESSES),
            # temperature berilmaydi: Gemini 3.5 hujjatida u eskirgan, kelajakda xato beradi.
            config=self._types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=list[_Guess],
            ),
        )
        return list(response.parsed or [])

    async def guess(self, query: str) -> list[SongHit]:
        try:
            items = await self._ask(query)
        except Exception as exc:  # noqa: BLE001 — limit tugashi, tarmoq xatosi: bot yiqilmasin
            logger.warning("Gemini javob bermadi: %r", exc)
            return []
        hits = []
        for item in items[:MAX_GUESSES]:
            if isinstance(item, _Guess) and item.title.strip() and item.artist.strip():
                hits.append(SongHit(title=item.title.strip(), artist=item.artist.strip(), guess=True))
        return hits


_SONG_EXTRA = re.compile(
    r"\s*[(\[][^)\]]*(?:feat\.?|ft\.?|with\b|remaster|radio\s+edit|live|acoustic|instrumental|"
    r"official|video|audio|lyric|clip|klip|music|mv|hd|4k|slowed|reverb|sped\s+up|remix)[^)\]]*[)\]]",
    re.I,
)
_CYRILLIC_TO_LATIN = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "x", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu",
    "я": "ya", "ў": "o", "қ": "q", "ғ": "g", "ҳ": "h", "ә": "a", "і": "i", "ї": "i", "є": "e",
})
_TRANSLATION_NOISE = re.compile(r"\b(?:translation|translations|traduction|traducción|çeviri|перевод|tracklist)\b", re.I)
_SYNCED_TS = re.compile(r"^\s*\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]\s*", re.M)
_ARTIST_SPLIT = re.compile(r"\s*(?:,|&|\bfeat\.?|\bft\.?|\bx\b)\s*", re.I)


def _match_words(text: str) -> set[str]:
    """Taqqoslash uchun so'zlar: kirill lotinga, Bölay -> bolay ko'rinishiga keltiriladi."""
    latin = text.lower().translate(_CYRILLIC_TO_LATIN)
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", latin) if not unicodedata.combining(ch))
    return set(words(plain))


def _clean_song_title(title: str) -> str:
    cleaned = _SONG_EXTRA.sub("", title).strip()
    return cleaned or title.strip()


def _primary_artist(artist: str) -> str:
    return _ARTIST_SPLIT.split(artist.strip(), maxsplit=1)[0].strip()


def _song_matches(want_artist: str, want_title: str, got_artist: str, got_title: str) -> bool:
    """Topilgan qo'shiq haqiqatan ham so'ralgan ijrochi va nomga mos keladimi."""
    title_words = _match_words(_clean_song_title(want_title)) or _match_words(want_title)
    artist_words = _match_words(_primary_artist(want_artist)) or _match_words(want_artist)
    if not title_words or not artist_words:
        return False
    got_title_words = _match_words(got_title)
    got_all_words = got_title_words | _match_words(got_artist)
    if not (title_words & got_title_words):
        return False
    if len(title_words & got_all_words) / len(title_words) < 0.7:
        return False
    if len(artist_words & got_all_words) / len(artist_words) < 0.5:
        return False
    if _TRANSLATION_NOISE.search(f"{got_artist} {got_title}") and not _TRANSLATION_NOISE.search(want_title):
        return False
    return True


def _plain_from_lrclib(item: dict[str, Any]) -> str | None:
    if item.get("instrumental"):
        return None
    plain = (item.get("plainLyrics") or "").strip()
    if plain:
        return plain
    synced = (item.get("syncedLyrics") or "").strip()
    if not synced:
        return None
    stripped = _SYNCED_TS.sub("", synced).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", stripped)
    if not cleaned or re.fullmatch(r"[\s♪♫•\-]+", cleaned):
        return None
    return cleaned


class LrclibLyrics:
    """LRCLIB (lrclib.net): tekin, kalitsiz qo'shiq matnlari (o'zbek, rus, ingliz...)."""

    API = "https://lrclib.net/api"
    HEADERS = {"User-Agent": "MusicFinderBot/1.0"}

    def _get_json(self, path: str, params: dict[str, str]) -> Any:
        url = f"{self.API}/{path}?{urlencode(params)}"
        request = urllib.request.Request(url, headers=self.HEADERS)
        try:
            with urllib.request.urlopen(request, timeout=SEARCH_TIMEOUT) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise

    def _fetch(self, artist: str, title: str) -> str | None:
        clean_title = _clean_song_title(title)
        primary = _primary_artist(artist)
        for art, trk in dict.fromkeys([(artist, title), (primary, clean_title)]):
            if not art or not trk:
                continue
            item = self._get_json("get", {"artist_name": art, "track_name": trk})
            if isinstance(item, dict) and (text := _plain_from_lrclib(item)):
                return text
        query = f"{primary or artist} {clean_title or title}".strip()
        items = self._get_json("search", {"q": query})
        if not isinstance(items, list):
            return None
        for item in items:
            if not isinstance(item, dict):
                continue
            text = _plain_from_lrclib(item)
            if not text:
                continue
            if _song_matches(artist, title, item.get("artistName") or "", item.get("trackName") or ""):
                return text
        # Shazam remix/cover ijrochisini berganda (masalan, "Amr Azeez — Tamally Maak"):
        # ko'p so'zli aniq qo'shiq nomi bo'yicha qidiramiz.
        title_words = _match_words(clean_title or title)
        if len(title_words) >= 2:
            by_title = self._get_json("search", {"track_name": clean_title or title})
            if isinstance(by_title, list):
                for item in by_title:
                    if not isinstance(item, dict):
                        continue
                    text = _plain_from_lrclib(item)
                    if not text or len(text) < 100:
                        continue
                    if _match_words(item.get("trackName") or "") == title_words:
                        return text
        return None

    async def lyrics(self, artist: str, title: str) -> str | None:
        return await _safely("LRCLIB", self._fetch, artist, title, timeout=SEARCH_TIMEOUT + 4)


def extract_genius_lyrics(html: str) -> str | None:
    """Genius sahifasidan qo'shiq matnini ajratib oladi (sarlavha va izoh tugmalarini olib tashlaydi)."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup.find_all("div", class_=re.compile("LyricsHeader")):
        tag.decompose()
    for tag in soup.find_all(attrs={"data-exclude-from-selection": "true"}):
        tag.decompose()
    containers = soup.find_all("div", attrs={"data-lyrics-container": "true"})
    if not containers:
        return None
    for br in soup.find_all("br"):
        br.replace_with(NavigableString("\n"))
    parts = [part for container in containers if (part := container.get_text().strip())]
    text = "\n".join(parts)
    return re.sub(r"\n{3,}", "\n\n", text) or None


class GeniusLyrics:
    """Genius (tokensiz, PublicAPI + sahifa): LRCLIB topmagan qo'shiqlar uchun zaxira."""

    def _fetch(self, artist: str, title: str) -> str | None:
        pub = PublicAPI(timeout=SEARCH_TIMEOUT)
        clean_title = _clean_song_title(title)
        primary = _primary_artist(artist)
        data = pub.search_all(f"{primary or artist} {clean_title or title}".strip(), per_page=5)
        candidates: list[dict[str, Any]] = []
        for section in data.get("sections") or []:
            if section.get("type") in ("song", "top_hit"):
                for hit in section.get("hits") or []:
                    if hit.get("type") == "song" and isinstance(hit.get("result"), dict):
                        candidates.append(hit["result"])
        for song in candidates:
            got_artist = (song.get("artist_names") or (song.get("primary_artist") or {}).get("name") or "").strip()
            got_title = (song.get("title") or "").strip()
            path = (song.get("path") or "").lstrip("/") or (song.get("url") or "").removeprefix("https://genius.com/").lstrip("/")
            if not path or not _song_matches(artist, title, got_artist, got_title):
                continue
            html = (pub._make_request(path, web=True) or {}).get("html")
            if html and (text := extract_genius_lyrics(html)):
                return text
        return None

    async def lyrics(self, artist: str, title: str) -> str | None:
        return await _safely("Genius (matn)", self._fetch, artist, title)


class LrclibSearch:
    """So'zlardan qo'shiq qidirishda LRCLIB zaxirasi."""

    def _search(self, query: str) -> list[SongHit]:
        url = f"{LrclibLyrics.API}/search?{urlencode({'q': query})}"
        request = urllib.request.Request(url, headers=LrclibLyrics.HEADERS)
        with urllib.request.urlopen(request, timeout=SEARCH_TIMEOUT) as resp:
            items = json.load(resp)
        if not isinstance(items, list):
            return []
        hits: list[SongHit] = []
        seen: set[tuple[str, str]] = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            title = (item.get("trackName") or "").strip()
            artist = (item.get("artistName") or "").strip()
            key = (artist.lower(), title.lower())
            if title and artist and key not in seen:
                seen.add(key)
                hits.append(SongHit(title=title, artist=artist))
                if len(hits) >= MAX_RESULTS:
                    break
        return hits

    async def search(self, query: str) -> list[SongHit]:
        return await _safely("LRCLIB (qidiruv)", self._search, query) or []


_YT_URL_OR_HANDLE = re.compile(r"https?://|www\.|t\.me/|youtu\.be/|youtube\.com/|\S+@\S+\.\S+|^\s*@", re.I)
_YT_PROMO = re.compile(
    r"(?:obuna\s+bo|подпис|subscribe|instagram|telegram|spotify|apple\s+music|yandex\s+music|"
    r"facebook|tiktok|rizanova|videoni\s+tomosha|baho\s+bering|layk\s+va\s+komment|hamkorlik|"
    r"murojaat|barcha\s+platforma|ilovasini|official\s+channel|rasmiy\s+kanal|\+998|"
    r"music\s+by|lyrics\s+by|produced\s+by|directed\s+by|mix\s*&|arrangement|автор\s+слов)",
    re.I,
)
_YT_HEADER_ONLY = re.compile(r"^(?:qo['’`]?shiq\s+matni|matni|текст\s+песни|lyrics)\s*:?\s*$", re.I)
_YT_SHORT_DESC = re.compile(r'"shortDescription":"((?:[^"\\]|\\.)*)"')


def extract_youtube_lyrics(description: str) -> str | None:
    """YouTube video izohidan reklama/havolalarni olib tashlab, haqiqiy qo'shiq matnini ajratadi."""
    if not description or len(description) < 100:
        return None
    blocks: list[str] = []
    for raw_block in re.split(r"\n\s*\n", description.strip()):
        kept: list[str] = []
        for raw_line in raw_block.splitlines():
            line = raw_line.strip()
            if not line or _YT_HEADER_ONLY.match(line):
                continue
            if _YT_URL_OR_HANDLE.search(line) or _YT_PROMO.search(line):
                continue
            if line.startswith("#") or len(re.findall(r"#\w+", line)) >= 2:
                continue
            if re.search(r"\b\d{1,2}:\d{2}\b", line):  # taym-kod / treklist
                continue
            kept.append(line)
        if len(kept) >= 2 and sum(len(x) for x in kept) / len(kept) <= 95:
            blocks.append("\n".join(kept))
    text = "\n\n".join(blocks).strip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 6 or len(text) < 100:
        return None
    return text


def _yt_description(vid: str) -> str:
    if not is_video_id(vid):
        return ""
    request = urllib.request.Request(
        watch_url(vid),
        headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.9"},
    )
    with urllib.request.urlopen(request, timeout=YT_DESC_TIMEOUT) as resp:
        html = resp.read().decode("utf-8", "ignore")
    match = _YT_SHORT_DESC.search(html)
    if not match:
        return ""
    try:
        return str(json.loads(f'"{match.group(1)}"'))
    except ValueError:
        return ""


class YoutubeLyrics:
    """O'zbekcha va boshqa mahalliy qo'shiqlar matni: YouTube video izohlaridan."""

    def __init__(self, youtube: YoutubeSearch | None = None) -> None:
        self._youtube = youtube

    async def lyrics(self, artist: str, title: str) -> str | None:
        if self._youtube is None:
            return None
        clean_title = _clean_song_title(title)
        primary = _primary_artist(artist)
        queries = list(dict.fromkeys([
            f"{artist} {title}",
            f"{primary} {clean_title} matni",
        ]))
        seen: set[str] = set()
        for query in queries:
            videos = await self._youtube.results(query, 6)
            vids: list[str] = []
            for video in videos:
                vid = video_id(video.url)
                if vid and vid not in seen and _song_matches(artist, title, "", video.title):
                    seen.add(vid)
                    vids.append(vid)
                    if len(vids) >= 3:
                        break
            if not vids:
                continue
            descs = await asyncio.gather(
                *(_safely("YouTube (matn)", _yt_description, vid, timeout=YT_DESC_TIMEOUT + 1) for vid in vids)
            )
            for desc in descs:
                if desc and (text := extract_youtube_lyrics(desc)):
                    return text
        return None


class LyricsFinder:
    def __init__(
        self, searches: Sequence[Search], gemini: GeminiGuesser | None, gemini_limit: DailyLimit,
        text_sources: Sequence[TextSource] | None = None,
    ) -> None:
        self.searches = list(searches)
        self.gemini = gemini
        self.gemini_limit = gemini_limit
        self.text_sources: list[TextSource] = (
            [LrclibLyrics(), GeniusLyrics()] if text_sources is None else list(text_sources)
        )

    async def find(self, query: str, user_id: int) -> list[SongHit]:
        tasks = [asyncio.ensure_future(s.search(query)) for s in self.searches]  # hammasi bir vaqtda
        done, pending = await asyncio.wait(tasks, timeout=FAST_ANSWER)
        if pending and any(task.result() for task in done):
            for task in pending:  # natija bor: sekin manbani kutib o'tirmaymiz
                task.cancel()
        elif pending:
            await asyncio.wait(pending)  # hali hech narsa yo'q: qolganlarini kutamiz (har birida o'z chegarasi bor)
        hits = merge(*(task.result() if task.done() and not task.cancelled() else [] for task in tasks))
        if hits:
            return hits
        if self.gemini is not None and self.gemini_limit.allow(user_id):
            return await self.gemini.guess(query)
        return []

    async def fast_lyrics(self, artist: str, title: str) -> str | None:
        """Tezkor matn manbalari (LRCLIB + Genius) bir vaqtda: birinchi topilgani darhol qaytadi."""
        fast = [s for s in self.text_sources if not isinstance(s, YoutubeLyrics)]
        if len(fast) <= 1:
            return await fast[0].lyrics(artist, title) if fast else None
        tasks = [asyncio.ensure_future(s.lyrics(artist, title)) for s in fast]
        pending: set[asyncio.Future[str | None]] = set(tasks)
        try:
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                for task in tasks:  # bir vaqtda tugaganlarda manbalar tartibi saqlanadi
                    if task in done and (text := task.result()):
                        return text
        finally:
            for task in pending:
                task.cancel()
        return None

    async def slow_lyrics(self, artist: str, title: str) -> str | None:
        """Zaxira matn manbasi (YouTube video izohlari)."""
        for source in self.text_sources:
            if isinstance(source, YoutubeLyrics):
                if text := await source.lyrics(artist, title):
                    return text
        return None

    async def song_lyrics(self, artist: str, title: str) -> str | None:
        """Qo'shiqning matnini qidiradi: avval tezkor manbalar (LRCLIB + Genius), zaxira — YouTube."""
        if text := await self.fast_lyrics(artist, title):
            return text
        return await self.slow_lyrics(artist, title)
