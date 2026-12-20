import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings
from app.main import create_app


class FakeRedis:
    def __init__(self, available: bool = True) -> None:
        self.available = available

    async def ping(self) -> bool:
        if not self.available:
            raise ConnectionError("Redis unavailable")
        return True

    async def aclose(self) -> None:
        return None


@pytest.fixture
def application():
    settings = Settings(
        app_env="test",
        redis_url=None,
        syncinit_service_token=SecretStr("test-service-token-for-local-tests"),
    )
    app = create_app(settings)
    app.state.redis = FakeRedis()
    return app


@pytest.fixture
def client(application):
    with TestClient(application) as test_client:
        yield test_client
