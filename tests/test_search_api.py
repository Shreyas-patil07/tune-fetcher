import json

from app.services.ommr_client import OMMRUnavailable
from app.services.search_service import SearchReferenceStore


AUTH = {"Authorization": "Bearer test-service-token-for-local-tests"}


def test_search_returns_syncinit_compatible_items_and_stores_reference(client, application):
    response = client.get("/api/search?q=Alfaaz", headers=AUTH)

    assert response.status_code == 200
    payload = response.json()
    items = payload["data"]["tracks"]["items"]
    assert len(items) == 1

    item = items[0]
    assert item["title"] == "Alfaaz"
    assert item["name"] == "Alfaaz"
    assert item["artist"] == "Artist Name"
    assert item["performer"]["name"] == "Artist Name"
    assert item["album"]["name"] == "Example Album"
    assert isinstance(item["id"], int)
    assert 0 < item["id"] < 9_007_199_254_740_991

    key = f"{SearchReferenceStore.KEY_PREFIX}{item['id']}"
    candidate = json.loads(application.state.redis.values[key])
    assert candidate["title"] == "Alfaaz"
    assert candidate["artist"] == "Artist Name"
    assert application.state.redis.expiries[key] == 900


def test_search_calls_ommr_with_configured_sources(client, application):
    response = client.get("/api/search?q=Alfaaz&offset=20&limit=10", headers=AUTH)

    assert response.status_code == 200
    assert application.state.ommr_client.search_calls[-1] == {
        "query": "Alfaaz",
        "sources": "applemusic,ytmusic",
        "page": 3,
        "limit": 10,
    }


def test_search_rejects_non_page_aligned_offset(client):
    response = client.get("/api/search?q=Alfaaz&offset=5&limit=10", headers=AUTH)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_offset"


def test_search_requires_service_authentication(client):
    response = client.get("/api/search?q=Alfaaz")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_search_returns_empty_items_for_no_matches(client, application):
    application.state.ommr_client.search_payload = {
        "query": "No Such Song",
        "results": [],
        "total": 0,
    }

    response = client.get("/api/search?q=No+Such+Song", headers=AUTH)

    assert response.status_code == 200
    assert response.json()["data"]["tracks"]["items"] == []
    assert response.json()["total"] == 0


def test_search_skips_malformed_results_without_artist(client, application):
    application.state.ommr_client.search_payload = {
        "query": "Alfaaz",
        "results": [
            {"title": "Unattributed candidate", "artists": []},
            {
                "title": "Alfaaz",
                "artists": [{"name": "Artist Name"}],
                "album": "",
                "images": [{"url": "http://invalid-image.example/image.jpg"}],
            },
        ],
        "total": 2,
    }

    response = client.get("/api/search?q=Alfaaz", headers=AUTH)

    assert response.status_code == 200
    items = response.json()["data"]["tracks"]["items"]
    assert len(items) == 1
    assert "image" not in items[0]


def test_search_maps_ommr_outage_to_gateway_error(client, application):
    async def fail_search(**kwargs):
        raise OMMRUnavailable("internal upstream details must not leak")

    application.state.ommr_client.search = fail_search
    response = client.get("/api/search?q=Alfaaz", headers=AUTH)

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "ommr_unavailable"
    assert "internal upstream details" not in response.text


def test_search_fails_when_redis_cannot_store_results(client, application):
    application.state.redis.available = False

    response = client.get("/api/search?q=Alfaaz", headers=AUTH)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "search_reference_store_unavailable"
