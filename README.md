This is a [Next.js](https://nextjs.org) project bootstrapped with [`create-next-app`](https://nextjs.org/docs/app/api-reference/cli/create-next-app).

## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
# or
bun dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit the file.

## Local Development

The dashboard calls the FastAPI backend directly from the browser, so both servers need to be running.

1. Configure the frontend API URL:

   ```bash
   cp .env.example .env.local
   ```

   The default value is `http://localhost:8000`.

2. Start the backend:

   ```bash
   cd backend
   source venv/bin/activate
   uvicorn main:app --reload --port 8000
   ```

   The backend allows `http://localhost:3000` and `http://127.0.0.1:3000` by default. Override this with the `CORS_ORIGINS` environment variable if needed.

3. Start the frontend from the project root:

   ```bash
   npm run dev
   ```

4. Open [http://localhost:3000](http://localhost:3000), paste a YouTube URL, and click **Periksa Video** to load its metadata.

## Video Download (Stage 2)

After metadata is loaded, click **Download Video** to start a download. The frontend polls the backend and shows progress, speed, and ETA.

### Endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/downloads` | Start a download. Body: `{"url": "https://..."}`. |
| `GET` | `/downloads/{job_id}` | Get download status and progress. |
| `GET` | `/downloads/{job_id}/file` | Download the completed file. |
| `DELETE` | `/downloads/{job_id}` | Cancel an active download or delete a completed file. |

The `POST /video-info` endpoint and its response contract are unchanged.

### Download limits

Configure these environment variables before starting the backend:

| Variable | Default | Description |
|---|---:|---|
| `DOWNLOAD_STORAGE_DIR` | `backend/storage/downloads` | Local storage directory. |
| `MAX_CONCURRENT_DOWNLOADS` | `1` | Maximum parallel downloads. |
| `MAX_QUEUED_DOWNLOADS` | `5` | Maximum queued downloads. |
| `DOWNLOAD_TIMEOUT_SECONDS` | `600` | Maximum total download time. |
| `DOWNLOAD_RETENTION_HOURS` | `24` | Retention for completed files. |
| `MAX_VIDEO_HEIGHT` | `1080` | Maximum video height selected by yt-dlp. |

Completed files are stored per job under `DOWNLOAD_STORAGE_DIR/<job_id>/`. The storage directory is not served as a static directory; files are only available through a valid `job_id`.

### Job registry limitation

Download jobs are kept in memory in a single backend process. Run Uvicorn with one worker (the default) for Stage 2:

```bash
uvicorn main:app --reload --port 8000
```

Restarting the backend clears the in-memory job registry. Active downloads are interrupted, and clients must start a new download after a restart. Files left on disk by a restart are treated as orphaned storage and removed by cleanup once they exceed the retention period. Multi-worker deployments would require a shared job store such as Redis or SQLite.

The download feature uses `yt-dlp` through its Python API and requires `ffmpeg` for merging video and audio streams. No Gemini, AI Highlight, auto clipping, or auto subtitle features are implemented in this stage.

## Auto Clipping (Stage 3)

Auto Clipping works on a completed Stage 2 download. It supports two modes:

- **Manual**: enter `start_seconds` and `end_seconds` to cut one clip.
- **Auto Split**: enter `split_seconds` to split the whole video into fixed-duration clips.

### Endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/clips` | Start one or more clips. Body: `{"job_id": "...", "mode": "manual", "start_seconds": 0, "end_seconds": 30}`. |
| `GET` | `/clips/{clip_id}` | Get clip status and progress. |
| `GET` | `/clips/{clip_id}/file` | Download the completed clip. |
| `DELETE` | `/clips/{clip_id}` | Cancel an active clip or delete a completed clip. |

`POST /clips` returns a list of clip jobs. Manual mode returns one clip; Auto Split returns one clip per segment.

### Clip limits

| Variable | Default | Description |
|---|---:|---|
| `CLIP_STORAGE_DIR` | `backend/storage/clips` | Local clip storage directory. |
| `MAX_CONCURRENT_CLIPS` | `1` | Maximum clips processed in parallel. |
| `MIN_CLIP_SECONDS` | `1` | Minimum clip duration. |
| `CLIP_TIMEOUT_SECONDS` | `600` | Maximum ffmpeg processing time per clip. |

Clip retention uses the same `DOWNLOAD_RETENTION_HOURS` setting as downloads. Completed clips are stored per clip under `CLIP_STORAGE_DIR/<clip_id>/clip.mp4`. The clip storage directory is not served as a static directory; files are only available through a valid `clip_id`.

Auto Clipping requires `ffmpeg`. It re-encodes clips with H.264/AAC for accurate cut points. No AI Highlight or Auto Subtitle features are implemented in this stage.

## AI Speaker Tracking (Stage 4)

Speaker tracking renders vertical 9:16 clips that automatically follow the
person who is speaking. It is designed for multi-person podcasts and runs on
CPU-only VPS instances.

### How it works

1. **Face + body detection** — MediaPipe Face Mesh samples the clip at a low
   frame rate (default 5 fps) to locate faces and measure mouth openness.
2. **Active speaker detection** — a WebRTC VAD extracts speech segments from the
   audio; the face whose mouth movement best correlates with speech is selected.
   Face detection alone is never treated as proof of who is speaking.
3. **Virtual camera** — the crop window follows the active speaker with
   exponential smoothing and a speed clamp so motion stays smooth. When two
   people fit inside the 9:16 window and both are active, the frame centers
   between them.
4. **Fallback** — if AI detection fails or is unavailable, the clip falls back
   to the safe static center crop. The response reports this via
   `tracking_fallback`.

Output is always 1080x1920 (9:16) H.264/AAC with audio/video kept in sync.

### Enabling

Tracking is **opt-in**. The dashboard shows an `AI Speaker Tracking (9:16)`
toggle in the Auto Clipping panel. The request field is `tracking`
(`true`/`false`); when omitted, the server default applies.

### Endpoints

The existing `POST /clips` and `GET /clips/{clip_id}` contracts are unchanged
except for two new response fields: `tracking` and `tracking_fallback`.

### Tracking limits

| Variable | Default | Description |
|---|---:|---|
| `SPEAKER_TRACKING_ENABLED` | `false` | Server default when the request omits `tracking`. |
| `TRACKING_SAMPLE_FPS` | `5` | Analysis sampling rate (lower is faster). |
| `TRACKING_DWELL_SECONDS` | `0.6` | Minimum time before switching speaker. |
| `TRACKING_SMOOTHING` | `0.25` | Crop movement smoothing (0-1). |
| `TRACKING_MAX_SPEED` | `900` | Max crop pan speed in px/s. |
| `TRACKING_DUO_DISTANCE_RATIO` | `0.55` | Max face distance (× width) for duo framing. |
| `TRACKING_MIN_ACTIVITY` | `0.08` | Minimum mouth activity to pick a speaker. |

### Dependencies

Tracking adds `mediapipe`, `opencv-python-headless`, `numpy`, and `webrtcvad`
(see `backend/requirements.txt`). The backend image is based on
`python:3.12-slim` because MediaPipe does not yet ship wheels for Python 3.13.
Run and test the backend through Docker:

```bash
docker compose up --build backend
```

### Tests

Run the backend unit tests from the `backend` directory:

```bash
source venv/bin/activate
python -m unittest discover -s tests -t . -v
```

Run the frontend checks from the project root:

```bash
npm run lint
npx tsc --noEmit
npm run build
```

This project uses [`next/font`](https://nextjs.org/docs/app/building-your-application/optimizing/fonts) to automatically optimize and load [Geist](https://vercel.com/font), a new font family for Vercel.

## Learn More

To learn more about Next.js, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the Next.js GitHub repository](https://github.com/vercel/next.js) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new?utm_medium=default-template&filter=next.js&utm_source=create-next-app&utm_campaign=create-next-app-readme) from the creators of Next.js.

Check out our [Next.js deployment documentation](https://nextjs.org/docs/app/building-your-application/deploying) for more details.
