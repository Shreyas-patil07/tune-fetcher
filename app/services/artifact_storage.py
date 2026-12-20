from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Protocol


class ArtifactStorageError(Exception):
    """Raised when an artifact storage operation fails."""


class ArtifactNotFound(ArtifactStorageError):
    """Raised when a stored artifact is no longer available."""


@dataclass(frozen=True)
class StoredObject:
    key: str
    last_modified: datetime


class ArtifactStorage(Protocol):
    is_remote: bool

    def store_file(self, source: Path, key: str, content_type: str) -> None: ...

    def local_path(self, key: str) -> Path: ...

    def create_download_url(self, key: str, filename: str, expires_in: int) -> str | None: ...

    def delete(self, key: str) -> None: ...

    def list_objects(self, prefix: str) -> list[StoredObject]: ...

    def check_ready(self) -> None: ...


def _safe_key(key: str) -> PurePosixPath:
    if not isinstance(key, str) or not key or "\\" in key or "\x00" in key:
        raise ArtifactStorageError("The artifact key is invalid.")

    path = PurePosixPath(key)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ArtifactStorageError("The artifact key is invalid.")
    return path


class LocalArtifactStorage:
    is_remote = False

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()

    def _path(self, key: str) -> Path:
        relative = _safe_key(key)
        target = (self.root / Path(*relative.parts)).resolve()
        if target == self.root or self.root not in target.parents:
            raise ArtifactStorageError("The artifact key is outside the storage root.")
        return target

    def store_file(self, source: Path, key: str, content_type: str) -> None:
        del content_type
        source = Path(source)
        if not source.is_file():
            raise ArtifactStorageError("The source artifact does not exist.")

        target = self._path(key)
        staged: Path | None = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            descriptor, staged_name = tempfile.mkstemp(prefix=".upload-", dir=target.parent)
            os.close(descriptor)
            staged = Path(staged_name)
            shutil.copyfile(source, staged)
            os.replace(staged, target)
        except (OSError, shutil.Error) as exc:
            raise ArtifactStorageError("The artifact could not be stored locally.") from exc
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)

    def local_path(self, key: str) -> Path:
        target = self._path(key)
        if not target.is_file():
            raise ArtifactNotFound("The artifact is not available.")
        return target

    def create_download_url(self, key: str, filename: str, expires_in: int) -> str | None:
        del key, filename, expires_in
        return None

    def delete(self, key: str) -> None:
        try:
            self._path(key).unlink(missing_ok=True)
        except OSError as exc:
            raise ArtifactStorageError("The local artifact could not be deleted.") from exc

    def list_objects(self, prefix: str) -> list[StoredObject]:
        relative = _safe_key(prefix.rstrip("/"))
        directory = self._path(relative.as_posix())
        if not directory.exists():
            return []

        objects: list[StoredObject] = []
        try:
            for path in directory.rglob("*"):
                if path.is_file():
                    stat = path.stat()
                    key = path.relative_to(self.root).as_posix()
                    objects.append(
                        StoredObject(
                            key=key,
                            last_modified=datetime.fromtimestamp(stat.st_mtime, UTC),
                        )
                    )
        except OSError as exc:
            raise ArtifactStorageError("Local artifact listing failed.") from exc
        return objects

    def check_ready(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            descriptor, probe = tempfile.mkstemp(prefix=".readiness-", dir=self.root)
            os.close(descriptor)
            Path(probe).unlink(missing_ok=True)
        except OSError as exc:
            raise ArtifactStorageError("Local artifact storage is not writable.") from exc


class S3ArtifactStorage:
    is_remote = True

    def __init__(self, settings: Any, *, client: Any | None = None) -> None:
        if client is None:
            import boto3
            from botocore.config import Config

            client = boto3.client(
                "s3",
                endpoint_url=str(settings.r2_endpoint_url),
                aws_access_key_id=settings.r2_access_key_id.get_secret_value(),
                aws_secret_access_key=settings.r2_secret_access_key.get_secret_value(),
                region_name=settings.r2_region,
                config=Config(
                    signature_version="s3v4",
                    connect_timeout=3,
                    read_timeout=5,
                    retries={"max_attempts": 2, "mode": "standard"},
                ),
            )
        self._client = client
        self._bucket = settings.r2_bucket

    def store_file(self, source: Path, key: str, content_type: str) -> None:
        safe_key = _safe_key(key).as_posix()
        if not Path(source).is_file():
            raise ArtifactStorageError("The source artifact does not exist.")
        try:
            self._client.upload_file(
                str(source),
                self._bucket,
                safe_key,
                ExtraArgs={
                    "ContentType": content_type,
                    "CacheControl": "private, no-store",
                    "Metadata": {"managed-by": "tune-fetcher"},
                },
            )
        except Exception as exc:
            raise ArtifactStorageError(
                "The artifact could not be uploaded to object storage."
            ) from exc

    def local_path(self, key: str) -> Path:
        del key
        raise ArtifactStorageError("Remote artifacts do not have a local filesystem path.")

    def create_download_url(self, key: str, filename: str, expires_in: int) -> str:
        safe_key = _safe_key(key).as_posix()
        safe_filename = Path(filename).name
        if not safe_filename or safe_filename in {".", ".."}:
            raise ArtifactStorageError("The download filename is invalid.")
        try:
            self._client.head_object(Bucket=self._bucket, Key=safe_key)
            return self._client.generate_presigned_url(
                "get_object",
                Params={
                    "Bucket": self._bucket,
                    "Key": safe_key,
                    "ResponseContentType": "audio/mpeg",
                    "ResponseContentDisposition": f'attachment; filename="{safe_filename}"',
                    "ResponseCacheControl": "private, no-store",
                },
                ExpiresIn=max(1, min(int(expires_in), 604800)),
            )
        except Exception as exc:
            response = getattr(exc, "response", {})
            code = (
                str(response.get("Error", {}).get("Code", ""))
                if isinstance(response, dict)
                else ""
            )
            if code in {"404", "NoSuchKey", "NotFound"}:
                raise ArtifactNotFound("The artifact is not available.") from exc
            raise ArtifactStorageError("A private artifact URL could not be created.") from exc

    def delete(self, key: str) -> None:
        safe_key = _safe_key(key).as_posix()
        try:
            self._client.delete_object(Bucket=self._bucket, Key=safe_key)
        except Exception as exc:
            raise ArtifactStorageError("The remote artifact could not be deleted.") from exc

    def list_objects(self, prefix: str) -> list[StoredObject]:
        safe_prefix = _safe_key(prefix.rstrip("/")).as_posix().rstrip("/") + "/"
        objects: list[StoredObject] = []
        try:
            paginator = self._client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._bucket, Prefix=safe_prefix):
                for item in page.get("Contents", []):
                    key = item.get("Key")
                    last_modified = item.get("LastModified")
                    if not isinstance(key, str) or not isinstance(last_modified, datetime):
                        continue
                    if last_modified.tzinfo is None:
                        last_modified = last_modified.replace(tzinfo=UTC)
                    objects.append(
                        StoredObject(key=key, last_modified=last_modified.astimezone(UTC))
                    )
        except Exception as exc:
            raise ArtifactStorageError("Remote artifact listing failed.") from exc
        return objects

    def check_ready(self) -> None:
        try:
            self._client.head_bucket(Bucket=self._bucket)
        except Exception as exc:
            raise ArtifactStorageError("Remote artifact storage is unavailable.") from exc

    def close(self) -> None:
        close = getattr(self._client, "close", None)
        if callable(close):
            close()


def create_artifact_storage(settings: Any) -> ArtifactStorage:
    if settings.storage_backend == "s3":
        return S3ArtifactStorage(settings)
    return LocalArtifactStorage(settings.local_storage_path)
