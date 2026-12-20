from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.services.artifact_storage import (
    ArtifactNotFound,
    ArtifactStorageError,
    LocalArtifactStorage,
    S3ArtifactStorage,
)


class FakeS3Client:
    def __init__(self):
        self.uploads = []
        self.deletes = []
        self.presign = None
        self.head_error = None

    def upload_file(self, filename, bucket, key, ExtraArgs):
        self.uploads.append((filename, bucket, key, ExtraArgs))

    def head_object(self, **kwargs):
        if self.head_error:
            raise self.head_error
        return {}

    def generate_presigned_url(self, operation, Params, ExpiresIn):
        self.presign = (operation, Params, ExpiresIn)
        return "https://account.r2.example/signed"

    def delete_object(self, **kwargs):
        self.deletes.append(kwargs)

    def head_bucket(self, **kwargs):
        return {}

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return FakePaginator()


class FakePaginator:
    def paginate(self, **kwargs):
        return [
            {
                "Contents": [
                    {
                        "Key": "artifacts/song.mp3",
                        "LastModified": datetime(2026, 12, 20, tzinfo=UTC),
                    }
                ]
            }
        ]


def r2_settings():
    return Settings(
        app_env="test",
        redis_url=None,
        storage_backend="s3",
        r2_endpoint_url="https://account-id.r2.cloudflarestorage.com",
        r2_bucket="tune-fetcher-audio",
        r2_access_key_id=SecretStr("access-key"),
        r2_secret_access_key=SecretStr("secret-key"),
    )


def test_local_storage_atomically_stores_lists_and_deletes_files(tmp_path):
    source = tmp_path / "source.mp3"
    source.write_bytes(b"audio")
    storage = LocalArtifactStorage(tmp_path / "bucket")

    storage.store_file(source, "artifacts/job.mp3", "audio/mpeg")

    assert storage.local_path("artifacts/job.mp3").read_bytes() == b"audio"
    objects = storage.list_objects("artifacts/")
    assert [item.key for item in objects] == ["artifacts/job.mp3"]

    storage.delete("artifacts/job.mp3")
    with pytest.raises(ArtifactNotFound):
        storage.local_path("artifacts/job.mp3")


@pytest.mark.parametrize("key", ["../outside.mp3", "/outside.mp3", r"artifacts\\..\\outside.mp3"])
def test_local_storage_rejects_unsafe_keys(tmp_path, key):
    storage = LocalArtifactStorage(tmp_path / "bucket")

    with pytest.raises(ArtifactStorageError):
        storage.local_path(key)


def test_local_storage_readiness_creates_writable_root(tmp_path):
    storage = LocalArtifactStorage(tmp_path / "new-root")

    storage.check_ready()

    assert storage.root.is_dir()


def test_s3_storage_uploads_and_creates_short_lived_private_url(tmp_path):
    source = tmp_path / "source.mp3"
    source.write_bytes(b"audio")
    client = FakeS3Client()
    storage = S3ArtifactStorage(r2_settings(), client=client)

    storage.store_file(source, "artifacts/job.mp3", "audio/mpeg")
    url = storage.create_download_url("artifacts/job.mp3", "job.mp3", 45)

    assert url == "https://account.r2.example/signed"
    assert client.uploads[0][1:3] == ("tune-fetcher-audio", "artifacts/job.mp3")
    assert client.uploads[0][3]["ContentType"] == "audio/mpeg"
    assert client.uploads[0][3]["CacheControl"] == "private, no-store"
    operation, params, expiry = client.presign
    assert operation == "get_object"
    assert params["Bucket"] == "tune-fetcher-audio"
    assert params["Key"] == "artifacts/job.mp3"
    assert params["ResponseContentType"] == "audio/mpeg"
    assert params["ResponseContentDisposition"] == 'attachment; filename="job.mp3"'
    assert expiry == 45


def test_s3_storage_clamps_presigned_url_lifetime(tmp_path):
    storage = S3ArtifactStorage(r2_settings(), client=FakeS3Client())

    storage.create_download_url("artifacts/job.mp3", "job.mp3", 900_000)

    assert storage._client.presign[2] == 604800


def test_s3_storage_maps_missing_objects_to_not_found():
    class MissingObject(Exception):
        response = {"Error": {"Code": "404"}}

    client = FakeS3Client()
    client.head_error = MissingObject()
    storage = S3ArtifactStorage(r2_settings(), client=client)

    with pytest.raises(ArtifactNotFound):
        storage.create_download_url("artifacts/missing.mp3", "missing.mp3", 30)


def test_s3_storage_lists_objects_and_checks_bucket_readiness():
    client = FakeS3Client()
    storage = S3ArtifactStorage(r2_settings(), client=client)

    assert storage.list_objects("artifacts/")[0].key == "artifacts/song.mp3"
    storage.check_ready()

