import hashlib
import json
from typing import Any

from redis.exceptions import RedisError


class DownloadJobStoreError(Exception):
    """Raised when transient job state cannot be read or written."""


class IdempotencyConflict(Exception):
    """Raised when an idempotency key is reused for a different request."""


class IdempotencyPending(Exception):
    """Raised when a concurrent request has reserved a key but not saved its job yet."""


class DownloadJobStore:
    JOB_KEY_PREFIX = "tune-fetcher:download-job:"
    IDEMPOTENCY_KEY_PREFIX = "tune-fetcher:idempotency:"
    CANCEL_KEY_PREFIX = "tune-fetcher:download-cancel:"

    def __init__(self, redis: Any, ttl_seconds: int) -> None:
        self._redis = redis
        self._ttl = ttl_seconds

    @staticmethod
    def _idempotency_key(value: str) -> str:
        digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
        return f"{DownloadJobStore.IDEMPOTENCY_KEY_PREFIX}{digest}"

    async def create(
        self,
        job: dict[str, Any],
        idempotency_key: str | None,
        request_fingerprint: str,
    ) -> tuple[bool, dict[str, Any] | None]:
        job_id = job["job_id"]
        job_key = f"{self.JOB_KEY_PREFIX}{job_id}"
        mapping_key = self._idempotency_key(idempotency_key) if idempotency_key else None
        mapping = json.dumps(
            {"job_id": job_id, "fingerprint": request_fingerprint},
            separators=(",", ":"),
        )

        try:
            if mapping_key:
                reserved = await self._redis.set(mapping_key, mapping, ex=self._ttl, nx=True)
                if not reserved:
                    raw_mapping = await self._redis.get(mapping_key)
                    existing = json.loads(raw_mapping) if raw_mapping else None
                    if not isinstance(existing, dict):
                        raise DownloadJobStoreError("Invalid idempotency record.")
                    if existing.get("fingerprint") != request_fingerprint:
                        raise IdempotencyConflict
                    existing_job_id = existing.get("job_id")
                    if not isinstance(existing_job_id, str):
                        raise DownloadJobStoreError("Invalid idempotency record.")
                    existing_job = await self.get(existing_job_id)
                    if existing_job is None:
                        raise IdempotencyPending
                    return False, existing_job

            stored = await self._redis.set(
                job_key,
                json.dumps(job, separators=(",", ":")),
                ex=self._ttl,
                nx=True,
            )
            if not stored:
                if mapping_key:
                    await self._redis.delete(mapping_key)
                raise DownloadJobStoreError("Could not allocate a unique job reference.")
            return True, job
        except (IdempotencyConflict, IdempotencyPending, DownloadJobStoreError):
            raise
        except (RedisError, Exception) as exc:
            if mapping_key:
                try:
                    await self._redis.delete(mapping_key)
                except Exception:
                    pass
            raise DownloadJobStoreError from exc

    async def get(self, job_id: str) -> dict[str, Any] | None:
        try:
            raw = await self._redis.get(f"{self.JOB_KEY_PREFIX}{job_id}")
            if raw is None:
                return None
            value = json.loads(raw)
        except (RedisError, TypeError, json.JSONDecodeError, Exception) as exc:
            raise DownloadJobStoreError from exc
        return value if isinstance(value, dict) else None

    async def update(self, job_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        current = await self.get(job_id)
        if current is None:
            return None
        current.update(changes)
        try:
            await self._redis.set(
                f"{self.JOB_KEY_PREFIX}{job_id}",
                json.dumps(current, separators=(",", ":")),
                ex=self._ttl,
            )
        except Exception as exc:
            raise DownloadJobStoreError from exc
        return current

    async def request_cancel(self, job_id: str) -> None:
        try:
            await self._redis.set(
                f"{self.CANCEL_KEY_PREFIX}{job_id}",
                "1",
                ex=self._ttl,
            )
        except Exception as exc:
            raise DownloadJobStoreError from exc

    @classmethod
    def cancel_key(cls, job_id: str) -> str:
        return f"{cls.CANCEL_KEY_PREFIX}{job_id}"
