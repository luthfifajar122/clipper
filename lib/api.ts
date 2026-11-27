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
