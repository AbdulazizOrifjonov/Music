from __future__ import annotations

import asyncio
from datetime import date

import pytest

from bot.services.limits import DailyLimit
from bot.services import lyrics
from bot.services.lyrics import (
    GeminiGuesser, GeniusLyrics, LrclibLyrics, LrclibSearch, LyricsFinder, SongHit, YoutubeLyrics, YoutubeSearch,
    YoutubeVideo, _Guess, _song_matches, extract_genius_lyrics, extract_youtube_lyrics, merge, parse_genius,
    parse_itunes,
    parse_videos, split_title, words,
)


def test_words_ignore_uzbek_apostrophes():
    assert words("Qo'shiq, ko‘zlaring — G'ALABA!") == ["qoshiq", "kozlaring", "galaba"]


def genius_hit(title, artist, highlight, url="https://genius.com/x"):
    """Genius javobidagi bitta natija: highlight — moslashgan so'zlar []ichida."""
    value, ranges, pos = "", [], 0
    for part in highlight.split(" "):
        if part.startswith("[") and part.endswith("]"):
            word = part[1:-1]
            ranges.append({"start": pos, "end": pos + len(word)})
        else:
            word = part
        value += word + " "
        pos += len(word) + 1
    return {
        "type": "song",
        "highlights": [{"property": "lyrics", "value": value, "ranges": ranges}],
        "result": {"title": title, "artist_names": artist, "url": url},
    }


def test_parse_genius_keeps_only_real_matches():
    data = {"sections": [{"type": "lyric", "hits": [
        genius_hit("Good", "A", "[never] [gonna] [give] [you] [up]"),
        genius_hit("Weak", "B", "[never] say [never] again"),  # 1 so'z / 5 — tashlanadi
        genius_hit("Good (Live)", "Cover", "[never] [gonna] [give] [you] [up]"),  # o'sha qo'shiq — tashlanadi
        {"type": "album", "result": {"title": "Album"}},
    ]}]}
    hits = parse_genius(data, "Never gonna give you up")
    assert hits == [SongHit("Good", "A", "https://genius.com/x")]


def test_parse_genius_limits_to_ten():
    data = {"sections": [{"hits": [genius_hit(f"S{n}", "A", "[a] [b] [c]") for n in range(14)]}]}
    assert len(parse_genius(data, "a b c")) == 10


class FakeGenius:
    def __init__(self, hits, delay=0.0):
        self.hits, self.delay = hits, delay

    async def search(self, query):
        await asyncio.sleep(self.delay)
        return self.hits


class FakeGemini:
    def __init__(self):
        self.calls = 0

    async def guess(self, query):
        self.calls += 1
        return [SongHit("Taxmin", "Kimdir", guess=True)]


async def test_genius_first_then_gemini():
    gemini = FakeGemini()
    finder = LyricsFinder([FakeGenius([SongHit("A", "B")]), FakeGenius([])], gemini, DailyLimit(5))
    assert await finder.find("a b c", 1) == [SongHit("A", "B")]
    assert gemini.calls == 0  # manbalardan biri topdi — Gemini so'ralmaydi

    finder.searches = [FakeGenius([]), FakeGenius([])]
    assert (await finder.find("a b c", 1))[0].guess is True


async def test_gemini_daily_limit_per_user():
    gemini = FakeGemini()
    finder = LyricsFinder([FakeGenius([])], gemini, DailyLimit(2))
    for _ in range(3):
        await finder.find("a b c", 1)
    assert gemini.calls == 2
    assert await finder.find("a b c", 2)  # boshqa odamning limiti alohida


async def test_without_gemini_key():
    assert await LyricsFinder([FakeGenius([])], None, DailyLimit(5)).find("a b c", 1) == []


