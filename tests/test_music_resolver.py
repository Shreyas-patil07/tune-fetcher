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


def candidate(identity_status="strong", ytmusic_url=None):
    return {
        "canonical_id": "tf_track_abcdefghijk",
        "identity_status": identity_status,
        "title": "Alfaaz",
        "artists": [{"name": "Artist Name", "role": "main"}],
        "album": "Example Album",
        "duration_ms": 210000,
        "source_ids": {"ytmusic": "abcdefghijk", "applemusic": "12345"},
        "video_id": "abcdefghijk",
        "ytmusic_url": ytmusic_url or "https://music.youtube.com/watch?v=abcdefghijk",
    }


def test_resolution_returns_accepted_ytmusic_link():
    resolved = normalize_resolution(candidate())

    assert resolved.identity_status == "strong"
    assert resolved.video_id == "abcdefghijk"
    assert resolved.ytmusic_url == "https://music.youtube.com/watch?v=abcdefghijk"
    assert resolved.youtube_url == "https://www.youtube.com/watch?v=abcdefghijk"
    assert resolved.requires_confirmation is False


def test_probable_match_requires_explicit_confirmation():
    resolver = MusicResolver()

    with pytest.raises(RecordingIdentityNeedsConfirmation):
        asyncio.run(resolver.resolve_candidate(candidate(identity_status="probable")))


def test_probable_match_is_returned_after_confirmation():
    resolver = MusicResolver()

    result = asyncio.run(
        resolver.resolve_candidate(
            candidate(identity_status="probable"),
            confirm_probable=True,
        )
    )

    assert result.identity_status == "probable"
    assert result.requires_confirmation is False


def test_weak_identity_is_rejected():
    with pytest.raises(RecordingIdentityRejected):
        normalize_resolution(candidate(identity_status="weak"))


def test_missing_artist_or_title_is_a_no_match():
    value = candidate()
    value["artists"] = []
    with pytest.raises(RecordingNotMatched):
        normalize_resolution(value)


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
        normalize_resolution(candidate(ytmusic_url=url))


def test_missing_ytmusic_link_is_rejected():
    value = candidate()
    value["ytmusic_url"] = None

    with pytest.raises(YouTubeMusicLinkUnavailable):
        normalize_resolution(value)
