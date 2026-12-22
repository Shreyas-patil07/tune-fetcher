import json
import logging
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from redis import Redis

from app.core.config import get_settings
from app.services.artifact_storage import create_artifact_storage
from app.services.download_jobs import DownloadJobStore
from app.services.media_extractor import (
    MediaExtractionCancelled,
    MediaExtractionError,
    extract_mp3,
)

logger = logging.getLogger("tune_fetcher.download_worker")


def _job_key(job_id: str) -> str:
    return f"{DownloadJobStore.JOB_KEY_PREFIX}{job_id}"


def _read_job(redis: Redis, job_id: str) -> dict | None:
    raw = redis.get(_job_key(job_id))
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _update_job(redis: Redis, job_id: str, ttl: int, **changes) -> dict | None:
    value = _read_job(redis, job_id)
    if value is None:
        return None
    value.update(changes)
    value["updated_at"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    redis.set(_job_key(job_id), json.dumps(value, separators=(",", ":")), ex=ttl)
    return value


def _cancelled(redis: Redis, job_id: str) -> bool:
    return bool(redis.exists(DownloadJobStore.cancel_key(job_id)))


def process_download_job(job_id: str, recording: dict) -> None:
    settings = get_settings()
    if not settings.redis_url:
        raise RuntimeError("REDIS_URL must be configured before processing download jobs.")

    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    storage = None
    now = datetime.now(UTC)
    try:
        storage = create_artifact_storage(settings)
        job = _read_job(redis, job_id)
        if not job or job.get("status") != "queued":
            return
        if _cancelled(redis, job_id):
            _update_job(
                redis,
                job_id,
                settings.job_metadata_ttl_seconds,
                status="cancelled",
                completed_at=now.isoformat().replace("+00:00", "Z"),
            )
            return

        _update_job(
            redis,
            job_id,
            settings.job_metadata_ttl_seconds,
            status="running",
            started_at=now.isoformat().replace("+00:00", "Z"),
            progress=None,
        )
        logger.info("Download job started: job_id=%s", job_id, extra={"job_id": job_id})

        storage_root = Path(settings.local_storage_path).resolve()
        storage_root.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory(prefix=f"{job_id}-", dir=storage_root) as temp:
            work_dir = Path(temp)

            def cancellation_requested() -> bool:
                return _cancelled(redis, job_id)

            output_path, duration_seconds, size_bytes = extract_mp3(
                recording=recording,
                work_dir=work_dir,
                settings=settings,
                cancelled=cancellation_requested,
                job_id=job_id,
            )
            if cancellation_requested():
                raise MediaExtractionCancelled
            artifact_key = f"{settings.r2_artifact_prefix}{job_id}.mp3"
            storage.store_file(output_path, artifact_key, "audio/mpeg")

        completed_at = datetime.now(UTC)
        expires_at = completed_at + timedelta(seconds=settings.artifact_ttl_seconds)
        artifact = {
            "format": "mp3",
            "content_type": "audio/mpeg",
            "size_bytes": size_bytes,
            "duration_seconds": duration_seconds,
            "expires_at": expires_at.isoformat().replace("+00:00", "Z"),
        }
        _update_job(
            redis,
            job_id,
            settings.job_metadata_ttl_seconds,
            status="completed",
            completed_at=completed_at.isoformat().replace("+00:00", "Z"),
            artifact=artifact,
            artifact_key=artifact_key,
            file_url=f"/v1/downloads/{job_id}/file",
            error=None,
        )
        logger.info("Download job completed", extra={"job_id": job_id})
    except MediaExtractionCancelled:
        _update_job(
            redis,
            job_id,
            settings.job_metadata_ttl_seconds,
            status="cancelled",
            completed_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        )
        logger.info("Download job cancelled", extra={"job_id": job_id})
    except MediaExtractionError as exc:
        logger.error(
            (
                "Download job failed: job_id=%s stage=%s code=%s tool=%s "
                "exit_code=%s diagnostic_tail=%s"
            ),
            job_id,
            exc.stage,
            exc.code,
            exc.tool,
            exc.exit_code,
            exc.diagnostic or "[no subprocess diagnostics]",
            extra={
                "job_id": job_id,
                "media_stage": exc.stage,
                "media_error_code": exc.code,
                "media_tool": exc.tool,
                "media_exit_code": exc.exit_code,
            },
        )
        public_error_codes = {
            "youtube_rate_limited",
            "youtube_verification_required",
        }
        public_error_code = (
            exc.code if exc.code in public_error_codes else "download_failed"
        )
        _update_job(
            redis,
            job_id,
            settings.job_metadata_ttl_seconds,
            status="failed",
            completed_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            error={
                "code": public_error_code,
                "message": exc.public_message or "Audio processing failed.",
            },
        )
        raise
    except Exception:
        logger.exception(
            "Unexpected download worker failure: job_id=%s",
            job_id,
            extra={"job_id": job_id},
        )
        _update_job(
            redis,
            job_id,
            settings.job_metadata_ttl_seconds,
            status="failed",
            completed_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            error={"code": "download_failed", "message": "Audio processing failed."},
        )
        raise
    finally:
        redis.delete(DownloadJobStore.cancel_key(job_id))
        close = getattr(storage, "close", None)
        if callable(close):
            close()
        redis.close()
