from datetime import datetime
from typing import Literal

from pydantic import BaseModel


DownloadStatus = Literal[
    "queued",
    "validating",
    "downloading",
    "processing",
    "completed",
    "failed",
    "cancelled",
    "expired",
]


class DownloadRequest(BaseModel):
    url: str


class DownloadJobResponse(BaseModel):
    job_id: str
    status: DownloadStatus
    progress: float | None = None
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    speed: float | None = None
    eta: int | None = None
    title: str | None = None
    duration: float | None = None
    video_id: str | None = None
    filename: str | None = None
    error: str | None = None
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime
    deduplicated: bool = False
