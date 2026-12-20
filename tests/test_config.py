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


def test_s3_storage_requires_r2_credentials():
    with pytest.raises(ValidationError, match="R2_ENDPOINT_URL"):
        Settings(app_env="test", redis_url=None, storage_backend="s3")


def test_s3_storage_accepts_valid_r2_configuration():
    settings = Settings(
        app_env="test",
        redis_url=None,
        storage_backend="s3",
        r2_endpoint_url="https://account-id.r2.cloudflarestorage.com",
        r2_bucket="tune-fetcher-audio",
        r2_access_key_id=SecretStr("access-key"),
        r2_secret_access_key=SecretStr("secret-key"),
    )

    assert settings.r2_region == "auto"
    assert settings.r2_artifact_prefix == "artifacts/"


def test_s3_storage_rejects_non_https_endpoint():
    with pytest.raises(ValidationError, match="must use HTTPS"):
        Settings(
            app_env="test",
            redis_url=None,
            storage_backend="s3",
            r2_endpoint_url="http://account-id.r2.cloudflarestorage.com",
            r2_bucket="tune-fetcher-audio",
            r2_access_key_id=SecretStr("access-key"),
            r2_secret_access_key=SecretStr("secret-key"),
        )


@pytest.mark.parametrize("prefix", ["../outside", r"artifacts\private", "/absolute"])
def test_artifact_prefix_rejects_unsafe_paths(prefix):
    with pytest.raises(ValidationError):
        Settings(app_env="test", redis_url=None, r2_artifact_prefix=prefix)



def test_music_search_requires_youtube_music_provider():
    with pytest.raises(ValidationError, match="must include ytmusic"):
        Settings(app_env="test", redis_url=None, music_search_sources="applemusic")


def test_music_search_country_is_normalized_to_uppercase():
    settings = Settings(app_env="test", redis_url=None, music_search_country="in")

    assert settings.music_search_country == "IN"
