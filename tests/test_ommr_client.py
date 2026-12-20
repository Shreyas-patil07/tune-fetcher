import httpx
import pytest

from app.services.ommr_client import (
    OMMRClient,
    OMMRNotConfigured,
    OMMRProtocolError,
    OMMRUnavailable,
)


@pytest.mark.asyncio
async def test_search_sends_expected_ommr_parameters():
    requests = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"query": "Alfaaz", "results": [], "total": 0})

    client = OMMRClient(
        "https://ommr.test",
        transport=httpx.MockTransport(handler),
    )
    try:
        result = await client.search("Alfaaz", "applemusic,ytmusic", 1, 10)
    finally:
        await client.aclose()

    assert result["total"] == 0
    assert str(requests[0].url) == (
        "https://ommr.test/v1/search?q=Alfaaz&sources=applemusic%2Cytmusic&page=1&limit=10"
    )


@pytest.mark.asyncio
async def test_resolve_sends_artist_title_and_optional_album():
    requests = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"track": None})

    client = OMMRClient("https://ommr.test", transport=httpx.MockTransport(handler))
    try:
        await client.resolve("Artist", "Alfaaz", "Album", "applemusic,ytmusic")
    finally:
        await client.aclose()

    params = dict(requests[0].url.params)
    assert params == {
        "artist": "Artist",
        "title": "Alfaaz",
        "album": "Album",
        "sources": "applemusic,ytmusic",
    }


@pytest.mark.asyncio
async def test_unconfigured_client_fails_closed():
    client = OMMRClient(None)

    with pytest.raises(OMMRNotConfigured):
        await client.search("Alfaaz", "applemusic,ytmusic", 1, 10)


@pytest.mark.asyncio
async def test_ommr_server_error_is_sanitized():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="private upstream diagnostic")

    client = OMMRClient("https://ommr.test", transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(OMMRUnavailable, match="503"):
            await client.search("Alfaaz", "applemusic,ytmusic", 1, 10)
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_invalid_json_is_a_protocol_error():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json")

    client = OMMRClient("https://ommr.test", transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(OMMRProtocolError):
            await client.search("Alfaaz", "applemusic,ytmusic", 1, 10)
    finally:
        await client.aclose()