async def test_sources_are_asked_at_the_same_time():
    slow = [FakeGenius([SongHit("A", "B")], delay=0.3) for _ in range(3)]
    started = asyncio.get_running_loop().time()
    await LyricsFinder(slow, None, DailyLimit(5)).find("a b c", 1)
    assert asyncio.get_running_loop().time() - started < 0.6  # 3 x 0.3 s emas: bir vaqtda


async def test_slow_source_is_not_awaited_when_others_answered(monkeypatch):
    monkeypatch.setattr(lyrics, "FAST_ANSWER", 0.1)
    finder = LyricsFinder([FakeGenius([SongHit("Tez", "A")]), FakeGenius([SongHit("Sekin", "B")], delay=5)],
                          None, DailyLimit(5))
    started = asyncio.get_running_loop().time()
    assert await finder.find("a b c", 1) == [SongHit("Tez", "A")]
    assert asyncio.get_running_loop().time() - started < 1


async def test_slow_source_is_awaited_when_nothing_found_yet(monkeypatch):
    monkeypatch.setattr(lyrics, "FAST_ANSWER", 0.05)
    finder = LyricsFinder([FakeGenius([]), FakeGenius([SongHit("Sekin", "B")], delay=0.2)], None, DailyLimit(5))
    assert await finder.find("a b c", 1) == [SongHit("Sekin", "B")]


def test_parse_itunes():
    data = {"results": [{"trackName": "Bohemian Rhapsody", "artistName": "Queen"}, {"trackName": "", "artistName": "X"}]}
    assert parse_itunes(data) == [SongHit("Bohemian Rhapsody", "Queen")]


@pytest.mark.parametrize(("title", "channel", "expected"), [
    ("Queen – Bohemian Rhapsody (Official Video Remastered)", "Queen Official", ("Queen", "Bohemian Rhapsody")),
    ("Shahloxonim - Yor-yor | Шахлохоним - Ёр-ёр (AUDIO)", "RizaNovaUZ", ("Shahloxonim", "Yor-yor")),
    ("Onajonim", "Abdulla Qurbonov - Topic", ("Abdulla Qurbonov", "Onajonim")),
    ("Afruza - Onajonim [Official Music Video]", "Afruza", ("Afruza", "Onajonim")),
])
def test_split_youtube_titles(title, channel, expected):
    assert split_title(title, channel) == expected


def test_merge_puts_songs_found_by_several_sources_first():
    genius = [SongHit("Other Song", "Somebody", "https://genius.com/other"),
              SongHit("Bohemian Rhapsody", "Queen", "https://genius.com/br")]
    itunes = [SongHit("Bohemian Rhapsody", "Queen")]
    youtube = [SongHit("Bohemian Rhapsody", "Queen", listen_url="https://www.youtube.com/watch?v=1")]
    top, second = merge(genius, itunes, youtube)
    assert (top.title, top.url, top.listen_url) == (
        "Bohemian Rhapsody", "https://genius.com/br", "https://www.youtube.com/watch?v=1")  # havolalar birlashdi
    assert second.title == "Other Song"


def test_merge_keeps_same_title_by_different_artists():
    hits = merge([SongHit("O'zbegim", "Sherali Jo'rayev")], [SongHit("O'zbegim", "Shahzoda")])
    assert [h.artist for h in hits] == ["Sherali Jo'rayev", "Shahzoda"]


def test_merge_limits_to_ten():
    assert len(merge([SongHit(f"S{n}", "A") for n in range(14)])) == 10


def test_daily_limit_resets_next_day():
    day = [date(2026, 12, 9)]
    limit = DailyLimit(1, today=lambda: day[0])
    assert limit.allow(1) and not limit.allow(1)
    day[0] = date(2026, 12, 10)
    assert limit.allow(1)


async def test_gemini_guess_parsing(monkeypatch):
    g = GeminiGuesser("fake-key", "gemini-test")

    async def ask(query):
        return [_Guess(title=" Yor-yor ", artist="Xalq"), _Guess(title="", artist="Bo'sh"),
                _Guess(title="B", artist="C"), _Guess(title="D", artist="E"), _Guess(title="F", artist="G")]

    monkeypatch.setattr(g, "_ask", ask)
    hits = await g.guess("so'zlar")
    assert hits == [SongHit("Yor-yor", "Xalq", guess=True), SongHit("B", "C", guess=True)]


