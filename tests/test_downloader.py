from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from bot.services import downloader as dl
from bot.services import ydl_pool
from bot.services.downloader import (
    DownloadError,
    Downloader,
    FetchResult,
    MediaFile,
    VideoInfo,
    _chosen_res,
    classify_error,
    kind_of,
    quality_options,
    run_tool,
)

MB = 1_000_000
REAL_PIN_PHOTOS = dl._pin_photos  # fixture almashtirishidan oldingi haqiqiy funksiya
REAL_IG_PHOTOS = dl._instagram_photos


@pytest.fixture(autouse=True)
def offline_pinterest_photos(monkeypatch):
    """Testlar internetga chiqmasin: Pinterest va Instagram rasm zaxirasi sukut bo'yicha bo'sh (kerak bo'lsa test o'zi beradi)."""
    monkeypatch.setattr(dl, "_pin_photos", lambda url: [])
    monkeypatch.setattr(dl, "_instagram_photos", lambda url: [])


    async def reachable(host):
        return True
    monkeypatch.setattr(dl, "_tls_reachable", reachable)  # sayt tekshiruvi ham internetga chiqmasin


@pytest.mark.parametrize(
    ("stderr", "kind"),
    [
        ("ERROR: [Instagram] x: Requested content is not available, rate-limit reached or login required", "blocked"),
        ("ERROR: [Instagram] x: Instagram sent an empty media response. Check if ... logged-in", "hidden"),
        ("ERROR: [youtube] x: Sign in to confirm you're not a bot", "blocked"),
        ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", "private"),
        ("ERROR: [youtube] x: Sign in to confirm your age", "private"),
        ("ERROR: [youtube] x: Video unavailable", "not_found"),
        ("ERROR: [Instagram] x: There is no video in this post", "no_video"),
        ("ERROR: [Pinterest] x: No video formats found!", "no_video"),
        ("ERROR: Unsupported URL: https://www.pinterest.com/pin/1/", "not_found"),
        ("ERROR: [TikTok] x: Unable to download webpage: Read timed out. (read timeout=20.0)", "blocked"),
        ("ERROR: Unable to download webpage: HTTP Error 404: Not Found", "not_found"),
        ("ERROR: unable to download video data: HTTP Error 403: Forbidden", "blocked"),
        ("ERROR: something new and strange", "failed"),
    ],
)
def test_classify_error(stderr, kind):
    assert classify_error(stderr) == kind


def fmt(w, h, vcodec="avc1.4d401f", acodec="none", size=None, tbr=None):
    return {"width": w, "height": h, "vcodec": vcodec, "acodec": acodec, "filesize": size, "tbr": tbr}


def test_quality_options_prefers_h264_and_hides_too_big():
    info = VideoInfo(
        title="x",
        duration=100,
        formats=[
            {"vcodec": "none", "acodec": "mp4a.40.2", "filesize": 1 * MB, "tbr": 128},
            {"vcodec": "none", "acodec": "opus", "filesize": 2 * MB, "tbr": 160},
            fmt(640, 360, size=3 * MB),
            fmt(854, 480, vcodec="vp9", size=4 * MB, tbr=900),
            fmt(854, 480, size=5 * MB, tbr=800),  # H.264 afzal, garchi kattaroq bo'lsa ham
            fmt(1280, 720, size=60 * MB),  # 50 MB dan katta — tugma chiqmaydi
            fmt(1920, 1080, tbr=5000),  # hajm noma'lum: tbr bo'yicha ~62.5 MB — katta
        ],
    )
    options = [(o.res, o.size) for o in quality_options(info, 50 * MB)]
    assert options == [(360, 4 * MB), (480, 6 * MB)]


def test_quality_options_vertical_and_tiny_videos():
    vertical = VideoInfo(title="x", duration=10, formats=[fmt(1080, 1920, size=MB), fmt(720, 1280, size=MB)])
    assert [o.res for o in quality_options(vertical, 50 * MB)] == [720, 1080]

    tiny = VideoInfo(title="x", duration=19, formats=[fmt(192, 144, size=MB), fmt(320, 240, size=MB)])
    assert [o.res for o in quality_options(tiny, 50 * MB)] == [240]

    unknown = VideoInfo(title="x", duration=None, formats=[fmt(640, 360)])
    assert [(o.res, o.size) for o in quality_options(unknown, 50 * MB)] == [(360, None)]


def test_quality_options_falls_to_240_when_360_too_big():
    # Uzun video (13:47 sinovi): 360p video 43 MB + ovoz 24 MB = 67 MB > limit, 240p sig'adi.
    info = VideoInfo(
        title="x",
        duration=827,
        formats=[
            {"vcodec": "none", "acodec": "mp4a.40.2", "filesize": 24 * MB, "tbr": 233},
            fmt(640, 360, size=43 * MB),
            fmt(426, 240, size=21 * MB),
        ],
    )
    assert [(o.res, o.size) for o in quality_options(info, 50 * MB)] == [(240, 45 * MB)]


def test_quality_options_prefers_https_with_size_over_hls_estimate():
    # HLS (m3u8_native) formatlarda filesize yo'q, tbr esa sun'iy katta (~71 MB); haqiqiy HTTPS 480p ~25 MB.
    info = VideoInfo(
        title="x",
        duration=827,
        formats=[
            {"vcodec": "none", "acodec": "mp4a.40.2", "protocol": "https", "filesize": 13 * MB, "tbr": 129},
            {**fmt(854, 480, tbr=691), "protocol": "m3u8_native"},
            {**fmt(854, 480, size=12 * MB, tbr=111), "protocol": "https"},
        ],
    )
    assert [(o.res, o.size) for o in quality_options(info, 50 * MB)] == [(480, 25 * MB)]


def test_chosen_res():
    assert _chosen_res("RES 1280 720\n{...}") == 720
    assert _chosen_res("RES 1080 1920\n") == 1080
    assert _chosen_res("RES NA NA\n") is None
    assert _chosen_res("") is None


def test_kind_of(tmp_path):
    def make(name, size=10):
        path = tmp_path / name
        path.write_bytes(b"0" * size)
        return path

    assert kind_of(make("a.mp4")) == "video"
    assert kind_of(make("b.JPG")) == "photo"
    assert kind_of(make("c.webp")) == "photo"
    assert kind_of(make("d.gif")) == "animation"
    assert kind_of(make("e.png", dl.PHOTO_MAX_BYTES + 1)) == "document"  # rasm uchun juda katta
    assert kind_of(make("f.txt")) is None
    assert kind_of(make("g.html")) is None


async def test_run_tool_timeout_kills_process():
    started = time.monotonic()
    with pytest.raises(DownloadError) as exc:
        await run_tool([sys.executable, "-c", "import time; time.sleep(30)"], [], 0.5)
    assert exc.value.kind == "timeout"
    assert time.monotonic() - started < 10  # bot 30 soniya kutib qolmadi


async def test_run_tool_error_is_classified():
    cmd = [sys.executable, "-c", "import sys; sys.stderr.write('ERROR: [youtube] x: Video unavailable'); sys.exit(1)"]
    with pytest.raises(DownloadError) as exc:
        await run_tool(cmd, [], 10)
    assert exc.value.kind == "not_found"


async def test_run_tool_without_check_returns_output():
    cmd = [sys.executable, "-c", "import sys; print('ok'); sys.stderr.write('warn'); sys.exit(1)"]
    out, err = await run_tool(cmd, [], 10, check=False)
    assert out.strip() == "ok" and err == "warn"


def make_fake_ytdlp(steps):
    """steps: har bir chaqiruv uchun ro'yxat: [(eni, bo'yi, fayl hajmi yoki None), ...] — har bir video."""
    calls = []

    async def fake(cmd, args, timeout, check=True):
        assert cmd == dl.YTDLP
        calls.append(args)
        template = args[args.index("-o") + 1]
        out = ""
        for n, (w, h, size) in enumerate(steps[len(calls) - 1], start=1):
            out += f"RES {w} {h}\n"
            if size is None:
                continue
            target = Path(template.replace("%(autonumber)02d", f"{n:02}").replace("%(ext)s", "mp4"))
            target.write_bytes(b"0" * size)
            out += json.dumps({"filepath": str(target), "title": "T", "duration": 5, "width": w, "height": h}) + "\n"
        return out, ""

    return fake, calls


@pytest.fixture
def no_probe(monkeypatch):
    async def probe(path):
        return None, None, None

    monkeypatch.setattr(dl, "probe_video", probe)


async def test_download_falls_back_to_lower_quality(tmp_path, monkeypatch, no_probe):
    # 1080p: hajm oldindan katta deb topildi (fayl yo'q) -> 720p: fayl limitdan katta -> 480p: yaxshi.
    fake, calls = make_fake_ytdlp([[(1920, 1080, None)], [(1280, 720, 2000)], [(854, 480, 500)]])
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path / "tmp", max_bytes=1000)
    d.clean_tmp()
    async with d.job_dir() as work:
        result = await d.download("https://youtu.be/x", work, 1080)
        [video] = result.files
        assert result.title == "T"
        assert video.path.stat().st_size == 500
        assert (video.kind, video.width, video.height, video.duration) == ("video", 854, 480, 5)
        assert [p.name for p in work.iterdir()] == ["01.mp4"]  # katta fayllar o'chirildi
    sorts = [a[a.index("-S") + 1].split(",")[0] for a in calls]
    assert sorts == ["res:1080", "res:720", "res:480"]
    assert not work.exists()  # vaqtinchalik papka o'chdi


async def test_download_gives_up_when_smallest_is_too_big(tmp_path, monkeypatch, no_probe):
    # 240p video (eng kichigi) ham katta: bitta urinishdan keyin "too_big".
    fake, calls = make_fake_ytdlp([[(320, 240, None)]])
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path, max_bytes=1000)
    async with d.job_dir() as work:
        with pytest.raises(DownloadError) as exc:
            await d.download("https://youtu.be/x", work, 360)
    assert exc.value.kind == "too_big"
    assert len(calls) == 1


