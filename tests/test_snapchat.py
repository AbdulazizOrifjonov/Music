from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from bot.services import downloader as dl
from bot.services import snapchat as sc
from bot.services.downloader import DownloadError, Downloader

MB = 1_000_000
SC_CDN = "https://cf-st.sc-cdn.net"


def _flight_html(*records: tuple[str, object], body: str = "") -> str:
    lines = "\n".join(f"{rid}:{json.dumps(obj)}" for rid, obj in records)
    chunk = json.dumps(lines)
    return f"<html><head>{body}</head><body><script>self.__next_f.push([1,{chunk}])</script></body></html>"


def test_validate_snapchat_url_allows_only_https_snapchat_hosts():
    assert sc.validate_snapchat_url("https://snapchat.com/t/8ziDB5Vn") == "https://snapchat.com/t/8ziDB5Vn"
    assert sc.validate_snapchat_url("https://www.snapchat.com:443/t/8ziDB5Vn") == "https://www.snapchat.com/t/8ziDB5Vn"

    for bad in (
        "http://www.snapchat.com/spotlight/abc",
        "https://www.snapchat.com:8443/spotlight/abc",
        "https://user@www.snapchat.com/spotlight/abc",
        "https://evil.example/video.mp4",
        "https://snapchat.com.evil.example/x",
    ):
        with pytest.raises(sc.SnapchatError) as exc:
            sc.validate_snapchat_url(bad)
        assert exc.value.kind == "failed"

    with pytest.raises(sc.SnapchatError) as priv:
        sc.validate_snapchat_url("https://accounts.snapchat.com/accounts/login")
    assert priv.value.kind == "private"


def test_fetch_snapchat_page_follows_safe_redirects_and_rejects_offdomain(monkeypatch):
    seen: list[str] = []
    responses = {
        "https://snapchat.com/t/abc": (301, {"location": "https://www.snapchat.com:443/t/abc"}, ""),
        "https://www.snapchat.com/t/abc": (303, {"location": "/spotlight/W7_123?locale=uz-UZ"}, ""),
        "https://www.snapchat.com/spotlight/W7_123?locale=uz-UZ": (308, {"location": "/@ali/spotlight/W7_123"}, ""),
        "https://www.snapchat.com/@ali/spotlight/W7_123": (200, {}, "<html>ok</html>"),
    }

    class FakeSession:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def get(self, url, **kwargs):
            seen.append(url)
            status, headers, text = responses[url]
            return SimpleNamespace(status_code=status, headers=headers, text=text)

    import curl_cffi.requests as cf_requests

    monkeypatch.setattr(cf_requests, "Session", FakeSession)
    status, final_url, text = sc.fetch_snapchat_page("https://snapchat.com/t/abc")
    assert (status, final_url, text) == (200, "https://www.snapchat.com/@ali/spotlight/W7_123", "<html>ok</html>")
    assert len(seen) == 4

    responses["https://snapchat.com/t/evil"] = (302, {"location": "https://evil.example/steal"}, "")
    with pytest.raises(sc.SnapchatError) as exc:
        sc.fetch_snapchat_page("https://snapchat.com/t/evil")
    assert exc.value.kind == "failed"


def test_parse_spotlight_from_flight_and_ld_json():
    vid = "W7_SPOT123"
    ld = json.dumps({
        "@context": "https://schema.org",
        "@type": "VideoObject",
        "url": f"https://www.snapchat.com/@user/spotlight/{vid}",
        "name": "Mirror Check",
        "width": 540,
        "height": 956,
        "duration": "PT10S",
        "contentUrl": f"{SC_CDN}/c/video.27.IRZXSOY?uc=46",
    })
    flight_node = {
        "username": "user",
        "videoId": vid,
        "video": {
            "id": vid,
            "rawSnapId": vid,
            "caption": "$undefined",
            "videoUrl": f"{SC_CDN}/c/video.27.IRZXSOY?uc=46",
        },
        "upNext": [{"video": {"id": "35::other", "rawSnapId": "W7_OTHER", "videoUrl": f"{SC_CDN}/c/other.mp4"}}],
    }
    page = _flight_html(
        ("5", ["$", "main", None, {"children": [["$", "$L1", None, flight_node]]}]),
        body=f'<script type="application/ld+json">{ld}</script>',
    )
    post = sc.parse_snapchat_page(200, f"https://www.snapchat.com/@user/spotlight/{vid}", page)
    assert post.title == "Mirror Check"
    assert post.items == [sc.SnapchatItem("video", f"{SC_CDN}/c/video.27.IRZXSOY?uc=46", 540, 956, 10)]