async def test_gemini_error_means_nothing_found(monkeypatch):
    g = GeminiGuesser("fake-key", "gemini-test")

    async def ask(query):
        raise RuntimeError("429 RESOURCE_EXHAUSTED")

    monkeypatch.setattr(g, "_ask", ask)
    assert await g.guess("so'zlar") == []


@pytest.mark.parametrize(("title", "channel", "expected"), [
    ("ANDROMEDA - MONTAGEM COMA (Super Slowed)", "elysian.", ("ANDROMEDA", "MONTAGEM COMA (Super Slowed)")),
    ("ANDROMEDA - MONTAGEM COMA (OFFICIAL MUSIC VIDEO)", "x", ("ANDROMEDA", "MONTAGEM COMA")),
    ("базовый минимум", "Mirova - Topic", ("Mirova", "базовый минимум")),
])
def test_split_title(title, channel, expected):
    assert lyrics.split_title(title, channel) == expected


def test_video_id():
    assert lyrics.video_id("https://www.youtube.com/watch?v=Sfv6OmOB1W4") == "Sfv6OmOB1W4"
    assert lyrics.video_id("https://www.youtube.com/watch?v=Sfv6OmOB1W4&t=3") == "Sfv6OmOB1W4"
    assert lyrics.video_id("https://www.youtube.com/results?search_query=x") is None
    assert lyrics.video_id(None) is None
    assert lyrics.is_video_id("Sfv6OmOB1W4") and not lyrics.is_video_id("Sfv6OmOB1W4/")


# ---------------------------------------------------------------- YouTube qidiruvi: saralash, sahifalar, kesh


def entry(n, seconds=200, vid=None):
    return {"id": vid or f"vid{n:08}", "title": f"Qo'shiq {n}", "duration": seconds}


def test_only_song_length_videos_are_listed():
    data = {"entries": [
        entry(1, 204),
        entry(2, 6644),  # 1:50:44 — spektakl
        entry(3, 4),  # juda qisqa
        entry(4, None),  # jonli efir: davomiyligi yo'q
        {"id": "UCxxxxxxxxxxxxxxxxxxxxxx", "title": "Kanal", "duration": None},
        entry(5, 900),
    ]}
    assert [v.title for v in parse_videos(data)] == ["Qo'shiq 1", "Qo'shiq 5"]


class CountingSearch(YoutubeSearch):
    def __init__(self, total=60, clock=lambda: 0.0):
        super().__init__(clock=clock)
        self.total = total
        self.asked: list[tuple[str, int]] = []

    def _search(self, query, count=20):
        self.asked.append((query, count))
        return {"entries": [entry(n) for n in range(1, min(count, self.total) + 1)]}


async def test_one_word_search_gives_ten_and_is_remembered():
    search = CountingSearch()
    first = await search.results("Parvona")
    assert len(first) == 20 and search.asked == [("Parvona", 20)]
    assert await search.results("  parvona ") == first  # bir xil so'rov: YouTube qayta so'ralmaydi
    assert search.asked == [("Parvona", 20)]


async def test_next_pages_ask_youtube_for_more_only_when_needed():
    search = CountingSearch()
    await search.results("Parvona")
    await search.results("Parvona", 20)  # 2-sahifa: bor natija yetadi
    assert len(search.asked) == 1
    assert len(await search.results("Parvona", 30)) == 40  # 3-sahifa: yana so'raladi
    assert search.asked[-1] == ("Parvona", 40)


async def test_search_stops_when_youtube_has_no_more():
    search = CountingSearch(total=12)
    assert len(await search.results("kam", 10)) == 12
    assert len(await search.results("kam", 20)) == 12
    assert len(search.asked) == 1  # YouTube 20 tadan 12 tasini berdi: boshqasi yo'q


