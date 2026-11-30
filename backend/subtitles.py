import logging
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from config import settings

logger = logging.getLogger(__name__)


class SubtitlesUnavailable(Exception):
    pass


class SubtitlesTimeout(Exception):
    pass


class SubtitlesCancelled(Exception):
    pass


@dataclass
class Segment:
    start: float
    end: float
    text: str


_model_cache: dict[tuple[str, str], object] = {}


def _load_model(model_size: str, compute_type: str):
    key = (model_size, compute_type)

    if key in _model_cache:
        return _model_cache[key]

    try:
        from faster_whisper import WhisperModel
    except Exception as error:  # pragma: no cover - depends on environment
        raise SubtitlesUnavailable(
            "faster-whisper tidak tersedia di server."
        ) from error

    cache_dir = settings.whisper_cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)

    try:
        model = WhisperModel(
            model_size,
            device="cpu",
            compute_type=compute_type,
            download_root=str(cache_dir),
        )
    except Exception as error:
        raise SubtitlesUnavailable(
            f"Model whisper gagal dimuat: {error}"
        ) from error

    _model_cache[key] = model
    return model


def transcribe(
    video_path: str | Path,
    language: str | None = None,
    model_size: str | None = None,
    compute_type: str | None = None,
    timeout: float | None = None,
    cancel_event: threading.Event | None = None,
) -> list[Segment]:
    model_size = model_size or settings.whisper_model
    compute_type = compute_type or settings.whisper_compute_type
    language = language or settings.whisper_language
    timeout = settings.subtitle_timeout_seconds if timeout is None else timeout

    model = _load_model(model_size, compute_type)

    language_option = None if language in (None, "", "auto") else language
    beam_size = settings.whisper_beam_size
    cpu_threads = settings.whisper_cpu_threads

    try:
        segments_iter, _info = model.transcribe(
            str(video_path),
            language=language_option,
            vad_filter=True,
            beam_size=beam_size,
            cpu_threads=cpu_threads,
        )
    except Exception as error:
        raise SubtitlesUnavailable(
            f"Transkripsi gagal: {error}"
        ) from error

    result: list[Segment] = []
    deadline = time.monotonic() + timeout

    for segment in segments_iter:
        if cancel_event is not None and cancel_event.is_set():
            raise SubtitlesCancelled("Transkripsi dibatalkan.")

        if time.monotonic() > deadline:
            raise SubtitlesTimeout(
                f"Transkripsi melebihi batas {timeout:.0f} detik."
            )

        text = (segment.text or "").strip()

        if not text:
            continue

        result.append(
            Segment(start=segment.start, end=segment.end, text=text)
        )

    return result


def _format_timestamp(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0

    total = int(seconds)
    millis = int(round((seconds - total) * 1000))

    if millis >= 1000:
        total += 1
        millis -= 1000

    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60

    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def write_srt(segments: list[Segment], path: str | Path) -> Path:
    lines: list[str] = []

    for index, segment in enumerate(segments, start=1):
        lines.append(str(index))
        lines.append(
            f"{_format_timestamp(segment.start)} --> "
            f"{_format_timestamp(segment.end)}"
        )
        lines.append(segment.text)
        lines.append("")

    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8")

    return output_path


def _escape_filter_path(path: str) -> str:
    return (
        path.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )


def burn(
    video_in: str | Path,
    video_out: str | Path,
    srt_path: str | Path,
    font_size: int | None = None,
) -> None:
    font_size = font_size or settings.subtitle_font_size
    escaped = _escape_filter_path(str(srt_path))
    video_filter = (
        f"subtitles='{escaped}':"
        f"force_style='FontSize={font_size},Alignment=2,MarginV=40'"
    )

    command = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video_in),
        "-vf",
        video_filter,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(video_out),
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=settings.clip_timeout_seconds,
        )
    except FileNotFoundError as error:
        raise SubtitlesUnavailable(
            "ffmpeg tidak ditemukan di server."
        ) from error
    except subprocess.TimeoutExpired as error:
        raise SubtitlesUnavailable(
            "Waktu burn subtitle melebihi batas."
        ) from error

    if result.returncode != 0:
        raise SubtitlesUnavailable(
            f"ffmpeg burn subtitle gagal: {result.stderr[-500:]}"
        )


def generate(
    video_path: str | Path,
    srt_path: str | Path,
    language: str | None = None,
    font_size: int | None = None,
    timeout: float | None = None,
    cancel_event: threading.Event | None = None,
) -> None:
    segments = transcribe(
        video_path,
        language=language,
        timeout=timeout,
        cancel_event=cancel_event,
    )
    write_srt(segments, srt_path)

    if not segments:
        raise SubtitlesUnavailable("Tidak ada teks yang ditemukan.")