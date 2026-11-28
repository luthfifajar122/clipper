import logging
import subprocess

from tracking.planner import SpeechSegment

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_MS / 1000)
BYTES_PER_SAMPLE = 2


class SpeechDetectionUnavailable(Exception):
    pass


def _load_vad():
    try:
        import webrtcvad
    except Exception as error:  # pragma: no cover - depends on environment
        raise SpeechDetectionUnavailable(
            "webrtcvad tidak tersedia di server."
        ) from error

    return webrtcvad.Vad(2)


def _extract_pcm(video_path: str, start: float, duration: float) -> bytes:
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, start):.3f}",
        "-i",
        video_path,
        "-t",
        f"{max(0.1, duration):.3f}",
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "pipe:1",
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            timeout=600,
            check=True,
        )
    except FileNotFoundError as error:
        raise SpeechDetectionUnavailable(
            "ffmpeg tidak ditemukan di server."
        ) from error
    except subprocess.CalledProcessError as error:
        raise SpeechDetectionUnavailable(
            "Gagal mengekstrak audio untuk analisis pembicara."
        ) from error

    return result.stdout


def detect_speech(
    video_path: str,
    start: float,
    end: float,
) -> list[SpeechSegment]:
    vad = _load_vad()
    duration = max(0.1, end - start)
    pcm = _extract_pcm(video_path, start, duration)

    frame_bytes = FRAME_SAMPLES * BYTES_PER_SAMPLE
    segments: list[SpeechSegment] = []
    segment_start: float | None = None
    offset = 0
    index = 0

    while offset + frame_bytes <= len(pcm):
        frame = pcm[offset : offset + frame_bytes]
        offset += frame_bytes
        time = start + (index * FRAME_MS) / 1000.0

        try:
            is_speech = vad.is_speech(frame, SAMPLE_RATE)
        except Exception:
            is_speech = False

        if is_speech and segment_start is None:
            segment_start = time
        elif not is_speech and segment_start is not None:
            segments.append(
                SpeechSegment(start=segment_start, end=time)
            )
            segment_start = None

        index += 1

    if segment_start is not None:
        segments.append(SpeechSegment(start=segment_start, end=end))

    return segments