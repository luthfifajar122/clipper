import logging
import math
import mimetypes
import shutil
import subprocess
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from config import settings
from schemas import ClipRequest
from validation import is_path_within, sanitize_filename


logger = logging.getLogger(__name__)

ACTIVE_CLIP_STATUSES = {"queued", "processing"}


class ClipManagerError(Exception):
    pass


class ClipValidationError(ClipManagerError):
    pass


class ClipQueueFullError(ClipManagerError):
    pass


class ClipNotFoundError(ClipManagerError):
    pass


class ClipNotReadyError(ClipManagerError):
    pass


class ClipFileNotFoundError(ClipManagerError):
    pass


class ClipCancelled(Exception):
    pass


class ClipProcessingError(Exception):
    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class ClipJob:
    clip_id: str
    source_job_id: str
    mode: str
    start_seconds: float
    end_seconds: float
    source_title: str | None = None
    source_video_id: str | None = None
    source_file_path: Path | None = None
    status: str = "queued"
    progress: float | None = 0.0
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
    cancel_event: threading.Event = field(default_factory=threading.Event)


class ClipManager:
    def __init__(
        self,
        storage_dir: Path | None = None,
        max_workers: int | None = None,
    ) -> None:
        self.storage_dir = (storage_dir or settings.clip_storage_dir).resolve()
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, ClipJob] = {}
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers or settings.max_concurrent_clips,
            thread_name_prefix="clipai-clip",
        )
        self._cleanup_stop = threading.Event()
        self._cleanup_thread: threading.Thread | None = None

    def start_clips(
        self,
        request: ClipRequest,
        source: dict[str, Any],
    ) -> list[dict[str, Any]]:
        source_job_id = str(source["source_job_id"])
        file_path = Path(source["file_path"])
        duration = source.get("duration")
        title = source.get("title")
        video_id = source.get("video_id")

        if not file_path.exists() or not file_path.is_file():
            raise ClipValidationError("File video sumber tidak tersedia.")

        if not is_path_within(file_path, settings.storage_dir):
            raise ClipValidationError("File video sumber tidak valid.")

        if duration is None or not math.isfinite(float(duration)):
            raise ClipValidationError(
                "Durasi video tidak diketahui sehingga clip tidak dapat dibuat."
            )

        duration = float(duration)

        if duration <= 0:
            raise ClipValidationError("Durasi video tidak valid.")

        segments = self._plan_segments(request, duration)

        active_count = sum(
            1
            for job in self._jobs.values()
            if job.status in ACTIVE_CLIP_STATUSES
        )
        max_active_clips = (
            settings.max_concurrent_clips + settings.max_clips_per_request
        )

        if active_count + len(segments) > max_active_clips:
            raise ClipQueueFullError(
                "Antrean clip penuh. Coba lagi beberapa saat lagi."
            )

        jobs: list[ClipJob] = []

        for start_seconds, end_seconds in segments:
            job = ClipJob(
                clip_id=uuid.uuid4().hex,
                source_job_id=source_job_id,
                mode=request.mode,
                start_seconds=start_seconds,
                end_seconds=end_seconds,
                source_title=title,
                source_video_id=video_id,
                source_file_path=file_path,
            )
            self._jobs[job.clip_id] = job
            jobs.append(job)

            try:
                self._executor.submit(self._run_clip, job.clip_id)
            except RuntimeError as error:
                self._jobs.pop(job.clip_id, None)
                raise ClipQueueFullError(
                    "Server sedang berhenti dan tidak dapat menerima clip."
                ) from error

        return [self._job_to_dict(job) for job in jobs]

    def get_status(self, clip_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(clip_id)

            if not job:
                raise ClipNotFoundError("Clip tidak ditemukan.")

            return self._job_to_dict(job)

    def get_file(self, clip_id: str) -> tuple[Path, str, str]:
        with self._lock:
            job = self._jobs.get(clip_id)

            if not job:
                raise ClipNotFoundError("Clip tidak ditemukan.")

            if job.status != "completed":
                raise ClipNotReadyError("File clip belum siap diunduh.")

            file_path = job.file_path
            filename = job.filename

        if not file_path or not filename or not file_path.exists():
            raise ClipFileNotFoundError("File clip tidak tersedia.")

        if not is_path_within(file_path, self.storage_dir):
            raise ClipFileNotFoundError("File clip tidak tersedia.")

        media_type = (
            mimetypes.guess_type(filename)[0] or "application/octet-stream"
        )

        return file_path, filename, media_type

    def delete_clip(self, clip_id: str) -> tuple[str, dict[str, Any] | None]:
        with self._lock:
            job = self._jobs.get(clip_id)

            if not job:
                raise ClipNotFoundError("Clip tidak ditemukan.")

            if job.status in ACTIVE_CLIP_STATUSES:
                job.cancel_event.set()
                job.error = "Pembatalan clip diminta."
                job.updated_at = datetime.now(timezone.utc)
                return "cancelling", self._job_to_dict(job)

            self._jobs.pop(clip_id, None)

        self._remove_clip_dir(clip_id)
        return "deleted", None

    def start_cleanup(self) -> None:
        if self._cleanup_thread and self._cleanup_thread.is_alive():
            return

        self._cleanup_stop.clear()
        self._cleanup_thread = threading.Thread(
            target=self._cleanup_loop,
            name="clipai-clip-cleanup",
            daemon=True,
        )
        self._cleanup_thread.start()

    def shutdown(self) -> None:
        self._cleanup_stop.set()

        if self._cleanup_thread and self._cleanup_thread.is_alive():
            self._cleanup_thread.join(timeout=2)

        with self._lock:
            for job in self._jobs.values():
                if job.status in ACTIVE_CLIP_STATUSES:
                    job.cancel_event.set()

        self._executor.shutdown(wait=False, cancel_futures=True)

    def cleanup_expired(self) -> None:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=settings.retention_hours)
        clip_ids_to_remove: list[str] = []

        with self._lock:
            for clip_id, job in list(self._jobs.items()):
                if job.status in ACTIVE_CLIP_STATUSES:
                    continue

                if job.updated_at <= cutoff:
                    self._jobs.pop(clip_id, None)
                    clip_ids_to_remove.append(clip_id)

            known_clip_ids = set(self._jobs.keys())

        for clip_id in clip_ids_to_remove:
            self._remove_clip_dir(clip_id)

        if not self.storage_dir.exists():
            return

        for entry in self.storage_dir.iterdir():
            if not entry.is_dir() or entry.name in known_clip_ids:
                continue

            try:
                modified_at = datetime.fromtimestamp(
                    entry.stat().st_mtime, tz=timezone.utc
                )
            except FileNotFoundError:
                continue

            if modified_at <= cutoff:
                self._remove_clip_dir(entry.name)

    def _cleanup_loop(self) -> None:
        while not self._cleanup_stop.wait(
            settings.cleanup_interval_seconds
        ):
            try:
                self.cleanup_expired()
            except Exception:
                logger.exception("Gagal menjalankan cleanup clip.")

    def _plan_segments(
        self,
        request: ClipRequest,
        duration: float,
    ) -> list[tuple[float, float]]:
        if request.mode == "manual":
            start_seconds = request.start_seconds
            end_seconds = request.end_seconds

            if start_seconds is None or end_seconds is None:
                raise ClipValidationError(
                    "Waktu mulai dan selesai wajib diisi."
                )

            if not math.isfinite(start_seconds) or not math.isfinite(
                end_seconds
            ):
                raise ClipValidationError("Waktu clip tidak valid.")

            if start_seconds < 0:
                raise ClipValidationError(
                    "Waktu mulai tidak boleh kurang dari 0."
                )

            if end_seconds <= start_seconds:
                raise ClipValidationError(
                    "Waktu selesai harus lebih besar dari waktu mulai."
                )

            if end_seconds > duration + 0.5:
                raise ClipValidationError(
                    "Waktu selesai melebihi durasi video."
                )

            end_seconds = min(end_seconds, duration)
            clip_duration = end_seconds - start_seconds

            if clip_duration < settings.min_clip_seconds:
                raise ClipValidationError(
                    "Durasi clip minimal "
                    f"{settings.min_clip_seconds} detik."
                )

            if clip_duration > settings.max_clip_seconds:
                raise ClipValidationError(
                    "Durasi clip maksimal "
                    f"{settings.max_clip_seconds} detik."
                )

            return [(start_seconds, end_seconds)]

        split_seconds = request.split_seconds

        if split_seconds is None:
            raise ClipValidationError("Durasi split wajib diisi.")

        if not math.isfinite(split_seconds) or split_seconds <= 0:
            raise ClipValidationError("Durasi split tidak valid.")

        if split_seconds < settings.min_clip_seconds:
            raise ClipValidationError(
                "Durasi split minimal "
                f"{settings.min_clip_seconds} detik."
            )

        if split_seconds >= duration:
            return [(0.0, duration)]

        segments: list[tuple[float, float]] = []
        start_seconds = 0.0

        while start_seconds < duration - 1e-6:
            end_seconds = min(start_seconds + split_seconds, duration)
            segments.append((start_seconds, end_seconds))
            start_seconds = end_seconds

        if len(segments) > settings.max_clips_per_request:
            raise ClipValidationError(
                "Jumlah clip melebihi batas "
                f"{settings.max_clips_per_request} clip per permintaan."
            )

        return segments

    def _run_clip(self, clip_id: str) -> None:
        with self._lock:
            job = self._jobs.get(clip_id)

        if not job:
            return

        clip_dir = self.storage_dir / clip_id

        try:
            if job.cancel_event.is_set():
                raise ClipCancelled()

            clip_dir.mkdir(parents=True, exist_ok=True)
            output_path = clip_dir / "clip.mp4"

            self._update(job, status="processing", progress=0.0)
            self._run_ffmpeg(job, output_path)

            if not output_path.exists() or not output_path.is_file():
                raise ClipProcessingError(
                    "File clip tidak ditemukan setelah proses selesai.",
                    "clip_file_missing",
                )

            if output_path.stat().st_size == 0:
                raise ClipProcessingError(
                    "File clip kosong setelah proses selesai.",
                    "clip_file_empty",
                )

            if job.cancel_event.is_set():
                raise ClipCancelled()

            start_label = self._format_seconds(job.start_seconds)
            end_label = self._format_seconds(job.end_seconds)
            filename = sanitize_filename(
                f"{job.source_title or 'Video'} {start_label}-{end_label}",
                job.source_video_id,
                "mp4",
            )

            self._update(
                job,
                status="completed",
                progress=100.0,
                filename=filename,
                file_path=output_path.resolve(),
                error=None,
                error_code=None,
            )
        except ClipCancelled:
            self._update(
                job,
                status="cancelled",
                error="Clip dibatalkan.",
                error_code="cancelled",
            )
            self._remove_clip_dir(clip_id)
        except ClipProcessingError as error:
            self._update(
                job,
                status="failed",
                error=str(error),
                error_code=error.code,
            )
            self._remove_clip_dir(clip_id)
        except Exception:
            logger.exception("Clip job %s gagal.", clip_id)

            if job.cancel_event.is_set():
                self._update(
                    job,
                    status="cancelled",
                    error="Clip dibatalkan.",
                    error_code="cancelled",
                )
            else:
                self._update(
                    job,
                    status="failed",
                    error="Terjadi kesalahan saat memotong video.",
                    error_code="internal_error",
                )

            self._remove_clip_dir(clip_id)

    def _run_ffmpeg(self, job: ClipJob, output_path: Path) -> None:
        source_path = job.source_file_path

        if (
            not source_path
            or not source_path.exists()
            or not source_path.is_file()
        ):
            raise ClipProcessingError(
                "File video sumber tidak ditemukan.",
                "source_missing",
            )

        duration = max(0.1, job.end_seconds - job.start_seconds)
        command = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{job.start_seconds:.3f}",
            "-i",
            str(source_path),
            "-t",
            f"{duration:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            "-progress",
            "pipe:1",
            "-nostats",
            str(output_path),
        ]

        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except FileNotFoundError as error:
            raise ClipProcessingError(
                "ffmpeg tidak ditemukan di server.",
                "ffmpeg_missing",
            ) from error

        timer = threading.Timer(
            settings.clip_timeout_seconds,
            self._kill_process,
            args=(process,),
        )
        timer.start()

        try:
            if process.stdout:
                for raw_line in process.stdout:
                    line = raw_line.strip()

                    if line.startswith("out_time_ms="):
                        raw_value = line.split("=", 1)[1]

                        try:
                            out_seconds = int(raw_value) / 1_000_000
                        except ValueError:
                            continue

                        progress = min(
                            99.0,
                            round((out_seconds / duration) * 100, 1),
                        )
                        self._update(job, progress=progress)
                    elif line.startswith("progress=end"):
                        break

            return_code = process.wait()
        finally:
            timer.cancel()

            if process.poll() is None:
                self._kill_process(process)

        stderr = process.stderr.read() if process.stderr else ""

        if job.cancel_event.is_set():
            raise ClipCancelled()

        if return_code != 0:
            logger.error(
                "ffmpeg clip %s gagal (code=%s): %s",
                job.clip_id,
                return_code,
                stderr[-1000:],
            )

            if return_code == -9:
                raise ClipProcessingError(
                    "Waktu clipping melebihi batas.",
                    "timeout",
                )

            raise ClipProcessingError(
                "Gagal memotong video. Pastikan file sumber valid.",
                "ffmpeg_failed",
            )

    def _update(self, job: ClipJob, **fields: Any) -> None:
        with self._lock:
            for key, value in fields.items():
                setattr(job, key, value)

            job.updated_at = datetime.now(timezone.utc)

    def _remove_clip_dir(self, clip_id: str) -> None:
        clip_dir = self.storage_dir / clip_id

        if not is_path_within(clip_dir, self.storage_dir):
            return

        if clip_dir.exists():
            shutil.rmtree(clip_dir, ignore_errors=True)

    def _job_to_dict(self, job: ClipJob) -> dict[str, Any]:
        return {
            "clip_id": job.clip_id,
            "source_job_id": job.source_job_id,
            "mode": job.mode,
            "status": job.status,
            "progress": job.progress,
            "start_seconds": job.start_seconds,
            "end_seconds": job.end_seconds,
            "filename": job.filename,
            "error": job.error,
            "error_code": job.error_code,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
        }

    @staticmethod
    def _kill_process(process: Any) -> None:
        try:
            process.kill()
        except Exception:
            pass

    @staticmethod
    def _format_seconds(seconds: float) -> str:
        total = max(0, int(round(seconds)))
        minutes = total // 60
        remaining = total % 60
        return f"{minutes}:{remaining:02d}"