import json
from datetime import UTC, datetime

from app.services.artifact_storage import (
    ArtifactStorageError,
    LocalArtifactStorage,
)
from app.services.download_jobs import DownloadJobStore
from app.services.download_queue import DownloadQueueFull

AUTH = {"Authorization": "Bearer test-service-token-for-local-tests"}


def create_result(client):
    response = client.get("/api/search?q=Alfaaz", headers=AUTH)
    assert response.status_code == 200
    return response.json()["data"]["tracks"]["items"][0]["id"]


def create_download(client, result_id, headers=None, **overrides):
    payload = {
        "result_id": result_id,
        "format": "mp3",
        "authorized_use": True,
        **overrides,
    }
    return client.post("/v1/downloads", headers={**AUTH, **(headers or {})}, json=payload)


def create_completed_job(application, job_id, artifact_key):
    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    record = {
        "job_id": job_id,
        "status": "completed",
        "progress": None,
        "created_at": now,
        "updated_at": now,
        "started_at": now,
        "completed_at": now,
        "artifact": {
            "format": "mp3",
            "content_type": "audio/mpeg",
            "size_bytes": 14,
            "duration_seconds": 12,
            "expires_at": "2099-01-01T00:00:00Z",
        },
        "artifact_key": artifact_key,
        "file_url": f"/v1/downloads/{job_id}/file",
        "error": None,
    }
    application.state.redis.values[f"{DownloadJobStore.JOB_KEY_PREFIX}{job_id}"] = json.dumps(
        record
    )


def test_create_download_resolves_before_enqueueing(client, application):
    result_id = create_result(client)

    response = create_download(client, result_id)

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["status_url"] == f"/v1/downloads/{body['job_id']}"
    assert body["job_id"] in application.state.download_queue.jobs
    recording = application.state.download_queue.jobs[body["job_id"]]
    assert recording["title"] == "Alfaaz"
    assert recording["video_id"] == "abcdefghijk"
    assert recording["identity_status"] == "strong"


def test_download_requires_service_authentication(client):
    response = client.post(
        "/v1/downloads",
        json={"result_id": 123, "format": "mp3", "authorized_use": True},
    )

    assert response.status_code == 401


def test_download_requires_authorized_use_attestation(client):
    response = client.post(
        "/v1/downloads",
        headers=AUTH,
        json={"result_id": 123, "format": "mp3"},
    )

    assert response.status_code == 400


def test_download_rejects_expired_search_result(client):
    response = create_download(client, 1234567890123)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "result_reference_expired"


def test_probable_identity_requires_confirmation(client, application):
    result_id = create_result(client)
    reference_key = f"tune-fetcher:search-result:{result_id}"
    candidate = json.loads(application.state.redis.values[reference_key])
    candidate["identity_status"] = "probable"
    application.state.redis.values[reference_key] = json.dumps(candidate)

    rejected = create_download(client, result_id)
    accepted = create_download(client, result_id, confirm_probable=True)

    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "recording_confirmation_required"
    assert accepted.status_code == 202
    assert len(application.state.download_queue.jobs) == 1


def test_idempotency_key_prevents_duplicate_jobs(client, application):
    result_id = create_result(client)
    headers = {"Idempotency-Key": "syncinit-import-001"}

    first = create_download(client, result_id, headers)
    retry = create_download(client, result_id, headers)

    assert first.status_code == 202
    assert retry.status_code == 202
    assert first.json()["job_id"] == retry.json()["job_id"]
    assert len(application.state.download_queue.jobs) == 1


def test_idempotency_key_cannot_be_reused_for_different_payload(client):
    result_id = create_result(client)
    headers = {"Idempotency-Key": "syncinit-import-002"}

    first = create_download(client, result_id, headers)
    retry = create_download(client, result_id, headers, confirm_probable=True)

    assert first.status_code == 202
    assert retry.status_code == 409
    assert retry.json()["error"]["code"] == "idempotency_key_reused"


def test_download_status_and_queued_cancellation(client, application):
    result_id = create_result(client)
    created = create_download(client, result_id)
    job_id = created.json()["job_id"]

    status_response = client.get(f"/v1/downloads/{job_id}", headers=AUTH)
    cancelled = client.delete(f"/v1/downloads/{job_id}", headers=AUTH)

    assert status_response.status_code == 200
    assert status_response.json()["status"] == "queued"
    assert cancelled.status_code == 202
    assert cancelled.json()["status"] == "cancelled"
    assert job_id in application.state.download_queue.cancelled


def test_terminal_job_cannot_be_cancelled(client, application):
    result_id = create_result(client)
    job_id = create_download(client, result_id).json()["job_id"]
    key = f"{DownloadJobStore.JOB_KEY_PREFIX}{job_id}"
    record = json.loads(application.state.redis.values[key])
    record["status"] = "completed"
    application.state.redis.values[key] = json.dumps(record)

    response = client.delete(f"/v1/downloads/{job_id}", headers=AUTH)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "job_already_terminal"


def test_file_route_streams_unexpired_local_mp3(client, application, tmp_path):
    job_id = "a" * 32
    source = tmp_path / "source.mp3"
    source.write_bytes(b"ID3-test-audio")
    storage = LocalArtifactStorage(tmp_path / "storage")
    storage.store_file(source, f"artifacts/{job_id}.mp3", "audio/mpeg")
    application.state.artifact_storage = storage
    create_completed_job(application, job_id, f"artifacts/{job_id}.mp3")

    response = client.get(f"/v1/downloads/{job_id}/file", headers=AUTH)

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/mpeg"
    assert response.content == b"ID3-test-audio"
    assert response.headers["cache-control"] == "private, no-store"


def test_file_route_redirects_to_short_lived_private_r2_url(client, application):
    class FakeRemoteStorage:
        is_remote = True

        def __init__(self):
            self.calls = []

        def create_download_url(self, key, filename, expires_in):
            self.calls.append((key, filename, expires_in))
            return "https://account.r2.example/signed-object"

    job_id = "b" * 32
    artifact_key = f"artifacts/{job_id}.mp3"
    storage = FakeRemoteStorage()
    application.state.artifact_storage = storage
    create_completed_job(application, job_id, artifact_key)

    response = client.get(
        f"/v1/downloads/{job_id}/file",
        headers=AUTH,
        follow_redirects=False,
    )

    assert response.status_code == 307
    assert response.headers["location"] == "https://account.r2.example/signed-object"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert storage.calls == [(artifact_key, f"{job_id}.mp3", 60)]


def test_file_route_returns_service_unavailable_when_r2_signing_fails(client, application):
    class UnavailableRemoteStorage:
        is_remote = True

        def create_download_url(self, key, filename, expires_in):
            raise ArtifactStorageError("private upstream diagnostics")

    job_id = "c" * 32
    application.state.artifact_storage = UnavailableRemoteStorage()
    create_completed_job(application, job_id, f"artifacts/{job_id}.mp3")

    response = client.get(f"/v1/downloads/{job_id}/file", headers=AUTH)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "artifact_storage_unavailable"
    assert "private upstream diagnostics" not in response.text


def test_file_route_requires_authentication(client):
    response = client.get(f"/v1/downloads/{'d' * 32}/file")

    assert response.status_code == 401


def test_queue_full_fails_without_running_extraction(client, application):
    result_id = create_result(client)
    application.state.download_queue.raise_on_enqueue = DownloadQueueFull()

    response = create_download(client, result_id)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "queue_full"
