import asyncio
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from redis.asyncio import Redis

from app import __version__
from app.api.routes.audio import router as audio_router
from app.api.routes.downloads import router as downloads_router
from app.api.routes.health import router as health_router
from app.api.routes.music import router as music_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.services.artifact_storage import create_artifact_storage
from app.services.audio_providers.jamendo import JamendoAudioProvider
from app.services.audio_providers.openverse import OpenverseAudioProvider
from app.services.download_queue import RQDownloadQueue
from app.services.metadata_resolver import MusicMetadataResolver

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")


def create_app(
    settings: Settings | None = None,
    *,
    redis_client=None,
    metadata_resolver=None,
    audio_provider=None,
    jamendo_provider=None,
    download_queue=None,
    artifact_storage=None,
) -> FastAPI:
    config = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        redis_client = application.state.redis
        created_client = False
        created_queue = False

        if application.state.metadata_resolver is None:
            application.state.metadata_resolver = MusicMetadataResolver(
                sources=config.music_search_sources,
                country=config.music_search_country,
                timeout_seconds=config.music_search_timeout_seconds,
            )
            application.state.owns_metadata_resolver = True

        if application.state.audio_provider is None:
            token = (
                config.openverse_api_token.get_secret_value()
                if config.openverse_api_token
                else None
            )
            application.state.audio_provider = OpenverseAudioProvider(
                timeout_seconds=config.audio_search_timeout_seconds,
                api_token=token,
            )
            application.state.owns_audio_provider = True

        if redis_client is None and config.redis_url:
            redis_client = Redis.from_url(config.redis_url, decode_responses=True)
            application.state.redis = redis_client
            created_client = True

        if application.state.download_queue is None and config.redis_url:
            application.state.download_queue = RQDownloadQueue(
                config.redis_url,
                max_queue_size=config.max_queue_size,
                job_timeout_seconds=(config.media_process_timeout_seconds * 2) + 60,
            )
            created_queue = True

        if application.state.jamendo_provider is None and config.jamendo_client_id:
            client_id = config.jamendo_client_id.get_secret_value().strip()
            if client_id:
                application.state.jamendo_provider = JamendoAudioProvider(
                    client_id, timeout_seconds=config.audio_search_timeout_seconds
                )
        smoke_task = None
        if config.jamendo_smoke_test and application.state.jamendo_provider is not None:
            smoke_task = asyncio.create_task(application.state.jamendo_provider.smoke_test())

        try:
            yield
        finally:
            if smoke_task is not None:
                smoke_task.cancel()
                with suppress(asyncio.CancelledError):
                    await smoke_task
            if jamendo_provider is None and application.state.jamendo_provider is not None:
                await application.state.jamendo_provider.aclose()
                application.state.jamendo_provider = None
            if created_queue and application.state.download_queue is not None:
                application.state.download_queue.close()
            if created_client and redis_client is not None:
                await redis_client.aclose()
            resolver = application.state.metadata_resolver
            if application.state.owns_metadata_resolver and resolver is not None:
                await resolver.aclose()
            provider = application.state.audio_provider
            if application.state.owns_audio_provider and provider is not None:
                await provider.aclose()
            storage = application.state.artifact_storage
            if application.state.owns_artifact_storage:
                close = getattr(storage, "close", None)
                if callable(close):
                    close()

    application = FastAPI(
        title="Tune Fetcher API",
        description="Music discovery and authorized audio retrieval service.",
        version=__version__,
        lifespan=lifespan,
    )
    application.state.settings = config
    application.state.redis = redis_client
    application.state.download_queue = download_queue
    application.state.metadata_resolver = metadata_resolver
    application.state.owns_metadata_resolver = metadata_resolver is None
    application.state.jamendo_provider = jamendo_provider
    application.state.audio_provider = audio_provider
    application.state.owns_audio_provider = audio_provider is None
    application.state.artifact_storage = artifact_storage or create_artifact_storage(config)
    application.state.owns_artifact_storage = artifact_storage is None

    @application.middleware("http")
    async def request_context(request: Request, call_next):
        candidate = request.headers.get("x-request-id", "")
        request_id = candidate if REQUEST_ID_PATTERN.fullmatch(candidate) else uuid.uuid4().hex
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    register_exception_handlers(application)
    application.include_router(health_router)
    application.include_router(music_router)
    application.include_router(audio_router)
    application.include_router(downloads_router)

    return application


app = create_app()
