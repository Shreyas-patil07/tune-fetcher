import httpx
import pytest

from app.services.metadata_resolver import (
    MetadataUnavailable,
    MusicMetadataResolver,
    _normalized_text,
)


def youtube_result(
    video_id="abcdefghijk",
    title="Alfaaz",
    artist="Artist Name",
    duration_seconds=210,
):
    return {
        "resultType": "song",
        "videoId": video_id,
        "title": title,
        "artists": [{"name": artist, "id": "artist-id"}],
        "album": {"name": "Example Album", "id": "album-id"},
        "duration": "3:30",
        "duration_seconds": duration_seconds,
        "isAvailable": True,
        "thumbnails": [
            {"url": "https://images.example/cover-300.jpg", "width": 300, "height": 300},
            {"url": "https://images.example/cover-600.jpg", "width": 600, "height": 600},
        ],
    }


def apple_result(
    track_id=12345,
    title="Alfaaz",
    artist="Artist Name",
    duration_ms=210000,
):
    return {
        "trackId": track_id,
        "trackName": title,
        "artistName": artist,
        "collectionName": "Example Album",
        "trackTimeMillis": duration_ms,
    }


class FakeYTMusic:
    def __init__(self, results=None, error=None):
        self.results = results if results is not None else [youtube_result()]
        self.error = error
        self.calls = []

    def search(self, query, **kwargs):
        self.calls.append((query, kwargs))
        if self.error:
            raise self.error
        return self.results[: kwargs["limit"]]


@pytest.mark.asyncio
async def test_search_cross_checks_youtube_music_with_apple_metadata():
    requests = []

    async def handler(request: httpx.Request):
        requests.append(request)
        return httpx.Response(200, json={"resultCount": 1, "results": [apple_result()]})

    youtube = FakeYTMusic()
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    resolver = MusicMetadataResolver(
        ytmusic_client=youtube,
        http_client=http,
        sources="applemusic,ytmusic",
        country="IN",
    )
    try:
        payload = await resolver.search("Alfaaz", page=1, limit=10)
    finally:
        await http.aclose()

    assert youtube.calls == [
        ("Alfaaz", {"filter": "songs", "limit": 10, "ignore_spelling": True})
    ]
    assert requests[0].url.host == "itunes.apple.com"
    assert requests[0].url.params["media"] == "music"
    assert requests[0].url.params["entity"] == "song"
    assert requests[0].url.params["country"] == "IN"
    assert payload["total"] == 1

    result = payload["results"][0]
    assert result["identity_status"] == "strong"
    assert result["available_on"] == ["ytmusic", "applemusic"]
    assert result["source_ids"] == {"ytmusic": "abcdefghijk", "applemusic": "12345"}
    assert result["ytmusic_url"] == "https://music.youtube.com/watch?v=abcdefghijk"
    assert result["duration_ms"] == 210000
    assert result["images"][-1]["url"] == "https://images.example/cover-600.jpg"


@pytest.mark.asyncio
async def test_apple_mismatch_keeps_candidate_as_probable():
    async def handler(request: httpx.Request):
        return httpx.Response(
            200,
            json={"resultCount": 1, "results": [apple_result(title="Different Song")]},
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    resolver = MusicMetadataResolver(
        ytmusic_client=FakeYTMusic(),
        http_client=http,
        sources="applemusic,ytmusic",
    )
    try:
        payload = await resolver.search("Alfaaz", page=1, limit=10)
    finally:
        await http.aclose()

    result = payload["results"][0]
    assert result["identity_status"] == "probable"
    assert result["available_on"] == ["ytmusic"]
    assert result["source_ids"] == {"ytmusic": "abcdefghijk"}


@pytest.mark.asyncio
async def test_apple_provider_failure_degrades_to_probable_results():
    async def handler(request: httpx.Request):
        return httpx.Response(503, text="private provider diagnostics")

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    resolver = MusicMetadataResolver(
        ytmusic_client=FakeYTMusic(),
        http_client=http,
        sources="applemusic,ytmusic",
    )
    try:
        payload = await resolver.search("Alfaaz", page=1, limit=10)
    finally:
        await http.aclose()

    assert payload["results"][0]["identity_status"] == "probable"
    assert payload["results"][0]["available_on"] == ["ytmusic"]


@pytest.mark.asyncio
async def test_youtube_music_failure_fails_search():
    resolver = MusicMetadataResolver(
        ytmusic_client=FakeYTMusic(error=RuntimeError("private provider diagnostics")),
        sources="ytmusic",
    )

    with pytest.raises(MetadataUnavailable):
        await resolver.search("Alfaaz", page=1, limit=10)


@pytest.mark.asyncio
async def test_search_filters_invalid_or_unavailable_youtube_candidates():
    results = [
        youtube_result(video_id="invalid"),
        {**youtube_result(video_id="bcdefghijkl"), "isAvailable": False},
        youtube_result(video_id="mnopqrstuvw"),
    ]
    resolver = MusicMetadataResolver(
        ytmusic_client=FakeYTMusic(results=results),
        sources="ytmusic",
    )

    payload = await resolver.search("Alfaaz", page=1, limit=10)

    assert len(payload["results"]) == 1
    assert payload["results"][0]["video_id"] == "mnopqrstuvw"


@pytest.mark.asyncio
async def test_search_paginates_provider_candidates():
    results = [
        youtube_result(video_id="abcdefghijk", title="Song One"),
        youtube_result(video_id="bcdefghijkl", title="Song Two"),
        youtube_result(video_id="mnopqrstuvw", title="Song Three"),
    ]
    youtube = FakeYTMusic(results=results)
    resolver = MusicMetadataResolver(ytmusic_client=youtube, sources="ytmusic")

    payload = await resolver.search("Song", page=2, limit=1)

    assert youtube.calls[0][1]["limit"] == 2
    assert [item["title"] for item in payload["results"]] == ["Song Two"]


def test_resolver_requires_youtube_music_as_a_source():
    with pytest.raises(ValueError, match="must include ytmusic"):
        MusicMetadataResolver(sources="applemusic")



def test_normalized_text_preserves_non_latin_song_titles():
    assert _normalized_text("दिल से") == "दिल से"
    assert _normalized_text("दिल से") == _normalized_text("दिल से")



def test_default_youtube_music_session_has_timeout_and_closes(monkeypatch):
    from app.services import metadata_resolver as module

    captured = {"closed": False, "timeout": None}

    class FakeSession:
        def request(self, *args, **kwargs):
            captured["timeout"] = kwargs.get("timeout")

        def close(self):
            captured["closed"] = True

    class FakeYTMusic:
        def __init__(self, requests_session):
            self.requests_session = requests_session

    monkeypatch.setattr(module.requests, "Session", FakeSession)
    monkeypatch.setattr(module, "YTMusic", FakeYTMusic)

    resolver = MusicMetadataResolver(sources="ytmusic", timeout_seconds=9)
    resolver._ytmusic_session.request("GET", "https://music.youtube.com")

    assert captured["timeout"] == (5, 9)
    assert captured["closed"] is False

    import asyncio

    asyncio.run(resolver.aclose())

    assert captured["closed"] is True
