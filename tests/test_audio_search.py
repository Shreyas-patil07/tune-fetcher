from app.services.audio_providers.openverse import AudioProviderUnavailable

AUTH = {"Authorization": "Bearer test-service-token-for-local-tests"}


def test_audio_search_returns_direct_file_url_and_license_metadata(client, application):
    response = client.get("/api/audio/search?q=Eine+kleine+Nachtmusik", headers=AUTH)

    assert response.status_code == 200
    payload = response.json()
    assert payload["provider"] == "openverse"
    assert payload["query"] == "Eine kleine Nachtmusik"
    assert len(payload["items"]) == 1
    item = payload["items"][0]
    assert item["download_url"].startswith("https://upload.wikimedia.org/")
    assert item["source_page_url"].startswith("https://commons.wikimedia.org/")
    assert item["license"] == "pdm"
    assert item["duration_seconds"] == 180
    assert item["rights_status"] == "catalog_claim_not_independently_verified"
    assert "does not independently verify rights" in payload["notice"]
    assert application.state.audio_provider.calls == [
        {"query": "Eine kleine Nachtmusik", "limit": 10}
    ]


def test_audio_search_requires_service_authentication(client):
    response = client.get("/api/audio/search?q=music")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_audio_search_rejects_blank_query(client):
    response = client.get("/api/audio/search?q=%20%20", headers=AUTH)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "query_required"


def test_audio_search_maps_provider_outage_to_gateway_error(client, application):
    async def fail_search(query: str, limit: int = 10):
        raise AudioProviderUnavailable("internal provider diagnostic")

    application.state.audio_provider.search = fail_search
    response = client.get("/api/audio/search?q=music", headers=AUTH)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "audio_catalog_unavailable"
    assert "internal provider diagnostic" not in response.text