async def test_download_carousel_keeps_videos_that_fit(tmp_path, monkeypatch, no_probe):
    # Karuselda 3 video: o'rtadagisi katta — qolgan ikkitasi yuboriladi, qayta urinish yo'q.
    fake, calls = make_fake_ytdlp([[(720, 1280, 100), (720, 1280, 5000), (720, 1280, 200)]])
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path, max_bytes=1000)
    async with d.job_dir() as work:
        result = await d.download("https://www.instagram.com/p/x/", work, 1080)
        assert [f.path.name for f in result.files] == ["01.mp4", "03.mp4"]
    assert len(calls) == 1


async def test_download_carousel_all_too_big(tmp_path, monkeypatch, no_probe):
    fake, calls = make_fake_ytdlp([[(720, 1280, None), (720, 1280, None)]])
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path, max_bytes=1000)
    async with d.job_dir() as work:
        with pytest.raises(DownloadError) as exc:
            await d.download("https://www.instagram.com/p/x/", work, 1080)
    assert exc.value.kind == "too_big" and len(calls) == 1


async def test_download_nothing_selected_is_failure(tmp_path, monkeypatch, no_probe):
    fake, _ = make_fake_ytdlp([[]])
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path, max_bytes=1000)
    async with d.job_dir() as work:
        with pytest.raises(DownloadError) as exc:
            await d.download("https://youtu.be/x", work, 1080)
    assert exc.value.kind == "failed"


def fake_gallery_tool(names, stdout_extra=""):
    """gallery-dl o'rniga: fayllarni yozadi va ularning yo'lini stdout ga chiqaradi."""
    calls = []

    async def fake(cmd, args, timeout, check=True):
        calls.append((cmd, args, check))
        if cmd == dl.YTDLP:
            raise DownloadError("no_video", "There is no video in this post")
        workdir = Path(args[args.index("-D") + 1])
        lines = []
        for name in names:
            (workdir / name).write_bytes(b"0" * 10)
            lines.append(str(workdir / name))
        return "\n".join(lines) + "\n" + stdout_extra, ""

    return fake, calls


async def test_fetch_falls_back_to_gallery_for_photos(tmp_path, monkeypatch, no_probe):
    outside = tmp_path / "outside.jpg"  # ish papkasidan tashqaridagi fayl — yuborilmasligi kerak
    outside.write_bytes(b"0")
    fake, calls = fake_gallery_tool(["1.jpg", "2.png", "3.gif", "4.mp4"], stdout_extra=f"# skipped\n{outside}\n")
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path / "tmp", max_bytes=1000)
    d.clean_tmp()
    async with d.job_dir() as work:
        result = await d.fetch("https://www.pinterest.com/pin/1/", work, 1080)
        assert isinstance(result, FetchResult) and result.title == ""
        assert [(f.path.name, f.kind) for f in result.files] == [
            ("1.jpg", "photo"), ("2.png", "photo"), ("3.gif", "animation"), ("4.mp4", "video"),
        ]
    gallery_cmd, gallery_args, check = calls[-1]
    assert gallery_cmd == dl.GALLERY_DL and check is False
    assert gallery_args[-1] == "https://www.pinterest.com/pin/1/"
    assert gallery_args[gallery_args.index("--range") + 1] == "1-20"


async def test_fetch_without_photos_says_no_media(tmp_path, monkeypatch, no_probe):
    # Instagram rasmlari akkauntsiz ochilmaydi: gallery-dl hech narsa bermaydi.
    fake, _ = fake_gallery_tool([])
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path, max_bytes=1000)
    async with d.job_dir() as work:
        with pytest.raises(DownloadError) as exc:
            await d.fetch("https://www.instagram.com/p/x/", work, 1080)
    assert exc.value.kind == "no_media"


async def test_fetch_does_not_try_gallery_for_other_errors(tmp_path, monkeypatch):
    calls = []

    async def fake(cmd, args, timeout, check=True):
        calls.append(cmd)
        raise DownloadError("private")

    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path, max_bytes=1000)
    async with d.job_dir() as work:
        with pytest.raises(DownloadError) as exc:
            await d.fetch("https://www.instagram.com/p/x/", work, 1080)
    assert exc.value.kind == "private" and calls == [dl.YTDLP]


async def test_job_dir_removed_even_on_error(tmp_path):
    d = Downloader(tmp_path / "tmp", MB)
    d.clean_tmp()
    with pytest.raises(RuntimeError):
        async with d.job_dir() as work:
            (work / "part.mp4").write_bytes(b"x")
            raise RuntimeError("xato")
    assert list((tmp_path / "tmp").iterdir()) == []


def test_clean_tmp_removes_leftovers(tmp_path):
    old = tmp_path / "tmp" / "eski-ish"
    old.mkdir(parents=True)
    (old / "video.mp4").write_bytes(b"x")
    Downloader(tmp_path / "tmp", MB).clean_tmp()
    assert list((tmp_path / "tmp").iterdir()) == []


def test_media_file_defaults():
    item = MediaFile(path=Path("x.jpg"), kind="photo")
    assert (item.duration, item.width, item.height) == (None, None, None)


INFO_JSON = json.dumps({"_type": "video", "title": "T", "duration": 5, "formats": []})


def make_tool_with_info(fail_saved=False):
    """-J so'rovi ma'lumot qaytaradi; yuklash so'rovi bitta 480p video yozadi."""
    calls = []

    async def fake(cmd, args, timeout, check=True):
        calls.append(args)
        if "-J" in args:
            return INFO_JSON, ""
        if fail_saved and "--load-info-json" in args:
            raise DownloadError("failed", "HTTP Error 403: Forbidden")
        target = Path(args[args.index("-o") + 1].replace("%(autonumber)02d", "01").replace("%(ext)s", "mp4"))
        target.write_bytes(b"0" * 10)
        return "RES 854 480\n" + json.dumps({"filepath": str(target), "title": "T", "duration": 5}) + "\n", ""

    return fake, calls


async def test_download_reuses_info_from_quality_step(tmp_path, monkeypatch, no_probe):
    fake, calls = make_tool_with_info()
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path / "tmp", max_bytes=1000)
    d.clean_tmp()
    url = "https://youtu.be/x"
    assert (await d.info(url)).title == "T"
    async with d.job_dir() as work:
        result = await d.download(url, work, 480)
    assert len(result.files) == 1
    download_args = calls[1]
    saved = Path(download_args[download_args.index("--load-info-json") + 1])
    assert url not in download_args  # sayt qayta so'ralmadi
    assert json.loads(saved.read_text(encoding="utf-8"))["title"] == "T"


async def test_download_without_info_uses_link(tmp_path, monkeypatch, no_probe):
    fake, calls = make_tool_with_info()
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path / "tmp", max_bytes=1000)
    d.clean_tmp()
    async with d.job_dir() as work:
        await d.download("https://youtu.be/x", work, 480)
    assert calls[0][-1] == "https://youtu.be/x"
    assert "--load-info-json" not in calls[0]


async def test_old_info_is_not_used(tmp_path, monkeypatch, no_probe):
    import os

    fake, calls = make_tool_with_info()
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path / "tmp", max_bytes=1000)
    d.clean_tmp()
    url = "https://youtu.be/x"
    await d.info(url)
    [saved] = (d.tmp_dir / "info").glob("*.json")
    old = time.time() - dl.INFO_TTL - 60
    os.utime(saved, (old, old))
    async with d.job_dir() as work:
        await d.download(url, work, 480)
    assert calls[1][-1] == url
    assert not saved.exists()  # eskisi o'chirildi


async def test_broken_saved_info_falls_back_to_link(tmp_path, monkeypatch, no_probe):
    fake, calls = make_tool_with_info(fail_saved=True)
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path / "tmp", max_bytes=1000)
    d.clean_tmp()
    url = "https://youtu.be/x"
    await d.info(url)
    async with d.job_dir() as work:
        result = await d.download(url, work, 480)
    assert len(result.files) == 1
    assert "--load-info-json" in calls[1]
    assert calls[2][-1] == url  # ikkinchi urinish linkdan
    assert list((d.tmp_dir / "info").glob("*.json")) == []


def youtube_json(sizes):
    """sizes: {res: video hajmi (bayt)}; ovoz 1 MB."""
    formats = [{"format_id": "a", "vcodec": "none", "acodec": "mp4a.40.2", "filesize": MB}]
    for res, size in sizes.items():
        formats.append({"width": res * 16 // 9, "height": res, "vcodec": "avc1", "acodec": "none", "filesize": size})
    return json.dumps({"_type": "video", "title": "T", "duration": 125, "formats": formats})


def make_youtube_tool(info_json):
    calls = []

    async def fake(cmd, args, timeout, check=True):
        calls.append(args)
        if "-J" in args:
            return info_json, ""
        target = Path(args[args.index("-o") + 1].replace("%(autonumber)02d", "01").replace("%(ext)s", "mp4"))
        target.write_bytes(b"0" * 10)
        return "RES 1280 720\n" + json.dumps({"filepath": str(target), "title": "T", "duration": 5}) + "\n", ""

    return fake, calls


async def test_youtube_fetch_takes_best_quality_that_fits(tmp_path, monkeypatch, no_probe):
    fake, calls = make_youtube_tool(youtube_json({360: 3 * MB, 720: 9 * MB, 1080: 80 * MB}))
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path / "tmp", max_bytes=50 * MB)
    d.clean_tmp()
    async with d.job_dir() as work:
        result = await d.fetch("https://youtu.be/x", work, 1080)
    assert len(result.files) == 1
    assert len(calls) == 2  # bitta o'qish, bitta yuklash
    assert "-J" in calls[0]
    download = calls[1]
    assert download[download.index("-S") + 1].startswith("res:720,")  # 1080p 50 MB ga sig'madi
    assert "--load-info-json" in download and "https://youtu.be/x" not in download


async def test_youtube_fetch_too_big_stops_early(tmp_path, monkeypatch, no_probe):
    fake, calls = make_youtube_tool(youtube_json({360: 70 * MB, 720: 200 * MB}))
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path / "tmp", max_bytes=50 * MB)
    d.clean_tmp()
    async with d.job_dir() as work:
        with pytest.raises(DownloadError) as exc:
            await d.fetch("https://youtu.be/x", work, 1080)
    assert exc.value.kind == "too_big"
    assert len(calls) == 1  # yuklashga urinmadi


