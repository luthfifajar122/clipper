from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CROP_WIDTH = 1080
DEFAULT_CROP_HEIGHT = 1920
DEFAULT_SENDCMD_FPS = 10


@dataclass
class CropKeyframe:
    time: float
    cx: float
    cy: float


@dataclass
class CropPlan:
    source_width: int
    source_height: int
    keyframes: list[CropKeyframe] = field(default_factory=list)
    tracking: bool = True
    fallback: bool = False

    @property
    def is_empty(self) -> bool:
        return not self.keyframes


def compute_layout(
    source_width: int,
    source_height: int,
    crop_width: int = DEFAULT_CROP_WIDTH,
    crop_height: int = DEFAULT_CROP_HEIGHT,
) -> tuple[int, int, int, int]:
    if source_width <= 0 or source_height <= 0:
        raise ValueError("Dimensi sumber tidak valid.")

    scale = max(crop_width / source_width, crop_height / source_height)
    new_width = max(crop_width, int(round(source_width * scale)))
    new_height = max(crop_height, int(round(source_height * scale)))

    if new_width % 2:
        new_width += 1
    if new_height % 2:
        new_height += 1

    max_x = new_width - crop_width
    max_y = new_height - crop_height

    return new_width, new_height, max_x, max_y


def _clamp(value: float, low: float, high: float) -> float:
    if high < low:
        return low
    return max(low, min(high, value))


def build_crop_offset(
    keyframe: CropKeyframe,
    source_width: int,
    source_height: int,
    crop_width: int = DEFAULT_CROP_WIDTH,
    crop_height: int = DEFAULT_CROP_HEIGHT,
) -> tuple[int, int]:
    new_width, new_height, max_x, max_y = compute_layout(
        source_width, source_height, crop_width, crop_height
    )

    scale = new_width / source_width
    scaled_cx = keyframe.cx * scale
    scaled_cy = keyframe.cy * scale

    offset_x = _clamp(scaled_cx - crop_width / 2, 0, max_x)
    offset_y = _clamp(scaled_cy - crop_height / 2, 0, max_y)

    return int(round(offset_x)), int(round(offset_y))


def to_sendcmd(
    plan: CropPlan,
    output_path: Path,
    crop_width: int = DEFAULT_CROP_WIDTH,
    crop_height: int = DEFAULT_CROP_HEIGHT,
    fps: int = DEFAULT_SENDCMD_FPS,
) -> Path:
    if plan.is_empty:
        raise ValueError("Crop plan kosong.")

    step = 1.0 / max(1, fps)
    lines: list[str] = []
    last_time = -1.0

    for keyframe in sorted(plan.keyframes, key=lambda item: item.time):
        if keyframe.time - last_time < step - 1e-6 and lines:
            continue

        offset_x, offset_y = build_crop_offset(
            keyframe,
            plan.source_width,
            plan.source_height,
            crop_width,
            crop_height,
        )

        lines.append(
            f"{max(0.0, keyframe.time):.3f} crop x {offset_x};"
        )
        lines.append(
            f"{max(0.0, keyframe.time):.3f} crop y {offset_y};"
        )
        last_time = keyframe.time

    if not lines:
        raise ValueError("Tidak ada keyframe yang dapat ditulis.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return output_path


def build_video_filter(
    plan: CropPlan,
    sendcmd_path: Path,
    crop_width: int = DEFAULT_CROP_WIDTH,
    crop_height: int = DEFAULT_CROP_HEIGHT,
) -> str:
    new_width, new_height, _, _ = compute_layout(
        plan.source_width, plan.source_height, crop_width, crop_height
    )

    return (
        f"scale={new_width}:{new_height},"
        f"sendcmd=f={sendcmd_path},"
        f"crop={crop_width}:{crop_height},"
        f"setsar=1"
    )