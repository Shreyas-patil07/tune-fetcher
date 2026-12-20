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


class FakeOMMR:
    def __init__(self, search_payload=None, resolve_payload=None) -> None:
        self.search_payload = search_payload or {
            "query": "Alfaaz",
            "page": 1,
            "limit": 10,
            "total": 1,
            "results": [
                {
                    "canonical_id": "ommr_track_example",
                    "title": "Alfaaz",
                    "artists": [{"name": "Artist Name", "role": "main"}],
                    "album": "Example Album",
                    "images": [
                        {"url": "https://images.example/cover.jpg", "width": 600, "height": 600}
                    ],
                    "available_on": ["applemusic", "ytmusic"],
                }
            ],
        }
        self.resolve_payload = resolve_payload or {
            "track": {
                "canonical_id": "ommr_track_example",
                "identity_status": "strong",
                "title": "Alfaaz",
                "artists": [{"name": "Artist Name", "role": "main"}],
                "album": {"title": "Example Album"},
                "duration_ms": 210000,
                "ids": {"ytmusic": "abcdefghijk"},
                "extensions": {
                    "platform_links": {
                        "platforms": {
                            "ytmusic": {
                                "id": "abcdefghijk",
                                "id_type": "video_id",
                                "url": "https://music.youtube.com/watch?v=abcdefghijk",
                            },
                            "youtube": {
                                "id": "abcdefghijk",
                                "id_type": "video_id",
                                "url": "https://www.youtube.com/watch?v=abcdefghijk",
                            },
                        }
                    }
                },
            }
        }
        self.search_calls = []
        self.resolve_calls = []

    async def search(self, query: str, sources: str, page: int, limit: int):
        self.search_calls.append({"query": query, "sources": sources, "page": page, "limit": limit})
        return self.search_payload

    async def resolve(self, artist: str, title: str, album: str | None, sources: str):
        self.resolve_calls.append(
            {"artist": artist, "title": title, "album": album, "sources": sources}
        )
        return self.resolve_payload

    async def aclose(self) -> None:
        return None


@pytest.fixture
def application():
    settings = Settings(
        app_env="test",
        redis_url=None,
        syncinit_service_token=SecretStr("test-service-token-for-local-tests"),
        ommr_search_sources="applemusic,ytmusic",
    )
    app = create_app(settings)
    app.state.redis = FakeRedis()
    app.state.ommr_client = FakeOMMR()
    app.state.download_queue = FakeDownloadQueue()
    return app


@pytest.fixture
def client(application):
    with TestClient(application) as test_client:
        yield test_client
