export type VideoInfo = {
  success: boolean;
  title: string | null;
  duration: number | null;
  thumbnail: string | null;
  channel: string | null;
  video_id: string | null;
};

export type DownloadStatus =
  | "queued"
  | "validating"
  | "downloading"
  | "processing"
  | "completed"
  | "failed"
  | "cancelled"
  | "expired";

export type DownloadJob = {
  job_id: string;
  status: DownloadStatus;
  progress: number | null;
  downloaded_bytes: number | null;
  total_bytes: number | null;
  speed: number | null;
  eta: number | null;
  title: string | null;
  duration: number | null;
  video_id: string | null;
  filename: string | null;
  error: string | null;
  error_code: string | null;
  created_at: string;
  updated_at: string;
  deduplicated?: boolean;
};

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export type ClipStatus =
  | "queued"
  | "processing"
  | "completed"
  | "failed"
  | "cancelled"
  | "expired";

export type ClipMode = "manual" | "auto" | "edit" | "framing";

export type EditSegment = {
  start_seconds: number;
  end_seconds: number;
  crop_cx: number;
  crop_cy: number;
};

export type ClipJob = {
  clip_id: string;
  source_job_id: string;
  mode: ClipMode;
  status: ClipStatus;
  progress: number | null;
  start_seconds: number;
  end_seconds: number;
  filename: string | null;
  tracking: boolean;
  tracking_fallback: boolean;
  crop_cx: number | null;
  crop_cy: number | null;
  segments: EditSegment[] | null;
  subtitles: boolean;
  subtitle_status: "none" | "done" | "failed" | "unavailable";
  phase: "queued" | "rendering" | "transcribing" | "burning" | "done";
  error: string | null;
  error_code: string | null;
  created_at: string;
  updated_at: string;
};

export type ClipRequest = {
  job_id: string;
  mode: ClipMode;
  start_seconds?: number;
  end_seconds?: number;
  split_seconds?: number;
  tracking?: boolean;
  crop_cx?: number;
  crop_cy?: number;
  segments?: EditSegment[];
  subtitles?: boolean;
  subtitle_language?: string;
};

const API_URL = process.env.NEXT_PUBLIC_API_URL;

function getApiBaseUrl() {
  if (!API_URL) {
    throw new Error("NEXT_PUBLIC_API_URL belum dikonfigurasi.");
  }

  return API_URL.replace(/\/+$/, "");
}

async function parseJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

function getErrorMessage(payload: unknown): string | null {
  if (
    payload &&
    typeof payload === "object" &&
    "detail" in payload &&
    typeof payload.detail === "string"
  ) {
    return payload.detail;
  }

  return null;
}

async function requestJson<T>(
  path: string,
  init?: RequestInit
): Promise<T> {
  let response: Response;

  try {
    response = await fetch(`${getApiBaseUrl()}${path}`, init);
  } catch {
    throw new ApiError(
      "Tidak dapat terhubung ke server. Pastikan backend berjalan.",
      0
    );
  }

  const payload = await parseJson(response);

  if (!response.ok) {
    throw new ApiError(
      getErrorMessage(payload) ?? "Gagal memproses permintaan.",
      response.status
    );
  }

  return payload as T;
}

export async function fetchVideoInfo(url: string): Promise<VideoInfo> {
  return requestJson<VideoInfo>("/video-info", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ url }),
  });
}

export async function startDownload(url: string): Promise<DownloadJob> {
  return requestJson<DownloadJob>("/downloads", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ url }),
  });
}

export async function getDownloadStatus(
  jobId: string
): Promise<DownloadJob> {
  return requestJson<DownloadJob>(
    `/downloads/${encodeURIComponent(jobId)}`
  );
}

export async function cancelDownload(
  jobId: string
): Promise<DownloadJob | null> {
  let response: Response;

  try {
    response = await fetch(
      `${getApiBaseUrl()}/downloads/${encodeURIComponent(jobId)}`,
      { method: "DELETE" }
    );
  } catch {
    throw new ApiError(
      "Tidak dapat terhubung ke server. Pastikan backend berjalan.",
      0
    );
  }

  if (response.status === 204) {
    return null;
  }

  const payload = await parseJson(response);

  if (!response.ok) {
    throw new ApiError(
      getErrorMessage(payload) ?? "Gagal menghapus download.",
      response.status
    );
  }

  return payload as DownloadJob;
}

export function getDownloadFileUrl(jobId: string) {
  return `${getApiBaseUrl()}/downloads/${encodeURIComponent(jobId)}/file`;
}

export async function startClips(payload: ClipRequest): Promise<ClipJob[]> {
  return requestJson<ClipJob[]>("/clips", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
}

export async function getClipStatus(clipId: string): Promise<ClipJob> {
  return requestJson<ClipJob>(`/clips/${encodeURIComponent(clipId)}`);
}

export async function cancelClip(
  clipId: string
): Promise<ClipJob | null> {
  let response: Response;

  try {
    response = await fetch(
      `${getApiBaseUrl()}/clips/${encodeURIComponent(clipId)}`,
      { method: "DELETE" }
    );
  } catch {
    throw new ApiError(
      "Tidak dapat terhubung ke server. Pastikan backend berjalan.",
      0
    );
  }

  if (response.status === 204) {
    return null;
  }

  const payload = await parseJson(response);

  if (!response.ok) {
    throw new ApiError(
      getErrorMessage(payload) ?? "Gagal menghapus clip.",
      response.status
    );
  }

  return payload as ClipJob;
}

export function getClipFileUrl(clipId: string) {
  return `${getApiBaseUrl()}/clips/${encodeURIComponent(clipId)}/file`;
}
