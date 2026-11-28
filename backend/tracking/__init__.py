import logging
from pathlib import Path

from tracking import audio, detector
from tracking.crop_plan import CropPlan
from tracking.planner import DEFAULT_SAMPLE_FPS, plan_crop

logger = logging.getLogger(__name__)


def analyze(
    video_path: str | Path,
    start: float,
    end: float,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
) -> CropPlan:
    path = str(video_path)

    try:
        detection = detector.detect(path, start, end, sample_fps)
    except detector.TrackingUnavailable as error:
        logger.info("Speaker tracking dilewati: %s", error)
        return CropPlan(
            source_width=0,
            source_height=0,
            tracking=False,
            fallback=True,
        )

    if detection.source_width <= 0 or detection.source_height <= 0:
        return CropPlan(
            source_width=0,
            source_height=0,
            tracking=False,
            fallback=True,
        )

    try:
        speech = audio.detect_speech(path, start, end)
    except audio.SpeechDetectionUnavailable as error:
        logger.info("Analisis audio dilewati: %s", error)
        speech = []

    return plan_crop(
        detection.samples,
        speech,
        detection.source_width,
        detection.source_height,
        max(0.1, end - start),
        sample_fps=sample_fps,
    )