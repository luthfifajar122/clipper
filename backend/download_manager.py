import logging
import mimetypes
import shutil
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yt_dlp
from yt_dlp.utils import DownloadError

from config import settings
from validation import (
    extract_youtube_video_id,
    is_path_within,
    sanitize_filename,
    validate_youtube_url,
)


logger = logging.getLogger(__name__)

ACTIVE_STATUSES = {"queued", "validating", "downloading", "processing"}


class DownloadManagerError(Exception):
    pass


class QueueFullError(DownloadManagerError):
    pass


class JobNotFoundError(DownloadManagerError):
    pass


class JobNotReadyError(DownloadManagerError):
    pass


class FileNotFoundForJobError(DownloadManagerError):
    pass


class DownloadCancelled(Exception):
    pass


class DownloadLimitExceeded(Exception):
    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class DownloadJob:
    job_id: str
    url: str
    video_id: str
    status: str = "queued"
    progress: float | None = 0.0
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    speed: float | None = None
    eta: int | None = None
    title: str | None = None
    duration: float | None = None
    filename: str | None = None
    file_path: Path | None = None
    error: str | None = None
    error_code: str | None = None
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    updated_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    started_at: datetime | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)


class DownloadManager:
    def __init__(
        self,
        storage_dir: Path | None = None,
        max_workers: int | None = None,
    ) -> None:
        self.storage_dir = (storage_dir or settings.storage_dir).resolve()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, DownloadJob] = {}
        self._active_video_ids: dict[str, str] = {}
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers or settings.max_concurrent_downloads,
            thread_name_prefix="clipai-download",
        )
        self._cleanup_stop = threading.Event()
        self._cleanup_thread: threading.Thread | None = None

    def start_download(self, url: str) -> tuple[dict[str, Any], bool]:
        normalized_url = validate_youtube_url(url)
        video_id = extract_youtube_video_id(normalized_url)

        with self._lock:
            active_job_id = self._active_video_ids.get(video_id)

            if active_job_id:
                active_job = self._jobs.get(active_job_id)

                if active_job and active_job.status in ACTIVE_STATUSES:
                    return self._job_to_dict(active_job), True

            for job in self._jobs.values():
                if (
                    job.video_id == video_id
                    and job.status == "completed"
                    and job.file_path
                    and job.file_path.exists()
                ):
                    return self._job_to_dict(job), True

            active_count = sum(
                1
                for job in self._jobs.values()
                if job.status in ACTIVE_STATUSES
            )
            max_active_jobs = (
                settings.max_concurrent_downloads
                + settings.max_queued_downloads
            )

            if active_count >= max_active_jobs:
                raise QueueFullError(
                    "Antrean download penuh. Coba lagi beberapa saat lagi."
                )

            job = DownloadJob(
                job_id=uuid.uuid4().hex,
                url=normalized_url,
                video_id=video_id,
            )
            self._jobs[job.job_id] = job
            self._active_video_ids[video_id] = job.job_id

            try:
                self._executor.submit(self._run_job, job.job_id)
            except RuntimeError as error:
                self._jobs.pop(job.job_id, None)
                self._active_video_ids.pop(video_id, None)
                raise QueueFullError(
                    "Server sedang berhenti dan tidak dapat menerima download."
                ) from error

            return self._job_to_dict(job), False

    def get_status(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)

            if not job:
                raise JobNotFoundError("Job download tidak ditemukan.")

            return self._job_to_dict(job)

    def get_source(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)

            if not job:
                raise JobNotFoundError("Job download tidak ditemukan.")

            if job.status != "completed":
                raise JobNotReadyError("File belum siap diunduh.")

            file_path = job.file_path
            filename = job.filename
            title = job.title
            duration = job.duration
            video_id = job.video_id

        if not file_path or not file_path.exists():
            raise FileNotFoundForJobError("File hasil download tidak tersedia.")

        if not is_path_within(file_path, self.storage_dir):
            raise FileNotFoundForJobError("File hasil download tidak tersedia.")

        return {
            "source_job_id": job_id,
            "file_path": file_path,
            "filename": filename,
            "title": title,
            "duration": duration,
            "video_id": video_id,
        }

    def get_file(self, job_id: str) -> tuple[Path, str, str]:
        source = self.get_source(job_id)
        file_path = source["file_path"]
        filename = source["filename"]

        if not filename:
            raise FileNotFoundForJobError("File hasil download tidak tersedia.")

        media_type = (
            mimetypes.guess_type(filename)[0] or "application/octet-stream"
        )

        return file_path, filename, media_type

    def delete_job(self, job_id: str) -> tuple[str, dict[str, Any] | None]:
        with self._lock:
            job = self._jobs.get(job_id)

            if not job:
                raise JobNotFoundError("Job download tidak ditemukan.")

            if job.status in ACTIVE_STATUSES:
                job.cancel_event.set()
                job.error = "Pembatalan download diminta."
                job.updated_at = datetime.now(timezone.utc)
                return "cancelling", self._job_to_dict(job)

            self._jobs.pop(job_id, None)

            if self._active_video_ids.get(job.video_id) == job_id:
                self._active_video_ids.pop(job.video_id, None)

        self._remove_job_dir(job_id)
        return "deleted", None

    def start_cleanup(self) -> None:
        if self._cleanup_thread and self._cleanup_thread.is_alive():
            return

        self._cleanup_stop.clear()
        self._cleanup_thread = threading.Thread(
            target=self._cleanup_loop,
            name="clipai-download-cleanup",
            daemon=True,
        )
        self._cleanup_thread.start()

    def shutdown(self) -> None:
        self._cleanup_stop.set()

        if self._cleanup_thread and self._cleanup_thread.is_alive():
            self._cleanup_thread.join(timeout=2)

        with self._lock:
            for job in self._jobs.values():
                if job.status in ACTIVE_STATUSES:
                    job.cancel_event.set()

        self._executor.shutdown(wait=False, cancel_futures=True)

    def cleanup_expired(self) -> None:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=settings.retention_hours)
        job_ids_to_remove: list[str] = []

        with self._lock:
            for job_id, job in list(self._jobs.items()):
                if job.status in ACTIVE_STATUSES:
                    continue

                if job.updated_at <= cutoff:
                    self._jobs.pop(job_id, None)

                    if self._active_video_ids.get(job.video_id) == job_id:
                        self._active_video_ids.pop(job.video_id, None)

                    job_ids_to_remove.append(job_id)

            known_job_ids = set(self._jobs.keys())

        for job_id in job_ids_to_remove:
            self._remove_job_dir(job_id)

        if not self.storage_dir.exists():
            return

        for entry in self.storage_dir.iterdir():
            if not entry.is_dir() or entry.name in known_job_ids:
                continue

            try:
                modified_at = datetime.fromtimestamp(
                    entry.stat().st_mtime, tz=timezone.utc
                )
            except FileNotFoundError:
                continue

            if modified_at <= cutoff:
                self._remove_job_dir(entry.name)

    def _cleanup_loop(self) -> None:
        while not self._cleanup_stop.wait(
            settings.cleanup_interval_seconds
        ):
            try:
                self.cleanup_expired()
            except Exception:
                logger.exception("Gagal menjalankan cleanup download.")

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)

        if not job:
            return

        job_dir = self.storage_dir / job_id

        try:
            if job.cancel_event.is_set():
                raise DownloadCancelled()

            job_dir.mkdir(parents=True, exist_ok=True)
            self._update(job, status="validating", progress=0.0)

            info = self._probe(job)
            self._validate_info(job, info)
            self._update(
                job,
                status="downloading",
                progress=0.0,
                started_at=datetime.now(timezone.utc),
            )

            if job.cancel_event.is_set():
                raise DownloadCancelled()

            file_path = self._download(job, job_dir)
            self._validate_final_file(file_path)

            if job.cancel_event.is_set():
                raise DownloadCancelled()

            extension = file_path.suffix.lstrip(".") or "mp4"
            filename = sanitize_filename(job.title, job.video_id, extension)
            file_size = file_path.stat().st_size

            self._update(
                job,
                status="completed",
                progress=100.0,
                downloaded_bytes=file_size,
                total_bytes=file_size,
                speed=None,
                eta=0,
                filename=filename,
                file_path=file_path,
                error=None,
                error_code=None,
            )
        except DownloadCancelled:
            self._update(
                job,
                status="cancelled",
                error="Download dibatalkan.",
                error_code="cancelled",
                speed=None,
                eta=None,
            )
            self._remove_job_dir(job_id)
        except DownloadLimitExceeded as error:
            self._update(
                job,
                status="failed",
                error=str(error),
                error_code=error.code,
                speed=None,
                eta=None,
            )
            self._remove_job_dir(job_id)
        except DownloadError:
            if job.cancel_event.is_set() or job.error_code == "cancelled":
                self._update(
                    job,
                    status="cancelled",
                    error="Download dibatalkan.",
                    error_code="cancelled",
                    speed=None,
                    eta=None,
                )
            elif job.error_code:
                self._update(
                    job,
                    status="failed",
                    speed=None,
                    eta=None,
                )
            else:
                self._update(
                    job,
                    status="failed",
                    error=(
                        "Video tidak dapat diunduh. Pastikan video dapat "
                        "diakses dan tidak dibatasi."
                    ),
                    error_code="download_failed",
                    speed=None,
                    eta=None,
                )
            self._remove_job_dir(job_id)
        except Exception:
            logger.exception("Download job %s gagal.", job_id)

            if job.cancel_event.is_set() or job.error_code == "cancelled":
                self._update(
                    job,
                    status="cancelled",
                    error="Download dibatalkan.",
                    error_code="cancelled",
                    speed=None,
                    eta=None,
                )
            elif job.error_code:
                self._update(
                    job,
                    status="failed",
                    speed=None,
                    eta=None,
                )
            else:
                self._update(
                    job,
                    status="failed",
                    error="Terjadi kesalahan saat mengunduh video.",
                    error_code="internal_error",
                    speed=None,
                    eta=None,
                )
            self._remove_job_dir(job_id)
        finally:
            with self._lock:
                if self._active_video_ids.get(job.video_id) == job_id:
                    self._active_video_ids.pop(job.video_id, None)

    def _probe(self, job: DownloadJob) -> dict[str, Any]:
        options = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "socket_timeout": 30,
            "retries": 3,
        }

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(job.url, download=False)

        if not info:
            raise DownloadLimitExceeded(
                "Informasi video tidak dapat dibaca.",
                "metadata_unavailable",
            )

        return info

    def _validate_info(
        self,
        job: DownloadJob,
        info: dict[str, Any],
    ) -> None:
        if info.get("_type") == "playlist" or info.get("entries"):
            raise DownloadLimitExceeded(
                "Playlist tidak didukung. Gunakan link satu video.",
                "playlist_not_supported",
            )

        if info.get("is_live") or info.get("live_status") in {
            "is_live",
            "is_upcoming",
        }:
            raise DownloadLimitExceeded(
                "Live stream tidak didukung untuk download.",
                "live_not_supported",
            )

        duration = info.get("duration")
        title = info.get("title")

        self._update(
            job,
            title=title,
            duration=float(duration) if duration is not None else None,
        )

        if duration is None:
            raise DownloadLimitExceeded(
                "Durasi video tidak diketahui sehingga tidak dapat divalidasi.",
                "duration_unknown",
            )

        if duration > settings.max_video_duration_seconds:
            duration_limit = settings.max_video_duration_seconds

            if duration_limit >= 60:
                limit_label = f"{duration_limit // 60} menit"
            else:
                limit_label = f"{duration_limit} detik"

            raise DownloadLimitExceeded(
                f"Durasi video melebihi batas {limit_label}.",
                "duration_limit_exceeded",
            )

        return

    def _download(self, job: DownloadJob, job_dir: Path) -> Path:
        options = {
            "paths": {
                "home": str(job_dir),
                "temp": str(job_dir),
            },
            "outtmpl": "video.%(ext)s",
            "format": (
                f"bestvideo[height<={settings.max_video_height}]+bestaudio/"
                f"best[height<={settings.max_video_height}]/best"
            ),
            "merge_output_format": "mp4",
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "restrictfilenames": True,
            "socket_timeout": 30,
            "retries": 3,
            "fragment_retries": 3,
            "concurrent_fragment_downloads": 1,
            "overwrites": True,
            "continuedl": False,
            "progress_hooks": [lambda data: self._progress_hook(job, data)],
        }

        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.extract_info(job.url, download=True)

        return self._find_downloaded_file(job_dir)

    def _progress_hook(
        self,
        job: DownloadJob,
        data: dict[str, Any],
    ) -> None:
        if job.cancel_event.is_set():
            self._set_abort(job, "cancelled", "Download dibatalkan.")
            raise DownloadCancelled()

        status = data.get("status")

        if status == "downloading":
            if job.started_at:
                elapsed = (
                    datetime.now(timezone.utc) - job.started_at
                ).total_seconds()

                if elapsed > settings.download_timeout_seconds:
                    message = "Waktu download melebihi batas."
                    self._set_abort(job, "timeout", message)
                    raise DownloadLimitExceeded(message, "timeout")

            downloaded = data.get("downloaded_bytes") or 0
            total = data.get("total_bytes") or data.get(
                "total_bytes_estimate"
            )

            if downloaded > settings.max_video_filesize_bytes:
                message = (
                    "Ukuran file melebihi batas "
                    f"{settings.max_video_filesize_bytes // (1024 * 1024)} MB."
                )
                self._set_abort(job, "filesize_limit_exceeded", message)
                raise DownloadLimitExceeded(
                    message, "filesize_limit_exceeded"
                )

            if total and total > settings.max_video_filesize_bytes:
                message = (
                    "Ukuran file melebihi batas "
                    f"{settings.max_video_filesize_bytes // (1024 * 1024)} MB."
                )
                self._set_abort(job, "filesize_limit_exceeded", message)
                raise DownloadLimitExceeded(
                    message, "filesize_limit_exceeded"
                )

            progress = None
            if total and total > 0:
                progress = min(
                    99.9,
                    round((downloaded / total) * 100, 1),
                )

            self._update(
                job,
                status="downloading",
                progress=progress,
                downloaded_bytes=downloaded,
                total_bytes=total,
                speed=data.get("speed"),
                eta=data.get("eta"),
            )
        elif status == "finished":
            self._update(
                job,
                progress=99.0,
                speed=None,
                eta=0,
            )

    def _validate_final_file(self, file_path: Path) -> None:
        if not file_path.exists() or not file_path.is_file():
            raise DownloadError("File hasil download tidak ditemukan.")

        if file_path.stat().st_size > settings.max_video_filesize_bytes:
            file_path.unlink(missing_ok=True)
            raise DownloadLimitExceeded(
                (
                    "Ukuran file melebihi batas "
                    f"{settings.max_video_filesize_bytes // (1024 * 1024)} MB."
                ),
                "filesize_limit_exceeded",
            )

    def _find_downloaded_file(self, job_dir: Path) -> Path:
        candidates: list[Path] = []

        for path in job_dir.iterdir():
            if not path.is_file():
                continue

            if path.name.endswith((".part", ".ytdl", ".temp")):
                continue

            if path.stat().st_size == 0:
                continue

            candidates.append(path)

        if not candidates:
            raise DownloadError("File hasil download tidak ditemukan.")

        candidates.sort(
            key=lambda path: (
                path.suffix.lower() != ".mp4",
                -path.stat().st_size,
            )
        )

        return candidates[0].resolve()

    def _set_abort(
        self,
        job: DownloadJob,
        code: str,
        message: str,
    ) -> None:
        with self._lock:
            job.error_code = code
            job.error = message
            job.updated_at = datetime.now(timezone.utc)

    def _update(self, job: DownloadJob, **fields: Any) -> None:
        with self._lock:
            for key, value in fields.items():
                setattr(job, key, value)

            job.updated_at = datetime.now(timezone.utc)

    def _remove_job_dir(self, job_id: str) -> None:
        job_dir = self.storage_dir / job_id

        if not is_path_within(job_dir, self.storage_dir):
            return

        if job_dir.exists():
            shutil.rmtree(job_dir, ignore_errors=True)

    def _job_to_dict(
        self,
        job: DownloadJob,
        deduplicated: bool = False,
    ) -> dict[str, Any]:
        return {
            "job_id": job.job_id,
            "status": job.status,
            "progress": job.progress,
            "downloaded_bytes": job.downloaded_bytes,
            "total_bytes": job.total_bytes,
            "speed": job.speed,
            "eta": job.eta,
            "title": job.title,
            "duration": job.duration,
            "video_id": job.video_id,
            "filename": job.filename,
            "error": job.error,
            "error_code": job.error_code,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "deduplicated": deduplicated,
        }
