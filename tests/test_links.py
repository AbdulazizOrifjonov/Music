from __future__ import annotations

import pytest

from bot.services.links import cache_key, check_link, find_links


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("https://youtu.be/abc", ["https://youtu.be/abc"]),
        ("mana: youtu.be/abc!", ["youtu.be/abc"]),
        ("(https://www.tiktok.com/@a/video/1).", ["https://www.tiktok.com/@a/video/1"]),
        ("ikkita: https://instagram.com/reel/X va https://youtube.com/shorts/Y",
         ["https://instagram.com/reel/X", "https://youtube.com/shorts/Y"]),
        ("«https://vm.tiktok.com/ZM123/»", ["https://vm.tiktok.com/ZM123/"]),
        ("salom.Qalaysan? ertaga 6 da darsim bor", []),
        ("", []),
        (None, []),
    ],
)
def test_find_links(text, expected):
    assert find_links(text) == expected


@pytest.mark.parametrize(
    ("raw", "site"),
    [
        ("https://www.youtube.com/watch?v=jNQXAC9IVRw", "youtube"),
        ("https://m.youtube.com/watch?v=x", "youtube"),
        ("youtu.be/jNQXAC9IVRw", "youtube"),
        ("https://youtube.com/shorts/abc", "youtube"),
        ("https://www.instagram.com/reel/abc/", "instagram"),
        ("https://www.tiktok.com/@user/video/123", "tiktok"),
        ("https://vm.tiktok.com/ZMabc/", "tiktok"),
        ("https://vt.tiktok.com/ZSabc/", "tiktok"),
        ("https://pin.it/abc", "pinterest"),
        ("https://fb.watch/abc/", "facebook"),
        ("https://www.snapchat.com/spotlight/abc", "snapchat"),
        ("https://snapchat.com/t/8ziDB5Vn", "snapchat"),
        ("https://t.snapchat.com/8ziDB5Vn", "snapchat"),
        ("https://story.snapchat.com/s/abc", "snapchat"),
        ("https://www.snapchat.com/@user/spotlight/W7_abc", "snapchat"),
        ("https://www.snapchat.com/@user/highlight/1234-5678", "snapchat"),
        ("HTTPS://WWW.YOUTUBE.COM/watch?v=x", "youtube"),
    ],
)
def test_allowed(raw, site):
    assert check_link(raw).site == site


@pytest.mark.parametrize(
    "raw",
    [
        "https://youtube.com.evil.com/watch?v=x",  # boshqa domen
        "https://evilyoutube.com/x",
        "https://music.youtube.com/watch?v=x",  # faqat www. va m. ruxsat
        "https://youtube.com@evil.com/x",  # login qismi orqali aldash
        "https://user:pass@youtube.com/x",
        "http://127.0.0.1/x",  # ichki IP
        "http://192.168.1.1/admin",
        "http://[::1]/x",
        "http://localhost/x",
        "http://169.254.169.254/latest/meta-data",
        "https://youtube.com:8080/x",  # boshqa port
        "ftp://youtube.com/x",
        "file:///etc/passwd",
        "https://example.com/video.mp4",
        "https://youtube.com:99999/x",  # noto'g'ri port
    ],
)
def test_rejected(raw):
    assert check_link(raw).site is None


def test_clean_url_drops_fragment_and_forces_https():
    link = check_link("http://www.youtube.com/watch?v=x#t=10")
    assert link.url == "https://www.youtube.com/watch?v=x"


@pytest.mark.parametrize(
    ("a", "b"),
    [
        # Ulashish izlari (igsh, si, utm) va www./m. farqi bir xil kontentga ishora qiladi.
        ("https://www.instagram.com/reel/abc/?igsh=1", "https://instagram.com/reel/abc"),
        ("https://youtu.be/abc?si=xyz", "https://youtu.be/abc"),
        ("https://youtu.be/abc?si=xyz", "https://www.youtube.com/watch?v=abc&si=1"),
        ("https://youtube.com/shorts/abc?feature=share", "https://m.youtube.com/watch?v=abc"),
        ("https://m.youtube.com/watch?v=abc&feature=share", "https://www.youtube.com/watch?v=abc"),
        ("https://www.facebook.com/watch/?v=1&ref=x", "https://facebook.com/watch?v=1"),
    ],
)
def test_cache_key_ignores_share_noise(a, b):
    assert cache_key(a, 720) == cache_key(b, 720)


def test_cache_key_keeps_what_matters():
    assert cache_key("https://youtube.com/watch?v=a", 720) != cache_key("https://youtube.com/watch?v=b", 720)
    assert cache_key("https://youtu.be/a", 360) != cache_key("https://youtu.be/a", 720)
    assert cache_key("https://www.tiktok.com/@x/video/1", 1080) != cache_key("https://www.tiktok.com/@x/video/2", 1080)


def test_search_urls():
    from bot.services.links import apple_search_url, google_search_url, spotify_search_url, youtube_search_url

    assert youtube_search_url("Yor-yor", "A & B") == "https://www.youtube.com/results?search_query=A+%26+B+Yor-yor"
    assert spotify_search_url("Song/1", "Me") == "https://open.spotify.com/search/Me%20Song%2F1"
    assert apple_search_url("S", "A") == "https://music.apple.com/search?term=A+S"
    assert google_search_url("bir ikki lyrics") == "https://www.google.com/search?q=bir+ikki+lyrics"
