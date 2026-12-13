"""FFmpeg bilan ishlash: haqiqiy ffmpeg kichik sinov fayllarini yaratadi (internet kerak emas)."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from bot.services.media import CLIP_SECONDS, MediaError, clip_offsets, cut_clip, extract_audio, probe_media

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None, reason="ffmpeg o'rnatilmagan"
)


def make(path, *inputs_and_codecs: str) -> None:
    cmd = ["ffmpeg", "-v", "error", "-y", *inputs_and_codecs, str(path)]
    subprocess.run(cmd, check=True, timeout=60)


VIDEO_IN = ["-f", "lavfi", "-i", "testsrc=size=64x64:rate=10:duration=3"]
SINE_IN = ["-f", "lavfi", "-i", "sine=frequency=440:duration=3"]


@pytest.mark.parametrize(
    ("duration", "expected"),
    [
        (None, [0.0]),
        (8, [0.0]),
        (16, [0.0]),  # 15 soniya + 1 — bitta urinish
        (25, [0.0, 10.0]),
        (30, [0.0, 15.0]),
        (40, [12.0, 25.0]),  # ikkinchi parcha oxiridan chiqib ketmaydi
        (120, [24.0, 54.0, 84.0]),  # uzun yozuv: uchta joy (boshi, o'rtasi, oxirgi xit)
        (200, [40.0, 90.0, 140.0]),
    ],
)
def test_clip_offsets(duration, expected):
    offsets = clip_offsets(duration)
    assert offsets == expected
    if duration:
        assert all(o + CLIP_SECONDS <= max(duration, CLIP_SECONDS) for o in offsets)


@needs_ffmpeg
async def test_extract_aac_without_reencoding(tmp_path):
    src = tmp_path / "v.mp4"
    make(src, *VIDEO_IN, *SINE_IN, "-c:v", "libx264", "-c:a", "aac", "-shortest")
    out = tmp_path / "a.m4a"
    info = await extract_audio(src, out)
    assert info.audio_codec == "aac" and 2.5 < info.duration < 3.5
    probed = await probe_media(out)
    assert probed.audio_codec == "aac" and out.stat().st_size > 0


@needs_ffmpeg
async def test_extract_opus_is_converted_to_aac(tmp_path):
    src = tmp_path / "v.webm"
    make(src, *VIDEO_IN, *SINE_IN, "-c:v", "libvpx", "-c:a", "libopus", "-shortest")
    out = tmp_path / "a.m4a"
    await extract_audio(src, out)
    assert (await probe_media(out)).audio_codec == "aac"


@needs_ffmpeg
async def test_video_without_sound(tmp_path):
    src = tmp_path / "silent.mp4"
    make(src, *VIDEO_IN, "-c:v", "libx264")
    with pytest.raises(MediaError) as exc:
        await extract_audio(src, tmp_path / "a.m4a")
    assert exc.value.kind == "no_audio"


@needs_ffmpeg
async def test_cut_clip_makes_mono_16k_wav(tmp_path):
    src = tmp_path / "voice.ogg"
    make(src, *SINE_IN, "-c:a", "libopus")  # Telegram ovozli xabari kabi
    clip = tmp_path / "clip.wav"
    await cut_clip(src, clip, 0)
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,channels", "-of", "csv=p=0", str(clip)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert out == "16000,1"


@needs_ffmpeg
async def test_cut_clip_restores_speed(tmp_path):
    src = tmp_path / "fast.ogg"
    make(src, *SINE_IN, "-c:a", "libopus")  # 3 soniya
    clip = tmp_path / "slow.wav"
    await cut_clip(src, clip, 0, rate=0.8)  # tezlashtirilgan qo'shiqni asliga qaytarish: sekinroq va uzunroq
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate,channels:format=duration",
         "-of", "csv=p=0", str(clip)],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    assert out[0] == "16000,1"
    assert abs(float(out[-1]) - 3 / 0.8) < 0.1  # 3 s -> 3.75 s


@needs_ffmpeg
async def test_broken_file(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"bu video emas")
    with pytest.raises(MediaError) as exc:
        await probe_media(bad)
    assert exc.value.kind == "bad_file"
