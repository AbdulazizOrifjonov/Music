"""Videolar ovozining nusxasi (Shazam uchun): haqiqiy ffmpeg bilan, internet kerak emas."""

from __future__ import annotations

import os
import time

from bot.services import sounds
from bot.services.media import probe_media
from bot.services.sounds import SoundStore
from tests.test_media import SINE_IN, VIDEO_IN, make, needs_ffmpeg


@needs_ffmpeg
async def test_keep_takes_the_sound_of_a_video_without_reencoding(tmp_path):
    video = tmp_path / "v.mp4"
    make(video, *VIDEO_IN, *SINE_IN, "-c:v", "libx264", "-c:a", "aac", "-shortest")
    store = SoundStore(tmp_path / "sounds")
    kept = await store.keep("uniq-1", video)
    assert kept is not None and kept == store.get("uniq-1")
    assert (await probe_media(kept)).audio_codec == "aac"  # o'sha ovoz, qayta kodlanmagan
    assert kept.stat().st_size < video.stat().st_size and video.exists()


@needs_ffmpeg
async def test_silent_video_keeps_nothing(tmp_path):
    video = tmp_path / "v.mp4"
    make(video, *VIDEO_IN, "-c:v", "libx264")
    store = SoundStore(tmp_path / "sounds")
    assert await store.keep("uniq-2", video) is None
    assert store.get("uniq-2") is None and list((tmp_path / "sounds").iterdir()) == []


def test_old_and_extra_sounds_are_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(sounds, "MAX_SOUNDS", 2)
    now = time.time()
    for n in range(4):
        path = tmp_path / f"u{n}.mka"
        path.write_bytes(b"x")
        os.utime(path, (now - n * 10, now - n * 10))
    SoundStore(tmp_path).prune()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["u0.mka", "u1.mka"]  # eng yangilari qoldi


def test_expired_sound_is_not_used(tmp_path):
    store = SoundStore(tmp_path)
    path = tmp_path / "u1.mka"
    path.write_bytes(b"x")
    assert store.get("u1") == path
    old = time.time() - sounds.SOUND_TTL - 60
    os.utime(path, (old, old))
    assert store.get("u1") is None


def test_strange_ids_stay_inside_the_folder(tmp_path):
    store = SoundStore(tmp_path)
    assert store._path("../../evil").parent == tmp_path
    assert store.get(None) is None