async def test_search_cache_expires_after_a_day():
    now = [0.0]
    search = CountingSearch(clock=lambda: now[0])
    await search.results("Parvona")
    now[0] = 23 * 3600
    await search.results("Parvona")
    assert len(search.asked) == 1
    now[0] = 24 * 3600 + 1
    await search.results("Parvona")
    assert len(search.asked) == 2


async def test_search_survives_a_restart_through_the_database(tmp_path):
    from bot.db import Database

    wall = [1000.0]
    db = Database(tmp_path / "s.db", clock=lambda: wall[0])
    await db.connect()
    try:
        first = CountingSearch()
        first.store = db
        found = await first.results("Parvona")
        again = CountingSearch()  # bot qayta yoqildi: xotira bo'sh
        again.store = db
        wall[0] += 5 * 3600
        assert await again.results("parvona ") == found
        assert again.asked == []  # YouTube'ga qayta so'rov ketmadi
        wall[0] += 20 * 3600  # 25 soat o'tdi: eskirgan
        third = CountingSearch()
        third.store = db
        await third.results("Parvona")
        assert len(third.asked) == 1
    finally:
        await db.close()


async def test_failed_search_is_not_remembered(monkeypatch):
    search = CountingSearch()
    calls = []

    def broken(query, count=20):
        calls.append(query)
        raise OSError("tarmoq yo'q")
    monkeypatch.setattr(search, "_search", broken)
    assert await search.results("Parvona") == []
    assert await search.results("Parvona") == []
    assert len(calls) == 2


async def test_search_retries_with_cookies_when_server_ip_blocked(tmp_path, monkeypatch):
    # Render/Oracle kabi server IP ni YouTube "bot" deb to'xtatadi: akkauntsiz qidiruv yiqiladi,
    # cookie bilan takrorlanganda natija keladi.
    search = CountingSearch()
    cookie_file = tmp_path / "youtube_cookies.txt"
    cookie_file.write_text("# Netscape HTTP Cookie File\n")
    search.cookies = cookie_file
    seen = []

    def broken(query, count=20):
        raise OSError("Sign in to confirm you're not a bot")

    def with_cookies(query, count=20):
        seen.append((query, count))
        return {"entries": [entry(1), entry(2)]}

    monkeypatch.setattr(search, "_search", broken)
    monkeypatch.setattr(search, "_search_cookies", with_cookies)
    assert [v.title for v in await search.results("Parvona")] == [entry(1)["title"], entry(2)["title"]]
    assert seen == [("Parvona", 20)]


async def test_song_variants_are_ten_at_most():
    assert len(await CountingSearch().videos("Ijrochi Qo'shiq")) == 10


def test_search_without_song_length_results_falls_back_to_any_video():
    from bot.services.lyrics import parse_videos
    data = {"entries": [
        {"id": "AAAAAAAAAA1", "title": "Qisqa parcha", "duration": 12},
        {"id": "BBBBBBBBBB2", "title": "1 soatlik miks", "duration": 3600},
        {"id": "CCCCCCCCCC3", "title": "Jonli efir", "duration": None},
    ]}
    assert [v.title for v in parse_videos(data)] == ["Qisqa parcha"]  # "topilmadi" o'rniga


def test_song_length_results_are_preferred():
    from bot.services.lyrics import parse_videos
    data = {"entries": [
        {"id": "AAAAAAAAAA1", "title": "Qisqa parcha", "duration": 12},
        {"id": "BBBBBBBBBB2", "title": "Qo'shiq", "duration": 200},
    ]}
    assert [v.title for v in parse_videos(data)] == ["Qo'shiq"]


# ---------------------------------------------------------------- qo'shiq matni (LRCLIB va Genius)


