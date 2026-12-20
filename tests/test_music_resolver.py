import pytest

from app.services.music_resolver import (
    MusicResolver,
    RecordingIdentityNeedsConfirmation,
    RecordingIdentityRejected,
    RecordingNotMatched,
    YouTubeMusicLinkUnavailable,
    normalize_resolution,
)
from tests.conftest import FakeOMMR


def test_resolution_returns_accepted_ytmusic_link():
    resolved = normalize_resolution(FakeOMMR().resolve_payload)

    assert resolved.identity_status == "strong"
    assert resolved.video_id == "abcdefghijk"
    assert resolved.ytmusic_url == "https://music.youtube.com/watch?v=abcdefghijk"
    assert resolved.youtube_url == "https://www.youtube.com/watch?v=abcdefghijk"
    assert resolved.requires_confirmation is False


def test_probable_match_requires_explicit_confirmation():
    payload = FakeOMMR().resolve_payload
    payload["track"]["identity_status"] = "probable"

    with pytest.raises(RecordingIdentityNeedsConfirmation):
        normalize_resolution(payload) if False else _resolve_without_confirmation(payload)


def _resolve_without_confirmation(payload):
    class ResolverClient:
        async def resolve(self, **kwargs):
            return payload

    candidate = {"artist": "Artist Name", "title": "Alfaaz", "album": "Example Album"}
    return _run(MusicResolver(ResolverClient(), "applemusic,ytmusic").resolve_candidate(candidate))


def _run(awaitable):
    import asyncio

    return asyncio.run(awaitable)


def test_probable_match_is_returned_after_confirmation():
    payload = FakeOMMR().resolve_payload
    payload["track"]["identity_status"] = "probable"

    class ResolverClient:
        async def resolve(self, **kwargs):
            return payload

    result = _run(
        MusicResolver(ResolverClient(), "applemusic,ytmusic").resolve_candidate(
            {"artist": "Artist Name", "title": "Alfaaz"},
            confirm_probable=True,
        )
    )

    assert result.identity_status == "probable"
    assert result.requires_confirmation is False


def test_weak_identity_is_rejected():
    payload = FakeOMMR().resolve_payload
    payload["track"]["identity_status"] = "weak"

    with pytest.raises(RecordingIdentityRejected):
        normalize_resolution(payload)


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
    ],
)
def test_noncanonical_ytmusic_urls_are_rejected(url):
    payload = FakeOMMR().resolve_payload
    payload["track"]["extensions"]["platform_links"]["platforms"]["ytmusic"]["url"] = url

    with pytest.raises(YouTubeMusicLinkUnavailable):
        normalize_resolution(payload)


def test_missing_ytmusic_link_is_rejected():
    payload = FakeOMMR().resolve_payload
    del payload["track"]["extensions"]["platform_links"]["platforms"]["ytmusic"]

    with pytest.raises(YouTubeMusicLinkUnavailable):
        normalize_resolution(payload)
