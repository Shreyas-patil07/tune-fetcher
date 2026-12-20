import re
from typing import Any
from urllib.parse import parse_qs, urlparse

from app.schemas.music import ArtistSummary, ResolvedRecording

VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
ACCEPTED_IDENTITY_STATUSES = {"verified", "strong", "probable"}


class RecordingNotMatched(Exception):
    """OMMR found no accepted canonical recording."""


class RecordingIdentityRejected(Exception):
    """OMMR identity status is not acceptable for this workflow."""


class RecordingIdentityNeedsConfirmation(Exception):
    """OMMR returned a probable match that requires explicit confirmation."""


class YouTubeMusicLinkUnavailable(Exception):
    """OMMR did not return a valid accepted YouTube Music link."""


def _artist_summaries(value: Any) -> list[ArtistSummary]:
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


def _validated_ytmusic_link(platform: Any) -> tuple[str, str]:
    if not isinstance(platform, dict):
        raise YouTubeMusicLinkUnavailable

    video_id = platform.get("id")
    raw_url = platform.get("url")
    id_type = platform.get("id_type")
    if (
        not isinstance(video_id, str)
        or not VIDEO_ID_PATTERN.fullmatch(video_id)
        or id_type != "video_id"
    ):
        raise YouTubeMusicLinkUnavailable
    if not isinstance(raw_url, str):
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


def normalize_resolution(payload: dict[str, Any]) -> ResolvedRecording:
    track = payload.get("track")
    if track is None or not isinstance(track, dict):
        raise RecordingNotMatched

    identity_status = track.get("identity_status")
    if not isinstance(identity_status, str) or identity_status not in ACCEPTED_IDENTITY_STATUSES:
        raise RecordingIdentityRejected

    extensions = track.get("extensions")
    platform_links = extensions.get("platform_links") if isinstance(extensions, dict) else None
    platforms = platform_links.get("platforms") if isinstance(platform_links, dict) else None
    video_id, ytmusic_url = _validated_ytmusic_link(
        platforms.get("ytmusic") if isinstance(platforms, dict) else None
    )

    youtube_url: str | None = None
    youtube = platforms.get("youtube") if isinstance(platforms, dict) else None
    if isinstance(youtube, dict):
        candidate = youtube.get("url")
        expected = f"https://www.youtube.com/watch?v={video_id}"
        if candidate == expected:
            youtube_url = expected

    album = track.get("album")
    album_title = album.get("title") if isinstance(album, dict) else None
    duration = track.get("duration_ms")
    isrc = track.get("isrc")
    canonical_id = track.get("canonical_id")
    title = track.get("title")

    if not isinstance(title, str) or not title.strip():
        raise RecordingNotMatched

    return ResolvedRecording(
        canonical_id=canonical_id if isinstance(canonical_id, str) else "",
        identity_status=identity_status,
        title=title.strip(),
        artists=_artist_summaries(track.get("artists")),
        album=album_title if isinstance(album_title, str) and album_title else None,
        duration_ms=duration if isinstance(duration, int) and duration > 0 else None,
        isrc=isrc if isinstance(isrc, str) and isrc else None,
        video_id=video_id,
        ytmusic_url=ytmusic_url,
        youtube_url=youtube_url,
        requires_confirmation=identity_status == "probable",
    )


class MusicResolver:
    def __init__(self, ommr_client: Any, sources: str) -> None:
        self._ommr = ommr_client
        self._sources = sources

    async def resolve_candidate(
        self,
        candidate: dict[str, Any],
        confirm_probable: bool = False,
    ) -> ResolvedRecording:
        artist = candidate.get("artist")
        title = candidate.get("title")
        album = candidate.get("album")

        if not isinstance(artist, str) or not artist.strip():
            raise RecordingNotMatched("The selected result has no artist metadata.")
        if not isinstance(title, str) or not title.strip():
            raise RecordingNotMatched("The selected result has no title metadata.")

        payload = await self._ommr.resolve(
            artist=artist,
            title=title,
            album=album if isinstance(album, str) else None,
            sources=self._sources,
        )
        resolved = normalize_resolution(payload)
        if resolved.requires_confirmation:
            if not confirm_probable:
                raise RecordingIdentityNeedsConfirmation
            return resolved.model_copy(update={"requires_confirmation": False})
        return resolved