def test_parse_spotlight_unavailable_ignores_up_next_videos():
    vid = "W7_MISSING"
    up_next = {"video": {"id": "35::other", "rawSnapId": "W7_OTHER", "videoUrl": f"{SC_CDN}/c/other.27.IRZXSOY"}}
    page = _flight_html(
        ("5", ["$", "main", None, {"data-resolved": "unavailable", "videoId": vid, "upNext": [up_next], "videoNotFound": True}]),
    )
    for status in (404, 200):
        with pytest.raises(sc.SnapchatError) as exc:
            sc.parse_snapchat_page(status, f"https://www.snapchat.com/@user/spotlight/{vid}", page)
        assert exc.value.kind == "not_found"


def test_parse_spotlight_falls_back_to_og_video():
    page = (
        '<html><head>'
        '<meta property="og:title" content="Cool Video"/>'
        f'<meta property="og:video" content="{SC_CDN}/c/og.27.IRZXSOY"/>'
        '<meta property="og:video:width" content="720"/>'
        '<meta property="og:video:height" content="1280"/>'
        '</head><body></body></html>'
    )
    post = sc.parse_snapchat_page(200, "https://www.snapchat.com/@user/spotlight/W7_OG", page)
    assert post.title == "Cool Video"
    assert post.items == [sc.SnapchatItem("video", f"{SC_CDN}/c/og.27.IRZXSOY", 720, 1280, None)]


def test_parse_highlight_extracts_mixed_media_and_caps_at_max():
    hid = "a2af156f-63c9-490a-ab05-5f3487dafcb7"
    raw_items = [
        {"kind": "image", "id": f"i{n}", "src": f"{SC_CDN}/d/img{n}.400"}
        if n % 2 == 0 else
        {"kind": "video", "id": f"v{n}", "src": f"{SC_CDN}/d/vid{n}.1322"}
        for n in range(25)
    ]
    raw_items.insert(0, {"kind": "image", "id": "bad", "src": "https://evil.example/x.jpg"})
    page = _flight_html(
        ("5", ["$", "main", None, {"storyId": hid, "surface": "highlight_page", "sequence": {"items": raw_items}}]),
    )
    post = sc.parse_snapchat_page(200, f"https://www.snapchat.com/@user/highlight/{hid}", page)
    assert len(post.items) == sc.SNAPCHAT_MAX_ITEMS
    assert post.items[0] == sc.SnapchatItem("photo", f"{SC_CDN}/d/img0.400")
    assert post.items[1] == sc.SnapchatItem("video", f"{SC_CDN}/d/vid1.1322")


def test_parse_story_handles_specific_snap_expired_snap_and_empty_profile():
    items = [
        {"kind": "image", "id": "snap-0", "src": f"{SC_CDN}/d/s0.1023"},
        {"kind": "video", "id": "snap-1", "src": f"{SC_CDN}/d/s1.1322"},
        {"kind": "image", "id": "snap-2", "src": f"{SC_CDN}/d/s2.1023"},
    ]
    entry = {"id": "snap-2", "title": "My Story", "playback": {"kind": "story", "sequence": {"items": items}}}
    page = _flight_html(("22", [["$", "$L1", None, {"entry": entry, "openAtSnapId": "snap-1"}]]))

    # Specific snap in middle starts at that snap so it is never dropped past MAX_ITEMS.
    mid = sc.parse_snapchat_page(200, "https://www.snapchat.com/@user/snap-1", page)
    assert [it.url for it in mid.items] == [f"{SC_CDN}/d/s1.1322", f"{SC_CDN}/d/s2.1023"]
    assert mid.title == "My Story"

    # Entry ID (story tile URL) or /story or profile URL returns full sequence.
    full = sc.parse_snapchat_page(200, "https://www.snapchat.com/@user/snap-2", page)
    assert len(full.items) == 3
    assert len(sc.parse_snapchat_page(200, "https://www.snapchat.com/@user/story", page).items) == 3
    assert len(sc.parse_snapchat_page(200, "https://www.snapchat.com/@user", page).items) == 3

    # Expired/unknown snap ID on a profile that now has a different story -> not_found.
    with pytest.raises(sc.SnapchatError) as exc:
        sc.parse_snapchat_page(200, "https://www.snapchat.com/@user/oldExpiredSnapId1234567890", page)
    assert exc.value.kind == "not_found"

    # Profile with no active story -> not_found.
    empty_page = _flight_html(("5", ["$", "main", None, {"username": "empty"}]))
    with pytest.raises(sc.SnapchatError) as exc2:
        sc.parse_snapchat_page(200, "https://www.snapchat.com/@empty", empty_page)
    assert exc2.value.kind == "not_found"


