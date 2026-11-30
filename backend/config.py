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


def _float_env(name: str, default: float, minimum: float = 0.0) -> float:
    raw_value = os.getenv(name)

    if raw_value is None:
        return default

    try:
        value = float(raw_value)
    except ValueError:
        return default

    return max(minimum, value)


def _bool_env(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)

    if raw_value is None:
        return default

    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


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
        self.min_clip_seconds = _int_env("MIN_CLIP_SECONDS", 1)
        self.clip_timeout_seconds = _int_env(
            "CLIP_TIMEOUT_SECONDS", 600, minimum=30
        )
        self.speaker_tracking_enabled = _bool_env(
            "SPEAKER_TRACKING_ENABLED", False
        )
        self.tracking_sample_fps = _float_env(
            "TRACKING_SAMPLE_FPS", 5.0, minimum=0.5
        )
        self.tracking_dwell_seconds = _float_env(
            "TRACKING_DWELL_SECONDS", 0.6, minimum=0.0
        )
        self.tracking_smoothing = _float_env(
            "TRACKING_SMOOTHING", 0.25, minimum=0.0
        )
        self.tracking_max_speed = _float_env(
            "TRACKING_MAX_SPEED", 900.0, minimum=1.0
        )
        self.tracking_duo_distance_ratio = _float_env(
            "TRACKING_DUO_DISTANCE_RATIO", 0.55, minimum=0.0
        )
        self.tracking_min_activity = _float_env(
            "TRACKING_MIN_ACTIVITY", 0.08, minimum=0.0
        )
        self.max_edit_segments = _int_env("MAX_EDIT_SEGMENTS", 20)
        self.subtitles_enabled = _bool_env("SUBTITLES_ENABLED", False)
        self.whisper_model = os.getenv("WHISPER_MODEL", "base")
        self.whisper_language = os.getenv("WHISPER_LANGUAGE", "auto")
        self.whisper_compute_type = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
        self.whisper_beam_size = _int_env("WHISPER_BEAM_SIZE", 1, minimum=1)
        self.whisper_cpu_threads = _int_env("WHISPER_CPU_THREADS", 0, minimum=0)
        self.subtitle_timeout_seconds = _int_env(
            "SUBTITLE_TIMEOUT_SECONDS", 900, minimum=30
        )
        self.subtitle_font_size = _int_env("SUBTITLE_FONT_SIZE", 48)
        self.whisper_cache_dir = Path(
            os.getenv(
                "WHISPER_CACHE_DIR",
                str(BASE_DIR / "storage" / "whisper"),
            )
        ).expanduser().resolve()


settings = Settings()