async def test_other_sites_fetch_without_reading_first(tmp_path, monkeypatch, no_probe):
    fake, calls = make_youtube_tool(youtube_json({}))
    monkeypatch.setattr(dl, "run_tool", fake)
    d = Downloader(tmp_path / "tmp", max_bytes=50 * MB)
    d.clean_tmp()
    async with d.job_dir() as work:
        await d.fetch("https://www.instagram.com/reel/abc/", work, 1080)
    assert len(calls) == 1 and "-J" not in calls[0]


# --- Instagram: fayl manzilini Telegram'ga berish ---

CDN = "https://scontent.cdninstagram.com"
REEL = {
    "id": "r1", "title": "Video by someone", "duration": 16.2,
    "formats": [
        {"format_id": "dash-1a", "ext": "m4a", "protocol": "https", "vcodec": "none", "acodec": "mp4a",
         "url": f"{CDN}/a.m4a"},
        {"format_id": "1", "ext": "mp4", "protocol": "https", "url": f"{CDN}/small.mp4"},
        {"format_id": "2", "ext": "mp4", "protocol": "https", "url": f"{CDN}/ready.mp4", "width": 720, "height": 1280},
        {"format_id": "dash-2v", "ext": "mp4", "protocol": "https", "vcodec": "vp09", "acodec": "none",
         "width": 1080, "height": 1920, "url": f"{CDN}/video-only.mp4"},
    ],
}


def photo_entry(name: str, host: str = "https://x.fbcdn.net") -> dict:
    return {"id": name, "formats": [], "thumbnails": [{"url": f"{host}/{name}-small.jpg"}, {"url": f"{host}/{name}-big.jpg"}]}


def fake_json(data):
    calls = []

    async def fake(self, url):
        calls.append(url)
        return json.loads(json.dumps(data))

    return fake, calls


async def test_direct_only_for_instagram(tmp_path, monkeypatch):
    fake, calls = fake_json(REEL)
    monkeypatch.setattr(Downloader, "_extract", fake)
    d = Downloader(tmp_path, 50 * MB)
    assert await d.direct("https://youtu.be/abc") is None
    assert await d.direct("https://www.facebook.com/watch/?v=1") is None
    assert calls == []  # boshqa saytlarda internetga chiqmaydi


async def test_direct_reel_gives_ready_mp4(tmp_path, monkeypatch):
    fake, calls = fake_json(REEL)
    monkeypatch.setattr(Downloader, "_extract", fake)
    result = await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/reel/r1/")
    assert result.title == "Video by someone"
    assert result.files == [dl.RemoteFile(f"{CDN}/ready.mp4", "video", 16, 720, 1280)]
    assert calls == ["https://www.instagram.com/reel/r1/"]
    opts = dl.DIRECT_OPTS
    assert opts["noplaylist"] and opts["ignore_no_formats_error"]
    assert opts["allowed_extractors"] == ["default", "-generic"]  # "istalgan sahifa" ekstraktori o'chiq


def test_direct_item_picks_sharpest_ready_mp4_regardless_of_order():
    # Tartib qanday bo'lmasin, eng katta tayyor MP4 olinadi (eng tiniq sifat).
    entry = {"duration": 16.2, "formats": [
        {"format_id": "big", "ext": "mp4", "protocol": "https", "url": f"{CDN}/big.mp4",
         "width": 1080, "height": 1920},
        {"format_id": "dash-2v", "ext": "mp4", "protocol": "https", "vcodec": "vp09", "acodec": "none",
         "width": 1080, "height": 1920, "url": f"{CDN}/video-only.mp4"},
        {"format_id": "small", "ext": "mp4", "protocol": "https", "url": f"{CDN}/small.mp4",
         "width": 480, "height": 854},
    ]}
    item = dl._direct_item(entry, dl.DIRECT_SITES["instagram"])
    assert item is not None and item.kind == "video" and item.url.endswith("/big.mp4")
    assert (item.width, item.height) == (1080, 1920)


def test_direct_item_picks_largest_photo_thumbnail():
    entry = {"formats": [], "thumbnails": [
        {"url": f"{CDN}/large.jpg", "width": 1080, "height": 1350},
        {"url": f"{CDN}/small.jpg", "width": 320, "height": 400},
        {"url": f"{CDN}/medium.jpg", "width": 640, "height": 800},
    ]}
    item = dl._direct_item(entry, dl.DIRECT_SITES["instagram"])
    assert item is not None and item.url.endswith("/large.jpg")


async def test_direct_reel_gives_its_small_sound_for_shazam(tmp_path, monkeypatch):
    fake, _ = fake_json(REEL)
    monkeypatch.setattr(Downloader, "_extract", fake)
    result = await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/reel/r1/")
    assert result.sound_url == f"{CDN}/a.m4a"  # faqat ovoz (~0.5 MB), butun video emas


def _audio(name: str, tbr: float, host: str = CDN) -> dict:
    return {"format_id": f"dash-{name}", "ext": "m4a", "protocol": "https", "vcodec": "none", "acodec": "mp4a",
            "tbr": tbr, "url": f"{host}/{name}.m4a"}


@pytest.mark.parametrize(("formats", "expected"), [
    ([_audio("big", 128), _audio("small", 43)], f"{CDN}/small.m4a"),  # eng kichigi
    ([f for f in REEL["formats"] if f["format_id"] != "dash-1a"], f"{CDN}/small.mp4"),  # ovoz alohida yo'q
    ([_audio("evil", 40, "https://evil.example"), *REEL["formats"][1:3]], f"{CDN}/small.mp4"),  # begona server
    ([REEL["formats"][3]], None),  # faqat ovozsiz video
])
def test_sound_url_choice(formats, expected):
    assert dl._sound_url({"formats": formats}, dl.DIRECT_SITES["instagram"]) == expected


async def test_direct_carousel_with_photos_and_video(tmp_path, monkeypatch):
    post = {"_type": "playlist", "title": "Post by someone",
            "entries": [photo_entry("p1"), dict(REEL), photo_entry("p2")]}
    fake, _ = fake_json(post)
    monkeypatch.setattr(Downloader, "_extract", fake)
    result = await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/p/abc/")
    assert [(f.kind, f.url.rsplit("/", 1)[1]) for f in result.files] == [
        ("photo", "p1-big.jpg"), ("video", "ready.mp4"), ("photo", "p2-big.jpg")]
    assert result.sound_url is None  # albom: qaysi videoning qo'shig'i — noaniq


@pytest.mark.parametrize("data", [
    {"id": "x", "formats": [f for f in REEL["formats"] if f["format_id"].startswith("dash")]},  # faqat DASH qismlari
    {"_type": "playlist", "entries": [photo_entry("p1"), photo_entry("evil", "https://evil.example")]},
    {"_type": "playlist", "entries": []},
    {"id": "x", "formats": [{"format_id": "1", "ext": "mp4", "protocol": "https", "url": "http://x.fbcdn.net/a.mp4"}]},
])
async def test_direct_gives_up_without_safe_ready_files(tmp_path, monkeypatch, data):
    fake, _ = fake_json(data)
    monkeypatch.setattr(Downloader, "_extract", fake)
    assert await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/p/abc/") is None


