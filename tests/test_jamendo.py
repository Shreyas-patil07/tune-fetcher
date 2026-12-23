import logging

import httpx
import pytest

from app.services.audio_providers.jamendo import JamendoAudioProvider
from app.services.audio_providers.openverse import (
    AudioProviderProtocolError,
    AudioProviderUnavailable,
)

AUTH = {"Authorization": "Bearer test-service-token-for-local-tests"}


def track(**overrides):
    return {
        "id": "123",
        "name": "Alfaaz",
        "artist_name": "Example Artist",
        "duration": 150,
        "audio": "https://prod-1.storage.jamendo.com/?trackid=123&format=mp32",
        "license_ccurl": "http://creativecommons.org/licenses/by-nc-nd/3.0/",
        "audiodownload_allowed": True,
        "audiodownload": "https://prod-1.storage.jamendo.com/download/track/123/mp32/",
        **overrides,
    }


@pytest.mark.asyncio
async def test_search_normalization_and_secret_not_logged(caplog):
    def respond(request):
        assert request.url.params["client_id"] == "private-client-id"
        assert request.url.params["namesearch"] == "Alfaaz"
        assert request.url.params["type"] == "single albumtrack"
        assert request.url.params["audiodlformat"] == "mp32"
        return httpx.Response(
            200,
            json={
                "headers": {"status": "success"},
                "results": [
                    track(),
                    track(),
                    track(id="124", audiodownload_allowed=False),
                    track(id="125", audiodownload_allowed="true"),
                    track(id="126", audio="https://invalid.example/audio.mp3"),
                    track(id="127", license_ccurl="https://invalid.example/license"),
                    track(id="128", audio="https://prod-1.storage.jamendo.com/?client_id=secret"),
                ],
            },
        )

    caplog.set_level(logging.INFO, logger="httpx")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        payload = await JamendoAudioProvider("private-client-id", http_client=http).search("Alfaaz")
    assert payload["total"] == 3
    items = payload["results"]
    assert items[0]["duration_ms"] == 150000
    assert items[0]["license_url"] == "https://creativecommons.org/licenses/by-nc-nd/3.0/"
    assert [item["download_allowed"] for item in items] == [True, False, False]
    assert "private-client-id" not in caplog.text
    assert items[0]["download_url"].endswith("/download/track/123/mp32/")
    assert items[1]["download_url"] is None
    assert items[2]["download_url"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "error"),
    [
        ({"headers": {"status": "failed"}, "results": []}, AudioProviderUnavailable),
        ({"headers": {"status": "success"}, "results": {}}, AudioProviderProtocolError),
    ],
)
async def test_upstream_errors(body, error):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    async with httpx.AsyncClient(transport=transport) as http:
        with pytest.raises(error):
            await JamendoAudioProvider("test", http_client=http).search("Love")


def test_jamendo_route_requires_auth_and_configuration(client):
    assert client.get("/api/audio/jamendo/search?q=Love").status_code == 401
    response = client.get("/api/audio/jamendo/search?q=Love", headers=AUTH)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "jamendo_not_configured"


def test_jamendo_route(client, application):
    class FakeProvider:
        async def search(self, query, limit):
            assert query == "Love"
            assert limit == 2
            return {"results": [], "total": 0}

    application.state.jamendo_provider = FakeProvider()
    response = client.get("/api/audio/jamendo/search?q=Love&limit=2", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["provider"] == "jamendo"
    assert response.json()["items"] == []
    assert client.get("/api/audio/jamendo/search?q=%20", headers=AUTH).status_code == 400
    application.state.jamendo_provider = None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "download",
    [
        None,
        "",
        "http://prod-1.storage.jamendo.com/file",
        "https://example.com/file",
        "https://prod-1.storage.jamendo.com/?client_id=secret",
    ],
)
async def test_download_url_fails_closed(download):
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200,
            json={
                "headers": {"status": "success"},
                "results": [track(audiodownload=download)],
            },
        )
    )
    async with httpx.AsyncClient(transport=transport) as http:
        result = await JamendoAudioProvider("test", http_client=http).search("Love")
    assert result["results"][0]["download_url"] is None


@pytest.mark.asyncio
async def test_download_smoke_reads_permitted_file(caplog):
    def respond(request):
        assert request.method == "GET"
        return httpx.Response(200, content=b"ID3example", headers={"content-type": "audio/mpeg"})

    caplog.set_level(logging.INFO, logger="uvicorn.error")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        provider = JamendoAudioProvider("test", http_client=http)
        await provider._download_smoke(track()["audiodownload"])
    assert "status=200 bytes=10 type=audio/mpeg complete=True" in caplog.text


@pytest.mark.asyncio
async def test_download_smoke_rejects_html(caplog):
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            200, content=b"<html>error</html>", headers={"content-type": "text/html"}
        )
    )
    caplog.set_level(logging.INFO, logger="uvicorn.error")
    async with httpx.AsyncClient(transport=transport) as http:
        provider = JamendoAudioProvider("test", http_client=http)
        await provider._download_smoke(track()["audiodownload"])
    assert "failed=not_mp3 type=text/html" in caplog.text