@pytest.mark.parametrize(("status", "url", "kind"), [
    (403, "https://www.snapchat.com/@user/spotlight/W7_1", "blocked"),
    (429, "https://www.snapchat.com/@user/spotlight/W7_1", "blocked"),
    (502, "https://www.snapchat.com/@user/spotlight/W7_1", "failed"),
    (200, "https://www.snapchat.com/download", "not_found"),
    (200, "https://accounts.snapchat.com/accounts/login", "private"),
])
def test_parse_snapchat_status_and_redirect_errors(status, url, kind):
    with pytest.raises(sc.SnapchatError) as exc:
        sc.parse_snapchat_page(status, url, "<html></html>")
    assert exc.value.kind == kind


async def test_downloader_fetch_snapchat_spotlight_and_highlight(tmp_path: Path, monkeypatch):
    async def reachable(_host: str) -> bool:
        return True

    monkeypatch.setattr(dl, "_tls_reachable", reachable)

    # 1. Spotlight with complete JSON-LD metadata: ffprobe is skipped.
    probed: list[Path] = []

    async def fake_probe(path: Path):
        probed.append(path)
        return 7, 480, 854

    monkeypatch.setattr(dl, "probe_video", fake_probe)
    monkeypatch.setattr(
        dl,
        "fetch_snapchat_post",
        lambda url: sc.SnapchatPost(
            items=[sc.SnapchatItem("video", f"{SC_CDN}/c/spot.27.IRZXSOY", 540, 956, 10)],
            title="Spot",
        ),
    )

    def fake_save_cdn(url: str, target: Path, limit: int, hosts=dl.DIRECT_HOSTS):
        assert hosts == sc.SNAPCHAT_CDN_HOSTS
        target.write_bytes(b"mp4-bytes")
        return "video/mp4"

    monkeypatch.setattr(dl, "_save_cdn_url", fake_save_cdn)

    d = Downloader(tmp_path, 50 * MB)
    async with d.job_dir() as workdir:
        res = await d.fetch("https://snapchat.com/t/abc", workdir, 1080)
        assert res.title == "Spot"
        assert len(res.files) == 1
        assert (res.files[0].kind, res.files[0].duration, res.files[0].width, res.files[0].height) == ("video", 10, 540, 956)
        assert res.files[0].path.name == "snap-01.mp4"
        assert probed == []

    # 2. Highlight with image (png Content-Type) + video (missing metadata -> probed).
    monkeypatch.setattr(
        dl,
        "fetch_snapchat_post",
        lambda url: sc.SnapchatPost(
            items=[
                sc.SnapchatItem("photo", f"{SC_CDN}/d/p1.400"),
                sc.SnapchatItem("video", f"{SC_CDN}/d/v2.1322"),
            ],
            title="",
        ),
    )

    def fake_save_mixed(url: str, target: Path, limit: int, hosts=dl.DIRECT_HOSTS):
        target.write_bytes(b"bytes")
        return "image/png" if "p1" in url else "video/mp4"

    monkeypatch.setattr(dl, "_save_cdn_url", fake_save_mixed)
    async with d.job_dir() as workdir:
        res = await d.fetch("https://www.snapchat.com/@u/highlight/1234", workdir, 1080)
        assert [f.kind for f in res.files] == ["photo", "video"]
        assert res.files[0].path.name == "snap-01.png"
        assert (res.files[1].duration, res.files[1].width, res.files[1].height) == (7, 480, 854)
        assert len(probed) == 1


async def test_downloader_fetch_snapchat_propagates_too_big_and_not_found(tmp_path: Path, monkeypatch):
    async def reachable(_host: str) -> bool:
        return True

    monkeypatch.setattr(dl, "_tls_reachable", reachable)
    d = Downloader(tmp_path, 50 * MB)

    monkeypatch.setattr(
        dl,
        "fetch_snapchat_post",
        lambda url: (_ for _ in ()).throw(sc.SnapchatError("not_found", "unavailable")),
    )
    with pytest.raises(DownloadError) as nf:
        async with d.job_dir() as workdir:
            await d.fetch("https://snapchat.com/t/8ziDB5Vn", workdir, 1080)
    assert nf.value.kind == "not_found"

    monkeypatch.setattr(
        dl,
        "fetch_snapchat_post",
        lambda url: sc.SnapchatPost(items=[sc.SnapchatItem("video", f"{SC_CDN}/c/big.27.IRZXSOY")]),
    )
    monkeypatch.setattr(dl, "_save_cdn_url", lambda *a, **kw: (_ for _ in ()).throw(DownloadError("too_big")))
    with pytest.raises(DownloadError) as tb:
        async with d.job_dir() as workdir:
            await d.fetch("https://www.snapchat.com/@u/spotlight/W7_BIG", workdir, 1080)
    assert tb.value.kind == "too_big"
