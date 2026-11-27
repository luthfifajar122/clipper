from contextlib import asynccontextmanager
import json
import os
import subprocess

from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from clip_manager import (
    ClipFileNotFoundError,
    ClipManager,
    ClipNotFoundError,
    ClipNotReadyError,
    ClipQueueFullError,
    ClipValidationError,
)
from download_manager import (
    DownloadManager,
    FileNotFoundForJobError,
    JobNotFoundError,
    JobNotReadyError,
    QueueFullError,
)
from schemas import (
    ClipRequest,
    ClipResponse,
    DownloadJobResponse,
    DownloadRequest,
)
from validation import validate_youtube_url


cors_origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    ).split(",")
    if origin.strip()
]

download_manager = DownloadManager()
clip_manager = ClipManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    download_manager.cleanup_expired()
    clip_manager.cleanup_expired()
    download_manager.start_cleanup()
    clip_manager.start_cleanup()

    try:
        yield
    finally:
        clip_manager.shutdown()
        download_manager.shutdown()


app = FastAPI(title="AI Video Clipper API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


class VideoRequest(BaseModel):
    url: str


@app.get("/")
def home():
    return {
        "message": "AI Video Clipper API is running"
    }


@app.get("/health")
def health():
    return {"status": "online"}


@app.post("/video-info")
def video_info(request: VideoRequest):
    video_url = validate_youtube_url(request.url)

    try:
        result = subprocess.run(
            [
                "yt-dlp",
                "--dump-single-json",
                "--skip-download",
                "--no-warnings",
                "--no-playlist",
                video_url
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=True
        )

        data = json.loads(result.stdout)

        return {
            "success": True,
            "title": data.get("title"),
            "duration": data.get("duration"),
            "thumbnail": data.get("thumbnail"),
            "channel": data.get("channel"),
            "video_id": data.get("id")
        }

    except subprocess.TimeoutExpired:
        raise HTTPException(
            status_code=408,
            detail="Waktu pemeriksaan video habis."
        )
    except subprocess.CalledProcessError:
        raise HTTPException(
            status_code=400,
            detail="Video tidak dapat diperiksa. Pastikan video dapat diakses."
        )
    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=str(error)
        )


@app.post(
    "/downloads",
    response_model=DownloadJobResponse,
    status_code=202,
)
def start_download(request: DownloadRequest):
    try:
        job, deduplicated = download_manager.start_download(request.url)
    except QueueFullError as error:
        raise HTTPException(status_code=429, detail=str(error))

    return {**job, "deduplicated": deduplicated}


@app.get("/downloads/{job_id}", response_model=DownloadJobResponse)
def download_status(job_id: str):
    try:
        return download_manager.get_status(job_id)
    except JobNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error))


@app.get("/downloads/{job_id}/file")
def download_file(job_id: str):
    try:
        file_path, filename, media_type = download_manager.get_file(job_id)
    except JobNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except JobNotReadyError as error:
        raise HTTPException(status_code=409, detail=str(error))
    except FileNotFoundForJobError as error:
        raise HTTPException(status_code=410, detail=str(error))

    return FileResponse(
        path=file_path,
        media_type=media_type,
        filename=filename,
    )


@app.delete("/downloads/{job_id}")
def delete_download(job_id: str):
    try:
        outcome, job = download_manager.delete_job(job_id)
    except JobNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error))

    if outcome == "cancelling" and job is not None:
        payload = DownloadJobResponse.model_validate(job).model_dump(
            mode="json"
        )
        return JSONResponse(status_code=202, content=payload)

    return Response(status_code=204)


@app.post(
    "/clips",
    response_model=list[ClipResponse],
    status_code=202,
)
def start_clips(request: ClipRequest):
    try:
        source = download_manager.get_source(request.job_id)
    except JobNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except JobNotReadyError as error:
        raise HTTPException(status_code=409, detail=str(error))
    except FileNotFoundForJobError as error:
        raise HTTPException(status_code=410, detail=str(error))

    try:
        jobs = clip_manager.start_clips(request, source)
    except ClipValidationError as error:
        raise HTTPException(status_code=400, detail=str(error))
    except ClipQueueFullError as error:
        raise HTTPException(status_code=429, detail=str(error))

    return jobs


@app.get("/clips/{clip_id}", response_model=ClipResponse)
def clip_status(clip_id: str):
    try:
        return clip_manager.get_status(clip_id)
    except ClipNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error))


@app.get("/clips/{clip_id}/file")
def clip_file(clip_id: str):
    try:
        file_path, filename, media_type = clip_manager.get_file(clip_id)
    except ClipNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error))
    except ClipNotReadyError as error:
        raise HTTPException(status_code=409, detail=str(error))
    except ClipFileNotFoundError as error:
        raise HTTPException(status_code=410, detail=str(error))

    return FileResponse(
        path=file_path,
        media_type=media_type,
        filename=filename,
    )


@app.delete("/clips/{clip_id}")
def delete_clip(clip_id: str):
    try:
        outcome, job = clip_manager.delete_clip(clip_id)
    except ClipNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error))

    if outcome == "cancelling" and job is not None:
        payload = ClipResponse.model_validate(job).model_dump(mode="json")
        return JSONResponse(status_code=202, content=payload)

    return Response(status_code=204)