async def test_local_instagram_server_is_swapped_for_global_one(tmp_path, monkeypatch):
    # Instagram bizga Toshkentdagi serverni beradi; Telegram (Yevropa) umumiy manzildan o'ziga yaqinidan oladi.
    reel = json.loads(json.dumps(REEL))
    for f in reel["formats"]:
        f["url"] = f["url"].replace(CDN, "https://instagram.ftas6-2.fna.fbcdn.net/o1") + "?_nc_ht=x&oh=sig&oe=1"
    fake, _ = fake_json(reel)
    monkeypatch.setattr(Downloader, "_extract", fake)
    [video] = (await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/reel/r1/")).files
    assert video.url == "https://scontent.cdninstagram.com/o1/ready.mp4?_nc_ht=x&oh=sig&oe=1"  # imzo o'sha
    assert video.local_url == "https://instagram.ftas6-2.fna.fbcdn.net/o1/ready.mp4?_nc_ht=x&oh=sig&oe=1"


def test_pinterest_urls_are_not_changed():
    site = dl.DIRECT_SITES["pinterest"]
    assert dl._for_telegram("https://v1.pinimg.com/videos/a.mp4", site) == ("https://v1.pinimg.com/videos/a.mp4", None)


async def test_save_remote_prefers_local_url(tmp_path, monkeypatch):
    saved = []

    def fake_save(url, target, limit):
        saved.append(url)
        target.write_bytes(b"data")

    monkeypatch.setattr(dl, "_save_url", fake_save)
    item = dl.RemoteFile(f"{CDN}/p.jpg", "photo", local_url="https://instagram.ftas6-2.fna.fbcdn.net/p.jpg")
    await Downloader(tmp_path, 50 * MB).save_remote([item], tmp_path)
    assert saved == ["https://instagram.ftas6-2.fna.fbcdn.net/p.jpg"]


class FakeExtractor:
    def __init__(self) -> None:
        self.json_urls: list[str] = []
        self.initialized = 0

    def _download_json(self, url, *args, **kwargs):
        self.json_urls.append(url)
        return {"data": url}

    def initialize(self):
        if isinstance(FakeYDL.answer, Exception):  # masalan, internet yo'q
            raise FakeYDL.answer
        self.initialized += 1


def test_instagram_precheck_is_skipped():
    extractor = FakeExtractor()

    class YDL:
        def get_info_extractor(self, name):
            assert name == "Instagram"
            return extractor

    dl._skip_instagram_precheck(YDL())
    ruling = "https://www.instagram.com/api/v1/web/get_ruling_for_content/"
    assert extractor._download_json(ruling, "id", query={}) == {"status": "ok"}  # so'rov yuborilmadi
    graphql = "https://www.instagram.com/api/graphql"
    assert extractor._download_json(graphql, "id") == {"data": graphql}  # ma'lumot so'rovi o'zgarmagan
    assert extractor.json_urls == [graphql]


def test_precheck_skip_survives_changed_yt_dlp():
    class YDL:
        def get_info_extractor(self, name):
            raise KeyError(name)

    dl._skip_instagram_precheck(YDL())  # xato chiqmaydi: oddiy tartib ishlaydi


class FakeYDL:
    """yt_dlp.YoutubeDL o'rniga: nechta obyekt ochilgani va nima so'ralganini yozadi."""

    made: list[FakeYDL] = []
    answer: Any = None  # dict yoki istisno
    delay = 0.0

    def __init__(self, opts) -> None:
        self.opts, self.urls = opts, []
        self.extractor = FakeExtractor()
        FakeYDL.made.append(self)

    def get_info_extractor(self, name):
        return self.extractor

    def extract_info(self, url, download=True):
        assert download is False
        self.urls.append(url)
        time.sleep(FakeYDL.delay)
        if isinstance(FakeYDL.answer, Exception):
            raise FakeYDL.answer
        return FakeYDL.answer


@pytest.fixture
def fake_ydl(monkeypatch):
    FakeYDL.made, FakeYDL.answer, FakeYDL.delay = [], dict(REEL), 0.0
    monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL


async def test_extract_keeps_one_session(tmp_path, fake_ydl):
    d = Downloader(tmp_path, 50 * MB)
    await d.direct("https://www.instagram.com/reel/a/")
    await d.direct("https://www.instagram.com/reel/b/")
    assert len(fake_ydl.made) == 1  # dastur va Instagram sessiyasi qayta ochilmadi
    assert fake_ydl.made[0].urls == ["https://www.instagram.com/reel/a/", "https://www.instagram.com/reel/b/"]
    assert fake_ydl.made[0].opts == dl.DIRECT_OPTS  # mazmuni bir xil (hovuz har obyektga nusxa beradi)


async def test_extract_errors_are_classified(tmp_path, fake_ydl):
    fake_ydl.answer = dl.yt_dlp.utils.DownloadError("ERROR: [Instagram] x: login required")
    with pytest.raises(DownloadError) as err:
        await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/p/abc/")
    assert err.value.kind == "private"


async def test_extract_timeout_drops_session(tmp_path, fake_ydl, monkeypatch):
    monkeypatch.setattr(dl, "ATTEMPT_TIMEOUT", 0.2)
    fake_ydl.delay = 1.0
    d = Downloader(tmp_path, 50 * MB)
    with pytest.raises(DownloadError) as err:
        await d.direct("https://www.instagram.com/p/abc/")
    assert err.value.kind == "timeout"
    assert len(fake_ydl.made) == 2  # 2-urinish yangi sessiya bilan bo'ldi
    fake_ydl.delay = 0.0
    assert await d.direct("https://www.instagram.com/reel/r1/") is not None
    assert len(fake_ydl.made) == 3  # osilib qolgan sessiya o'rniga yangisi ochildi


async def test_warm_up_opens_instagram_session_once(tmp_path, fake_ydl):
    d = Downloader(tmp_path, 50 * MB)
    await d.warm_up()
    await d.direct("https://www.instagram.com/reel/a/")
    assert len(fake_ydl.made) == 1  # birinchi link tayyor sessiyadan foydalandi
    assert fake_ydl.made[0].extractor.initialized == 1


async def test_warm_up_failure_is_harmless(tmp_path, fake_ydl):
    fake_ydl.answer = OSError("internet yo'q")
    d = Downloader(tmp_path, 50 * MB)
    await d.warm_up()  # xato chiqmaydi
    fake_ydl.answer = dict(REEL)
    assert await d.direct("https://www.instagram.com/reel/a/") is not None
    assert len(fake_ydl.made) == 2  # ochilmagan sessiya tashlandi, yangisi ochildi


async def test_save_remote_downloads_files(tmp_path, monkeypatch):
    async def probe(path):
        return 17, 720, 1280

    saved = []

    def fake_save(url, target, limit):
        saved.append((url, target.name, limit))
        target.write_bytes(b"data")

    monkeypatch.setattr(dl, "probe_video", probe)
    monkeypatch.setattr(dl, "_save_url", fake_save)
    d = Downloader(tmp_path, 50 * MB)
    items = [dl.RemoteFile(f"{CDN}/v.mp4", "video"), dl.RemoteFile(f"{CDN}/p.jpg", "photo")]
    local = await d.save_remote(items, tmp_path)
    assert [(m.kind, m.path.name, m.duration, m.width) for m in local] == [
        ("video", "remote-01.mp4", 17, 720), ("photo", "remote-02.jpg", None, None)]
    assert all(limit == 50 * MB for *_, limit in saved)


class FakeResponse:
    def __init__(self, data: bytes, url: str = f"{CDN}/a.jpg") -> None:
        self.data, self.url = data, url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def geturl(self):
        return self.url

    def read(self, size):
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


def test_save_url_limits(tmp_path, monkeypatch):
    target = tmp_path / "a.jpg"
    monkeypatch.setattr(dl.urllib.request, "urlopen", lambda req, timeout: FakeResponse(b"x" * 10))
    dl._save_url(f"{CDN}/a.jpg", target, limit=10)
    assert target.read_bytes() == b"x" * 10

    with pytest.raises(DownloadError) as err:
        dl._save_url(f"{CDN}/a.jpg", target, limit=9)
    assert err.value.kind == "too_big"

    monkeypatch.setattr(dl.urllib.request, "urlopen",
                        lambda req, timeout: FakeResponse(b"x", "http://127.0.0.1/secret"))
    with pytest.raises(DownloadError) as err:
        dl._save_url(f"{CDN}/a.jpg", target, limit=10)
    assert err.value.kind == "failed"  # boshqa joyga yo'naltirish qabul qilinmaydi

    def refuse(req, timeout):
        raise dl.urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(dl.urllib.request, "urlopen", refuse)
    with pytest.raises(DownloadError) as err:
        dl._save_url(f"{CDN}/a.jpg", target, limit=10)
    assert err.value.kind == "blocked"


# --- Pinterest: hajm tekshiriladi, rasmli pinlar avvalgidek ---

PIN = "https://v1.pinimg.com"
PIN_VIDEO = {
    "id": "pin1", "title": "Pin",
    "formats": [
        {"format_id": "V_HLSV4-501", "ext": "mp4", "protocol": "m3u8_native", "url": f"{PIN}/a.m3u8"},
        {"format_id": "V_720P", "ext": "mp4", "protocol": "https", "url": f"{PIN}/720.mp4", "height": 1920},
    ],
}


@pytest.mark.parametrize(("size", "ok"), [(18 * MB, True), (21 * MB, False), (None, False)])
async def test_pinterest_video_size_is_checked(tmp_path, monkeypatch, size, ok):
    fake, _ = fake_json(PIN_VIDEO)
    monkeypatch.setattr(Downloader, "_extract", fake)
    asked = []
    monkeypatch.setattr(dl, "_remote_size", lambda url: asked.append(url) or size)
    result = await Downloader(tmp_path, 50 * MB).direct("https://www.pinterest.com/pin/1/")
    assert asked == [f"{PIN}/720.mp4"]
    assert (result is not None) is ok  # katta yoki noma'lum bo'lsa — oddiy yuklash


async def test_pinterest_photo_pin_uses_old_way(tmp_path, monkeypatch):
    fake, _ = fake_json({"id": "p", "formats": [], "thumbnails": [{"url": "https://i.pinimg.com/orig.jpg"}]})
    monkeypatch.setattr(Downloader, "_extract", fake)
    assert await Downloader(tmp_path, 50 * MB).direct("https://www.pinterest.com/pin/1/") is None


async def test_instagram_size_is_not_asked(tmp_path, monkeypatch):
    fake, _ = fake_json(REEL)
    monkeypatch.setattr(Downloader, "_extract", fake)
    monkeypatch.setattr(dl, "_remote_size", lambda url: pytest.fail("Instagram uchun hajm so'ralmaydi"))
    assert await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/reel/r1/") is not None


async def test_silent_video_parts_are_not_chosen(tmp_path, monkeypatch):
    # Facebook'dagi kabi: ovozsiz video qismi (acodec "none") eng oxirida turibdi.
    data = {"id": "x", "formats": [
        {"format_id": "hd", "ext": "mp4", "protocol": "https", "url": f"{CDN}/hd.mp4"},
        {"format_id": "123v", "ext": "mp4", "protocol": "https", "vcodec": "vp09", "acodec": "none",
         "url": f"{CDN}/silent.mp4"},
    ]}
    fake, _ = fake_json(data)
    monkeypatch.setattr(Downloader, "_extract", fake)
    result = await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/reel/x/")
    assert result.files[0].url == f"{CDN}/hd.mp4"


@pytest.mark.parametrize("kind", ["no_video", "not_found"])
async def test_direct_hands_over_when_nothing_found(tmp_path, monkeypatch, kind):
    async def fake(self, url):
        raise DownloadError(kind)

    monkeypatch.setattr(Downloader, "_extract", fake)
    assert await Downloader(tmp_path, 50 * MB).direct("https://www.pinterest.com/pin/1/") is None


def test_remote_size(monkeypatch):
    class Head:
        def __init__(self, length):
            self.headers = {"Content-Length": length} if length else {}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(dl.urllib.request, "urlopen", lambda req, timeout: Head("1234"))
    assert dl._remote_size(f"{PIN}/a.mp4") == 1234
    monkeypatch.setattr(dl.urllib.request, "urlopen", lambda req, timeout: Head(None))
    assert dl._remote_size(f"{PIN}/a.mp4") is None

    def broken(req, timeout):
        raise OSError("connection reset")

    monkeypatch.setattr(dl.urllib.request, "urlopen", broken)
    assert dl._remote_size(f"{PIN}/a.mp4") is None


# ---------------------------------------------------------------- pin.it qisqa linklari


def redirects(chain):
    """Soxta internet: manzil -> (javob kodi, Location)."""
    seen = []

    def redirect_of(url):
        seen.append(url)
        return chain[url]
    return redirect_of, seen


def test_pin_it_is_expanded_step_by_step():
    redirect_of, seen = redirects({
        "https://pin.it/2GjuJylhD": (308, "https://api.pinterest.com/url_shortener/2GjuJylhD/redirect/"),
        "https://api.pinterest.com/url_shortener/2GjuJylhD/redirect/":
            (302, "https://www.pinterest.com/pin/1038853839075075234/sent/?invite_code=x&sender=1"),
    })
    assert dl.expand_pin_it("https://pin.it/2GjuJylhD", redirect_of) == "https://www.pinterest.com/pin/1038853839075075234/"
    assert len(seen) == 2  # pin sahifasining o'zi ochilmaydi


@pytest.mark.parametrize("target", [
    "https://evil.com/pin/1/",  # boshqa sayt
    "http://www.pinterest.com/pin/1/",  # https emas
    "https://pinterest.com.evil.com/pin/1/",
    "https://127.0.0.1/pin/1/",  # ichki manzil
    "https://user@www.pinterest.com/x",
])
def test_pin_it_refuses_foreign_redirects(target):
    redirect_of, seen = redirects({"https://pin.it/A": (302, target)})
    with pytest.raises(DownloadError) as err:
        dl.expand_pin_it("https://pin.it/A", redirect_of)
    assert err.value.kind == "not_found"
    assert seen == ["https://pin.it/A"]  # begona manzilga so'rov yuborilmadi


def test_pin_it_without_pin_and_redirect_loops():
    redirect_of, _ = redirects({"https://pin.it/A": (200, None)})
    with pytest.raises(DownloadError):
        dl.expand_pin_it("https://pin.it/A", redirect_of)
    loop, seen = redirects({"https://pin.it/A": (302, "https://pin.it/A")})
    with pytest.raises(DownloadError):
        dl.expand_pin_it("https://pin.it/A", loop)
    assert len(seen) == dl.REDIRECT_HOPS


def test_pin_it_network_error_is_classified():
    def broken(url):
        raise OSError("timed out")
    with pytest.raises(DownloadError) as err:
        dl.expand_pin_it("https://pin.it/A", broken)
    assert err.value.kind == "blocked"


async def test_expand_only_touches_pin_it_and_remembers(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(dl, "expand_pin_it", lambda url: calls.append(url) or "https://www.pinterest.com/pin/5/")
    d = Downloader(tmp_path, 50 * MB)
    assert await d.expand("https://www.youtube.com/watch?v=x") == "https://www.youtube.com/watch?v=x"
    assert await d.expand("https://pin.it/A") == "https://www.pinterest.com/pin/5/"
    assert await d.expand("https://pin.it/A") == "https://www.pinterest.com/pin/5/"
    assert calls == ["https://pin.it/A"]


async def test_photo_pin_skips_second_ytdlp_run(tmp_path, monkeypatch):
    d = Downloader(tmp_path, 50 * MB)

    async def no_video(url):
        raise DownloadError("no_video")

    async def photos(url, workdir, cookies=None):
        path = workdir / "1.jpg"
        path.write_bytes(b"x")
        return [MediaFile(path, "photo")]

    async def ytdlp(*args, **kwargs):
        raise AssertionError("yt-dlp qayta ishga tushmasligi kerak")

    monkeypatch.setattr(d, "_extract", no_video)
    monkeypatch.setattr(d, "gallery", photos)
    monkeypatch.setattr(d, "download", ytdlp)
    url = "https://www.pinterest.com/pin/5/"
    assert await d.direct(url) is None
    result = await d.fetch(url, tmp_path, 1080)
    assert [f.kind for f in result.files] == ["photo"]


# ---------------------------------------------------------------- ro'yxatdagi qo'shiqning ovozi


def fake_audio_download(ext, info=None):
    def download(url, workdir, pool):
        (workdir / f"audio.{ext}").write_bytes(b"song")
        return info or {"title": "ANDROMEDA - MONTAGEM COMA", "channel": "elysian.", "duration": 128.0}
    return download


async def test_audio_returns_song_with_cover(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "_download_audio", fake_audio_download("m4a"))
    covers = []

    def cover(vid, target):
        covers.append(vid)
        target.write_bytes(b"jpg")
        return True
    monkeypatch.setattr(dl, "_save_thumbnail", cover)
    song = await Downloader(tmp_path, 50 * MB).audio("https://www.youtube.com/watch?v=AAAAAAAAAA1", tmp_path)
    assert song.path.name == "audio.m4a"
    assert (song.title, song.channel, song.duration) == ("ANDROMEDA - MONTAGEM COMA", "elysian.", 128)
    assert song.thumb == tmp_path / "cover.jpg" and covers == ["AAAAAAAAAA1"]


async def test_audio_without_cover_and_webm_is_converted(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "_download_audio", fake_audio_download("webm"))
    monkeypatch.setattr(dl, "_save_thumbnail", lambda vid, target: False)

    async def convert(src, dst):
        dst.write_bytes(b"aac")
    monkeypatch.setattr(dl, "extract_audio", convert)
    song = await Downloader(tmp_path, 50 * MB).audio("https://www.youtube.com/watch?v=AAAAAAAAAA1", tmp_path)
    assert song.path.name == "song.m4a" and song.thumb is None


async def test_audio_skipped_by_size_limit_is_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "_download_audio", lambda url, workdir, pool: {"title": "x"})  # fayl yo'q
    monkeypatch.setattr(dl, "_save_thumbnail", lambda vid, target: False)
    with pytest.raises(DownloadError) as err:
        await Downloader(tmp_path, 50 * MB).audio("https://www.youtube.com/watch?v=AAAAAAAAAA1", tmp_path)
    assert err.value.kind == "too_big"


async def test_audio_ytdlp_error_is_classified(tmp_path, monkeypatch):
    import yt_dlp

    def fail(url, workdir, pool):
        raise yt_dlp.utils.DownloadError("ERROR: [youtube] x: Video unavailable")
    monkeypatch.setattr(dl, "_download_audio", fail)
    monkeypatch.setattr(dl, "_save_thumbnail", lambda vid, target: False)
    with pytest.raises(DownloadError) as err:
        await Downloader(tmp_path, 50 * MB).audio("https://www.youtube.com/watch?v=AAAAAAAAAA1", tmp_path)
    assert err.value.kind == "not_found"


def test_thumbnail_needs_real_video_id(tmp_path):
    assert dl._save_thumbnail("../../etc", tmp_path / "c.jpg") is False


# ---------------------------------------------------------------- Pinterest rasmli pinlari: manzillar Telegram'ga


async def test_photo_pin_gives_photo_urls_to_telegram(tmp_path, monkeypatch):
    d = Downloader(tmp_path, 50 * MB)

    async def no_video(url):
        raise DownloadError("no_video")
    monkeypatch.setattr(d, "_extract", no_video)
    urls = ["https://i.pinimg.com/originals/1.jpg", "https://i.pinimg.com/originals/2.png"]
    monkeypatch.setattr(dl, "_pin_photos", lambda url: urls)
    result = await d.direct("https://www.pinterest.com/pin/5/")
    assert [(f.url, f.kind) for f in result.files] == [(urls[0], "photo"), (urls[1], "photo")]


async def test_photo_pin_without_list_falls_back(tmp_path, monkeypatch):
    d = Downloader(tmp_path, 50 * MB)

    async def no_video(url):
        raise DownloadError("no_video")
    monkeypatch.setattr(d, "_extract", no_video)

    def broken(url):
        raise RuntimeError("gallery-dl")
    for pin_photos in (lambda url: [], broken):
        monkeypatch.setattr(dl, "_pin_photos", pin_photos)
        assert await d.direct("https://www.pinterest.com/pin/5/") is None  # oddiy yuklash ishlaydi


class FakeGalleryExtractor:
    def __init__(self, items):
        self.items = items

    def __iter__(self):
        from gallery_dl.extractor.message import Message
        yield Message.Directory, {}
        for url, ext in self.items:
            yield Message.Url, url, {"extension": ext}


@pytest.mark.parametrize(("items", "expected"), [
    ([("https://i.pinimg.com/originals/a.jpg", "jpg")], ["https://i.pinimg.com/originals/a.jpg"]),
    ([("https://i.pinimg.com/a.jpg", "jpg"), ("https://v1.pinimg.com/v.mp4", "mp4")], []),  # video bor
    ([("https://evil.com/a.jpg", "jpg")], []),  # begona server
    ([("http://i.pinimg.com/a.jpg", "jpg")], []),  # https emas
])
def test_pin_photos_only_takes_pinterest_photos(monkeypatch, items, expected):
    from gallery_dl.extractor.pinterest import PinterestPinExtractor
    monkeypatch.setattr(PinterestPinExtractor, "from_url", classmethod(lambda cls, url: FakeGalleryExtractor(items)))
    assert REAL_PIN_PHOTOS("https://www.pinterest.com/pin/5/") == expected


def test_ydl_pool_reuses_objects():
    from bot.services.ydl_pool import YdlPool
    pool = YdlPool({"quiet": True}, keep=1)
    with pool.get() as first:
        pass
    with pool.get() as again:
        assert again is first  # ochiq obyekt qayta ishlatildi
        with pool.get() as other:
            assert other is not first  # band bo'lsa — yangisi, navbat yo'q


def test_player_cache_switch_exists_in_installed_ytdlp():
    # yt-dlp yangilanganda shu test tushsa: kesh sozlamasi yo'qolgan, qo'shiq yuklash ~4 s sekinlashadi.
    assert dl._enable_player_cache() is True


def test_audio_cache_lives_in_tmp_dir(tmp_path):
    d = Downloader(tmp_path, 50 * MB)
    assert d._audio_pool.opts["cachedir"] == str(tmp_path / "yt-cache")


def test_pin_photos_ignores_non_pin_links():
    assert REAL_PIN_PHOTOS("https://www.pinterest.com/someone/board/") == []  # internetga chiqmaydi


# ---------------------------------------------------------------- tarmoqda yopiq sayt: tez va aniq javob


async def test_blocked_site_fails_fast_and_stops_download(tmp_path, monkeypatch):
    d = Downloader(tmp_path, 50 * MB)
    stopped = []

    async def slow_fetch(url, workdir, max_res):
        try:
            await asyncio.sleep(60)  # yt-dlp javobsiz saytni kutyapti
        except asyncio.CancelledError:
            stopped.append(url)
            raise

    async def blocked(host):
        return False
    monkeypatch.setattr(d, "_fetch", slow_fetch)
    monkeypatch.setattr(dl, "_tls_reachable", blocked)
    started = time.monotonic()
    with pytest.raises(DownloadError) as err:
        await d.fetch("https://www.tiktok.com/t/ZPNEMDkDd/", tmp_path, 1080)
    assert err.value.kind == "unreachable"
    assert time.monotonic() - started < 5 and stopped  # kutilmadi, yuklash to'xtatildi


async def test_open_site_result_is_not_delayed(tmp_path, monkeypatch):
    d = Downloader(tmp_path, 50 * MB)

    async def quick_fetch(url, workdir, max_res):
        return FetchResult(files=[], title="ok")

    async def slow_probe(host):
        await asyncio.sleep(60)
        return True
    monkeypatch.setattr(d, "_fetch", quick_fetch)
    monkeypatch.setattr(dl, "_tls_reachable", slow_probe)
    started = time.monotonic()
    assert (await d.fetch("https://www.youtube.com/watch?v=x", tmp_path, 1080)).title == "ok"
    assert time.monotonic() - started < 5


async def test_reachability_is_remembered(tmp_path, monkeypatch):
    d = Downloader(tmp_path, 50 * MB)
    calls = []

    async def probe(host):
        calls.append(host)
        return False
    monkeypatch.setattr(dl, "_tls_reachable", probe)
    assert await d.reachable("https://www.tiktok.com/t/A/") is False
    assert await d.reachable("https://www.tiktok.com/t/B/") is False
    assert calls == ["www.tiktok.com"]


# ---------------------------------------------------------------- uyqudan keyin: o'lik ulanish va qayta urinish


async def test_network_error_is_retried_with_fresh_session(tmp_path, fake_ydl, monkeypatch):
    calls = []

    def flaky(self, url, download=True):
        calls.append(self)
        if len(calls) == 1:
            raise dl.yt_dlp.utils.DownloadError("ERROR: Unable to download webpage: Read timed out")
        return dict(REEL)
    monkeypatch.setattr(FakeYDL, "extract_info", flaky)
    assert await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/reel/a/") is not None
    assert len(calls) == 2 and calls[0] is not calls[1]  # ikkinchi urinish yangi ulanish bilan


async def test_site_block_is_not_retried(tmp_path, fake_ydl):
    fake_ydl.answer = dl.yt_dlp.utils.DownloadError("ERROR: Sign in to confirm you're not a bot")
    with pytest.raises(DownloadError) as err:
        await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/reel/a/")
    assert err.value.kind == "blocked" and len(fake_ydl.made) == 1


async def test_idle_session_is_replaced(tmp_path, fake_ydl, monkeypatch):
    d = Downloader(tmp_path, 50 * MB)
    await d.direct("https://www.instagram.com/reel/a/")
    first, used = d._direct_pool._free.get_nowait()
    d._direct_pool._free.put((first, used - ydl_pool.MAX_IDLE - 1))  # 5 daqiqadan ko'p ishlatilmadi
    await d.direct("https://www.instagram.com/reel/b/")
    assert len(fake_ydl.made) == 2


def test_pool_drops_idle_and_broken_objects(monkeypatch):
    made = []

    class Obj:
        def __init__(self, opts):
            made.append(self)
            self.closed = False

        def close(self):
            self.closed = True
    monkeypatch.setattr(ydl_pool.yt_dlp, "YoutubeDL", Obj)
    now = [0.0]
    pool = ydl_pool.YdlPool({}, clock=lambda: now[0])
    with pool.get():
        pass
    now[0] = ydl_pool.MAX_IDLE + 1
    with pool.get() as second:
        pass
    assert len(made) == 2 and made[0].closed  # eskirgan obyekt yopildi, yangisi ochildi
    with pytest.raises(RuntimeError), pool.get() as third:
        raise RuntimeError("tarmoq uzildi")
    assert third is second and third.closed  # xatodan keyin qaytarilmaydi
    with pool.get():
        pass
    assert len(made) == 3


def test_network_errors_are_told_apart_from_blocks():
    assert dl.is_network_error("ERROR: Unable to download webpage: Read timed out (read timeout=10)")
    assert dl.is_network_error("ERROR: [Errno 11001] getaddrinfo failed")
    assert not dl.is_network_error("ERROR: Sign in to confirm you're not a bot")
    assert not dl.is_network_error("ERROR: HTTP Error 403: Forbidden (connection)")
    assert not dl.is_network_error("ERROR: Video unavailable")


# ---------------------------------------------------------------- oldindan yuklash


class PrefetchDownloader(Downloader):
    def __init__(self, tmp_path, delay=0.0, error=None):
        super().__init__(tmp_path, 50 * MB, prefetch_count=1)
        self.delay, self.error, self.calls = delay, error, []

    async def audio(self, url, workdir):
        self.calls.append(url)
        await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        path = workdir / "audio.m4a"
        path.write_bytes(b"song")
        return dl.AudioFile(path, "Qo'shiq", "Kanal", 200)


async def wait_prefetch(d):
    for _ in range(200):
        if not d._prefetch_tasks:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("oldindan yuklash tugamadi")


async def test_prefetched_song_is_ready(tmp_path):
    d = PrefetchDownloader(tmp_path)
    d.prefetch(["AAAAAAAAAA1"])
    d.prefetch(["AAAAAAAAAA1"])  # ikkinchi marta yuklanmaydi
    await wait_prefetch(d)
    song = await d.ready_audio("AAAAAAAAAA1")
    assert song is not None and song.path.read_bytes() == b"song"
    assert d.calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]
    assert await d.ready_audio("BBBBBBBBBB2") is None


