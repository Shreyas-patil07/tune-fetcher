from functools import lru_cache
from typing import Literal

from pydantic import AnyHttpUrl, PositiveInt, SecretStr, field_validator, model_validator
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

    ommr_base_url: AnyHttpUrl | None = None
    ommr_timeout_seconds: PositiveInt = 12
    ommr_search_sources: str = "applemusic,ytmusic"

    search_result_ttl_seconds: PositiveInt = 900
    job_metadata_ttl_seconds: PositiveInt = 7200
    artifact_ttl_seconds: PositiveInt = 3600

    storage_backend: Literal["local", "s3"] = "local"
    local_storage_path: str = "./var/artifacts"

    max_queue_size: PositiveInt = 100
    max_audio_download_bytes: PositiveInt = 100_000_000
    max_audio_output_bytes: PositiveInt = 100_000_000
    max_audio_duration_seconds: PositiveInt = 900
    media_process_timeout_seconds: PositiveInt = 900
    media_process_termination_grace_seconds: PositiveInt = 5
    yt_dlp_socket_timeout_seconds: PositiveInt = 20

    @field_validator("ommr_search_sources")
    @classmethod
    def validate_ommr_sources(cls, value: str) -> str:
        sources = [source.strip() for source in value.split(",") if source.strip()]
        if not sources or len(set(sources)) != len(sources):
            raise ValueError("OMMR_SEARCH_SOURCES must be a unique comma-separated source list.")
        if not set(sources).issubset({"applemusic", "ytmusic"}):
            raise ValueError("Phase 2 supports only applemusic and ytmusic search sources.")
        return ",".join(sources)

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        token = self.syncinit_service_token
        token_value = token.get_secret_value() if token else ""

        if self.app_env == "production" and len(token_value) < 32:
            raise ValueError(
                "SYNCINIT_SERVICE_TOKEN must contain at least 32 characters in production."
            )

        if self.storage_backend == "s3":
            raise ValueError("S3 storage is not configured until Phase 4.")

        if self.max_audio_download_bytes < self.max_audio_output_bytes:
            raise ValueError(
                "MAX_AUDIO_DOWNLOAD_BYTES must be at least MAX_AUDIO_OUTPUT_BYTES."
            )

        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
