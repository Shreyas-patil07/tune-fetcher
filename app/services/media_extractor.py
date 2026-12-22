import json
import logging
import math
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

logger = logging.getLogger("tune_fetcher.media_extractor")
_URL_PATTERN = re.compile(r"""https?://[^\s"'<>]+""", re.IGNORECASE)
_BEARER_PATTERN = re.compile(r"\bBearer\s+[^\s,;]+", re.IGNORECASE)
_SECRET_PATTERN = re.compile(
    r"\b(authorization|proxy-authorization|cookie|set-cookie|"
    r"token|access_token|refresh_token|api_key|apikey|password|passwd|"
    r"signature|sig|lsig)\s*([=:])\s*([^\s,;]+)",
    re.IGNORECASE,
)
_DIAGNOSTIC_TAIL_BYTES = 16 * 1024
_DIAGNOSTIC_TAIL_LINES = 20
_DIAGNOSTIC_LINE_LIMIT = 1_000
_DIAGNOSTIC_TOTAL_LIMIT = 8_000


class MediaExtractionError(Exception):
    """Raised when a media extraction or validation step fails."""

    def __init__(
        self,
        message: str,
        *,
        stage: str = "validation",
        code: str = "media_extraction_failed",
        tool: str | None = None,
        exit_code: int | None = None,
        diagnostic: str | None = None,
        public_message: str | None = None,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.code = code
        self.tool = tool
        self.exit_code = exit_code
        self.diagnostic = diagnostic
        self.public_message = public_message

    def __str__(self) -> str:
        details = [f"stage={self.stage}", f"code={self.code}"]
        if self.tool:
            details.append(f"tool={self.tool}")
        if self.exit_code is not None:
            details.append(f"exit_code={self.exit_code}")
        message = f"{super().__str__()} ({', '.join(details)})"
        if self.diagnostic:
            message = f"{message}\nDiagnostic tail:\n{self.diagnostic}"
        return message


class MediaExtractionCancelled(Exception):
    """Raised when an extraction job is cancelled."""


def validate_youtube_source(video_id: str, url: str) -> str:
    """Accept only the canonical public YouTube watch URL for the resolved video ID."""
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
        or parsed.hostname != "www.youtube.com"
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


def _classify_yt_dlp_failure(diagnostic: str | None) -> tuple[str, str] | None:
    """Map known YouTube-side access failures to safe, actionable public errors."""
    if not diagnostic:
        return None

    normalized = diagnostic.casefold()
    if "http error 429" in normalized or "too many requests" in normalized:
        return (
            "youtube_rate_limited",
            "YouTube is rate-limiting requests from the hosted worker. Audio conversion did not start. Retry later or use another authorized audio source.",
        )
    if (
        "sign in to confirm you're not a bot" in normalized
        or "login_required" in normalized
    ):
        return (
            "youtube_verification_required",
            "YouTube requires verification for requests from the hosted worker. The job cannot continue anonymously. Retry later or use another authorized audio source.",
        )
    return None


def _sanitize_diagnostic(value: object) -> str:
    text = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)
    text = _BEARER_PATTERN.sub("Bearer [REDACTED]", text)

    def redact_url(match: re.Match[str]) -> str:
        raw = match.group(0)
        suffix = ""
        while raw and raw[-1] in ".,);]}":
            suffix = raw[-1] + suffix
            raw = raw[:-1]
        try:
            parsed = urlsplit(raw)
            hostname = parsed.hostname
            if not parsed.scheme or not hostname:
                return "[URL REDACTED]" + suffix
            authority = f"[{hostname}]" if ":" in hostname else hostname
            if parsed.port:
                authority += f":{parsed.port}"
            redacted = f"{parsed.scheme}://{authority}{parsed.path}"
            if parsed.query or parsed.fragment:
                redacted += "?[REDACTED]"
            return redacted + suffix
        except ValueError:
            return "[URL REDACTED]" + suffix

    text = _URL_PATTERN.sub(redact_url, text)
    text = _SECRET_PATTERN.sub(r"\1\2[REDACTED]", text)
    return text


