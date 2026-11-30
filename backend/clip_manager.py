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
from schemas import ClipRequest, EditSegment
from tracking import analyze as analyze_speaker_tracking
from tracking.crop_plan import (
    CropKeyframe,
    CropPlan,
    build_video_filter,
    compute_layout,
    to_sendcmd,
)
from validation import is_path_within, sanitize_filename


logger = logging.getLogger(__name__)

ACTIVE_CLIP_STATUSES = {"queued", "processing"}

CLIP_WIDTH = 1080
CLIP_HEIGHT = 1920
CLIP_VIDEO_FILTER = (
    f"scale={CLIP_WIDTH}:{CLIP_HEIGHT}:force_original_aspect_ratio=increase,"
    f"crop={CLIP_WIDTH}:{CLIP_HEIGHT},setsar=1"
)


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
    tracking: bool = False
    tracking_fallback: bool = False
    crop_cx: float | None = None
    crop_cy: float | None = None
    segments: list[EditSegment] | None = None
    subtitles: bool = False
    subtitle_status: str = "none"
    subtitle_language: str | None = None
    phase: str = "queued"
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

        if request.tracking is None:
            tracking_enabled = settings.speaker_tracking_enabled
        else:
            tracking_enabled = bool(request.tracking)

        crop_cx = request.crop_cx
        crop_cy = request.crop_cy

        if request.subtitles is None:
            subtitles_enabled = settings.subtitles_enabled
        else:
            subtitles_enabled = bool(request.subtitles)

        subtitle_language = request.subtitle_language

        edit_segments: list[EditSegment] | None = None

        if request.mode == "edit":
            edit_segments = self._validate_edit_segments(request, duration)
            tracking_enabled = False

        if request.mode == "framing":
            crop_cx = 0.5 if crop_cx is None else crop_cx
            crop_cy = 0.5 if crop_cy is None else crop_cy

            if not math.isfinite(crop_cx) or not (0.0 <= crop_cx <= 1.0):
                raise ClipValidationError(
                    "Posisi crop horizontal tidak valid (0..1)."
                )

            if not math.isfinite(crop_cy) or not (0.0 <= crop_cy <= 1.0):
                raise ClipValidationError(
                    "Posisi crop vertikal tidak valid (0..1)."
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
                tracking=tracking_enabled,
                crop_cx=crop_cx,
                crop_cy=crop_cy,
                segments=edit_segments,
                subtitles=subtitles_enabled,
                subtitle_language=subtitle_language,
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
        if request.mode == "edit":
            return [self._edit_overall_range(request, duration)]

        if request.mode in ("manual", "framing"):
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

        return segments

    def _validate_edit_segments(
        self,
        request: ClipRequest,
        duration: float,
    ) -> list[EditSegment]:
        raw_segments = request.segments

        if not raw_segments:
            raise ClipValidationError(
                "Segmen edit wajib diisi minimal satu."
            )

        if len(raw_segments) > settings.max_edit_segments:
            raise ClipValidationError(
                "Jumlah segmen melebihi batas "
                f"{settings.max_edit_segments}."
            )

        validated: list[EditSegment] = []
        previous_end = -1.0

        for segment in raw_segments:
            start_seconds = segment.start_seconds
            end_seconds = segment.end_seconds
            crop_cx = segment.crop_cx
            crop_cy = segment.crop_cy

            if not math.isfinite(start_seconds) or not math.isfinite(
                end_seconds
            ):
                raise ClipValidationError("Waktu segmen tidak valid.")

            if start_seconds < 0:
                raise ClipValidationError(
                    "Waktu mulai segmen tidak boleh kurang dari 0."
                )

            if end_seconds <= start_seconds:
                raise ClipValidationError(
                    "Waktu selesai segmen harus lebih besar dari mulai."
                )

            if end_seconds > duration + 0.5:
                raise ClipValidationError(
                    "Waktu segmen melebihi durasi video."
                )

            if start_seconds < previous_end - 1e-6:
                raise ClipValidationError(
                    "Segmen tidak boleh tumpang tindih."
                )

            if end_seconds - start_seconds < settings.min_clip_seconds:
                raise ClipValidationError(
                    "Durasi segmen minimal "
                    f"{settings.min_clip_seconds} detik."
                )

            if not math.isfinite(crop_cx) or not (0.0 <= crop_cx <= 1.0):
                raise ClipValidationError(
                    "Posisi crop horizontal tidak valid (0..1)."
                )

            if not math.isfinite(crop_cy) or not (0.0 <= crop_cy <= 1.0):
                raise ClipValidationError(
                    "Posisi crop vertikal tidak valid (0..1)."
                )

            validated.append(
                EditSegment(
                    start_seconds=start_seconds,
                    end_seconds=min(end_seconds, duration),
                    crop_cx=crop_cx,
                    crop_cy=crop_cy,
                )
            )
            previous_end = end_seconds

        return validated

    def _edit_overall_range(
        self,
        request: ClipRequest,
        duration: float,
    ) -> tuple[float, float]:
        validated = self._validate_edit_segments(request, duration)
        overall_start = validated[0].start_seconds
        overall_end = max(segment.end_seconds for segment in validated)

        return overall_start, overall_end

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

            self._update(job, status="processing", progress=0.0, phase="rendering")

            if job.mode == "edit":
                self._run_ffmpeg_edit(job, output_path)
            else:
                video_filter = self._prepare_video_filter(job, clip_dir)
                self._run_ffmpeg(job, output_path, video_filter)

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

            if job.subtitles:
                self._apply_subtitles(job, output_path, clip_dir)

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
                phase="done",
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

    def _apply_subtitles(
        self,
        job: ClipJob,
        output_path: Path,
        clip_dir: Path,
    ) -> None:
        from subtitles import (
            SubtitlesCancelled,
            SubtitlesTimeout,
            SubtitlesUnavailable,
            burn,
            generate,
        )

        srt_path = clip_dir / "clip.srt"
        burned_path = clip_dir / "clip_sub.mp4"

        try:
            self._update(job, phase="transcribing", progress=88.0)
            generate(
                output_path,
                srt_path,
                language=job.subtitle_language,
                timeout=settings.subtitle_timeout_seconds,
                cancel_event=job.cancel_event,
            )

            if job.cancel_event.is_set():
                raise ClipCancelled()

            self._update(job, phase="burning", progress=96.0)
            burn(output_path, burned_path, srt_path)

            if burned_path.exists() and burned_path.stat().st_size > 0:
                shutil.move(str(burned_path), str(output_path))
                self._update(job, subtitle_status="done", phase="done")
            else:
                self._update(job, subtitle_status="failed", phase="done")
        except ClipCancelled:
            raise
        except SubtitlesCancelled:
            raise ClipCancelled()
        except SubtitlesTimeout as error:
            logger.info("Subtitle %s timeout: %s", job.clip_id, error)
            self._update(job, subtitle_status="failed", phase="done")
        except SubtitlesUnavailable as error:
            message = str(error)
            logger.info("Subtitle %s dilewati: %s", job.clip_id, message)

            if "tidak tersedia" in message or "gagal dimuat" in message:
                self._update(
                    job, subtitle_status="unavailable", phase="done"
                )
            else:
                self._update(job, subtitle_status="failed", phase="done")
        except Exception:
            logger.exception("Subtitle %s gagal.", job.clip_id)
            self._update(job, subtitle_status="failed", phase="done")
        finally:
            for path in (srt_path, burned_path):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _prepare_video_filter(self, job: ClipJob, clip_dir: Path) -> str:
        if job.mode == "framing" and job.source_file_path:
            return self._prepare_framing_filter(job, clip_dir)

        if not job.tracking or not job.source_file_path:
            return CLIP_VIDEO_FILTER

        if job.cancel_event.is_set():
            raise ClipCancelled()

        try:
            plan = analyze_speaker_tracking(
                job.source_file_path,
                job.start_seconds,
                job.end_seconds,
                settings.tracking_sample_fps,
            )
        except Exception:
            logger.exception("Analisis speaker tracking %s gagal.", job.clip_id)
            self._update(job, tracking_fallback=True)
            return CLIP_VIDEO_FILTER

        if job.cancel_event.is_set():
            raise ClipCancelled()

        if plan.is_empty or not plan.tracking:
            self._update(job, tracking_fallback=True)
            return CLIP_VIDEO_FILTER

        try:
            sendcmd_path = clip_dir / "crop_sendcmd.txt"
            to_sendcmd(plan, sendcmd_path)
            filter_chain = build_video_filter(plan, sendcmd_path)
        except Exception:
            logger.exception(
                "Gagal menyiapkan crop dinamis %s.", job.clip_id
            )
            self._update(job, tracking_fallback=True)
            return CLIP_VIDEO_FILTER

        self._update(job, tracking_fallback=plan.fallback)
        return filter_chain

    def _prepare_framing_filter(self, job: ClipJob, clip_dir: Path) -> str:
        source_path = job.source_file_path

        try:
            source_width, source_height = self._probe_dimensions(source_path)
        except Exception:
            logger.exception(
                "Gagal membaca dimensi sumber untuk framing %s.", job.clip_id
            )
            self._update(job, tracking_fallback=True)
            return CLIP_VIDEO_FILTER

        if source_width <= 0 or source_height <= 0:
            self._update(job, tracking_fallback=True)
            return CLIP_VIDEO_FILTER

        cx = 0.5 if job.crop_cx is None else job.crop_cx
        cy = 0.5 if job.crop_cy is None else job.crop_cy
        plan = CropPlan(
            source_width=source_width,
            source_height=source_height,
            keyframes=[
                CropKeyframe(
                    time=0.0,
                    cx=cx * source_width,
                    cy=cy * source_height,
                )
            ],
            tracking=False,
            fallback=False,
        )

        try:
            sendcmd_path = clip_dir / "crop_sendcmd.txt"
            to_sendcmd(plan, sendcmd_path)
            filter_chain = build_video_filter(plan, sendcmd_path)
        except Exception:
            logger.exception(
                "Gagal menyiapkan crop framing %s.", job.clip_id
            )
            self._update(job, tracking_fallback=True)
            return CLIP_VIDEO_FILTER

        self._update(job, tracking_fallback=False)
        return filter_chain

    @staticmethod
    def _probe_dimensions(source_path: Path) -> tuple[int, int]:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=s=x:p=0",
                str(source_path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )

        raw = result.stdout.strip().splitlines()[0]
        width_str, height_str = raw.split("x")[:2]

        return int(width_str), int(height_str)

    def _run_ffmpeg(
        self,
        job: ClipJob,
        output_path: Path,
        video_filter: str = CLIP_VIDEO_FILTER,
    ) -> None:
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
            "-vf",
            video_filter,
            "-pix_fmt",
            "yuv420p",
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

        self._execute_ffmpeg(job, command, duration)

    def _run_ffmpeg_edit(self, job: ClipJob, output_path: Path) -> None:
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

        segments = job.segments

        if not segments:
            raise ClipProcessingError(
                "Segmen edit tidak tersedia.",
                "edit_segments_missing",
            )

        try:
            source_width, source_height = self._probe_dimensions(source_path)
        except Exception:
            logger.exception(
                "Gagal membaca dimensi sumber untuk edit %s.", job.clip_id
            )
            self._update(job, tracking_fallback=True)
            source_width, source_height = 0, 0

        new_width, new_height, max_x, max_y = compute_layout(
            source_width or CLIP_WIDTH,
            source_height or CLIP_HEIGHT,
        )

        command: list[str] = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
        ]

        for segment in segments:
            segment_duration = max(0.1, segment.end_seconds - segment.start_seconds)
            command += [
                "-ss",
                f"{segment.start_seconds:.3f}",
                "-t",
                f"{segment_duration:.3f}",
                "-i",
                str(source_path),
            ]

        parts: list[str] = []
        for index, segment in enumerate(segments):
            offset_x, offset_y = self._segment_crop_offset(
                segment, source_width, source_height, new_width, new_height,
                max_x, max_y,
            )
            parts.append(
                f"[{index}:v]scale={new_width}:{new_height},"
                f"crop={CLIP_WIDTH}:{CLIP_HEIGHT}:{offset_x}:{offset_y},"
                f"setsar=1[v{index}]"
            )
            parts.append(f"[{index}:a]anull[a{index}]")

        concat_inputs = "".join(
            f"[v{index}][a{index}]" for index in range(len(segments))
        )
        parts.append(
            f"{concat_inputs}concat=n={len(segments)}:v=1:a=1[v][a]"
        )

        command += [
            "-filter_complex",
            ";".join(parts),
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-pix_fmt",
            "yuv420p",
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

        total_duration = sum(
            max(0.1, segment.end_seconds - segment.start_seconds)
            for segment in segments
        )
        self._execute_ffmpeg(job, command, total_duration)

    @staticmethod
    def _segment_crop_offset(
        segment: EditSegment,
        source_width: int,
        source_height: int,
        new_width: int,
        new_height: int,
        max_x: int,
        max_y: int,
    ) -> tuple[int, int]:
        if source_width <= 0 or source_height <= 0:
            return 0, 0

        scale = new_width / source_width
        scaled_cx = segment.crop_cx * source_width * scale
        scaled_cy = segment.crop_cy * source_height * scale

        offset_x = max(0, min(max_x, int(round(scaled_cx - CLIP_WIDTH / 2))))
        offset_y = max(0, min(max_y, int(round(scaled_cy - CLIP_HEIGHT / 2))))

        return offset_x, offset_y

    def _execute_ffmpeg(
        self,
        job: ClipJob,
        command: list[str],
        duration: float,
    ) -> None:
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
                            85.0,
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
            "tracking": job.tracking,
            "tracking_fallback": job.tracking_fallback,
            "crop_cx": job.crop_cx,
            "crop_cy": job.crop_cy,
            "segments": [
                segment.model_dump(mode="json")
                for segment in job.segments
            ]
            if job.segments
            else None,
            "subtitles": job.subtitles,
            "subtitle_status": job.subtitle_status,
            "phase": job.phase,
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