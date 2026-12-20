import asyncio

from fastapi import APIRouter, HTTPException, Request, status

from app.services.artifact_storage import ArtifactStorageError

router = APIRouter(tags=["health"])


@router.get("/healthz", summary="Process liveness")
async def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "tune-fetcher"}


@router.get("/readyz", summary="Dependency readiness")
async def readyz(request: Request) -> dict[str, object]:
    redis = request.app.state.redis
    if redis is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "redis_unavailable",
                "message": "The queue service is not available.",
            },
        )

    try:
        await redis.ping()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "redis_unavailable",
                "message": "The queue service is not available.",
            },
        ) from exc

    storage = request.app.state.artifact_storage
    try:
        await asyncio.to_thread(storage.check_ready)
    except ArtifactStorageError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "artifact_storage_unavailable",
                "message": "Artifact storage is not available.",
            },
        ) from exc

    return {
        "status": "ready",
        "dependencies": {"redis": "ready", "artifact_storage": "ready"},
    }
