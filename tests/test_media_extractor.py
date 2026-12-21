import json
import subprocess
import sys

import pytest

from app.services.media_extractor import (
    MediaExtractionError,
    _run_process,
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



def _run_test_process(command, *, log_path, job_id="test-job"):
    _run_process(
        command,
        cwd=log_path.parent,
        log_path=log_path,
        timeout_seconds=10,
        grace_seconds=1,
        cancelled=lambda: False,
        stage="download",
        tool="yt-dlp",
        job_id=job_id,
    )


def test_subprocess_failure_includes_stage_exit_code_and_redacted_diagnostics(tmp_path):
    log_path = tmp_path / "extractor.log"
    output = (
        "ERROR: Signature extraction failed\n"
        "Authorization: Bearer very-secret-token\n"
        "https://media.example/audio?sig=signed-secret&expire=123"
    )
    script = "import sys; sys.stderr.write(" + repr(output) + "); sys.exit(17)"

    with pytest.raises(MediaExtractionError) as error:
        _run_test_process([sys.executable, "-c", script], log_path=log_path)

    message = str(error.value)
    assert error.value.stage == "download"
    assert error.value.code == "subprocess_failed"
    assert error.value.tool == "yt-dlp"
    assert error.value.exit_code == 17
    assert "Signature extraction failed" in message
    assert "very-secret-token" not in message
    assert "signed-secret" not in message
    assert "[REDACTED]" in message


def test_subprocess_diagnostic_tail_is_bounded(tmp_path):
    log_path = tmp_path / "extractor.log"
    output = "".join(f"DIAGNOSTIC-{index:03d} " + ("x" * 180) + "\n" for index in range(100))
    script = "import sys; sys.stderr.write(" + repr(output) + "); sys.exit(9)"

    with pytest.raises(MediaExtractionError) as error:
        _run_test_process([sys.executable, "-c", script], log_path=log_path)

    message = str(error.value)
    assert "DIAGNOSTIC-099" in message
    assert len(error.value.diagnostic or "") <= 8_000
    assert "DIAGNOSTIC-000" not in (error.value.diagnostic or "")


def test_ffprobe_failure_preserves_sanitized_stderr(tmp_path, monkeypatch):
    audio = tmp_path / "broken.mp3"
    audio.write_bytes(b"not a valid mp3")

    def fail_probe(*args, **kwargs):
        raise subprocess.CalledProcessError(
            1,
            args[0],
            stderr="Invalid data found. token=secret-probe-token",
        )

    monkeypatch.setattr(subprocess, "run", fail_probe)

    with pytest.raises(MediaExtractionError) as error:
        inspect_mp3(audio, max_duration_seconds=900, max_output_bytes=1000)

    assert error.value.stage == "validation"
    assert error.value.code == "ffprobe_failed"
    assert error.value.exit_code == 1
    assert "Invalid data found" in str(error.value)
    assert "secret-probe-token" not in str(error.value)