async def test_pressing_a_number_waits_for_running_prefetch(tmp_path):
    d = PrefetchDownloader(tmp_path, delay=0.2)
    d.prefetch(["AAAAAAAAAA1"])
    await asyncio.sleep(0.05)  # yuklash boshlandi
    assert await d.ready_audio("AAAAAAAAAA1") is not None
    assert len(d.calls) == 1


async def test_queued_prefetch_is_cancelled_when_needed_now(tmp_path):
    d = PrefetchDownloader(tmp_path, delay=0.2)
    d.prefetch(["AAAAAAAAAA1", "BBBBBBBBBB2"])
    await asyncio.sleep(0.05)
    assert await d.ready_audio("BBBBBBBBBB2") is None  # navbatda edi: kutilmaydi, oddiy yuklanadi
    await wait_prefetch(d)
    assert d.calls == ["https://www.youtube.com/watch?v=AAAAAAAAAA1"]


async def test_failed_prefetch_leaves_nothing(tmp_path):
    d = PrefetchDownloader(tmp_path, error=DownloadError("too_big"))
    d.prefetch(["AAAAAAAAAA1"])
    await wait_prefetch(d)
    assert await d.ready_audio("AAAAAAAAAA1") is None
    assert not (tmp_path / "audio-cache" / "AAAAAAAAAA1").exists()


