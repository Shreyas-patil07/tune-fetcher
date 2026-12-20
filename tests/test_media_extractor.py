import json
import subprocess

import pytest

from app.services.media_extractor import (
    MediaExtractionError,
    inspect_mp3,
    validate_ytmusic_source,
)


def test_validate_ytmusic_source_accepts_canonical_music_link():
    url = "https://music.youtube.com/watch?v=abcdefghijk"

    assert validate_ytmusic_source("abcdefghijk", url) == url


@pytest.mark.parametrize(
    "video_id,url",
    [
        ("abcdefghijk", "http://music.youtube.com/watch?v=abcdefghijk"),
        ("abcdefghijk", "https://www.youtube.com/watch?v=abcdefghijk"),
        ("abcdefghijk", "https://music.youtube.com/watch?v=abcdefghijk&list=PL123"),
        ("zzzzzzzzzzz", "https://music.youtube.com/watch?v=abcdefghijk"),
        ("abcdefghijk", "https://music.youtube.com.evil.example/watch?v=abcdefghijk"),
        ("abcdefghijk", "https://user@music.youtube.com/watch?v=abcdefghijk"),
        ("abcdefghijk", "https://music.youtube.com:443/watch?v=abcdefghijk"),
    ],
)
def test_validate_ytmusic_source_rejects_unaccepted_links(video_id, url):
    with pytest.raises(MediaExtractionError):
        validate_ytmusic_source(video_id, url)


def test_inspect_mp3_accepts_valid_output(tmp_path, monkeypatch):
    audio = tmp_path / "result.mp3"
    audio.write_bytes(b"fake mp3 data")
    payload = {
        "format": {"duration": "180.25", "format_name": "mp3"},
        "streams": [{"codec_type": "audio", "codec_name": "mp3"}],
    }

    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args[0], 0, json.dumps(payload), "")

    monkeypatch.setattr(subprocess, "run", fake_run)

    duration, size = inspect_mp3(
        audio,
        max_duration_seconds=900,
        max_output_bytes=1000,
    )

    assert duration == 180
    assert size == len(b"fake mp3 data")


def test_inspect_mp3_rejects_non_mp3_output(tmp_path, monkeypatch):
    audio = tmp_path / "result.mp3"
    audio.write_bytes(b"not an mp3")
    payload = {
        "format": {"duration": "12", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
        "streams": [{"codec_type": "audio", "codec_name": "aac"}],
    }

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, json.dumps(payload), ""),
    )

    with pytest.raises(MediaExtractionError):
        inspect_mp3(audio, max_duration_seconds=900, max_output_bytes=1000)


def test_inspect_mp3_enforces_output_size(tmp_path):
    audio = tmp_path / "large.mp3"
    audio.write_bytes(b"x" * 20)

    with pytest.raises(MediaExtractionError):
        inspect_mp3(audio, max_duration_seconds=900, max_output_bytes=10)
