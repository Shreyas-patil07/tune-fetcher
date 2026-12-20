from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DownloadCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    result_id: int = Field(gt=0, le=9_007_199_254_740_991)
    format: Literal["mp3"] = "mp3"
    confirm_probable: bool = False
    authorized_use: Literal[True]


class DownloadAccepted(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    status_url: str


class DownloadArtifact(BaseModel):
    format: Literal["mp3"]
    content_type: Literal["audio/mpeg"]
    size_bytes: int = Field(gt=0)
    duration_seconds: int = Field(gt=0)
    expires_at: str


class DownloadFailure(BaseModel):
    code: str
    message: str


class DownloadStatusResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    progress: int | None = None
    created_at: str
    updated_at: str
    started_at: str | None = None
    completed_at: str | None = None
    artifact: DownloadArtifact | None = None
    file_url: str | None = None
    error: DownloadFailure | None = None
