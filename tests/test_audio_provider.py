import httpx
import pytest

from app.services.audio_providers.openverse import (
    AudioProviderUnavailable,
    OpenverseAudioProvider,
)


def openverse_result(**changes):
    value = {
        "id": "36537842-b067-4ca0-ad67-e00ff2e06b2e",
        "title": "Eine kleine Nachtmusik",
        "creator": "Wolfgang Amadeus Mozart",
        "creator_url": "https://en.wikipedia.org/wiki/Wolfgang_Amadeus_Mozart",
        "duration": 180000,
        "filesize": 4_200_000,
        "filetype": "mp3",
        "provider": "wikimedia",
        "source": "wikimedia",
        "url": "https://upload.wikimedia.org/wikipedia/commons/a/aa/Audio.mp3",
        "foreign_landing_url": "https://commons.wikimedia.org/wiki/File:Audio.mp3",
        "license": "pdm",
        "license_url": "https://creativecommons.org/publicdomain/mark/1.0/",
        "attribution": "Public domain recording",
    }
    value.update(changes)
    return value


@pytest.mark.asyncio
async def test_openverse_search_normalizes_real_response_shape_and_filters_unusable_results():
    requests = []

    async def handler(request: httpx.Request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "result_count": 4,
                "results": [
                    openverse_result(),
                    openverse_result(id="restricted", license="by-nc"),
                    openverse_result(
                        id="untrusted-host",
                        url="https://example.invalid/audio.mp3",
                    ),
                    openverse_result(
                        id="not-mp3",
                        filetype="ogg",
                        url="https://upload.wikimedia.org/audio.ogg",
                    ),
                    openverse_result(
                        id="wrong-source",
                        provider="jamendo",
                        source="jamendo",
                    ),
                ],
            },
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenverseAudioProvider(http_client=http)
    try:
        payload = await provider.search("Eine kleine Nachtmusik", limit=5)
    finally:
        await http.aclose()

    assert len(requests) == 1
    assert requests[0].url.host == "api.openverse.org"
    assert requests[0].url.path == "/v1/audio/"
    assert requests[0].url.params["source"] == "wikimedia_audio"
    assert requests[0].url.params["license"] == "cc0,pdm"
    assert requests[0].url.params["extension"] == "mp3"
    assert requests[0].url.params["category"] == "music"
    assert payload["total"] == 4
    assert len(payload["results"]) == 1
    result = payload["results"][0]
    assert result["download_url"] == "https://upload.wikimedia.org/wikipedia/commons/a/aa/Audio.mp3"
    assert result["license"] == "pdm"
    assert result["duration_ms"] == 180000
    assert result["rights_status"] == "catalog_claim_not_independently_verified"


@pytest.mark.asyncio
async def test_openverse_provider_maps_upstream_errors_to_safe_exception():
    async def handler(request: httpx.Request):
        return httpx.Response(429, text="private rate limit diagnostic")

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenverseAudioProvider(http_client=http)
    try:
        with pytest.raises(AudioProviderUnavailable):
            await provider.search("test")
    finally:
        await http.aclose()
