import json
import re
import secrets
from typing import Any
from urllib.parse import urlparse

from redis.exceptions import RedisError

from app.schemas.music import ArtistSummary

VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")


class SearchReferenceStoreError(Exception):
    """Raised when a search result cannot be stored or retrieved."""


class SearchReferenceStore:
    KEY_PREFIX = "tune-fetcher:search-result:"
    MIN_ID = 1_000_000_000_000
    MAX_ID = 9_000_000_000_000_000

    def __init__(self, redis: Any, ttl_seconds: int) -> None:
        self._redis = redis
        self._ttl = ttl_seconds

    async def save(self, candidate: dict[str, Any]) -> int:
        for _ in range(5):
            result_id = secrets.randbelow(self.MAX_ID - self.MIN_ID) + self.MIN_ID
            key = f"{self.KEY_PREFIX}{result_id}"
            try:
                stored = await self._redis.set(
                    key,
                    json.dumps(candidate, separators=(",", ":")),
                    ex=self._ttl,
                    nx=True,
                )
            except RedisError as exc:
                raise SearchReferenceStoreError from exc
            except Exception as exc:
                raise SearchReferenceStoreError from exc
            if stored:
                return result_id

        raise SearchReferenceStoreError("Could not allocate a unique result reference.")

    async def get(self, result_id: int) -> dict[str, Any] | None:
        try:
            raw = await self._redis.get(f"{self.KEY_PREFIX}{result_id}")
        except Exception as exc:
            raise SearchReferenceStoreError from exc

        if raw is None:
            return None

        try:
            candidate = json.loads(raw)
        except (TypeError, json.JSONDecodeError) as exc:
            raise SearchReferenceStoreError from exc

        return candidate if isinstance(candidate, dict) else None


def _artist_list(value: Any) -> list[ArtistSummary]:
    if not isinstance(value, list):
        return []

    artists = []
    for item in value:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if isinstance(name, str) and name.strip():
            role = item.get("role")
            artists.append(
                ArtistSummary(
                    name=name.strip(),
                    role=role if isinstance(role, str) else None,
                )
            )
    return artists


def _artwork_url(value: Any) -> str | None:
    if not isinstance(value, list):
        return None

    images = [image for image in value if isinstance(image, dict)]

    def image_area(image: dict[str, Any]) -> int:
        try:
            width = max(0, int(image.get("width") or 0))
            height = max(0, int(image.get("height") or 0))
            return width * height
        except (TypeError, ValueError):
            return 0

    images.sort(key=image_area, reverse=True)
    for image in images:
        raw_url = image.get("url")
        if not isinstance(raw_url, str):
            continue
        parsed = urlparse(raw_url)
        if parsed.scheme == "https" and parsed.hostname:
            return raw_url
    return None


def normalize_search_result(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None

    title = value.get("title")
    video_id = value.get("video_id")
    identity_status = value.get("identity_status")
    if (
        not isinstance(title, str)
        or not title.strip()
        or not isinstance(video_id, str)
        or not VIDEO_ID_PATTERN.fullmatch(video_id)
        or not isinstance(identity_status, str)
        or identity_status not in {"strong", "probable"}
    ):
        return None

    artists = _artist_list(value.get("artists"))
    if not artists:
        return None

    artist_names = [artist.name for artist in artists]
    album = value.get("album")
    album = album.strip() if isinstance(album, str) and album.strip() else None
    duration = value.get("duration_ms")
    duration = duration if isinstance(duration, int) and duration > 0 else None
    canonical_id = value.get("canonical_id")
    available_on = value.get("available_on")
    source_ids = value.get("source_ids")

    normalized_source_ids = {}
    if isinstance(source_ids, dict):
        for source in ("ytmusic", "applemusic"):
            provider_id = source_ids.get(source)
            if isinstance(provider_id, (str, int)) and str(provider_id):
                normalized_source_ids[source] = str(provider_id)

    return {
        "canonical_id": canonical_id if isinstance(canonical_id, str) else None,
        "title": title.strip(),
        "artist": ", ".join(artist_names),
        "artists": [artist.model_dump(exclude_none=True) for artist in artists],
        "album": album,
        "duration_ms": duration,
        "image": _artwork_url(value.get("images")),
        "available_on": [source for source in available_on if isinstance(source, str)]
        if isinstance(available_on, list)
        else ["ytmusic"],
        "source_ids": normalized_source_ids,
        "video_id": video_id,
        "ytmusic_url": f"https://music.youtube.com/watch?v={video_id}",
        "identity_status": identity_status,
    }