async def test_old_prefetched_songs_are_removed(tmp_path, monkeypatch):
    d = PrefetchDownloader(tmp_path)
    d.prefetch(["AAAAAAAAAA1"])
    await wait_prefetch(d)
    song, at = d._ready["AAAAAAAAAA1"]
    d._ready["AAAAAAAAAA1"] = (song, at - dl.PREFETCH_TTL - 1)
    assert await d.ready_audio("AAAAAAAAAA1") is None
    assert not (tmp_path / "audio-cache" / "AAAAAAAAAA1").exists()


async def test_video_info_is_retried_after_network_error(tmp_path, monkeypatch):
    answers = [DownloadError("timeout"), ("{}", "")]
    calls = []

    async def run_tool(cmd, args, timeout, check=True):
        calls.append(timeout)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(dl, "run_tool", run_tool)
    assert await Downloader(tmp_path, 50 * MB)._info_json("https://www.youtube.com/watch?v=x") == "{}"
    assert calls == [dl.INFO_ATTEMPT_TIMEOUT] * 2


async def test_video_info_private_is_not_retried(tmp_path, monkeypatch):
    calls = []

    async def run_tool(cmd, args, timeout, check=True):
        calls.append(1)
        raise DownloadError("private", "ERROR: Private video")
    monkeypatch.setattr(dl, "run_tool", run_tool)
    with pytest.raises(DownloadError):
        await Downloader(tmp_path, 50 * MB)._info_json("https://www.youtube.com/watch?v=x")
    assert calls == [1]


# ---------------------------------------------------------------- Instagram: bot akkaunti (cookie)


class FakeAccountYdl:
    """yt_dlp.YoutubeDL o'rniga: akkaunt bilan ochilganini yozib oladi."""

    opened: list[Any] = []
    reply: Any = REEL

    def __init__(self, opts):
        FakeAccountYdl.opened.append(opts.get("cookiefile"))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_info(self, url, download=False):
        if isinstance(self.reply, Exception):
            raise self.reply
        return json.loads(json.dumps(self.reply))


def account_downloader(tmp_path, monkeypatch, cookies: bool = True) -> Downloader:
    async def hidden(self, url):
        raise DownloadError("hidden")  # akkauntsiz: "empty media response"

    monkeypatch.setattr(Downloader, "_extract", hidden)
    FakeAccountYdl.opened, FakeAccountYdl.reply = [], REEL
    monkeypatch.setattr(dl.yt_dlp, "YoutubeDL", FakeAccountYdl)
    d = Downloader(tmp_path, 50 * MB)
    d.instagram_cookies = tmp_path / "ig.txt"
    if cookies:
        d.instagram_cookies.write_text("# Netscape HTTP Cookie File\n")
    return d


async def test_instagram_hidden_post_is_tried_with_bot_account(tmp_path, monkeypatch):
    d = account_downloader(tmp_path, monkeypatch)
    result = await d.direct("https://www.instagram.com/reel/r1/")
    assert result.files[0].url == f"{CDN}/ready.mp4"
    assert FakeAccountYdl.opened == [str(tmp_path / "ig.txt")]


async def test_instagram_without_cookie_file_keeps_old_answer(tmp_path, monkeypatch):
    d = account_downloader(tmp_path, monkeypatch, cookies=False)  # sozlangan, lekin fayl yo'q
    with pytest.raises(DownloadError) as exc:
        await d.direct("https://www.instagram.com/reel/r1/")
    assert exc.value.kind == "hidden" and FakeAccountYdl.opened == []


async def test_instagram_account_failure_keeps_the_first_error(tmp_path, monkeypatch):
    d = account_downloader(tmp_path, monkeypatch)
    FakeAccountYdl.reply = dl.yt_dlp.utils.DownloadError("This account is private")
    with pytest.raises(DownloadError) as exc:
        await d.direct("https://www.instagram.com/reel/r1/")
    assert exc.value.kind == "hidden"  # odamga tushunarli eski javob