def test_song_matches_handles_cyrillic_and_rejects_wrong_songs():
    assert _song_matches("Jah Khalib", "Medina", "Jah Khalib", "Медина")
    assert _song_matches("Ozodbek Nazarbekov", "Pariro'y (Live)", "Ozodbek Nazarbekov", "Pariroy")
    assert _song_matches("G'aybulla Tursunov", "Yoring Bölay", "", "G‘aybulla Tursunov - Yoring bo'lay (Audio)")
    assert _song_matches("Miyagi & Andy Panda", "Kosandra", "Miyagi", "Kosandra")
    assert not _song_matches("Shahzoda", "Hayot ayt", "Carla Bozulich (Ft. Shahzad Ismaily)", "Steal Away")
    assert not _song_matches("Miyagi", "Kosandra", "Genius English Translations", "Kosandra (English Translation)")


def test_extract_genius_lyrics_cleans_headers_and_excluded_nodes():
    html = """
    <div class="LyricsHeader__Container">10 Contributors Translations</div>
    <div data-lyrics-container="true">
        <div data-exclude-from-selection="true">About this song</div>
        [Verse 1]<br>Birinchi qator<br>Ikkinchi qator
    </div>
    <div data-lyrics-container="true">[Chorus]<br>Naqarot</div>
    """
    assert extract_genius_lyrics(html) == "[Verse 1]\nBirinchi qator\nIkkinchi qator\n[Chorus]\nNaqarot"


def test_lrclib_strips_synced_timestamps_and_skips_instrumental(monkeypatch):
    lrclib = LrclibLyrics()

    def fake_get_json(path, params):
        if path == "get":
            return None
        return [
            {"artistName": "Other", "trackName": "Wrong", "plainLyrics": "x"},
            {"artistName": "Artist", "trackName": "Track", "instrumental": True, "syncedLyrics": "[00:01.00] ♪"},
            {"artistName": "Artist", "trackName": "Track", "syncedLyrics": "[00:12.34] Bir\n[00:15.00] Ikki"},
        ]

    monkeypatch.setattr(lrclib, "_get_json", fake_get_json)
    assert lrclib._fetch("Artist", "Track (Official Video)") == "Bir\nIkki"


async def test_lyrics_finder_song_lyrics_falls_back_to_second_source():
    class FakeSource:
        def __init__(self, result):
            self.result = result
            self.calls = []

        async def lyrics(self, artist, title):
            self.calls.append((artist, title))
            return self.result

    first, second = FakeSource(None), FakeSource("Matn topildi")
    finder = LyricsFinder([], None, DailyLimit(5), [first, second])
    assert await finder.song_lyrics("Ijrochi", "Qo'shiq") == "Matn topildi"
    assert first.calls == [("Ijrochi", "Qo'shiq")]
    assert second.calls == [("Ijrochi", "Qo'shiq")]


def test_genius_lyrics_skips_non_matching_hits(monkeypatch):
    class FakePub:
        def __init__(self, timeout=8):
            pass

        def search_all(self, q, per_page=5):
            return {"sections": [{"type": "song", "hits": [
                {"type": "song", "result": {"artist_names": "Other", "title": "Wrong", "path": "/wrong"}},
                {"type": "song", "result": {"artist_names": "Artist", "title": "Song", "path": "/good"}},
            ]}]}

        def _make_request(self, path, web=False):
            assert path == "good" and web is True
            return {"html": '<div data-lyrics-container="true">Hello<br>World</div>'}

    monkeypatch.setattr(lyrics, "PublicAPI", FakePub)
    assert GeniusLyrics()._fetch("Artist", "Song") == "Hello\nWorld"


