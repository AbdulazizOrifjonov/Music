from __future__ import annotations

import pytest

from bot.services import recognizer as rec
from bot.services.media import MediaError, MediaInfo
from bot.services.recognizer import Recognizer, RecognizerUnavailable, SongMatch, parse_track

SHAZAM_REPLY = {
    "matches": [{"id": "1"}],
    "track": {
        "title": "Never Gonna Give You Up",
        "subtitle": "Rick Astley",
        "images": {"coverart": "https://img/small.jpg", "coverarthq": "https://img/hq.jpg"},
        "hub": {
            "options": [
                {"actions": [
                    {"type": "applemusicopen", "uri": "https://music.apple.com/gb/album/x?i=1"},
                    {"type": "uri", "uri": "https://audio-ssl.itunes.apple.com/preview.m4a"},
                ]},
            ],
            "providers": [{"actions": [{"uri": "spotify:search:Never"}]}],
        },
    },
}


def test_parse_track():
    assert parse_track(SHAZAM_REPLY) == SongMatch(
        "Never Gonna Give You Up", "Rick Astley", "https://img/hq.jpg", "https://music.apple.com/gb/album/x?i=1"
    )


def test_parse_track_not_found_and_minimal():
    assert parse_track({"matches": []}) is None
    assert parse_track({"track": {"title": "Faqat nom"}}) is None
    assert parse_track({"track": {"title": "A", "subtitle": "B"}}) == SongMatch("A", "B")


@pytest.fixture
def fake_media(monkeypatch):
    """ffmpeg o'rniga: 40 soniyalik fayl, parchalar "kesiladi"."""
    cuts = []

    async def probe(path):
        return MediaInfo(duration=40, audio_codec="aac")

    async def cut(src, dst, start, rate=1.0):
        cuts.append(start if rate == 1.0 else (start, rate))
        dst.write_bytes(b"wav")

    monkeypatch.setattr(rec, "probe_media", probe)
    monkeypatch.setattr(rec, "cut_clip", cut)
    return cuts


class ScriptedRecognizer(Recognizer):
    def __init__(self, replies):
        super().__init__()
        self.replies = list(replies)

    async def _shazam(self, clip):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


async def test_second_try_from_another_place(tmp_path, fake_media):
    r = ScriptedRecognizer([{"matches": []}, SHAZAM_REPLY])
    song = await r.recognize_file(tmp_path / "in.mp4", tmp_path)
    assert song.title == "Never Gonna Give You Up"
    assert fake_media == [12.0, 25.0]


async def test_first_try_found_no_second(tmp_path, fake_media):
    r = ScriptedRecognizer([SHAZAM_REPLY])
    assert (await r.recognize_file(tmp_path / "in.mp4", tmp_path)).artist == "Rick Astley"
    assert fake_media == [12.0]


async def test_not_found_anywhere(tmp_path, fake_media):
    r = ScriptedRecognizer([{"matches": []}, {"matches": []}])
    assert await r.recognize_file(tmp_path / "in.mp4", tmp_path) is None


async def test_one_failure_is_tolerated(tmp_path, fake_media):
    r = ScriptedRecognizer([ConnectionError("tarmoq"), {"matches": []}])
    assert await r.recognize_file(tmp_path / "in.mp4", tmp_path) is None


async def test_service_down(tmp_path, fake_media):
    r = ScriptedRecognizer([ConnectionError("tarmoq"), ValueError("API o'zgardi")])
    with pytest.raises(RecognizerUnavailable):
        await r.recognize_file(tmp_path / "in.mp4", tmp_path)


async def test_no_audio(tmp_path, monkeypatch):
    async def probe(path):
        return MediaInfo(duration=10, audio_codec=None)

    monkeypatch.setattr(rec, "probe_media", probe)
    with pytest.raises(MediaError) as exc:
        await ScriptedRecognizer([]).recognize_file(tmp_path / "in.mp4", tmp_path)
    assert exc.value.kind == "no_audio"


async def test_network_error_is_retried_on_the_same_clip(tmp_path, fake_media):
    r = ScriptedRecognizer([ConnectionError("uyqudan keyin o'lik ulanish"), SHAZAM_REPLY])
    song = await r.recognize_file(tmp_path / "in.mp4", tmp_path)
    assert song.title == "Never Gonna Give You Up"


async def test_rate_limit_is_not_retried(tmp_path, fake_media):
    from shazamio import RateLimited
    r = ScriptedRecognizer([RateLimited("429"), SHAZAM_REPLY, SHAZAM_REPLY])
    assert not r.limited_recently()
    with pytest.raises(RecognizerUnavailable):
        await r.recognize_file(tmp_path / "in.mp4", tmp_path)
    assert len(r.replies) == 2  # boshqa so'rov yuborilmadi: chegara uzaymaydi
    assert r.limited_recently()  # fondagi tayyorlash endi Shazam'ni odamlarga qoldiradi
    assert not r.limited_recently(seconds=0)


