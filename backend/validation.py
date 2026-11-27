import re
import unicodedata
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fastapi import HTTPException


ALLOWED_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "www.youtube-nocookie.com",
}

YOUTUBE_VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")


def validate_youtube_url(url: str) -> str:
    if not isinstance(url, str):
        raise HTTPException(
            status_code=400,
            detail="Masukkan link YouTube HTTPS yang valid.",
        )

    normalized_url = url.strip()
    parsed = urlparse(normalized_url)

    if (
        parsed.scheme != "https"
        or parsed.hostname not in ALLOWED_YOUTUBE_HOSTS
        or parsed.username
        or parsed.password
    ):
        raise HTTPException(
            status_code=400,
            detail="Masukkan link YouTube HTTPS yang valid.",
        )

    return normalized_url


def extract_youtube_video_id(url: str) -> str:
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    path_parts = [part for part in parsed.path.split("/") if part]
    video_id: str | None = None

    if hostname == "youtu.be":
        if path_parts:
            video_id = path_parts[0]
    elif path_parts:
        if path_parts[0] == "watch":
            video_id = parse_qs(parsed.query).get("v", [None])[0]
        elif path_parts[0] in {"shorts", "embed", "live", "v"}:
            if len(path_parts) > 1:
                video_id = path_parts[1]

    if not video_id or not YOUTUBE_VIDEO_ID_PATTERN.fullmatch(video_id):
        raise HTTPException(
            status_code=400,
            detail="Link YouTube tidak valid.",
        )

    return video_id


def sanitize_filename(
    title: str | None,
    video_id: str | None,
    extension: str,
) -> str:
    raw_stem = (title or "").strip()
    ascii_stem = (
        unicodedata.normalize("NFKD", raw_stem)
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    safe_stem = re.sub(r"[^A-Za-z0-9._ -]+", "_", ascii_stem)
    safe_stem = re.sub(r"\s+", " ", safe_stem).strip(" ._-")
    safe_stem = safe_stem[:100].strip(" ._-")

    if not safe_stem:
        safe_stem = f"video-{video_id}" if video_id else "video"

    safe_extension = extension.lstrip(".").lower()

    if not re.fullmatch(r"[a-z0-9]{1,5}", safe_extension):
        safe_extension = "mp4"

    return f"{safe_stem}.{safe_extension}"


def is_path_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False
