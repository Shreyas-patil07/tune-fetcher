import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings


def test_production_requires_a_long_service_token():
    with pytest.raises(ValidationError):
        Settings(app_env="production", redis_url=None)


def test_production_accepts_a_long_service_token():
    settings = Settings(
        app_env="production",
        redis_url=None,
        syncinit_service_token=SecretStr("x" * 40),
    )

    assert settings.app_env == "production"


def test_s3_storage_is_not_enabled_in_phase_one():
    with pytest.raises(ValidationError):
        Settings(app_env="test", redis_url=None, storage_backend="s3")
