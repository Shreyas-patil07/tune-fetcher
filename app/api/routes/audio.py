from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.core.auth import require_service_token
from app.services.audio_providers.openverse import (
    AudioProviderProtocolError,
    AudioProviderUnavailable,
)

router = APIRouter(
    prefix="/api/audio",
    tags=["audio discovery"],
    dependencies=[Depends(require_service_token)],
)


@router.get("/search", summary="Search openly licensed downloadable audio")
async def search_audio(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=120)],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> dict[str, Any]:
    query = q.strip()
    if not query:
        raise HTTPException(
            status_code=400,
            detail={"code": "query_required", "message": "Enter a song title to search."},
        )

    provider = request.app.state.audio_provider
    try:
        payload = await provider.search(query, limit=limit)
    except AudioProviderUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "audio_catalog_unavailable",
                "message": "The open audio catalogue is temporarily unavailable.",
            },
        ) from exc
    except AudioProviderProtocolError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "audio_catalog_invalid_response",
                "message": "The open audio catalogue returned an invalid response.",
            },
        ) from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "code": "audio_catalog_invalid_response",
                "message": "The open audio catalogue returned an invalid response.",
            },
        )

    results = payload["results"]
    return {
        "query": query,
        "provider": "openverse",
        "items": results,
        "total": payload.get("total", len(results)),
        "notice": (
            "Results are limited to Wikimedia Commons MP3 files catalogued as CC0 or Public "
            "Domain Mark. Openverse does not independently verify rights; review the source "
            "page and licence before use."
        ),
    }


@router.get("/jamendo/search", summary="Search Jamendo for streamable and downloadable music")
async def search_jamendo(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=120)],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> dict[str, Any]:
    query = q.strip()
    if not query:
        raise HTTPException(
            status_code=400,
            detail={"code": "query_required", "message": "Enter a song title to search."},
        )
    provider = request.app.state.jamendo_provider
    if provider is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "jamendo_not_configured", "message": "Jamendo is not configured."},
        )
    try:
        payload = await provider.search(query, limit=limit)
    except AudioProviderUnavailable as exc:
        raise HTTPException(
            status_code=502,
            detail={"code": "audio_catalog_unavailable", "message": "Jamendo is unavailable."},
        ) from exc
    except AudioProviderProtocolError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "audio_catalog_invalid_response",
                "message": "Jamendo returned an invalid response.",
            },
        ) from exc
    return {
        "query": query,
        "provider": "jamendo",
        "items": payload["results"],
        "total": payload["total"],
        "notice": (
            "Stream directly from Jamendo. Credit artists and review each track's licence. "
            "Download only using the supplied download URL; respect the track licence."
        ),
    }