def test_extract_youtube_lyrics_strips_promo_links_and_hashtags():
    desc = (
        "Videoni tomosha qiling, baho bering.\n\n"
        "Tun oqshom vaslingdan\nUmid uzmasdan\nDerazang tagida\nAsta kutaman\n\n"
        "Ey yor sani yoring bo'lay\nYoring bo'lay joning bo'lay\n\n"
        "Obuna bo'ling: https://youtube.com/@x\n"
        "Instagram: https://instagram.com/x\n"
        "#Uzbek #Music"
    )
    assert extract_youtube_lyrics(desc) == (
        "Tun oqshom vaslingdan\nUmid uzmasdan\nDerazang tagida\nAsta kutaman\n\n"
        "Ey yor sani yoring bo'lay\nYoring bo'lay joning bo'lay"
    )
    assert extract_youtube_lyrics("Obuna bo'ling @ https://rizanova.uz\nTelegram: https://t.me/x") is None


async def test_youtube_lyrics_uses_matching_video_description_without_second_search(monkeypatch):
    class FakeYT:
        def __init__(self):
            self.queries = []

        async def results(self, query, need=10):
            self.queries.append(query)
            return [YoutubeVideo("G'aybulla Tursunov - Yoring bo'lay (Audio)", "https://www.youtube.com/watch?v=BqwpHtWLLO4")]

    monkeypatch.setattr(
        lyrics, "_yt_description",
        lambda vid: "Tun oqshom vaslingdan\nUmid uzmasdan\nDerazang tagida\nAsta kutaman\n"
                    "Ey yor sani\nYoring bo'lay joning bo'lay",
    )
    yt = FakeYT()
    text = await YoutubeLyrics(yt).lyrics("G'aybulla Tursunov", "Yoring Bölay")
    assert text is not None and "Tun oqshom vaslingdan" in text
    assert yt.queries == ["G'aybulla Tursunov Yoring Bölay"]


def test_lrclib_search_parses_hits(monkeypatch):
    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def read(self):
            return b'[{"trackName": "Yoring bo\'lay", "artistName": "G\'aybulla Tursunov"}]'

    monkeypatch.setattr(lyrics.urllib.request, "urlopen", lambda req, timeout=8: FakeResp())
    hits = LrclibSearch()._search("Tun oqshom")
    assert hits == [SongHit("Yoring bo'lay", "G'aybulla Tursunov")]


def test_lrclib_falls_back_to_exact_multiword_track_name(monkeypatch):
    lrclib = LrclibLyrics()

    def fake_get_json(path, params):
        if path == "get":
            return None
        if params.get("q"):
            return []
        if params.get("track_name") == "Tamally Maak":
            return [{"artistName": "Amr Diab", "trackName": "Tamally Maak", "plainLyrics": "L" * 120}]
        return []

    monkeypatch.setattr(lrclib, "_get_json", fake_get_json)
    assert lrclib._fetch("Amr Azeez", "Tamally Maak") == "L" * 120


async def test_lyrics_finder_runs_fast_sources_in_parallel_before_youtube():
    class SlowFastSource:
        async def lyrics(self, artist, title):
            await asyncio.sleep(0.3)
            return "Matn"

    class BrokenYoutube(YoutubeLyrics):
        async def lyrics(self, artist, title):
            raise AssertionError("Tezkor manba topganda YouTube so'ralmasligi kerak")

    started = asyncio.get_running_loop().time()
    finder = LyricsFinder([], None, DailyLimit(5), [SlowFastSource(), SlowFastSource(), BrokenYoutube()])
    assert await finder.song_lyrics("A", "B") == "Matn"
    assert asyncio.get_running_loop().time() - started < 0.55


async def test_fast_lyrics_returns_first_hit_without_waiting_for_hanging_source():
    class QuickSource:
        async def lyrics(self, artist, title):
            await asyncio.sleep(0.02)
            return "Tez matn"

    class HangingSource:
        async def lyrics(self, artist, title):
            await asyncio.sleep(5)
            return "Sekin matn"

    started = asyncio.get_running_loop().time()
    finder = LyricsFinder([], None, DailyLimit(5), [HangingSource(), QuickSource()])
    assert await finder.fast_lyrics("A", "B") == "Tez matn"
    assert asyncio.get_running_loop().time() - started < 0.5
