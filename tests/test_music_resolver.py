import asyncio

import pytest

from app.services.music_resolver import (
    MusicResolver,
    RecordingIdentityNeedsConfirmation,
    RecordingIdentityRejected,
    RecordingNotMatched,
    YouTubeMusicLinkUnavailable,
    normalize_resolution,
)


def resolve_payload(identity_status="strong", ytmusic_url=None):
    ytmusic_url = ytmusic_url or "https://music.youtube.com/watch?v=abcdefghijk"
    return {
        "track": {
            "canonical_id": "ommr_track_example",
            "identity_status": identity_status,
            "title": "Alfaaz",
            "artists": [{"name": "Artist Name", "role": "main"}],
            "album": {"title": "Example Album"},
            "duration_ms": 210000,
            "ids": {"ytmusic": "abcdefghijk"},
            "extensions": {
                "platform_links": {
                    "platforms": {
                        "ytmusic": {
                            "id": "abcdefghijk",
                            "id_type": "video_id",
                            "url": ytmusic_url,
                        },
                        "youtube": {
                            "id": "abcdefghijk",
                            "id_type": "video_id",
                            "url": "https://www.youtube.com/watch?v=abcdefghijk",
                        },
                    }
                }
            },
        }
    }


class FakeResolverClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    async def resolve(self, **kwargs):
        self.calls.append(kwargs)
        return self.payload


def test_resolution_returns_accepted_ytmusic_link():
    resolved = normalize_resolution(resolve_payload())

    assert resolved.identity_status == "strong"
    assert resolved.video_id == "abcdefghijk"
    assert resolved.ytmusic_url == "https://music.youtube.com/watch?v=abcdefghijk"
    assert resolved.youtube_url == "https://www.youtube.com/watch?v=abcdefghijk"
    assert resolved.requires_confirmation is False


def test_probable_match_requires_explicit_confirmation():
    client = FakeResolverClient(resolve_payload(identity_status="probable"))
    resolver = MusicResolver(client, "applemusic,ytmusic")
    candidate = {"artist": "Artist Name", "title": "Alfaaz", "album": "Example Album"}

    with pytest.raises(RecordingIdentityNeedsConfirmation):
        asyncio.run(resolver.resolve_candidate(candidate))

    assert client.calls == [
        {
            "artist": "Artist Name",
            "title": "Alfaaz",
            "album": "Example Album",
            "sources": "applemusic,ytmusic",
        }
    ]


def test_probable_match_is_returned_after_confirmation():
    resolver = MusicResolver(
        FakeResolverClient(resolve_payload(identity_status="probable")),
        "applemusic,ytmusic",
    )

    result = asyncio.run(
        resolver.resolve_candidate(
            {"artist": "Artist Name", "title": "Alfaaz"},
            confirm_probable=True,
        )
    )

    assert result.identity_status == "probable"
    assert result.requires_confirmation is False


def test_weak_identity_is_rejected():
    with pytest.raises(RecordingIdentityRejected):
        normalize_resolution(resolve_payload(identity_status="weak"))


def test_unresolved_track_is_a_no_match():
    with pytest.raises(RecordingNotMatched):
        normalize_resolution({"track": None})


@pytest.mark.parametrize(
    "url",
    [
        "http://music.youtube.com/watch?v=abcdefghijk",
        "https://youtube.com/watch?v=abcdefghijk",
        "https://music.youtube.com/watch?v=abcdefghijk&list=PL123",
        "https://music.youtube.com/watch?v=zzzzzzzzzzz",
        "https://attacker.example/watch?v=abcdefghijk",
        "https://music.youtube.com.evil.example/watch?v=abcdefghijk",
        "https://user@music.youtube.com/watch?v=abcdefghijk",
        "https://music.youtube.com:443/watch?v=abcdefghijk",
        "https://music.youtube.com/watch?v=abcdefghijk#fragment",
        "https://music.youtube.com/watch?v=abcdefghijk&v=abcdefghijk",
        "https://music.youtube.com:invalid/watch?v=abcdefghijk",
    ],
)
def test_noncanonical_ytmusic_urls_are_rejected(url):
    with pytest.raises(YouTubeMusicLinkUnavailable):
        normalize_resolution(resolve_payload(ytmusic_url=url))


def test_missing_ytmusic_link_is_rejected():
    payload = resolve_payload()
    del payload["track"]["extensions"]["platform_links"]["platforms"]["ytmusic"]

    with pytest.raises(YouTubeMusicLinkUnavailable):
        normalize_resolution(payload)
