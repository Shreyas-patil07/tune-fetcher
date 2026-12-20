import asyncio
import hashlib
import logging
import re
import unicodedata
from difflib import SequenceMatcher
from functools import partial
from typing import Any

import httpx
import requests
from ytmusicapi import YTMusic

logger = logging.getLogger(__name__)

VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_PROVIDER_RESULTS = 50


class MetadataError(Exception):
    """Base exception for the built-in metadata resolver."""


class MetadataUnavailable(MetadataError):
    """Raised when YouTube Music search cannot be completed."""


class MetadataProtocolError(MetadataError):
    """Raised when a metadata provider returns an invalid payload."""


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _duration_seconds(value: Any) -> int | None:
    if isinstance(value, int) and value > 0:
        return value

    if not isinstance(value, str):
        return None

    try:
        parts = [int(part) for part in value.split(":")]
    except ValueError:
        return None

    if not parts or any(part < 0 for part in parts):
        return None

    total = 0
    for part in parts:
        total = total * 60 + part
    return total if total > 0 else None


def _normalized_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    value = re.sub(
        r"\([^)]*\b(?:remaster(?:ed)?|radio edit|single version|album version)\b[^)]*\)",
        " ",
        value,
    )
    value = re.sub(
        r"\[[^]]*\b(?:remaster(?:ed)?|radio edit|single version|album version)\b[^]]*\]",
        " ",
        value,
    )
    value = re.sub(r"\b(?:official audio|official video|lyrics?|visuali[sz]er)\b", " ", value)
    value = "".join(
        character
        if character.isalnum() or unicodedata.category(character).startswith("M")
        else " "
        for character in value
    )
    return " ".join(value.split())


def _similarity(left: str, right: str) -> float:
    left_normalized = _normalized_text(left)
    right_normalized = _normalized_text(right)
    if not left_normalized or not right_normalized:
        return 0.0

    sequence_score = SequenceMatcher(None, left_normalized, right_normalized).ratio()
    left_tokens = set(left_normalized.split())
    right_tokens = set(right_normalized.split())
    token_score = len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
    return max(sequence_score, token_score)


