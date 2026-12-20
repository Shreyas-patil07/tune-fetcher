from app.services.artifact_storage import ArtifactStorageError


def test_liveness_is_independent_of_dependencies(client):
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "tune-fetcher"}


def test_readiness_reports_redis_and_storage_ready(client):
    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "dependencies": {"redis": "ready", "artifact_storage": "ready"},
    }


def test_readiness_fails_when_redis_is_unavailable(client, application):
    application.state.redis.available = False

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "redis_unavailable"


def test_readiness_fails_when_storage_is_unavailable(client, application):
    class UnavailableStorage:
        def check_ready(self):
            raise ArtifactStorageError("private diagnostic")

    application.state.artifact_storage = UnavailableStorage()

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "artifact_storage_unavailable"
    assert "private diagnostic" not in response.text


def test_request_id_is_returned(client):
    response = client.get("/healthz", headers={"X-Request-ID": "test-request-123"})

    assert response.headers["X-Request-ID"] == "test-request-123"


def test_invalid_request_id_is_replaced(client):
    response = client.get("/healthz", headers={"X-Request-ID": "bad id with spaces"})

    assert response.headers["X-Request-ID"] != "bad id with spaces"
