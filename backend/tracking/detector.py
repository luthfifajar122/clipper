import logging
from dataclasses import dataclass

from tracking.planner import FaceBox, FaceSample

logger = logging.getLogger(__name__)

DEFAULT_SAMPLE_FPS = 5.0

_LIP_UPPER = 13
_LIP_LOWER = 14
_MOUTH_LEFT = 61
_MOUTH_RIGHT = 291


class TrackingUnavailable(Exception):
    pass


@dataclass
class DetectionResult:
    source_width: int
    source_height: int
    samples: list[FaceSample]


def _load_face_mesh():
    try:
        import mediapipe as mp
    except Exception as error:  # pragma: no cover - depends on environment
        raise TrackingUnavailable(
            "mediapipe tidak tersedia di server."
        ) from error

    solutions = getattr(mp, "solutions", None)

    if solutions is None or not hasattr(solutions, "face_mesh"):
        raise TrackingUnavailable(
            "mediapipe face_mesh tidak tersedia pada versi ini."
        )

    return solutions.face_mesh.FaceMesh(
        static_image_mode=False,
        max_num_faces=4,
        refine_landmarks=True,
        min_detection_confidence=0.4,
        min_tracking_confidence=0.4,
    )


def _pixel_distance(
    first: dict,
    second: dict,
    width: float,
    height: float,
) -> float:
    dx = (first["x"] - second["x"]) * width
    dy = (first["y"] - second["y"]) * height
    return (dx * dx + dy * dy) ** 0.5


def _mouth_openness(landmarks: list[dict], width: float, height: float) -> float:
    inner = _pixel_distance(
        landmarks[_LIP_UPPER], landmarks[_LIP_LOWER], width, height
    )
    outer = _pixel_distance(
        landmarks[_MOUTH_LEFT], landmarks[_MOUTH_RIGHT], width, height
    )

    if outer <= 1e-6:
        return 0.0

    ratio = inner / outer
    normalized = (ratio - 0.02) / (0.22 - 0.02)

    return max(0.0, min(1.0, normalized))


def _face_box(landmarks: list[dict]) -> FaceBox:
    xs = [point["x"] for point in landmarks]
    ys = [point["y"] for point in landmarks]

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)

    return FaceBox(
        cx=(min_x + max_x) / 2,
        cy=(min_y + max_y) / 2,
        width=max_x - min_x,
        height=max_y - min_y,
    )


def detect(
    video_path: str,
    start: float,
    end: float,
    sample_fps: float = DEFAULT_SAMPLE_FPS,
) -> DetectionResult:
    try:
        import cv2
    except Exception as error:  # pragma: no cover - depends on environment
        raise TrackingUnavailable(
            "opencv tidak tersedia di server."
        ) from error

    face_mesh = _load_face_mesh()
    capture = cv2.VideoCapture(video_path)

    if not capture.isOpened():
        raise TrackingUnavailable("Video sumber tidak dapat dibuka.")

    try:
        source_width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        source_height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        source_fps = capture.get(cv2.CAP_PROP_FPS) or sample_fps

        if source_width <= 0 or source_height <= 0:
            raise TrackingUnavailable("Dimensi video tidak valid.")

        capture.set(cv2.CAP_PROP_POS_MSEC, max(0.0, start) * 1000.0)

        samples: list[FaceSample] = []
        interval = 1.0 / max(0.1, sample_fps)
        next_time = start
        frame_index = 0

        while True:
            ok, frame = capture.read()

            if not ok:
                break

            current_time = start + frame_index / source_fps

            if current_time > end:
                break

            if current_time + 1e-6 >= next_time:
                samples.append(
                    _process_frame(face_mesh, frame, current_time)
                )
                next_time += interval

            frame_index += 1
    finally:
        capture.release()
        face_mesh.close()

    return DetectionResult(
        source_width=source_width,
        source_height=source_height,
        samples=samples,
    )


def _process_frame(face_mesh, frame, current_time: float) -> FaceSample:
    import cv2

    height, width = frame.shape[:2]
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    result = face_mesh.process(rgb)
    faces: list[FaceBox] = []

    if result.multi_face_landmarks:
        for landmarks in result.multi_face_landmarks:
            points = [
                {"x": landmark.x, "y": landmark.y}
                for landmark in landmarks.landmark
            ]
            box = _face_box(points)
            box.mouth = _mouth_openness(points, width, height)
            faces.append(box)

    faces.sort(key=lambda item: item.cx)

    return FaceSample(time=current_time, faces=faces)