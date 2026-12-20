from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.core.auth import require_service_token
from app.schemas.music import AlbumSummary, ArtistSummary, SearchResultItem
from app.services.metadata_resolver import (
    MetadataError,
    MetadataProtocolError,
    MetadataUnavailable,
)
from app.services.search_service import (
    SearchReferenceStore,
    SearchReferenceStoreError,
    normalize_search_result,
)

router = APIRouter(
    prefix="/api",
    tags=["music"],
    dependencies=[Depends(require_service_token)],
)


def _service_unavailable(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={"code": code, "message": message},
    )


@router.get("/search", summary="Search supported music metadata providers")
async def search_music(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=120)],
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> dict[str, Any]:
    query = q.strip()
    if not query:
        raise HTTPException(
            status_code=400,
            detail={"code": "query_required", "message": "Enter a music title to search."},
        )

    if offset % limit:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_offset",
                "message": "Offset must be a multiple of the requested limit.",
            },
        )

    redis = request.app.state.redis
    if redis is None:
        raise _service_unavailable("redis_unavailable", "The search service is not ready.")

    settings = request.app.state.settings
    metadata_resolver = request.app.state.metadata_resolver
    page = offset // limit + 1

    try:
        payload = await metadata_resolver.search(
            query=query,
            page=page,
            limit=limit,
        )
    except MetadataUnavailable as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "metadata_unavailable",
                "message": "Music search is temporarily unavailable.",
            },
        ) from exc
    except MetadataProtocolError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "metadata_invalid_response",
                "message": "A music provider returned an invalid response.",
            },
        ) from exc
    except MetadataError as exc:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "metadata_search_failed",
                "message": "Music search could not be completed.",
            },
        ) from exc

    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        raise HTTPException(
            status_code=502,
            detail={
                "code": "metadata_invalid_response",
                "message": "Music search returned an invalid response.",
            },
        )

    store = SearchReferenceStore(redis, settings.search_result_ttl_seconds)
    items: list[dict[str, Any]] = []

    for raw_result in raw_results:
        candidate = normalize_search_result(raw_result)
        if candidate is None:
            continue

        try:
            result_id = await store.save(candidate)
        except SearchReferenceStoreError as exc:
            raise _service_unavailable(
                "search_reference_store_unavailable",
                "Search results could not be stored. Try again.",
            ) from exc

        artist_items = [ArtistSummary.model_validate(artist) for artist in candidate["artists"]]
        first_artist = artist_items[0]
        duration = candidate["duration_ms"]
        item = SearchResultItem(
            id=result_id,
            title=candidate["title"],
            name=candidate["title"],
            performer=first_artist,
            artist=candidate["artist"],
            artists=artist_items,
            album=AlbumSummary(name=candidate["album"]),
            duration=duration,
            image=candidate["image"],
        )
        items.append(item.model_dump(exclude_none=True))

    total = payload.get("total")
    if not isinstance(total, int) or total < 0:
        total = len(raw_results)

    return {
        "data": {"tracks": {"items": items}},
        "query": query,
        "offset": offset,
        "limit": limit,
        "total": total,
    }
