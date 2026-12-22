import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.schemas.music import ArtistSummary, ResolvedRecording

VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
ACCEPTED_IDENTITY_STATUSES = {"strong", "probable"}


class RecordingNotMatched(Exception):
    """The selected search result is incomplete or cannot be resolved."""


class RecordingIdentityRejected(Exception):
    """The candidate does not have an acceptable identity status."""


class RecordingIdentityNeedsConfirmation(Exception):
    """The candidate has only a probable cross-provider match."""


class YouTubeMusicLinkUnavailable(Exception):
    """The selected result does not contain a valid YouTube Music song link."""


def _artists(value: Any) -> list[ArtistSummary]:
    if not isinstance(value, list):
        return []

    artists: list[ArtistSummary] = []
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


def _validated_ytmusic_link(candidate: dict[str, Any]) -> tuple[str, str]:
    video_id = candidate.get("video_id")
    raw_url = candidate.get("ytmusic_url")
    if (
        not isinstance(video_id, str)
        or not VIDEO_ID_PATTERN.fullmatch(video_id)
        or not isinstance(raw_url, str)
    ):
        raise YouTubeMusicLinkUnavailable

    try:
        parsed = urlparse(raw_url)
        query = parse_qs(parsed.query, strict_parsing=True) if parsed.query else {}
        port = parsed.port
    except ValueError as exc:
        raise YouTubeMusicLinkUnavailable from exc

    query_ids = query.get("v", [])
    if (
        parsed.scheme != "https"
        or parsed.hostname != "music.youtube.com"
        or port is not None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path != "/watch"
        or parsed.fragment
        or set(query) != {"v"}
        or len(query_ids) != 1
        or query_ids[0] != video_id
    ):
        raise YouTubeMusicLinkUnavailable

    return video_id, raw_url


def normalize_resolution(candidate: dict[str, Any]) -> ResolvedRecording:
    identity_status = candidate.get("identity_status")
    if not isinstance(identity_status, str) or identity_status not in ACCEPTED_IDENTITY_STATUSES:
        raise RecordingIdentityRejected

    title = candidate.get("title")
    if not isinstance(title, str) or not title.strip():
        raise RecordingNotMatched

    artists = _artists(candidate.get("artists"))
    if not artists:
        raise RecordingNotMatched

    video_id, ytmusic_url = _validated_ytmusic_link(candidate)
    canonical_id = candidate.get("canonical_id")
    duration = candidate.get("duration_ms")
    album = candidate.get("album")
    source_ids = candidate.get("source_ids")
    isrc = source_ids.get("isrc") if isinstance(source_ids, dict) else None

    return ResolvedRecording(
        canonical_id=(
            canonical_id
            if isinstance(canonical_id, str) and canonical_id
            else f"tf_track_{video_id}"
        ),
        identity_status=identity_status,
        title=title.strip(),
        artists=artists,
        album=album if isinstance(album, str) and album else None,
        duration_ms=duration if isinstance(duration, int) and duration > 0 else None,
        isrc=isrc if isinstance(isrc, str) and isrc else None,
        video_id=video_id,
        ytmusic_url=ytmusic_url,
        youtube_url=f"https://www.youtube.com/watch?v={video_id}",
        requires_confirmation=identity_status == "probable",
    )


class MusicResolver:
    async def resolve_candidate(
        self,
        candidate: dict[str, Any],
        confirm_probable: bool = False,
    ) -> ResolvedRecording:
        resolved = normalize_resolution(candidate)
        if resolved.requires_confirmation:
            if not confirm_probable:
                raise RecordingIdentityNeedsConfirmation
            return resolved.model_copy(update={"requires_confirmation": False})
        return resolved
