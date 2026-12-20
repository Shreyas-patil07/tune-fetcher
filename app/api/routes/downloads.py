import asyncio
import hashlib
import json
import math
import re
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi import Path as APIPath
from fastapi.responses import FileResponse, RedirectResponse

from app.core.auth import require_service_token
from app.schemas.downloads import (
    DownloadAccepted,
    DownloadCreateRequest,
    DownloadStatusResponse,
)
from app.services.artifact_storage import ArtifactNotFound, ArtifactStorageError
from app.services.download_jobs import (
    DownloadJobStore,
    DownloadJobStoreError,
    IdempotencyConflict,
    IdempotencyPending,
)
from app.services.download_queue import DownloadQueueError, DownloadQueueFull
from app.services.music_resolver import (
    MusicResolver,
    RecordingIdentityNeedsConfirmation,
    RecordingIdentityRejected,
    RecordingNotMatched,
    YouTubeMusicLinkUnavailable,
)
from app.services.ommr_client import (
    OMMRError,
    OMMRNotConfigured,
    OMMRProtocolError,
    OMMRUnavailable,
)
from app.services.search_service import SearchReferenceStore, SearchReferenceStoreError

router = APIRouter(
    prefix="/v1/downloads",
    tags=["downloads"],
    dependencies=[Depends(require_service_token)],
)
JOB_ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")
IDEMPOTENCY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _error(status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
    )


def _job_store(request: Request) -> DownloadJobStore:
    redis = request.app.state.redis
    if redis is None:
        raise _error(503, "redis_unavailable", "The download service is not ready.")
    return DownloadJobStore(redis, request.app.state.settings.job_metadata_ttl_seconds)


async def _get_job(request: Request, job_id: str) -> dict:
    try:
        job = await _job_store(request).get(job_id)
    except DownloadJobStoreError as exc:
        raise _error(
            503, "job_store_unavailable", "Download status is temporarily unavailable."
        ) from exc
    if job is None:
        raise _error(404, "job_not_found", "The download job was not found or has expired.")
    return job


def _status_response(job: dict) -> DownloadStatusResponse:
    return DownloadStatusResponse.model_validate(job)


@router.post("", response_model=DownloadAccepted, status_code=status.HTTP_202_ACCEPTED)
async def create_download(
    body: DownloadCreateRequest,
    request: Request,
    idempotency_key: str | None = Header(
        default=None,
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
    ),
) -> DownloadAccepted:
    if idempotency_key and not IDEMPOTENCY_PATTERN.fullmatch(idempotency_key):
        raise _error(400, "invalid_idempotency_key", "The Idempotency-Key header is invalid.")

    settings = request.app.state.settings
    redis = request.app.state.redis
    queue = request.app.state.download_queue
    if redis is None:
        raise _error(503, "redis_unavailable", "The download service is not ready.")
    if queue is None:
        raise _error(503, "queue_unavailable", "The download queue is not configured.")

    try:
        candidate = await SearchReferenceStore(
            redis,
            settings.search_result_ttl_seconds,
        ).get(body.result_id)
    except SearchReferenceStoreError as exc:
        raise _error(
            503, "search_reference_store_unavailable", "The selected result could not be loaded."
        ) from exc

    if candidate is None:
        raise _error(
            404, "result_reference_expired", "The selected search result has expired. Search again."
        )

    resolver = MusicResolver(request.app.state.ommr_client, settings.ommr_search_sources)
    try:
        recording = await resolver.resolve_candidate(
            candidate,
            confirm_probable=body.confirm_probable,
        )
    except RecordingNotMatched as exc:
        raise _error(
            409, "recording_not_matched", "OMMR could not match the selected recording."
        ) from exc
    except RecordingIdentityNeedsConfirmation as exc:
        raise _error(
            409,
            "recording_confirmation_required",
            "OMMR returned a probable match. Confirm the match before downloading.",
        ) from exc
    except RecordingIdentityRejected as exc:
        raise _error(
            422, "recording_identity_rejected", "OMMR did not accept this recording identity."
        ) from exc
    except YouTubeMusicLinkUnavailable as exc:
        raise _error(
            422, "ytmusic_link_unavailable", "OMMR did not provide an accepted YouTube Music link."
        ) from exc
    except OMMRNotConfigured as exc:
        raise _error(
            503, "ommr_not_configured", "The music metadata service is not configured."
        ) from exc
    except (OMMRUnavailable, OMMRProtocolError, OMMRError) as exc:
        raise _error(
            502, "ommr_unavailable", "Recording resolution is temporarily unavailable."
        ) from exc

    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    job_id = uuid.uuid4().hex
    job = {
        "job_id": job_id,
        "result_id": body.result_id,
        "status": "queued",
        "progress": None,
        "created_at": now,
        "updated_at": now,
        "started_at": None,
        "completed_at": None,
        "artifact": None,
        "artifact_key": None,
        "file_url": None,
        "error": None,
    }
    fingerprint = hashlib.sha256(
        json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()

    store = _job_store(request)
    try:
        created, existing = await store.create(job, idempotency_key, fingerprint)
    except IdempotencyConflict as exc:
        raise _error(
            409,
            "idempotency_key_reused",
            "This Idempotency-Key was already used with a different request.",
        ) from exc
    except IdempotencyPending as exc:
        raise _error(
            503,
            "idempotent_request_pending",
            "The original request is still being created. Retry with the same Idempotency-Key.",
        ) from exc
    except DownloadJobStoreError as exc:
        raise _error(
            503, "job_store_unavailable", "The download job could not be created."
        ) from exc

    if not created:
        return DownloadAccepted(
            job_id=existing["job_id"],
            status=existing["status"],
            status_url=f"/v1/downloads/{existing['job_id']}",
        )

    try:
        await queue.enqueue(job_id, recording.model_dump(mode="json"))
    except DownloadQueueFull as exc:
        await store.update(
            job_id,
            {
                "status": "failed",
                "completed_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "error": {
                    "code": "queue_full",
                    "message": "The download queue is full. Try again later.",
                },
            },
        )
        raise _error(503, "queue_full", "The download queue is full. Try again later.") from exc
    except DownloadQueueError as exc:
        await store.update(
            job_id,
            {
                "status": "failed",
                "completed_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "error": {
                    "code": "queue_unavailable",
                    "message": "The download queue is temporarily unavailable.",
                },
            },
        )
        raise _error(
            503, "queue_unavailable", "The download queue is temporarily unavailable."
        ) from exc

    return DownloadAccepted(
        job_id=job_id,
        status="queued",
        status_url=f"/v1/downloads/{job_id}",
    )


