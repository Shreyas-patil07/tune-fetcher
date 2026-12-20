import json
import math
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


class MediaExtractionError(Exception):
    """Raised when a media extraction or validation step fails."""


class MediaExtractionCancelled(Exception):
    """Raised when an extraction job is cancelled."""


def validate_ytmusic_source(video_id: str, url: str) -> str:
    if (
        not isinstance(video_id, str)
        or len(video_id) != 11
        or any(
            char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
            for char in video_id
        )
        or not isinstance(url, str)
    ):
        raise MediaExtractionError("The accepted source reference is invalid.")

    try:
        parsed = urlsplit(url)
        query = parse_qs(parsed.query, strict_parsing=True) if parsed.query else {}
        port = parsed.port
    except ValueError as exc:
        raise MediaExtractionError("The accepted source reference is invalid.") from exc

    values = query.get("v", [])
    if (
        parsed.scheme != "https"
        or parsed.hostname != "music.youtube.com"
        or port is not None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path != "/watch"
        or parsed.fragment
        or set(query) != {"v"}
        or len(values) != 1
        or values[0] != video_id
    ):
        raise MediaExtractionError("The accepted source reference is invalid.")
    return url


def _terminate_process(process: subprocess.Popen, grace_seconds: int) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            process.terminate()
        else:
            os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=grace_seconds)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        try:
            if os.name == "nt":
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


def _run_process(
    command: list[str],
    *,
    cwd: Path,
    log_path: Path,
    timeout_seconds: int,
    grace_seconds: int,
    cancelled: Callable[[], bool],
) -> None:
    started = time.monotonic()
    with log_path.open("wb") as log_file:
        try:
            process = subprocess.Popen(
                command,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                shell=False,
                start_new_session=True,
            )
        except OSError as exc:
            raise MediaExtractionError("A required media tool could not be started.") from exc

        while process.poll() is None:
            if cancelled():
                _terminate_process(process, grace_seconds)
                raise MediaExtractionCancelled
            if time.monotonic() - started > timeout_seconds:
                _terminate_process(process, grace_seconds)
                raise MediaExtractionError("Media processing exceeded its time limit.")
            time.sleep(0.25)

    if process.returncode != 0:
        raise MediaExtractionError("The media provider or converter could not process this item.")


def inspect_mp3(path: Path, *, max_duration_seconds: int, max_output_bytes: int) -> tuple[int, int]:
    if not path.is_file():
        raise MediaExtractionError("The converted audio file is missing.")

    size_bytes = path.stat().st_size
    if size_bytes <= 0 or size_bytes > max_output_bytes:
        raise MediaExtractionError("The converted audio file is empty or exceeds the size limit.")

    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration,format_name",
                "-show_entries",
                "stream=codec_type,codec_name",
                "-of",
                "json",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        payload = json.loads(result.stdout)
        media_format = payload.get("format", {})
        streams = payload.get("streams", [])
        duration = float(media_format.get("duration", 0))
        format_names = str(media_format.get("format_name", "")).split(",")
        audio_streams = [
            stream
            for stream in streams
            if isinstance(stream, dict)
            and stream.get("codec_type") == "audio"
            and stream.get("codec_name") == "mp3"
        ]
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError) as exc:
        raise MediaExtractionError("FFprobe could not validate the converted audio.") from exc

    if (
        not isinstance(streams, list)
        or "mp3" not in format_names
        or not audio_streams
        or not math.isfinite(duration)
        or duration <= 0
        or duration > max_duration_seconds
    ):
        raise MediaExtractionError(
            "The converted file is not a valid MP3 within configured limits."
        )

    return int(round(duration)), size_bytes


def extract_mp3(
    *,
    recording: dict,
    work_dir: Path,
    settings,
    cancelled: Callable[[], bool],
) -> tuple[Path, int, int]:
    video_id = recording.get("video_id")
    source_url = recording.get("ytmusic_url")
    accepted_url = validate_ytmusic_source(video_id, source_url)

    source_template = work_dir / "source.%(ext)s"
    log_path = work_dir / "extractor.log"
    download_command = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--format",
        "bestaudio/best",
        "--max-downloads",
        "1",
        "--max-filesize",
        str(settings.max_audio_download_bytes),
        "--socket-timeout",
        str(settings.yt_dlp_socket_timeout_seconds),
        "--retries",
        "2",
        "--fragment-retries",
        "2",
        "--no-progress",
        "--no-warnings",
        "--output",
        str(source_template),
        "--js-runtimes",
        "node",
        accepted_url,
    ]
    _run_process(
        download_command,
        cwd=work_dir,
        log_path=log_path,
        timeout_seconds=settings.media_process_timeout_seconds,
        grace_seconds=settings.media_process_termination_grace_seconds,
        cancelled=cancelled,
    )

    sources = [
        path
        for path in work_dir.glob("source.*")
        if path.is_file() and not path.name.endswith((".part", ".ytdl"))
    ]
    if len(sources) != 1 or sources[0].stat().st_size <= 0:
        raise MediaExtractionError("The media provider returned no usable audio stream.")
    if sources[0].stat().st_size > settings.max_audio_download_bytes:
        raise MediaExtractionError("The source audio exceeds the configured download limit.")

    output_path = work_dir / "output.mp3"
    convert_command = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(sources[0]),
        "-map",
        "0:a:0",
        "-vn",
        "-codec:a",
        "libmp3lame",
        "-q:a",
        "2",
        "-map_metadata",
        "-1",
        str(output_path),
    ]
    _run_process(
        convert_command,
        cwd=work_dir,
        log_path=work_dir / "ffmpeg.log",
        timeout_seconds=settings.media_process_timeout_seconds,
        grace_seconds=settings.media_process_termination_grace_seconds,
        cancelled=cancelled,
    )

    duration, size_bytes = inspect_mp3(
        output_path,
        max_duration_seconds=settings.max_audio_duration_seconds,
        max_output_bytes=settings.max_audio_output_bytes,
    )
    if cancelled():
        raise MediaExtractionCancelled
    return output_path, duration, size_bytes