def _read_diagnostic_tail(log_path: Path) -> str | None:
    try:
        with log_path.open("rb") as log_file:
            log_file.seek(0, os.SEEK_END)
            size = log_file.tell()
            log_file.seek(max(0, size - _DIAGNOSTIC_TAIL_BYTES))
            raw = log_file.read(_DIAGNOSTIC_TAIL_BYTES)
    except OSError:
        return None

    lines = raw.decode("utf-8", errors="replace").splitlines()
    if not lines:
        return None
    sanitized = [
        _sanitize_diagnostic(line)[-_DIAGNOSTIC_LINE_LIMIT:]
        for line in lines[-_DIAGNOSTIC_TAIL_LINES:]
        if line.strip()
    ]
    result = "\n".join(sanitized)
    if len(result) > _DIAGNOSTIC_TOTAL_LIMIT:
        result = result[-_DIAGNOSTIC_TOTAL_LIMIT:]
    return result or None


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
    stage: str,
    tool: str,
    job_id: str,
) -> None:
    started = time.monotonic()
    log_context = {
        "job_id": job_id,
        "media_stage": stage,
        "media_tool": tool,
    }
    logger.info(
        "Media subprocess started: job_id=%s stage=%s tool=%s",
        job_id,
        stage,
        tool,
        extra=log_context,
    )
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
            raise MediaExtractionError(
                "A required media tool could not be started.",
                stage=stage,
                code="process_start_failed",
                tool=tool,
                diagnostic=_sanitize_diagnostic(str(exc)),
            ) from None

        while process.poll() is None:
            if cancelled():
                _terminate_process(process, grace_seconds)
                logger.info(
                    "Media subprocess cancelled: job_id=%s stage=%s tool=%s",
                    job_id,
                    stage,
                    tool,
                    extra=log_context,
                )
                raise MediaExtractionCancelled
            elapsed = time.monotonic() - started
            if elapsed > timeout_seconds:
                _terminate_process(process, grace_seconds)
                diagnostic = _read_diagnostic_tail(log_path)
                raise MediaExtractionError(
                    f"{tool} exceeded the {timeout_seconds}-second processing limit.",
                    stage=stage,
                    code="process_timeout",
                    tool=tool,
                    exit_code=process.returncode,
                    diagnostic=diagnostic,
                )

    elapsed_ms = round((time.monotonic() - started) * 1000)
    if process.returncode != 0:
        diagnostic = _read_diagnostic_tail(log_path)
        logger.error(
            "Media subprocess failed: job_id=%s stage=%s tool=%s exit_code=%s",
            job_id,
            stage,
            tool,
            process.returncode,
            extra={
                **log_context,
                "media_error_code": "subprocess_failed",
                "media_exit_code": process.returncode,
                "media_duration_ms": elapsed_ms,
            },
        )
        classified_failure = (
            _classify_yt_dlp_failure(diagnostic)
            if tool == "yt-dlp"
            else None
        )
        failure_code, public_message = (
            classified_failure
            if classified_failure is not None
            else ("subprocess_failed", None)
        )
        raise MediaExtractionError(
            f"{tool} exited with a non-zero status.",
            stage=stage,
            code=failure_code,
            tool=tool,
            exit_code=process.returncode,
            diagnostic=diagnostic,
            public_message=public_message,
        )

    logger.info(
        "Media subprocess completed: job_id=%s stage=%s tool=%s duration_ms=%s",
        job_id,
        stage,
        tool,
        elapsed_ms,
        extra={**log_context, "media_duration_ms": elapsed_ms},
    )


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
    except subprocess.CalledProcessError as exc:
        diagnostic = _sanitize_diagnostic(exc.stderr or exc.stdout or "")
        raise MediaExtractionError(
            "FFprobe exited with a non-zero status.",
            stage="validation",
            code="ffprobe_failed",
            tool="ffprobe",
            exit_code=exc.returncode,
            diagnostic=diagnostic,
        ) from None
    except subprocess.TimeoutExpired:
        raise MediaExtractionError(
            "FFprobe exceeded its 30-second validation limit.",
            stage="validation",
            code="ffprobe_timeout",
            tool="ffprobe",
        ) from None
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
        raise MediaExtractionError(
            "FFprobe could not validate the converted audio.",
            stage="validation",
            code="ffprobe_invalid_output",
            tool="ffprobe",
        ) from None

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
    job_id: str = "unknown",
) -> tuple[Path, int, int]:
    video_id = recording.get("video_id")
    source_url = recording.get("youtube_url")
    accepted_url = validate_youtube_source(video_id, source_url)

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
        *(["--verbose"] if settings.media_debug_logs else []),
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
        stage="download",
        tool="yt-dlp",
        job_id=job_id,
    )

    sources = [
        path
        for path in work_dir.glob("source.*")
        if path.is_file() and not path.name.endswith((".part", ".ytdl"))
    ]
    if len(sources) != 1 or sources[0].stat().st_size <= 0:
        raise MediaExtractionError(
            "The media provider returned no usable audio stream.",
            stage="download",
            code="source_audio_missing",
            tool="yt-dlp",
        )
    if sources[0].stat().st_size > settings.max_audio_download_bytes:
        raise MediaExtractionError(
            "The source audio exceeds the configured download limit.",
            stage="download",
            code="source_audio_too_large",
            tool="yt-dlp",
        )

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
        stage="convert",
        tool="ffmpeg",
        job_id=job_id,
    )

    duration, size_bytes = inspect_mp3(
        output_path,
        max_duration_seconds=settings.max_audio_duration_seconds,
        max_output_bytes=settings.max_audio_output_bytes,
    )
    if cancelled():
        raise MediaExtractionCancelled
    return output_path, duration, size_bytes
