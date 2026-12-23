from functools import lru_cache
from typing import Literal

from pydantic import AnyHttpUrl, Field, PositiveInt, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    log_level: str = "INFO"
    api_port: PositiveInt = 8000

    redis_url: str | None = "redis://localhost:6379/0"
    syncinit_service_token: SecretStr | None = None

    music_search_sources: str = "applemusic,ytmusic"
    music_search_country: str = "IN"
    music_search_timeout_seconds: PositiveInt = 12
    openverse_api_token: SecretStr | None = None
    jamendo_client_id: SecretStr | None = None
    jamendo_smoke_test: bool = False
    audio_search_timeout_seconds: PositiveInt = 12

    search_result_ttl_seconds: PositiveInt = 900
    job_metadata_ttl_seconds: PositiveInt = 7200
    artifact_ttl_seconds: PositiveInt = 3600
    artifact_download_url_ttl_seconds: PositiveInt = Field(default=60, le=900)
    artifact_cleanup_interval_seconds: PositiveInt = 300
    artifact_cleanup_orphan_grace_seconds: PositiveInt = 300

    storage_backend: Literal["local", "s3"] = "local"
    local_storage_path: str = "./var/artifacts"
    r2_endpoint_url: AnyHttpUrl | None = None
    r2_bucket: str | None = None
    r2_access_key_id: SecretStr | None = None
    r2_secret_access_key: SecretStr | None = None
    r2_region: str = "auto"
    r2_artifact_prefix: str = "artifacts/"

    max_queue_size: PositiveInt = 100
    max_audio_download_bytes: PositiveInt = 100_000_000
    max_audio_output_bytes: PositiveInt = 100_000_000
    max_audio_duration_seconds: PositiveInt = 900
    media_process_timeout_seconds: PositiveInt = 900
    media_process_termination_grace_seconds: PositiveInt = 5
    yt_dlp_socket_timeout_seconds: PositiveInt = 20
    media_debug_logs: bool = False

    @field_validator("music_search_sources")
    @classmethod
    def validate_music_search_sources(cls, value: str) -> str:
        sources = [source.strip().lower() for source in value.split(",") if source.strip()]
        if not sources or len(set(sources)) != len(sources):
            raise ValueError("MUSIC_SEARCH_SOURCES must be a unique comma-separated source list.")
        if not set(sources).issubset({"applemusic", "ytmusic"}) or "ytmusic" not in sources:
            raise ValueError(
                "MUSIC_SEARCH_SOURCES must include ytmusic and may include applemusic."
            )
        return ",".join(sources)

    @field_validator("music_search_country")
    @classmethod
    def validate_music_search_country(cls, value: str) -> str:
        country = value.strip().upper()
        if len(country) != 2 or not country.isalpha() or not country.isascii():
            raise ValueError("MUSIC_SEARCH_COUNTRY must be a two-letter country code.")
        return country

    @field_validator("r2_artifact_prefix")
    @classmethod
    def validate_artifact_prefix(cls, value: str) -> str:
        prefix = value.strip()
        if (
            not prefix
            or prefix.startswith("/")
            or chr(92) in prefix
            or any(part in {"", ".", ".."} for part in prefix.rstrip("/").split("/"))
        ):
            raise ValueError("R2_ARTIFACT_PREFIX must be a safe, non-empty object-key prefix.")
        prefix = prefix.rstrip("/")
        if not prefix:
            raise ValueError("R2_ARTIFACT_PREFIX must be a safe, non-empty object-key prefix.")
        return f"{prefix}/"

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        token = self.syncinit_service_token
        token_value = token.get_secret_value() if token else ""

        if self.app_env == "production" and len(token_value) < 32:
            raise ValueError(
                "SYNCINIT_SERVICE_TOKEN must contain at least 32 characters in production."
            )

        if self.storage_backend == "s3":
            if not all(
                (
                    self.r2_endpoint_url,
                    self.r2_bucket,
                    self.r2_access_key_id,
                    self.r2_secret_access_key,
                )
            ):
                raise ValueError(
                    "R2_ENDPOINT_URL, R2_BUCKET, R2_ACCESS_KEY_ID and "
                    "R2_SECRET_ACCESS_KEY are required when STORAGE_BACKEND=s3."
                )
            if not self.r2_endpoint_url or self.r2_endpoint_url.scheme != "https":
                raise ValueError("R2_ENDPOINT_URL must use HTTPS.")
            if not self.r2_bucket or not self.r2_bucket.strip():
                raise ValueError("R2_BUCKET must not be empty.")

        if self.max_audio_download_bytes < self.max_audio_output_bytes:
            raise ValueError("MAX_AUDIO_DOWNLOAD_BYTES must be at least MAX_AUDIO_OUTPUT_BYTES.")

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
