import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app


class FakeRedis:
    def __init__(self, available: bool = True) -> None:
        self.available = available
        self.values: dict[str, str] = {}
        self.expiries: dict[str, int] = {}

    async def ping(self) -> bool:
        if not self.available:
            raise ConnectionError("Redis unavailable")
        return True

    async def set(self, name: str, value: str, ex: int | None = None, nx: bool = False):
        if not self.available:
            raise ConnectionError("Redis unavailable")
        if nx and name in self.values:
            return False
        self.values[name] = value
        if ex is not None:
            self.expiries[name] = ex
        return True

    async def get(self, name: str):
        if not self.available:
            raise ConnectionError("Redis unavailable")
        return self.values.get(name)

    async def delete(self, name: str):
        self.values.pop(name, None)
        self.expiries.pop(name, None)
        return 1

    async def aclose(self) -> None:
        return None


class FakeDownloadQueue:
    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}
        self.cancelled: list[str] = []
        self.raise_on_enqueue: Exception | None = None

    async def enqueue(self, job_id: str, recording: dict) -> None:
        if self.raise_on_enqueue:
            raise self.raise_on_enqueue
        self.jobs[job_id] = recording

    async def cancel(self, job_id: str) -> bool:
        self.cancelled.append(job_id)
        return True


class FakeMetadataResolver:
    def __init__(self, search_payload=None) -> None:
        self.search_payload = search_payload or {
            "query": "Alfaaz",
            "page": 1,
            "limit": 10,
            "total": 1,
            "results": [
                {
                    "canonical_id": "tf_track_abcdefghijk",
                    "title": "Alfaaz",
                    "artists": [{"name": "Artist Name", "role": "main"}],
                    "album": "Example Album",
                    "duration_ms": 210000,
                    "images": [
                        {"url": "https://images.example/cover.jpg", "width": 600, "height": 600}
                    ],
                    "available_on": ["applemusic", "ytmusic"],
                    "source_ids": {"ytmusic": "abcdefghijk", "applemusic": "12345"},
                    "video_id": "abcdefghijk",
                    "ytmusic_url": "https://music.youtube.com/watch?v=abcdefghijk",
                    "identity_status": "strong",
                }
            ],
        }
        self.search_calls = []

    async def search(self, query: str, page: int, limit: int):
        self.search_calls.append({"query": query, "page": page, "limit": limit})
        return self.search_payload

    async def aclose(self) -> None:
        return None


class FakeAudioProvider:
    def __init__(self, payload=None, error=None) -> None:
        self.payload = payload or {
            "query": "Eine kleine Nachtmusik",
            "total": 1,
            "results": [
                {
                    "id": "commons-audio-1",
                    "title": "Eine kleine Nachtmusik",
                    "creator": "Wolfgang Amadeus Mozart",
                    "creator_url": "https://en.wikipedia.org/wiki/Wolfgang_Amadeus_Mozart",
                    "duration_seconds": 180,
                    "size_bytes": 4_200_000,
                    "format": "mp3",
                    "provider": "openverse",
                    "source": "wikimedia_audio",
                    "download_url": "https://upload.wikimedia.org/wikipedia/commons/a/aa/Audio.mp3",
                    "source_page_url": "https://commons.wikimedia.org/wiki/File:Audio.mp3",
                    "license": "pdm",
                    "license_url": "https://creativecommons.org/publicdomain/mark/1.0/",
                    "attribution": "Public domain recording",
                    "rights_status": "catalog_claim_not_independently_verified",
                }
            ],
        }
        self.error = error
        self.calls = []

    async def search(self, query: str, limit: int = 10):
        self.calls.append({"query": query, "limit": limit})
        if self.error:
            raise self.error
        return self.payload

    async def aclose(self) -> None:
        return None


@pytest.fixture
def application():
    settings = Settings(
        app_env="test",
        redis_url=None,
        syncinit_service_token=SecretStr("test-service-token-for-local-tests"),
        music_search_sources="applemusic,ytmusic",
    )
    app = create_app(
        settings,
        metadata_resolver=FakeMetadataResolver(),
        audio_provider=FakeAudioProvider(),
    )
    app.state.redis = FakeRedis()
    app.state.download_queue = FakeDownloadQueue()
    return app


@pytest.fixture
def client(application):
    with TestClient(application) as test_client:
        yield test_client