async def test_account_is_only_for_instagram(tmp_path):
    d = Downloader(tmp_path, 50 * MB)
    d.instagram_cookies = tmp_path / "ig.txt"
    d.instagram_cookies.write_text("x")
    assert d.cookies_for("https://www.instagram.com/reel/r1/") == d.instagram_cookies
    assert d.cookies_for("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is None
    assert d.cookies_for("https://vm.tiktok.com/ZM1/") is None


async def test_ytdlp_download_retries_with_account_copy(tmp_path, monkeypatch):
    d = Downloader(tmp_path, 50 * MB)
    d.instagram_cookies = tmp_path / "ig.txt"
    d.instagram_cookies.write_text("# Netscape HTTP Cookie File\n")
    seen: list[list[str]] = []

    async def run(cmd, args, timeout, check=True):
        seen.append(list(args))
        if "--cookies" not in args:
            raise DownloadError("private")  # "login required"
        copy = Path(args[args.index("--cookies") + 1])
        assert copy.exists() and copy != d.instagram_cookies  # asl fayl emas, nusxasi
        out = tmp_path / "work" / "01.mp4"
        out.parent.mkdir(exist_ok=True)
        out.write_bytes(b"v")
        return (f"RES 720 1280\n" + json.dumps({"filepath": str(out), "title": "t", "duration": 5}), "")

    async def probe(path):
        return 5, 720, 1280

    monkeypatch.setattr(dl, "run_tool", run)
    monkeypatch.setattr(dl, "probe_video", probe)
    (tmp_path / "work").mkdir()
    result = await d._fetch("https://www.instagram.com/reel/r1/", tmp_path / "work", 1080)
    assert [f.kind for f in result.files] == ["video"]
    assert len(seen) == 2 and "--cookies" in seen[1]
    assert not list(tmp_path.glob("cookies-*.txt"))  # nusxa o'chirildi


# ---------------------------------------------------------------- Instagram: postning o'zidagi qo'shiq


MENE_GEL = {"title": "Mene Gel", "display_artist": "Uzeyir Mehdizade"}


@pytest.mark.parametrize(("product", "song"), [
    ({"clips_metadata": {"music_info": {"music_asset_info": MENE_GEL}}}, ("Uzeyir Mehdizade", "Mene Gel")),
    # musiqali rasmli post
    ({"music_metadata": {"music_info": {"music_asset_info": MENE_GEL}}}, ("Uzeyir Mehdizade", "Mene Gel")),
    # ijrochi music_consumption_info ichida
    ({"clips_metadata": {"music_info": {"music_asset_info": {"title": "Mene Gel"},
                                        "music_consumption_info": {"display_artist": "Uzeyir Mehdizade"}}}},
     ("Uzeyir Mehdizade", "Mene Gel")),
    # bir nechta qo'shiqdan yig'ilgan (mashup)
    ({"clips_metadata": {"music_info": {"music_asset_info": {
        "title": "Mix", "audio_parts": [{"display_artist": "A"}, {"display_artist": "B"}]}}}}, ("A, B", "Mix")),
    # eski ko'rinish
    ({"clips_music_attribution_info": {"song_name": "Mene Gel", "artist_name": "Uzeyir Mehdizade",
                                       "uses_original_audio": False}}, ("Uzeyir Mehdizade", "Mene Gel")),
    # muallifning o'z ovozi: qo'shiq nomi emas (Shazam kerak)
    ({"clips_metadata": {"original_sound_info": {"original_audio_title": "Original audio"}}}, None),
    ({"clips_music_attribution_info": {"song_name": "Original audio", "artist_name": "someone",
                                       "uses_original_audio": True}}, None),
    ({"clips_metadata": {"music_info": None}}, None),
    ({}, None),
    ([{"clips_metadata": {"music_info": {"music_asset_info": MENE_GEL}}}], ("Uzeyir Mehdizade", "Mene Gel")),
    (None, None),
])
def test_instagram_song_is_read_from_the_post(product, song):
    assert dl.instagram_song(product) == song


INSTAGRAM_PRODUCT = {
    "pk": "3500000000000000001", "code": "Dgpzq17zqTW", "user": {"username": "someone"}, "video_duration": 13.0,
    "video_versions": [{"url": f"{CDN}/v.mp4", "width": 720, "height": 1280, "type": 101}],
    "clips_metadata": {"music_info": {"music_asset_info": MENE_GEL}},
}


def _instagram_ie():
    ydl = dl.yt_dlp.YoutubeDL({"quiet": True, "skip_download": True})
    dl._read_instagram_music(ydl)
    return ydl, ydl.get_info_extractor("Instagram")


def test_instagram_song_reaches_ytdlp_result():
    """Haqiqiy yt-dlp (internetsiz): qo'shiq ma'lumotga qo'shiladi va qayta ishlashdan keyin ham qoladi."""
    ydl, ie = _instagram_ie()
    info = ie._extract_product(INSTAGRAM_PRODUCT, video_id="Dgpzq17zqTW", get_comments=False)
    info.update(extractor="Instagram", extractor_key="Instagram",
                webpage_url="https://www.instagram.com/reel/Dgpzq17zqTW/")
    done = ydl.process_ie_result(info, download=False)
    assert dl.song_hint(done) == ("Uzeyir Mehdizade", "Mene Gel")


def test_instagram_carousel_song_is_on_the_post_and_items():
    _, ie = _instagram_ie()
    product = {**INSTAGRAM_PRODUCT, "carousel_media": [{"pk": "1"}, {"pk": "2"}]}
    info = ie._extract_product(product, video_id="Dgpzq17zqTW", get_comments=False)
    assert info["_type"] == "playlist" and info["track"] == "Mene Gel"
    assert [e["artists"] for e in info["entries"]] == [["Uzeyir Mehdizade"], ["Uzeyir Mehdizade"]]


def test_instagram_original_sound_adds_nothing(caplog):
    _, ie = _instagram_ie()
    product = {**INSTAGRAM_PRODUCT, "clips_metadata": {"original_sound_info": {"original_audio_title": "x"}}}
    with caplog.at_level("INFO", logger="bot.services.downloader"):
        info = ie._extract_product(product, video_id="Dgpzq17zqTW", get_comments=False)
    assert "track" not in info and dl.song_hint(info) is None
    assert "original ovoz" in caplog.text


def test_broken_song_reading_does_not_break_the_video(monkeypatch):
    _, ie = _instagram_ie()

    def broken(product):
        raise KeyError("yt-dlp/Instagram o'zgardi")
    monkeypatch.setattr(dl, "instagram_song", broken)
    info = ie._extract_product(INSTAGRAM_PRODUCT, video_id="Dgpzq17zqTW", get_comments=False)
    assert info["formats"] and "track" not in info  # video baribir bor


def test_reading_song_survives_a_changed_ytdlp():
    class NoExtractor:
        def get_info_extractor(self, name):
            raise KeyError(name)
    dl._read_instagram_music(NoExtractor())  # xato chiqmaydi: oddiy tartib


# ---------------------------------------------------------------- tarmoq filtri: SSL sertifikati mos kelmadi


CERT_ERROR = ("ERROR: [Instagram] Ddbtt9HgjUs: Unable to download webpage: Failed to perform, curl: (60) SSL "
              "certificate OpenSSL verify result: unable to get local issuer certificate (20). (caused by "
              "CertificateVerifyError('Failed to perform'))")


def test_certificate_error_means_the_network_blocks_the_site():
    assert classify_error(CERT_ERROR) == "unreachable"
    assert classify_error("ERROR: [SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed") == "unreachable"
    assert not dl.is_network_error(CERT_ERROR)  # yangi ulanish ham xuddi shunday bo'ladi
    assert classify_error("ERROR: Unable to download webpage: Read timed out") == "blocked"  # o'zgarmadi


async def test_certificate_error_is_not_retried(tmp_path, fake_ydl):
    fake_ydl.answer = dl.yt_dlp.utils.DownloadError(CERT_ERROR)
    started = time.monotonic()
    with pytest.raises(DownloadError) as err:
        await Downloader(tmp_path, 50 * MB).direct("https://www.instagram.com/reel/a/")
    assert err.value.kind == "unreachable" and len(fake_ydl.made) == 1
    assert time.monotonic() - started < 2


async def test_audio_falls_back_to_default_pool_and_skips_deleted(tmp_path, monkeypatch):
    import yt_dlp

    d = Downloader(tmp_path, 50 * MB)
    pools = []

    def fake(url, workdir, pool):
        pools.append(pool)
        if pool is d._audio_pool:
            raise yt_dlp.utils.DownloadError("ERROR: [youtube] x: Requested format is not available")
        (workdir / "audio.m4a").write_bytes(b"ok")
        return {"title": "Song", "channel": "Ch", "duration": 60.0}

    monkeypatch.setattr(dl, "_download_audio", fake)
    monkeypatch.setattr(dl, "_save_thumbnail", lambda vid, target: False)
    song = await d.audio("https://www.youtube.com/watch?v=AAAAAAAAAA1", tmp_path)
    assert song.path.name == "audio.m4a"
    assert pools == [d._audio_pool, d._audio_fallback_pool]

    pools.clear()

    def missing(url, workdir, pool):
        pools.append(pool)
        raise yt_dlp.utils.DownloadError("ERROR: [youtube] x: Video unavailable")

    monkeypatch.setattr(dl, "_download_audio", missing)
    with pytest.raises(DownloadError) as err:
        await d.audio("https://www.youtube.com/watch?v=AAAAAAAAAA1", tmp_path)
    assert err.value.kind == "not_found" and pools == [d._audio_pool]


async def test_youtube_download_falls_back_from_visionos_to_default(tmp_path, monkeypatch, no_probe):
    d = Downloader(tmp_path / "tmp", 50 * MB)
    d.clean_tmp()
    seen = []

    async def fake(cmd, args, timeout, check=True):
        seen.append(list(args))
        if len(seen) == 1:
            raise DownloadError("blocked", "HTTP Error 403: Forbidden")
        target = Path(args[args.index("-o") + 1].replace("%(autonumber)02d", "01").replace("%(ext)s", "mp4"))
        target.write_bytes(b"ok")
        return "RES 1280 720\n" + json.dumps({"filepath": str(target), "title": "T", "duration": 5}), ""

    monkeypatch.setattr(dl, "run_tool", fake)
    async with d.job_dir() as work:
        result = await d.download("https://youtu.be/abc", work, 1080)
    assert len(result.files) == 1 and len(seen) == 2
    assert any("visionos" in a for a in seen[0])
    assert not any("visionos" in a for a in seen[1])


async def test_youtube_cookies_used_for_info_download_and_audio(tmp_path, monkeypatch, no_probe):
    d = Downloader(tmp_path / "tmp", 50 * MB)
    d.clean_tmp()
    d.youtube_cookies = tmp_path / "yt.txt"
    d.youtube_cookies.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tx\n")
    assert d.cookies_for("https://www.youtube.com/shorts/abc") == d.youtube_cookies
    assert d.cookies_for("https://www.instagram.com/reel/r1/") is None

    seen_tools: list[list[str]] = []

    async def fake_run(cmd, args, timeout, check=True):
        seen_tools.append(list(args))
        if "-J" in args:
            if "--cookies" not in args:
                raise DownloadError("blocked", "Sign in to confirm you're not a bot")
            return json.dumps({"title": "Short", "duration": 10, "formats": []}), ""
        assert "--cookies" in args and not any("visionos" in a for a in args)
        target = Path(args[args.index("-o") + 1].replace("%(autonumber)02d", "01").replace("%(ext)s", "mp4"))
        target.write_bytes(b"ok")
        return "RES 720 1280\n" + json.dumps({"filepath": str(target), "title": "Short", "duration": 10}), ""

    monkeypatch.setattr(dl, "run_tool", fake_run)
    async with d.job_dir() as work:
        res = await d._fetch("https://youtube.com/shorts/abc", work, 1080)
    assert [f.kind for f in res.files] == ["video"]
    assert len(seen_tools) == 3  # -J visionos (blocked) -> -J with cookies -> download with cookies
    assert "--cookies" not in seen_tools[0] and "--cookies" in seen_tools[1] and "--cookies" in seen_tools[2]

    # Keyingi audio yuklashda anonim urinmasdan to'g'ridan-to'g'ri cookie bilan ishlaydi.
    audio_calls: list[Path] = []
    monkeypatch.setattr(dl, "_save_thumbnail", lambda vid, target: False)

    def fake_audio_cookies(url, workdir, cookiefile, max_bytes, cachedir):
        audio_calls.append(cookiefile)
        assert cookiefile.exists() and cookiefile != d.youtube_cookies
        (workdir / "audio.m4a").write_bytes(b"ok")
        return {"title": "Song", "channel": "Ch", "duration": 60.0}

    monkeypatch.setattr(dl, "_download_audio_cookies", fake_audio_cookies)
    song_dir = tmp_path / "song"
    song_dir.mkdir()
    song = await d.audio("https://www.youtube.com/watch?v=AAAAAAAAAA1", song_dir)
    assert song.path.name == "audio.m4a" and len(audio_calls) == 1
    assert not list(d.tmp_dir.glob("cookies-*.txt"))


async def test_audio_falls_back_to_youtube_cookies_when_visionos_blocked(tmp_path, monkeypatch):
    import yt_dlp

    d = Downloader(tmp_path / "tmp", 50 * MB)
    d.clean_tmp()
    d.youtube_cookies = tmp_path / "yt.txt"
    d.youtube_cookies.write_text("# Netscape HTTP Cookie File\n")

    def blocked(url, workdir, pool):
        raise yt_dlp.utils.DownloadError("Sign in to confirm you're not a bot")

    def authed(url, workdir, cookiefile, max_bytes, cachedir):
        (workdir / "audio.m4a").write_bytes(b"ok")
        return {"title": "Song", "channel": "Ch", "duration": 30.0}

    monkeypatch.setattr(dl, "_download_audio", blocked)
    monkeypatch.setattr(dl, "_download_audio_cookies", authed)
    monkeypatch.setattr(dl, "_save_thumbnail", lambda vid, target: False)
    song = await d.audio("https://www.youtube.com/watch?v=AAAAAAAAAA1", tmp_path)
    assert song.path.name == "audio.m4a"
    assert d._use_yt_cookies("https://www.youtube.com/watch?v=AAAAAAAAAA1") == d.youtube_cookies


# ---------------------------------------------------------------- Instagram rasmli postlar (akkauntsiz va karusel)


def test_instagram_display_url_and_sidecar_recovered_in_ytdlp():
    _, ie = _instagram_ie()
    single = {"pk": "1", "display_url": f"{CDN}/single.jpg", "display_resources": [
        {"src": f"{CDN}/small.jpg", "config_width": 640, "config_height": 640},
        {"src": f"{CDN}/big.jpg", "config_width": 1080, "config_height": 1350},
    ]}
    info = ie._extract_product(single, video_id="DgtW76lCIQF", get_comments=False)
    item = dl._direct_item(info, dl.DIRECT_SITES["instagram"])
    assert item is not None and item.kind == "photo" and item.url == f"{CDN}/big.jpg"

    sidecar = {"pk": "2", "edge_sidecar_to_children": {"edges": [
        {"node": {"is_video": False, "display_url": f"{CDN}/s1.jpg"}},
        {"node": {"is_video": True, "video_url": f"{CDN}/s2.mp4"}},
    ]}}
    info_c = ie._extract_product(sidecar, video_id="DgtW76lCIQF", get_comments=False)
    assert info_c["_type"] == "playlist" and len(info_c["entries"]) == 2
    items = [dl._direct_item(e, dl.DIRECT_SITES["instagram"]) for e in info_c["entries"]]
    assert [(i.kind, i.url) for i in items] == [("photo", f"{CDN}/s1.jpg"), ("video", f"{CDN}/s2.mp4")]


def test_parse_instagram_embed_json_carousel_and_dom_unescape():
    gql = {"context": {}, "gql_data": {"shortcode_media": {
        "__typename": "GraphSidecar",
        "edge_sidecar_to_children": {"edges": [
            {"node": {"is_video": False, "display_resources": [
                {"src": f"{CDN}/p1-low.jpg", "config_width": 640, "config_height": 640},
                {"src": f"{CDN}/p1-hi.jpg", "config_width": 1080, "config_height": 1080},
            ]}},
            {"node": {"is_video": True, "video_url": f"{CDN}/v2.mp4"}},
            {"node": {"is_video": False, "display_url": "https://evil.example/x.jpg"}},
        ]},
    }}}
    embed_json = f'<html><script>"contextJSON":{json.dumps(json.dumps(gql))}</script></html>'
    assert dl._parse_instagram_embed(embed_json) == [("photo", f"{CDN}/p1-hi.jpg"), ("video", f"{CDN}/v2.mp4")]

    embed_dom = (
        '<html><img class="EmbeddedAvatar" src="https://scontent.cdninstagram.com/t51.2885-19/av.jpg">'
        '<img class="EmbeddedMediaImage" src="https://instagram.ftas6-1.fna.fbcdn.net/v/p.jpg?oh=1&amp;oe=2">'
        '<img class="EmbeddedMediaImage" src="https://evil.example/bad.jpg"></html>'
    )
    assert dl._parse_instagram_embed(embed_dom) == [
        ("photo", "https://instagram.ftas6-1.fna.fbcdn.net/v/p.jpg?oh=1&oe=2"),
    ]
    assert dl._parse_instagram_embed('<html><a href="/accounts/login/">Log in</a></html>') == []


async def test_direct_and_gallery_fall_back_to_instagram_embed(tmp_path, monkeypatch, no_probe):
    d = Downloader(tmp_path, 50 * MB)

    async def no_video(url):
        raise DownloadError("no_video")

    monkeypatch.setattr(d, "_extract", no_video)
    monkeypatch.setattr(dl, "_instagram_photos", lambda url: [
        ("photo", f"{CDN}/slide1.jpg"),
        ("photo", "https://instagram.ftas6-2.fna.fbcdn.net/slide2.jpg"),
    ])
    res = await d.direct("https://www.instagram.com/p/DgtW76lCIQF/?img_index=2&fqnt=MWw0")
    assert [(f.kind, f.url) for f in res.files] == [("photo", f"{CDN}/slide1.jpg"), ("photo", f"{CDN}/slide2.jpg")]
    assert res.files[1].local_url == "https://instagram.ftas6-2.fna.fbcdn.net/slide2.jpg"

    # Oddiy yuklash yo'lida gallery-dl bo'sh qaytarsa ham embed zaxirasidan fayl yuklanadi.
    fake, _ = fake_gallery_tool([])
    monkeypatch.setattr(dl, "run_tool", fake)
    saved = []

    def fake_save(url, target, limit):
        saved.append(url)
        target.write_bytes(b"img")

    monkeypatch.setattr(dl, "_save_url", fake_save)
    async with d.job_dir() as work:
        files = await d.gallery("https://www.instagram.com/p/DgtW76lCIQF/?img_index=2", work)
    assert [f.kind for f in files] == ["photo", "photo"]
    assert saved == [f"{CDN}/slide1.jpg", "https://instagram.ftas6-2.fna.fbcdn.net/slide2.jpg"]


def test_instagram_photos_handles_img_index_query(monkeypatch):
    pages = {
        "https://www.instagram.com/p/DgtW76lCIQF/embed/captioned/":
            f'<html><img class="EmbeddedMediaImage" src="{CDN}/slide1.jpg"></html>',
        "https://www.instagram.com/p/DgtW76lCIQF/embed/captioned/?img_index=2":
            f'<html><img class="EmbeddedMediaImage" src="{CDN}/slide2.jpg"></html>',
    }
    seen = []

    def fake_fetch(url):
        seen.append(url)
        return pages.get(url, "")

    monkeypatch.setattr(dl, "_fetch_embed_html", fake_fetch)
    url = "https://www.instagram.com/p/DgtW76lCIQF/?img_index=2&fqnt=MWw0cXN0OXBrZjhpdA=="
    assert REAL_IG_PHOTOS(url) == [("photo", f"{CDN}/slide2.jpg")]
    assert len(seen) == 2
