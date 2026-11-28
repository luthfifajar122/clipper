from dataclasses import dataclass, field

from tracking.crop_plan import CropKeyframe, CropPlan

DEFAULT_SAMPLE_FPS = 5.0
DEFAULT_DWELL_SECONDS = 0.6
DEFAULT_SMOOTHING = 0.25
DEFAULT_MAX_SPEED = 900.0
DEFAULT_DUO_DISTANCE_RATIO = 0.55
DEFAULT_MIN_ACTIVITY = 0.08
DEFAULT_ACTIVITY_WINDOW = 0.5


@dataclass
class FaceBox:
    cx: float
    cy: float
    width: float
    height: float
    mouth: float = 0.0


@dataclass
class FaceSample:
    time: float
    faces: list[FaceBox] = field(default_factory=list)


@dataclass
class SpeechSegment:
    start: float
    end: float


def _clamp(value: float, low: float, high: float) -> float:
    if high < low:
        return low
    return max(low, min(high, value))


def _smoothstep(previous: float, target: float, factor: float) -> float:
    return previous + (target - previous) * _clamp(factor, 0.0, 1.0)


def _mouth_activity(
    samples: list[FaceSample],
    face_index: int,
    start: float,
    end: float,
) -> float:
    values: list[float] = []

    for sample in samples:
        if sample.time < start or sample.time > end:
            continue

        if face_index >= len(sample.faces):
            continue

        values.append(sample.faces[face_index].mouth)

    if len(values) < 2:
        return 0.0

    activity = 0.0

    for previous, current in zip(values, values[1:]):
        activity += abs(current - previous)

    return activity / (len(values) - 1)


def _active_face_index(
    samples: list[FaceSample],
    start: float,
    end: float,
) -> tuple[int | None, float]:
    best_index: int | None = None
    best_activity = 0.0
    face_count = 0

    for sample in samples:
        if sample.time < start or sample.time > end:
            continue

        face_count = max(face_count, len(sample.faces))

    if face_count == 0:
        return None, 0.0

    for face_index in range(face_count):
        activity = _mouth_activity(samples, face_index, start, end)

        if activity > best_activity:
            best_activity = activity
            best_index = face_index

    return best_index, best_activity


def _is_speech(speech: list[SpeechSegment], time: float) -> bool:
    if not speech:
        return True

    for segment in speech:
        if segment.start <= time <= segment.end:
            return True

    return False


def _resolve_target(
    samples: list[FaceSample],
    speech: list[SpeechSegment],
    duration: float,
    source_width: int,
    dwell_seconds: float,
    duo_distance_ratio: float,
    min_activity: float,
    activity_window: float,
) -> list[tuple[float, float, float]]:
    targets: list[tuple[float, float, float]] = []
    current_index: int | None = None
    last_switch = -dwell_seconds

    times = sorted({sample.time for sample in samples})
    by_time = {sample.time: sample for sample in samples}

    for time in times:
        sample = by_time[time]

        if not sample.faces:
            targets.append((time, source_width / 2, 0.0))
            continue

        speaking = _is_speech(speech, time)
        candidate_index: int | None = None
        candidate_activity = 0.0

        if speaking:
            window_start = time - activity_window
            window_end = time + activity_window
            candidate_index, candidate_activity = _active_face_index(
                samples, window_start, window_end
            )

        if (
            candidate_index is not None
            and candidate_activity >= min_activity
            and (current_index is None or candidate_index != current_index)
            and time - last_switch >= dwell_seconds
        ):
            current_index = candidate_index
            last_switch = time

        if current_index is None or current_index >= len(sample.faces):
            current_index = 0 if sample.faces else None

        if current_index is None:
            targets.append((time, source_width / 2, 0.0))
            continue

        primary = sample.faces[current_index]
        target_x = primary.cx

        duo_index = _find_duo_partner(
            sample, current_index, source_width, duo_distance_ratio
        )

        if duo_index is not None:
            partner = sample.faces[duo_index]
            target_x = (primary.cx + partner.cx) / 2

        targets.append((time, target_x, primary.cy))

    return targets


def _find_duo_partner(
    sample: FaceSample,
    primary_index: int,
    source_width: int,
    duo_distance_ratio: float,
) -> int | None:
    if len(sample.faces) < 2:
        return None

    primary = sample.faces[primary_index]
    max_distance = source_width * duo_distance_ratio
    best_index: int | None = None
    best_distance = max_distance

    for index, face in enumerate(sample.faces):
        if index == primary_index:
            continue

        distance = abs(face.cx - primary.cx)

        if distance <= best_distance:
            best_distance = distance
            best_index = index

    return best_index


def plan_crop(
    samples: list[FaceSample],
    speech: list[SpeechSegment],
    source_width: int,
    source_height: int,
    duration: float,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
    dwell_seconds: float = DEFAULT_DWELL_SECONDS,
    smoothing: float = DEFAULT_SMOOTHING,
    max_speed: float = DEFAULT_MAX_SPEED,
    duo_distance_ratio: float = DEFAULT_DUO_DISTANCE_RATIO,
    min_activity: float = DEFAULT_MIN_ACTIVITY,
    activity_window: float = DEFAULT_ACTIVITY_WINDOW,
) -> CropPlan:
    plan = CropPlan(
        source_width=source_width,
        source_height=source_height,
        tracking=True,
        fallback=False,
    )

    if source_width <= 0 or source_height <= 0 or not samples:
        return _fallback_plan(source_width, source_height, duration)

    if not any(sample.faces for sample in samples):
        return _fallback_plan(source_width, source_height, duration)

    targets = _resolve_target(
        samples,
        speech,
        duration,
        source_width,
        dwell_seconds,
        duo_distance_ratio,
        min_activity,
        activity_window,
    )

    if not targets:
        return _fallback_plan(source_width, source_height, duration)

    interval = 1.0 / max(1.0, sample_fps)
    smoothed_x = targets[0][1]
    smoothed_y = targets[0][2]
    previous_time = targets[0][0]

    for time, target_x, target_y in targets:
        elapsed = max(0.0, time - previous_time)
        max_step = max_speed * elapsed if elapsed > 0 else max_speed

        candidate_x = _smoothstep(smoothed_x, target_x, smoothing)
        candidate_y = _smoothstep(smoothed_y, target_y, smoothing)

        smoothed_x = _clamp(
            candidate_x, smoothed_x - max_step, smoothed_x + max_step
        )
        smoothed_y = _clamp(
            candidate_y, smoothed_y - max_step, smoothed_y + max_step
        )

        plan.keyframes.append(
            CropKeyframe(time=time, cx=smoothed_x, cy=smoothed_y)
        )
        previous_time = time

    if not plan.keyframes:
        return _fallback_plan(source_width, source_height, duration)

    return plan


def _fallback_plan(
    source_width: int,
    source_height: int,
    duration: float,
) -> CropPlan:
    safe_width = source_width if source_width > 0 else 1
    safe_height = source_height if source_height > 0 else 1

    return CropPlan(
        source_width=safe_width,
        source_height=safe_height,
        keyframes=[CropKeyframe(time=0.0, cx=safe_width / 2, cy=safe_height / 2)],
        tracking=False,
        fallback=True,
    )