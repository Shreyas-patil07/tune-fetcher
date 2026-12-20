import fnmatch
import json
import os
from datetime import UTC, datetime, timedelta

from app.cleanup import cleanup_expired_artifacts
from app.core.config import Settings
from app.services.artifact_storage import LocalArtifactStorage
from app.services.download_jobs import DownloadJobStore


class MemoryRedis:
    def __init__(self):
        self.values = {}

    def scan_iter(self, match):
        for key in list(self.values):
            if fnmatch.fnmatch(key, match):
                yield key

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, ex=None):
        self.values[key] = value
        return True


def make_job(job_id, artifact_key, expires_at):
    return {
        "job_id": job_id,
        "status": "completed",
        "artifact_key": artifact_key,
        "artifact": {"expires_at": expires_at.isoformat().replace("+00:00", "Z")},
    }


def put_artifact(storage, source, key, modified_at=None):
    storage.store_file(source, key, "audio/mpeg")
    if modified_at is not None:
        timestamp = modified_at.timestamp()
        os.utime(storage.local_path(key), (timestamp, timestamp))


def test_cleanup_deletes_expired_and_orphaned_but_preserves_live_artifacts(tmp_path):
    now = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)
    settings = Settings(
        app_env="test",
        redis_url=None,
        local_storage_path=str(tmp_path / "bucket"),
        artifact_ttl_seconds=3600,
        artifact_cleanup_orphan_grace_seconds=60,
    )
    storage = LocalArtifactStorage(settings.local_storage_path)
    source = tmp_path / "source.mp3"
    source.write_bytes(b"audio")
    old = now - timedelta(seconds=3700)

    put_artifact(storage, source, "artifacts/expired.mp3")
    put_artifact(storage, source, "artifacts/active.mp3", old)
    put_artifact(storage, source, "artifacts/orphan-old.mp3", old)
    put_artifact(storage, source, "artifacts/orphan-new.mp3", now)

    redis = MemoryRedis()
    expired_id = "a" * 32
    active_id = "b" * 32
    redis.set(
        f"{DownloadJobStore.JOB_KEY_PREFIX}{expired_id}",
        json.dumps(make_job("expired", "artifacts/expired.mp3", now - timedelta(seconds=1))),
    )
    redis.set(
        f"{DownloadJobStore.JOB_KEY_PREFIX}{active_id}",
        json.dumps(make_job("active", "artifacts/active.mp3", now + timedelta(hours=1))),
    )

    removed = cleanup_expired_artifacts(redis, storage, settings, now=now)

    assert removed == 2
    assert not storage.local_path("artifacts/active.mp3").is_file() is False
    assert not (storage.root / "artifacts" / "expired.mp3").exists()
    assert not (storage.root / "artifacts" / "orphan-old.mp3").exists()
    assert (storage.root / "artifacts" / "orphan-new.mp3").is_file()

    expired_record = json.loads(redis.get(f"{DownloadJobStore.JOB_KEY_PREFIX}{expired_id}"))
    assert expired_record["artifact_key"] is None
    assert expired_record["artifact_expired"] is True


def test_cleanup_ignores_malformed_job_records(tmp_path):
    settings = Settings(app_env="test", redis_url=None, local_storage_path=str(tmp_path))
    storage = LocalArtifactStorage(tmp_path)
    redis = MemoryRedis()
    redis.set(f"{DownloadJobStore.JOB_KEY_PREFIX}{'c' * 32}", "{not-json")

    assert cleanup_expired_artifacts(redis, storage, settings) == 0