@router.get("/{job_id}", response_model=DownloadStatusResponse)
async def get_download_status(
    request: Request,
    job_id: str = APIPath(pattern=JOB_ID_PATTERN.pattern),
) -> DownloadStatusResponse:
    return _status_response(await _get_job(request, job_id))


@router.delete(
    "/{job_id}", response_model=DownloadStatusResponse, status_code=status.HTTP_202_ACCEPTED
)
async def cancel_download(
    request: Request,
    job_id: str = APIPath(pattern=JOB_ID_PATTERN.pattern),
) -> DownloadStatusResponse:
    job = await _get_job(request, job_id)
    if job["status"] in {"completed", "failed", "cancelled"}:
        raise _error(409, "job_already_terminal", "A terminal download job cannot be cancelled.")

    store = _job_store(request)
    try:
        await store.request_cancel(job_id)
    except DownloadJobStoreError as exc:
        raise _error(503, "job_store_unavailable", "Cancellation could not be requested.") from exc

    queue = request.app.state.download_queue
    if job["status"] == "queued":
        if queue is not None:
            await queue.cancel(job_id)
        updated = await store.update(
            job_id,
            {
                "status": "cancelled",
                "completed_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            },
        )
        return _status_response(updated or job)

    return _status_response(job)


@router.get("/{job_id}/file")
async def download_file(
    request: Request,
    job_id: str = APIPath(pattern=JOB_ID_PATTERN.pattern),
):
    job = await _get_job(request, job_id)
    if job["status"] != "completed" or not isinstance(job.get("artifact"), dict):
        raise _error(409, "file_not_ready", "The audio file is not ready yet.")

    try:
        expires_at = datetime.fromisoformat(job["artifact"]["expires_at"].replace("Z", "+00:00"))
    except (KeyError, AttributeError, TypeError, ValueError) as exc:
        raise _error(410, "artifact_expired", "The temporary audio file has expired.") from exc
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    remaining_seconds = math.ceil((expires_at - datetime.now(UTC)).total_seconds())
    if remaining_seconds <= 0:
        raise _error(410, "artifact_expired", "The temporary audio file has expired.")

    artifact_key = job.get("artifact_key")
    if not isinstance(artifact_key, str) or not artifact_key:
        raise _error(
            410, "artifact_unavailable", "The temporary audio file is no longer available."
        )

    storage = request.app.state.artifact_storage
    if storage.is_remote:
        expires_in = min(
            request.app.state.settings.artifact_download_url_ttl_seconds,
            remaining_seconds,
        )
        try:
            signed_url = await asyncio.to_thread(
                storage.create_download_url,
                artifact_key,
                f"{job_id}.mp3",
                expires_in,
            )
        except ArtifactNotFound as exc:
            raise _error(
                410, "artifact_unavailable", "The temporary audio file is no longer available."
            ) from exc
        except ArtifactStorageError as exc:
            raise _error(
                503, "artifact_storage_unavailable", "The audio file is temporarily unavailable."
            ) from exc

        if not signed_url:
            raise _error(
                503, "artifact_storage_unavailable", "The audio file is temporarily unavailable."
            )
        return RedirectResponse(
            signed_url,
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={
                "Cache-Control": "private, no-store",
                "Referrer-Policy": "no-referrer",
            },
        )

    try:
        artifact_path = storage.local_path(artifact_key)
    except ArtifactNotFound as exc:
        raise _error(
            410, "artifact_unavailable", "The temporary audio file is no longer available."
        ) from exc
    except ArtifactStorageError as exc:
        raise _error(
            503, "artifact_storage_unavailable", "The audio file is temporarily unavailable."
        ) from exc

    return FileResponse(
        artifact_path,
        media_type="audio/mpeg",
        filename=f"{job_id}.mp3",
        headers={"Cache-Control": "private, no-store"},
    )