def _yt_artists(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []

    artists: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name"))
        if name and name.casefold() not in seen:
            artists.append({"name": name, "role": "main"})
            seen.add(name.casefold())
    return artists


def _best_apple_match(
    title: str,
    artist_names: list[str],
    duration_ms: int | None,
    apple_results: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    best: dict[str, Any] | None = None
    best_status: str | None = None
    best_score = 0.0

    for candidate in apple_results:
        apple_title = _text(candidate.get("trackName"))
        apple_artist = _text(candidate.get("artistName"))
        if not apple_title or not apple_artist:
            continue

        title_score = _similarity(title, apple_title)
        artist_score = max((_similarity(name, apple_artist) for name in artist_names), default=0.0)
        apple_duration = candidate.get("trackTimeMillis")
        apple_duration = (
            apple_duration if isinstance(apple_duration, int) and apple_duration > 0 else None
        )
        duration_delta = (
            abs(duration_ms - apple_duration)
            if duration_ms is not None and apple_duration is not None
            else None
        )

        if title_score < 0.88 or artist_score < 0.78:
            continue
        if duration_delta is not None and duration_delta > 12_000:
            continue

        duration_score = (
            max(0.0, 1.0 - duration_delta / 12_000) if duration_delta is not None else 0.5
        )
        score = (title_score * 0.5) + (artist_score * 0.35) + (duration_score * 0.15)
        if score <= best_score:
            continue

        strong = (
            title_score >= 0.96
            and artist_score >= 0.94
            and duration_delta is not None
            and duration_delta <= 5_000
        )
        best = candidate
        best_status = "strong" if strong else "probable"
        best_score = score

    return best, best_status


class MusicMetadataResolver:
    """Resolve YouTube Music candidates and cross-check them against Apple catalog metadata."""

    def __init__(
        self,
        sources: str = "applemusic,ytmusic",
        country: str = "IN",
        timeout_seconds: int = 12,
        *,
        ytmusic_client: Any | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        configured_sources = [part.strip().lower() for part in sources.split(",") if part.strip()]
        if not configured_sources or len(set(configured_sources)) != len(configured_sources):
            raise ValueError("MUSIC_SEARCH_SOURCES must be a unique comma-separated source list.")
        if (
            not set(configured_sources).issubset({"applemusic", "ytmusic"})
            or "ytmusic" not in configured_sources
        ):
            raise ValueError(
                "MUSIC_SEARCH_SOURCES must include ytmusic and may include applemusic."
            )
        if not re.fullmatch(r"[A-Z]{2}", country):
            raise ValueError("MUSIC_SEARCH_COUNTRY must be a two-letter uppercase country code.")

        self._sources = configured_sources
        self._country = country
        self._ytmusic_session: requests.Session | None = None
        if ytmusic_client is not None:
            self._ytmusic = ytmusic_client
        else:
            self._ytmusic_session = requests.Session()
            self._ytmusic_session.request = partial(
                self._ytmusic_session.request,
                timeout=(5, timeout_seconds),
            )
            self._ytmusic = YTMusic(requests_session=self._ytmusic_session)
        self._ytmusic_lock = asyncio.Lock()
        self._owns_http_client = http_client is None
        self._http = http_client
        if self._http is None and "applemusic" in self._sources:
            self._http = httpx.AsyncClient(
                timeout=httpx.Timeout(timeout_seconds),
                headers={"accept": "application/json", "user-agent": "TuneFetcher/1.0"},
            )

    async def aclose(self) -> None:
        if self._owns_http_client and self._http is not None:
            await self._http.aclose()
        if self._ytmusic_session is not None:
            self._ytmusic_session.close()

    async def _search_apple(self, query: str) -> list[dict[str, Any]]:
        if "applemusic" not in self._sources or self._http is None:
            return []

        try:
            response = await self._http.get(
                "https://itunes.apple.com/search",
                params={
                    "term": query,
                    "media": "music",
                    "entity": "song",
                    "country": self._country,
                    "limit": MAX_PROVIDER_RESULTS,
                },
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("apple_metadata_search_unavailable: %s", type(exc).__name__)
            return []

        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            logger.warning("apple_metadata_search_invalid_response")
            return []

        return [item for item in payload["results"] if isinstance(item, dict)]

    async def search(
        self,
        query: str,
        page: int,
        limit: int,
    ) -> dict[str, Any]:
        requested = min(page * limit, MAX_PROVIDER_RESULTS)
        try:
            async with self._ytmusic_lock:
                raw_youtube_results = await asyncio.to_thread(
                    self._ytmusic.search,
                    query,
                    filter="songs",
                    limit=requested,
                    ignore_spelling=True,
                )
        except Exception as exc:
            raise MetadataUnavailable("YouTube Music search failed.") from exc

        if not isinstance(raw_youtube_results, list):
            raise MetadataProtocolError("YouTube Music returned an invalid search response.")

        apple_results = await self._search_apple(query) if "applemusic" in self._sources else []
        normalized: list[dict[str, Any]] = []

        for item in raw_youtube_results:
            if not isinstance(item, dict):
                continue

            title = _text(item.get("title"))
            video_id = _text(item.get("videoId"))
            artists = _yt_artists(item.get("artists"))
            if (
                not title
                or not video_id
                or not VIDEO_ID_PATTERN.fullmatch(video_id)
                or not artists
                or item.get("isAvailable") is False
            ):
                continue

            album_value = item.get("album")
            album = _text(album_value.get("name")) if isinstance(album_value, dict) else None
            duration_seconds = _duration_seconds(
                item.get("duration_seconds") or item.get("duration")
            )
            duration_ms = duration_seconds * 1000 if duration_seconds else None
            artist_names = [artist["name"] for artist in artists]
            apple_match, identity_status = _best_apple_match(
                title,
                artist_names,
                duration_ms,
                apple_results,
            )
            available_on = ["ytmusic"]
            source_ids = {"ytmusic": video_id}
            if apple_match is not None:
                available_on.append("applemusic")
                apple_track_id = apple_match.get("trackId")
                if isinstance(apple_track_id, (str, int)):
                    source_ids["applemusic"] = str(apple_track_id)
            else:
                identity_status = "probable"

            thumbnails = item.get("thumbnails")
            images = (
                [
                    image
                    for image in thumbnails
                    if isinstance(image, dict)
                    and isinstance(image.get("url"), str)
                    and image["url"].startswith("https://")
                ]
                if isinstance(thumbnails, list)
                else []
            )

            normalized.append(
                {
                    "canonical_id": (
                        "tf_track_" + hashlib.sha256(video_id.encode()).hexdigest()[:24]
                    ),
                    "title": title,
                    "artists": artists,
                    "album": album,
                    "duration_ms": duration_ms,
                    "images": images,
                    "available_on": available_on,
                    "source_ids": source_ids,
                    "video_id": video_id,
                    "ytmusic_url": f"https://music.youtube.com/watch?v={video_id}",
                    "identity_status": identity_status,
                }
            )

        start = (page - 1) * limit
        return {
            "query": query,
            "page": page,
            "limit": limit,
            "total": len(raw_youtube_results),
            "results": normalized[start : start + limit],
        }
