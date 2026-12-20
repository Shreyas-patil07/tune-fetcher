from __future__ import annotations

import json
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from redis import Redis

from app.core.config import get_settings
from app.services.artifact_storage import ArtifactStorage, create_artifact_storage
from app.services.download_jobs import DownloadJobStore

logger = logging.getLogger("tune_fetcher.artifact_cleanup")


def _decode(raw: Any) -> str | None:
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw if isinstance(raw, str) else None


def _utc(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def cleanup_expired_artifacts(
    redis: Any,
    storage: ArtifactStorage,
    settings: Any,
    *,
    now: datetime | None = None,
) -> int:
    """Delete expired objects and old unreferenced objects; return the delete count."""
    current = (now or datetime.now(UTC)).astimezone(UTC)
    prefix = settings.r2_artifact_prefix.rstrip("/") + "/"
    known_keys: set[str] = set()
    removed = 0

    for raw_key in redis.scan_iter(match=f"{DownloadJobStore.JOB_KEY_PREFIX}*"):
        redis_key = _decode(raw_key)
        if redis_key is None:
            continue
        raw_job = _decode(redis.get(redis_key))
        if raw_job is None:
            continue
        try:
            job = json.loads(raw_job)
        except (TypeError, json.JSONDecodeError):
            continue
        if not isinstance(job, dict):
            continue

        artifact_key = job.get("artifact_key")
        if not isinstance(artifact_key, str) or not artifact_key.startswith(prefix):
            continue
        known_keys.add(artifact_key)

        artifact = job.get("artifact")
        expires_at = _utc(artifact.get("expires_at")) if isinstance(artifact, dict) else None
        if expires_at is None or expires_at > current:
            continue

        storage.delete(artifact_key)
        job["artifact_key"] = None
        job["artifact_expired"] = True
        job["updated_at"] = current.isoformat().replace("+00:00", "Z")
        redis.set(
            redis_key,
            json.dumps(job, separators=(",", ":")),
            ex=settings.job_metadata_ttl_seconds,
        )
        known_keys.discard(artifact_key)
        removed += 1

    orphan_cutoff = current - timedelta(
        seconds=settings.artifact_ttl_seconds + settings.artifact_cleanup_orphan_grace_seconds
    )
    for item in storage.list_objects(prefix):
        if (
            item.key.startswith(prefix)
            and item.key not in known_keys
            and item.last_modified <= orphan_cutoff
        ):
            storage.delete(item.key)
            removed += 1

    return removed


def main() -> None:
    settings = get_settings()
    if not settings.redis_url:
        raise RuntimeError("REDIS_URL must be configured for artifact cleanup.")

    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    storage = create_artifact_storage(settings)
    logger.info(
        "Starting artifact cleanup",
        extra={"interval_seconds": settings.artifact_cleanup_interval_seconds},
    )
    try:
        while True:
            try:
                removed = cleanup_expired_artifacts(redis, storage, settings)
                if removed:
                    logger.info("Expired artifacts removed", extra={"removed_count": removed})
            except Exception:
                logger.exception("Artifact cleanup iteration failed")
            time.sleep(settings.artifact_cleanup_interval_seconds)
    except KeyboardInterrupt:
        logger.info("Stopping artifact cleanup")
    finally:
        redis.close()
        close = getattr(storage, "close", None)
        if callable(close):
            close()


if __name__ == "__main__":
    logging.basicConfig(level=get_settings().log_level.upper())
    main()
