import asyncio

import pytest

from app.services.download_jobs import (
    DownloadJobStore,
    IdempotencyConflict,
)


class MemoryRedis:
    def __init__(self):
        self.values = {}

    async def set(self, name, value, ex=None, nx=False):
        if nx and name in self.values:
            return False
        self.values[name] = value
        return True

    async def get(self, name):
        return self.values.get(name)

    async def delete(self, name):
        self.values.pop(name, None)
        return 1


def job(job_id):
    return {
        "job_id": job_id,
        "status": "queued",
        "created_at": "2026-12-21T00:00:00Z",
        "updated_at": "2026-12-21T00:00:00Z",
    }


def test_idempotent_create_returns_existing_job():
    async def scenario():
        store = DownloadJobStore(MemoryRedis(), 300)
        created, first = await store.create(job("a" * 32), "client-key", "fingerprint")
        repeated, existing = await store.create(job("b" * 32), "client-key", "fingerprint")

        assert created is True
        assert repeated is False
        assert first["job_id"] == existing["job_id"] == "a" * 32

    asyncio.run(scenario())


def test_idempotency_key_reuse_with_different_payload_is_rejected():
    async def scenario():
        store = DownloadJobStore(MemoryRedis(), 300)
        await store.create(job("a" * 32), "client-key", "first")

        with pytest.raises(IdempotencyConflict):
            await store.create(job("b" * 32), "client-key", "second")

    asyncio.run(scenario())
