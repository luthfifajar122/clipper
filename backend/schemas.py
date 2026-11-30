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


ClipStatus = Literal[
    "queued",
    "processing",
    "completed",
    "failed",
    "cancelled",
    "expired",
]

ClipMode = Literal["manual", "auto", "edit", "framing"]


class EditSegment(BaseModel):
    start_seconds: float
    end_seconds: float
    crop_cx: float = 0.5
    crop_cy: float = 0.5


class ClipRequest(BaseModel):
    job_id: str
    mode: ClipMode
    start_seconds: float | None = None
    end_seconds: float | None = None
    split_seconds: float | None = None
    tracking: bool | None = None
    crop_cx: float | None = None
    crop_cy: float | None = None
    segments: list[EditSegment] | None = None
    subtitles: bool | None = None
    subtitle_language: str | None = None


class ClipResponse(BaseModel):
    clip_id: str
    source_job_id: str
    mode: ClipMode
    status: ClipStatus
    progress: float | None = None
    start_seconds: float
    end_seconds: float
    filename: str | None = None
    error: str | None = None
    error_code: str | None = None
    tracking: bool = False
    tracking_fallback: bool = False
    crop_cx: float | None = None
    crop_cy: float | None = None
    segments: list[EditSegment] | None = None
    subtitles: bool = False
    subtitle_status: Literal["none", "done", "failed", "unavailable"] = "none"
    phase: Literal[
        "queued", "rendering", "transcribing", "burning", "done"
    ] = "queued"
    created_at: datetime
    updated_at: datetime
