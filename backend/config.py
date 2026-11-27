import os
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent


def _int_env(name: str, default: int, minimum: int = 1) -> int:
    raw_value = os.getenv(name)

    if raw_value is None:
        return default

    try:
        value = int(raw_value)
    except ValueError:
        return default

    return max(minimum, value)


class Settings:
    def __init__(self) -> None:
        self.storage_dir = Path(
            os.getenv(
                "DOWNLOAD_STORAGE_DIR",
                str(BASE_DIR / "storage" / "downloads"),
            )
        ).expanduser().resolve()
        self.clip_storage_dir = Path(
            os.getenv(
                "CLIP_STORAGE_DIR",
                str(BASE_DIR / "storage" / "clips"),
            )
        ).expanduser().resolve()
        self.max_video_duration_seconds = _int_env(
            "MAX_VIDEO_DURATION_SECONDS", 600
        )
        self.max_video_filesize_bytes = (
            _int_env("MAX_VIDEO_FILESIZE_MB", 200) * 1024 * 1024
        )
        self.max_concurrent_downloads = _int_env(
            "MAX_CONCURRENT_DOWNLOADS", 1
        )
        self.max_queued_downloads = _int_env("MAX_QUEUED_DOWNLOADS", 5)
        self.download_timeout_seconds = _int_env(
            "DOWNLOAD_TIMEOUT_SECONDS", 600, minimum=30
        )
        self.retention_hours = _int_env("DOWNLOAD_RETENTION_HOURS", 24)
        self.cleanup_interval_seconds = _int_env(
            "DOWNLOAD_CLEANUP_INTERVAL_SECONDS", 3600, minimum=60
        )
        self.max_video_height = _int_env("MAX_VIDEO_HEIGHT", 1080, minimum=144)
        self.max_concurrent_clips = _int_env("MAX_CONCURRENT_CLIPS", 1)
        self.max_clips_per_request = _int_env("MAX_CLIPS_PER_REQUEST", 20)
        self.min_clip_seconds = _int_env("MIN_CLIP_SECONDS", 1)
        self.max_clip_seconds = _int_env("MAX_CLIP_SECONDS", 600)
        self.clip_timeout_seconds = _int_env(
            "CLIP_TIMEOUT_SECONDS", 600, minimum=30
        )


settings = Settings()