# ---------------------------------------------------------------- tezlashtirilgan / sekinlashtirilgan versiya


async def test_sped_up_song_is_found_after_restoring_speed(tmp_path, fake_media):
    r = ScriptedRecognizer([{"matches": []}, {"matches": []}, SHAZAM_REPLY])
    song = await r.recognize_file(tmp_path / "in.mp4", tmp_path)
    assert song.title == "Never Gonna Give You Up"
    assert fake_media == [12.0, 25.0, (12.5, 0.8)]  # o'rtasidan, asl tezlikka qaytarilgan parcha


async def test_slowed_song_is_tried_too(tmp_path, fake_media):
    r = ScriptedRecognizer([{"matches": []}, {"matches": []}, {"matches": []}, SHAZAM_REPLY])
    assert (await r.recognize_file(tmp_path / "in.mp4", tmp_path)).artist == "Rick Astley"
    assert fake_media[2:] == [(12.5, 0.8), (12.5, 1.25)]


async def test_very_sped_up_song_is_tried_too(tmp_path, fake_media):
    # ×1.5 sped-up: 0.67 tezlikka qaytarilgan parcha topadi (eng mashhur ikki variantdan keyin).
    r = ScriptedRecognizer([{"matches": []}] * 4 + [SHAZAM_REPLY])
    assert (await r.recognize_file(tmp_path / "in.mp4", tmp_path)).artist == "Rick Astley"
    assert fake_media == [12.0, 25.0, (12.5, 0.8), (12.5, 1.25), (12.5, 0.67)]


async def test_speed_tries_are_skipped_when_shazam_was_used_recently(tmp_path, fake_media):
    import time
    r = ScriptedRecognizer([{"matches": []}, {"matches": []}, SHAZAM_REPLY])
    r._asked.extend([time.monotonic(), time.monotonic()])  # oxirgi 20 s da ko'p so'rov: tekin chegarani tejaymiz
    assert await r.recognize_file(tmp_path / "in.mp4", tmp_path) is None
    assert fake_media == [12.0, 25.0]


async def test_single_recent_call_still_allows_speed_tries(tmp_path, fake_media):
    import time
    r = ScriptedRecognizer([{"matches": []}, {"matches": []}, SHAZAM_REPLY])
    r._asked.append(time.monotonic())
    song = await r.recognize_file(tmp_path / "in.mp4", tmp_path)
    assert song is not None and song.title == "Never Gonna Give You Up"
    assert fake_media == [12.0, 25.0, (12.5, 0.8)]


async def test_speed_tries_can_be_turned_off(tmp_path, fake_media):
    r = ScriptedRecognizer([{"matches": []}, {"matches": []}, SHAZAM_REPLY])
    assert await r.recognize_file(tmp_path / "in.mp4", tmp_path, speeds=False) is None
    assert fake_media == [12.0, 25.0]


async def test_rate_limit_during_speed_tries_is_quiet(tmp_path, fake_media):
    from shazamio import RateLimited
    r = ScriptedRecognizer([{"matches": []}, {"matches": []}, RateLimited("429"), SHAZAM_REPLY])
    assert await r.recognize_file(tmp_path / "in.mp4", tmp_path) is None  # "topilmadi", xato emas
    assert r.limited_recently() and len(r.replies) == 1


# ---------------------------------------------------------------- AudD zaxirasi

class AuddRecognizer(ScriptedRecognizer):
    """AudD ulangan recognizer: tarmoq o'rniga tayyor javob qaytaradi."""

    def __init__(self, replies):
        super().__init__(replies)
        self.audd_token = "test-token"
        self.audd_calls = 0

    async def _audd(self, clip):
        self.audd_calls += 1
        return SongMatch(title="AudD Title", artist="AudD Artist")


async def test_audd_rescues_when_shazam_rate_limited(tmp_path, fake_media):
    from shazamio import RateLimited
    r = AuddRecognizer([RateLimited("429")])
    song = await r.recognize_file(tmp_path / "in.mp4", tmp_path)
    assert song is not None and song.title == "AudD Title"  # 429 xatosi emas, topildi
    assert r.audd_calls == 1 and r.limited_recently()


async def test_audd_tried_when_nothing_found_anywhere(tmp_path, fake_media):
    r = AuddRecognizer([{"matches": []}] * 6)  # 2 parcha + 4 tezlik sinovi, hammasi bo'sh
    song = await r.recognize_file(tmp_path / "in.mp4", tmp_path)
    assert song is not None and song.artist == "AudD Artist"
    assert r.audd_calls == 1 and fake_media[-1] == 12.5  # o'rtadan parcha AudD ga bordi


async def test_audd_tried_when_all_shazam_calls_fail(tmp_path, fake_media):
    r = AuddRecognizer([ConnectionError("tarmoq"), ValueError("API o'zgardi")])
    song = await r.recognize_file(tmp_path / "in.mp4", tmp_path)
    assert song is not None and song.title == "AudD Title"  # RecognizerUnavailable emas
