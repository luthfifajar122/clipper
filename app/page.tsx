"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  Scissors,
  Play,
  Sparkles,
  Video,
  Download,
  Settings,
  LayoutDashboard,
  History,
  Clock,
  Zap,
  Link as LinkIcon,
  Loader2,
  AlertCircle,
  CheckCircle2,
  User,
  X,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  cancelClip,
  cancelDownload,
  fetchVideoInfo,
  getClipFileUrl,
  getClipStatus,
  getDownloadFileUrl,
  getDownloadStatus,
  startClips,
  startDownload,
  type ClipJob,
  type ClipMode,
  type ClipRequest,
  type ClipStatus,
  type DownloadJob,
  type DownloadStatus,
  type EditSegment,
  type VideoInfo,
} from "@/lib/api";

type EditRow = {
  start: string;
  end: string;
  x: string;
  y: string;
};

const ACTIVE_DOWNLOAD_STATUSES: DownloadStatus[] = [
  "queued",
  "validating",
  "downloading",
  "processing",
];

const DOWNLOAD_STATUS_LABELS: Record<DownloadStatus, string> = {
  queued: "Mengantre",
  validating: "Memvalidasi",
  downloading: "Mengunduh",
  processing: "Memproses",
  completed: "Selesai",
  failed: "Gagal",
  cancelled: "Dibatalkan",
  expired: "Kedaluwarsa",
};

const ACTIVE_CLIP_STATUSES: ClipStatus[] = ["queued", "processing"];

const CLIP_STATUS_LABELS: Record<ClipStatus, string> = {
  queued: "Mengantre",
  processing: "Memotong",
  completed: "Selesai",
  failed: "Gagal",
  cancelled: "Dibatalkan",
  expired: "Kedaluwarsa",
};

const CLIP_PHASE_LABELS: Record<ClipJob["phase"], string> = {
  queued: "Mengantre",
  rendering: "Merender",
  transcribing: "Membuat subtitle (transkripsi)…",
  burning: "Menanam subtitle…",
  done: "Selesai",
};

function isDownloadActive(job: DownloadJob | null) {
  return Boolean(
    job && ACTIVE_DOWNLOAD_STATUSES.includes(job.status)
  );
}

function isClipActive(job: ClipJob | null) {
  return Boolean(
    job && ACTIVE_CLIP_STATUSES.includes(job.status)
  );
}

function getDownloadStatusClass(status: DownloadStatus | null) {
  if (!status) {
    return "border-white/10 bg-white/5 text-zinc-300";
  }

  if (status === "completed") {
    return "border-emerald-500/30 bg-emerald-500/10 text-emerald-300";
  }

  if (status === "failed" || status === "cancelled") {
    return "border-red-500/30 bg-red-500/10 text-red-300";
  }

  if (status === "expired") {
    return "border-amber-500/30 bg-amber-500/10 text-amber-300";
  }

  return "border-violet-500/30 bg-violet-500/10 text-violet-300";
}

function formatBytes(bytes: number | null) {
  if (bytes === null || !Number.isFinite(bytes)) {
    return "-";
  }

  if (bytes < 1024) {
    return `${bytes} B`;
  }

  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unitIndex = 0;

  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }

  return `${value.toFixed(value >= 100 ? 0 : 1)} ${units[unitIndex]}`;
}

function formatSpeed(bytesPerSecond: number | null) {
  if (bytesPerSecond === null || !Number.isFinite(bytesPerSecond)) {
    return "-";
  }

  return `${formatBytes(bytesPerSecond)}/s`;
}

function formatEta(seconds: number | null) {
  if (seconds === null || !Number.isFinite(seconds)) {
    return "-";
  }

  const total = Math.max(0, Math.round(seconds));

  if (total < 60) {
    return `${total} dtk`;
  }

  const minutes = Math.floor(total / 60);
  const remainingSeconds = total % 60;

  return `${minutes}m ${remainingSeconds}s`;
}

function formatDuration(seconds: number | null) {
  if (seconds === null || !Number.isFinite(seconds)) {
    return "-";
  }

  const total = Math.max(0, Math.round(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const remainingSeconds = total % 60;
  const pad = (value: number) => String(value).padStart(2, "0");

  if (hours > 0) {
    return `${hours}:${pad(minutes)}:${pad(remainingSeconds)}`;
  }

  return `${minutes}:${pad(remainingSeconds)}`;
}

function parseTimestamp(value: string): number | null {
  const trimmed = value.trim();

  if (!trimmed) {
    return null;
  }

  if (/^\d+(\.\d+)?$/.test(trimmed)) {
    const seconds = Number(trimmed);
    return Number.isFinite(seconds) ? seconds : null;
  }

  const parts = trimmed.split(":");

  if (parts.length < 2 || parts.length > 3) {
    return null;
  }

  const numbers = parts.map((part) => Number(part));

  if (numbers.some((part) => !Number.isFinite(part) || part < 0)) {
    return null;
  }

  let seconds = 0;

  for (const part of numbers) {
    seconds = seconds * 60 + part;
  }

  return seconds;
}

export default function Home() {
  const [url, setUrl] = useState("");
  const [videoInfo, setVideoInfo] = useState<VideoInfo | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [checkedUrl, setCheckedUrl] = useState<string | null>(null);
  const [downloadJob, setDownloadJob] = useState<DownloadJob | null>(null);
  const [isStartingDownload, setIsStartingDownload] = useState(false);
  const [isCancellingDownload, setIsCancellingDownload] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadNotice, setDownloadNotice] = useState<string | null>(null);
  const [clipJobs, setClipJobs] = useState<ClipJob[]>([]);
  const [clipMode, setClipMode] = useState<ClipMode>("manual");
  const [clipStart, setClipStart] = useState("0");
  const [clipEnd, setClipEnd] = useState("");
  const [clipSplit, setClipSplit] = useState("30");
  const [clipTracking, setClipTracking] = useState(false);
  const [clipSubtitles, setClipSubtitles] = useState(false);
  const [clipSubtitleLang, setClipSubtitleLang] = useState("auto");
  const [clipCrop, setClipCrop] = useState({ x: 0.5, y: 0.5 });
  const [editStage, setEditStage] = useState<"range" | "crop">("range");
  const [editRows, setEditRows] = useState<EditRow[]>([]);
  const [activeSegment, setActiveSegment] = useState(0);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [isStartingClips, setIsStartingClips] = useState(false);
  const [clipError, setClipError] = useState<string | null>(null);

  const activeDownloadJobId = isDownloadActive(downloadJob)
    ? downloadJob?.job_id ?? null
    : null;

  useEffect(() => {
    if (!activeDownloadJobId) {
      return;
    }

    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const poll = async () => {
      try {
        const nextJob = await getDownloadStatus(activeDownloadJobId);

        if (cancelled) {
          return;
        }

        setDownloadJob(nextJob);
        setDownloadError(null);
        setDownloadNotice(null);

        if (isDownloadActive(nextJob)) {
          timer = setTimeout(poll, 1500);
        }
      } catch (caughtError) {
        if (cancelled) {
          return;
        }

        if (caughtError instanceof ApiError && caughtError.status === 404) {
          setDownloadJob(null);
          setClipJobs([]);
          setClipError(null);
          setDownloadNotice(null);
          setDownloadError(
            "Job download tidak ditemukan. Silakan mulai download ulang."
          );
          return;
        }

        if (caughtError instanceof ApiError && caughtError.status === 0) {
          setDownloadError(null);
          setDownloadNotice("Sedang memproses...");
          timer = setTimeout(poll, 3000);
          return;
        }

        setDownloadNotice(null);
        setDownloadError(
          caughtError instanceof Error
            ? caughtError.message
            : "Gagal memeriksa status download."
        );
        timer = setTimeout(poll, 3000);
      }
    };

    timer = setTimeout(poll, 1000);

    return () => {
      cancelled = true;

      if (timer) {
        clearTimeout(timer);
      }
    };
  }, [activeDownloadJobId]);

  const activeClipKey = clipJobs
    .filter(isClipActive)
    .map((job) => job.clip_id)
    .sort()
    .join(",");

  useEffect(() => {
    if (!activeClipKey) {
      return;
    }

    const clipIds = activeClipKey.split(",");
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const poll = async () => {
      const results = await Promise.all(
        clipIds.map(async (clipId) => {
          try {
            return {
              clipId,
              job: await getClipStatus(clipId),
              error: null,
            };
          } catch (caughtError) {
            return {
              clipId,
              job: null,
              error: caughtError,
            };
          }
        })
      );

      if (cancelled) {
        return;
      }

      let firstError: string | null = null;
      let hasActiveClip = false;

      for (const result of results) {
        if (result.job) {
          if (isClipActive(result.job)) {
            hasActiveClip = true;
          }
          continue;
        }

        if (
          result.error instanceof ApiError &&
          result.error.status === 404
        ) {
          continue;
        }

        if (result.error instanceof Error) {
          firstError = firstError ?? result.error.message;
        } else {
          firstError = firstError ?? "Gagal memeriksa status clip.";
        }
      }

      setClipJobs((currentJobs) =>
        currentJobs.map((job) => {
          const result = results.find(
            (candidate) => candidate.clipId === job.clip_id
          );

          if (!result || result.job) {
            return result?.job ?? job;
          }

          if (
            result.error instanceof ApiError &&
            result.error.status === 404
          ) {
            return {
              ...job,
              status: "failed",
              error: "Clip tidak ditemukan.",
              error_code: "not_found",
            };
          }

          return job;
        })
      );
      setClipError(firstError);

      if (hasActiveClip) {
        timer = setTimeout(poll, 1500);
      }
    };

    timer = setTimeout(poll, 1000);

    return () => {
      cancelled = true;

      if (timer) {
        clearTimeout(timer);
      }
    };
  }, [activeClipKey]);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();

    const trimmedUrl = url.trim();

    if (!trimmedUrl || isLoading) {
      return;
    }

    setIsLoading(true);
    setError(null);
    setVideoInfo(null);

    try {
      const info = await fetchVideoInfo(trimmedUrl);
      setVideoInfo(info);
      setCheckedUrl(trimmedUrl);
      setDownloadError(null);
      setDownloadNotice(null);

      if (!isDownloadActive(downloadJob)) {
        setClipJobs([]);
        setClipError(null);
      }

      setDownloadJob((currentJob) =>
        isDownloadActive(currentJob) ? currentJob : null
      );
    } catch (caughtError) {
      setError(
        caughtError instanceof Error
          ? caughtError.message
          : "Terjadi kesalahan. Silakan coba lagi."
      );
    } finally {
      setIsLoading(false);
    }
  };

  const handleStartDownload = async () => {
    const targetUrl = checkedUrl ?? url.trim();

    if (
      !targetUrl ||
      isStartingDownload ||
      isDownloadActive(downloadJob)
    ) {
      return;
    }

    setIsStartingDownload(true);
    setDownloadError(null);
    setDownloadNotice(null);

    try {
      const job = await startDownload(targetUrl);
      setDownloadJob(job);
      setClipJobs([]);
      setClipError(null);
    } catch (caughtError) {
      setDownloadError(
        caughtError instanceof Error
          ? caughtError.message
          : "Gagal memulai download."
      );
    } finally {
      setIsStartingDownload(false);
    }
  };

  const handleDeleteDownload = async () => {
    if (!downloadJob || isCancellingDownload) {
      return;
    }

    setIsCancellingDownload(true);
    setDownloadError(null);
    setDownloadNotice(null);

    try {
      const updatedJob = await cancelDownload(downloadJob.job_id);

      if (updatedJob) {
        setDownloadJob(updatedJob);
      } else {
        setDownloadJob(null);
        setClipJobs([]);
        setClipError(null);
        setDownloadNotice(null);
      }
    } catch (caughtError) {
      setDownloadError(
        caughtError instanceof Error
          ? caughtError.message
          : "Gagal menghapus download."
      );
    } finally {
      setIsCancellingDownload(false);
    }
  };

  const handleStartEditStage = () => {
    const startSeconds = parseTimestamp(clipStart);
    const endSeconds = parseTimestamp(clipEnd);

    if (startSeconds === null || endSeconds === null) {
      setClipError("Isi waktu mulai dan selesai (format mm:ss atau detik).");
      return;
    }

    if (endSeconds <= startSeconds) {
      setClipError("Waktu selesai harus lebih besar dari waktu mulai.");
      return;
    }

    setClipError(null);
    setEditRows([
      { start: clipStart.trim(), end: clipEnd.trim(), x: "50", y: "50" },
    ]);
    setActiveSegment(0);
    setEditStage("crop");
  };

  const handleAddRow = () => {
    setEditRows((current) => {
      if (current.length === 0) {
        return current;
      }

      const last = current[current.length - 1];

      return [
        ...current,
        { start: last.end, end: clipEnd.trim(), x: "50", y: "50" },
      ];
    });
    setActiveSegment((current) => current + 1);
    setClipError(null);
  };

  const handleDeleteRow = (index: number) => {
    if (editRows.length <= 1) {
      return;
    }

    setEditRows((current) => current.filter((_, i) => i !== index));
    setActiveSegment((current) =>
      current >= editRows.length - 1 ? editRows.length - 2 : current
    );
  };

  const handleRowFieldChange = (
    index: number,
    field: keyof EditRow,
    value: string
  ) => {
    setEditRows((current) =>
      current.map((row, i) => (i === index ? { ...row, [field]: value } : row))
    );
  };

  const handleUpdateRowCrop = (index: number, xPercent: number, yPercent: number) => {
    setEditRows((current) =>
      current.map((row, i) =>
        i === index
          ? {
              ...row,
              x: String(Math.round(xPercent)),
              y: String(Math.round(yPercent)),
            }
          : row
      )
    );
  };

  const buildEditSegments = (): EditSegment[] => {
    const masterStart = parseTimestamp(clipStart);
    const masterEnd = parseTimestamp(clipEnd);

    if (masterStart === null || masterEnd === null) {
      throw new Error("Rentang induk tidak valid.");
    }

    if (editRows.length === 0) {
      throw new Error("Tambahkan minimal satu segmen.");
    }

    const segments: EditSegment[] = [];
    let previousEnd = masterStart;

    editRows.forEach((row, index) => {
      const start = parseTimestamp(row.start);
      const end = parseTimestamp(row.end);
      const xPercent = Number(row.x);
      const yPercent = Number(row.y);

      if (start === null || end === null) {
        throw new Error(`Segmen ${index + 1}: waktu tidak valid.`);
      }

      if (end <= start) {
        throw new Error(
          `Segmen ${index + 1}: selesai harus lebih besar dari mulai.`
        );
      }

      if (Math.abs(start - previousEnd) > 0.6) {
        throw new Error(
          `Segmen ${index + 1}: harus menyambung dari ${formatDuration(
            previousEnd
          )}.`
        );
      }

      if (!Number.isFinite(xPercent) || xPercent < 0 || xPercent > 100) {
        throw new Error(`Segmen ${index + 1}: X harus 0-100.`);
      }

      if (!Number.isFinite(yPercent) || yPercent < 0 || yPercent > 100) {
        throw new Error(`Segmen ${index + 1}: Y harus 0-100.`);
      }

      segments.push({
        start_seconds: start,
        end_seconds: end,
        crop_cx: xPercent / 100,
        crop_cy: yPercent / 100,
      });
      previousEnd = end;
    });

    if (Math.abs(previousEnd - masterEnd) > 0.6) {
      throw new Error(
        `Segmen terakhir harus berakhir di ${formatDuration(masterEnd)}.`
      );
    }

    return segments;
  };

  const handleStartClips = async () => {
    if (
      !downloadJob ||
      downloadJob.status !== "completed" ||
      isStartingClips
    ) {
      return;
    }

    setIsStartingClips(true);
    setClipError(null);

    try {
      const payload: ClipRequest = {
        job_id: downloadJob.job_id,
        mode: clipMode,
        tracking: clipTracking,
        subtitles: clipSubtitles,
        subtitle_language: clipSubtitleLang,
      };

      if (clipMode === "edit") {
        payload.segments = buildEditSegments();
      } else if (clipMode === "manual" || clipMode === "framing") {
        const startSeconds = parseTimestamp(clipStart);
        const endSeconds = parseTimestamp(clipEnd);

        if (startSeconds === null || endSeconds === null) {
          throw new Error("Isi waktu mulai dan selesai (format mm:ss atau detik).");
        }

        payload.start_seconds = startSeconds;
        payload.end_seconds = endSeconds;

        if (clipMode === "framing") {
          payload.crop_cx = clipCrop.x;
          payload.crop_cy = clipCrop.y;
        }
      } else {
        const splitSeconds = Number(clipSplit);

        if (
          !clipSplit.trim() ||
          !Number.isFinite(splitSeconds) ||
          splitSeconds <= 0
        ) {
          throw new Error("Isi durasi split dalam detik.");
        }

        payload.split_seconds = splitSeconds;
      }

      const jobs = await startClips(payload);
      setClipJobs((currentJobs) => [...currentJobs, ...jobs]);
    } catch (caughtError) {
      setClipError(
        caughtError instanceof Error
          ? caughtError.message
          : "Gagal membuat clip."
      );
    } finally {
      setIsStartingClips(false);
    }
  };

  const handleDeleteClip = async (clipId: string) => {
    setClipError(null);

    try {
      const updatedClip = await cancelClip(clipId);

      if (updatedClip) {
        setClipJobs((currentJobs) =>
          currentJobs.map((job) =>
            job.clip_id === clipId ? updatedClip : job
          )
        );
      } else {
        setClipJobs((currentJobs) =>
          currentJobs.filter((job) => job.clip_id !== clipId)
        );
      }
    } catch (caughtError) {
      setClipError(
        caughtError instanceof Error
          ? caughtError.message
          : "Gagal menghapus clip."
      );
    }
  };

  const focusAutoClipping = () => {
    const panel = document.getElementById("auto-clipping");

    if (panel) {
      panel.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }

    const input = document.getElementById("youtube-url");

    if (input instanceof HTMLInputElement) {
      input.scrollIntoView({ behavior: "smooth", block: "center" });
      input.focus();
    }
  };

  const downloadIsActive = isDownloadActive(downloadJob);
  const downloadProgress = downloadJob?.progress ?? null;
  const canStartDownload =
    Boolean(checkedUrl) &&
    !downloadIsActive &&
    !isStartingDownload;

  return (
    <main className="min-h-screen bg-[#09090b] text-white flex">
      <aside className="w-64 border-r border-white/10 p-6 hidden md:block">
        <div className="flex items-center gap-3 mb-12">
          <div className="bg-violet-600 p-2 rounded-xl">
            <Scissors size={22} />
          </div>
          <h1 className="font-bold text-xl">ClipAI</h1>
        </div>

        <p className="text-xs text-zinc-500 mb-4">MENU UTAMA</p>

        <nav className="space-y-2">
          <div className="flex gap-3 p-3 rounded-lg bg-violet-600">
            <LayoutDashboard size={19} />
            Dashboard
          </div>
          <div className="flex gap-3 p-3 text-zinc-400">
            <Video size={19} />
            Video Clipper
          </div>
          <div className="flex gap-3 p-3 text-zinc-400">
            <History size={19} />
            Riwayat
          </div>
          <div className="flex gap-3 p-3 text-zinc-400">
            <Settings size={19} />
            Pengaturan
          </div>
        </nav>

        <div className="mt-16 p-4 rounded-xl bg-white/5">
          <Sparkles className="text-violet-400 mb-2" />
          <p className="font-semibold">AI Video Studio</p>
          <p className="text-xs text-zinc-500 mt-2">
            Ubah video panjang menjadi konten pendek.
          </p>
        </div>
      </aside>

      <section className="flex-1 p-6 md:p-10">
        <header className="mb-10">
          <p className="text-zinc-500 text-sm">WORKSPACE / DASHBOARD</p>
          <h2 className="text-3xl font-bold mt-3">
            AI Video Clipper
          </h2>
          <p className="text-zinc-400 mt-2">
            Buat konten pendek secara otomatis menggunakan AI.
          </p>
        </header>

        <div className="grid md:grid-cols-3 gap-4 mb-8">
          {[
            { icon: Video, label: "Total Video", value: "0" },
            { icon: Scissors, label: "Total Clips", value: "0" },
            { icon: Download, label: "Video Diunduh", value: "0" },
          ].map((item) => (
            <div key={item.label}
              className="bg-[#18181b] border border-white/10 rounded-2xl p-5">
              <item.icon className="text-violet-400 mb-4" />
              <p className="text-zinc-400 text-sm">{item.label}</p>
              <h3 className="text-3xl font-bold mt-2">{item.value}</h3>
            </div>
          ))}
        </div>

        <div className="bg-[#18181b] border border-white/10 rounded-2xl p-6 md:p-8">
          <div className="flex items-center gap-3 mb-6">
            <div className="bg-violet-600/20 p-3 rounded-xl">
              <Sparkles className="text-violet-400" />
            </div>
            <div>
              <h3 className="font-bold text-xl">Buat Video Baru</h3>
              <p className="text-zinc-400 text-sm">
                Masukkan link video yang boleh kamu gunakan.
              </p>
            </div>
          </div>

          <label htmlFor="youtube-url" className="text-sm text-zinc-300">
            Link YouTube
          </label>

          <form onSubmit={handleSubmit} className="mt-3">
            <div className="flex flex-col md:flex-row gap-3">
              <div className="flex-1 flex items-center gap-3 bg-[#09090b] border border-white/10 rounded-xl px-4">
                <LinkIcon className="text-red-500 shrink-0" />
                <input
                  id="youtube-url"
                  value={url}
                  onChange={(event) => setUrl(event.target.value)}
                  placeholder="https://www.youtube.com/watch?v=..."
                  className="w-full bg-transparent py-4 outline-none text-sm"
                  autoComplete="off"
                  spellCheck={false}
                />
              </div>

              <button
                type="submit"
                disabled={!url.trim() || isLoading}
                className="bg-violet-600 hover:bg-violet-500 disabled:opacity-40 disabled:cursor-not-allowed px-6 py-4 rounded-xl font-semibold flex items-center justify-center gap-2"
              >
                {isLoading ? (
                  <Loader2 size={18} className="animate-spin" />
                ) : (
                  <Zap size={18} />
                )}
                {isLoading ? "Memeriksa..." : "Periksa Video"}
              </button>
            </div>
          </form>

          {error && (
            <div
              role="alert"
              className="mt-4 flex items-start gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300"
            >
              <AlertCircle size={18} className="mt-0.5 shrink-0" />
              <p>{error}</p>
            </div>
          )}

          {videoInfo && (
            <div className="mt-6 rounded-2xl border border-white/10 bg-[#09090b] p-4 md:p-5">
              <div className="mb-4 flex items-center gap-2 text-sm text-emerald-400">
                <CheckCircle2 size={16} />
                Video berhasil diperiksa
              </div>

              <div className="flex flex-col md:flex-row gap-5">
                <div className="w-full md:w-64 shrink-0">
                  {videoInfo.thumbnail ? (
                    <div
                      role="img"
                      aria-label={`Thumbnail ${videoInfo.title ?? "video"}`}
                      className="aspect-video w-full rounded-xl bg-zinc-800 bg-cover bg-center"
                      style={{
                        backgroundImage: `url("${videoInfo.thumbnail}")`,
                      }}
                    />
                  ) : (
                    <div className="aspect-video w-full rounded-xl bg-zinc-800 flex items-center justify-center">
                      <Video className="text-zinc-500" />
                    </div>
                  )}
                </div>

                <div className="min-w-0 flex-1">
                  <h4 className="text-lg font-semibold line-clamp-2">
                    {videoInfo.title ?? "Tanpa judul"}
                  </h4>

                  <div className="mt-3 space-y-2 text-sm text-zinc-400">
                    <p className="flex items-center gap-2">
                      <User size={16} className="text-violet-400" />
                      {videoInfo.channel ?? "-"}
                    </p>
                    <p className="flex items-center gap-2">
                      <Clock size={16} className="text-violet-400" />
                      {formatDuration(videoInfo.duration)}
                    </p>
                    <p className="flex items-center gap-2">
                      <Video size={16} className="text-violet-400" />
                      ID: {videoInfo.video_id ?? "-"}
                    </p>
                  </div>
                </div>
              </div>
            </div>
          )}

          {videoInfo && (
            <div className="mt-4 rounded-2xl border border-white/10 bg-[#09090b] p-4 md:p-5">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="flex items-start gap-3">
                  <div className="rounded-xl bg-violet-600/20 p-2.5">
                    <Download size={18} className="text-violet-400" />
                  </div>
                  <div>
                    <h4 className="font-semibold">Download Video</h4>
                    <p className="mt-1 text-xs text-zinc-500">
                      Unduh video asli tanpa pemrosesan.
                    </p>
                  </div>
                </div>

                <span
                  className={`inline-flex w-fit items-center rounded-full border px-3 py-1 text-xs font-medium ${getDownloadStatusClass(
                    downloadJob?.status ?? null
                  )}`}
                >
                  {downloadJob
                    ? DOWNLOAD_STATUS_LABELS[downloadJob.status]
                    : "Siap diunduh"}
                </span>
              </div>

              {!downloadJob && (
                <button
                  type="button"
                  onClick={handleStartDownload}
                  disabled={!canStartDownload}
                  className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-violet-600 px-5 py-3 text-sm font-semibold hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-40 sm:w-auto"
                >
                  {isStartingDownload ? (
                    <Loader2 size={17} className="animate-spin" />
                  ) : (
                    <Download size={17} />
                  )}
                  {isStartingDownload ? "Memulai..." : "Download Video"}
                </button>
              )}

              {downloadJob && downloadIsActive && (
                <div className="mt-4">
                  <div className="mb-2 flex items-center justify-between gap-3 text-xs text-zinc-400">
                    <span>
                      {downloadProgress === null
                        ? "Menghitung progres..."
                        : `${downloadProgress.toFixed(1)}%`}
                    </span>
                    <span>
                      {formatBytes(downloadJob.downloaded_bytes)}
                      {downloadJob.total_bytes
                        ? ` / ${formatBytes(downloadJob.total_bytes)}`
                        : ""}
                    </span>
                  </div>

                  <div className="h-2 w-full overflow-hidden rounded-full bg-white/10">
                    <div
                      className={`h-full rounded-full bg-violet-500 transition-all ${
                        downloadProgress === null
                          ? "w-1/3 animate-pulse"
                          : ""
                      }`}
                      style={
                        downloadProgress === null
                          ? undefined
                          : {
                              width: `${Math.min(
                                100,
                                Math.max(0, downloadProgress)
                              )}%`,
                            }
                      }
                    />
                  </div>

                  <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-zinc-500">
                    <span>Kecepatan: {formatSpeed(downloadJob.speed)}</span>
                    <span>ETA: {formatEta(downloadJob.eta)}</span>
                  </div>

                  <button
                    type="button"
                    onClick={handleDeleteDownload}
                    disabled={isCancellingDownload}
                    className="mt-4 inline-flex items-center justify-center gap-2 rounded-xl border border-white/10 px-4 py-2.5 text-sm text-zinc-300 hover:bg-white/5 disabled:opacity-40"
                  >
                    {isCancellingDownload ? (
                      <Loader2 size={16} className="animate-spin" />
                    ) : (
                      <X size={16} />
                    )}
                    Batalkan
                  </button>
                </div>
              )}

              {downloadJob && downloadJob.status === "completed" && (
                <div className="mt-4">
                  <div className="flex items-center gap-2 text-sm text-emerald-400">
                    <CheckCircle2 size={16} />
                    Download selesai
                    {downloadJob.downloaded_bytes
                      ? ` (${formatBytes(downloadJob.downloaded_bytes)})`
                      : ""}
                  </div>

                  <div className="mt-4 flex flex-col gap-3 sm:flex-row">
                    <a
                      href={getDownloadFileUrl(downloadJob.job_id)}
                      className="inline-flex items-center justify-center gap-2 rounded-xl bg-violet-600 px-5 py-3 text-sm font-semibold hover:bg-violet-500"
                    >
                      <Download size={17} />
                      Simpan Video
                    </a>

                    <button
                      type="button"
                      onClick={handleDeleteDownload}
                      disabled={isCancellingDownload}
                      className="inline-flex items-center justify-center gap-2 rounded-xl border border-white/10 px-4 py-2.5 text-sm text-zinc-300 hover:bg-white/5 disabled:opacity-40"
                    >
                      {isCancellingDownload ? (
                        <Loader2 size={16} className="animate-spin" />
                      ) : (
                        <Trash2 size={16} />
                      )}
                      Hapus File
                    </button>
                  </div>
                </div>
              )}

              {downloadJob &&
                ["failed", "cancelled", "expired"].includes(
                  downloadJob.status
                ) && (
                  <div className="mt-4">
                    <div className="flex items-start gap-2 text-sm text-red-300">
                      <AlertCircle size={16} className="mt-0.5 shrink-0" />
                      <p>
                        {downloadJob.error ??
                          DOWNLOAD_STATUS_LABELS[downloadJob.status]}
                      </p>
                    </div>

                    <div className="mt-4 flex flex-col gap-3 sm:flex-row">
                      <button
                        type="button"
                        onClick={handleStartDownload}
                        disabled={!canStartDownload}
                        className="inline-flex items-center justify-center gap-2 rounded-xl bg-violet-600 px-5 py-3 text-sm font-semibold hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        {isStartingDownload ? (
                          <Loader2 size={17} className="animate-spin" />
                        ) : (
                          <Zap size={17} />
                        )}
                        Coba Lagi
                      </button>

                      <button
                        type="button"
                        onClick={handleDeleteDownload}
                        disabled={isCancellingDownload}
                        className="inline-flex items-center justify-center gap-2 rounded-xl border border-white/10 px-4 py-2.5 text-sm text-zinc-300 hover:bg-white/5 disabled:opacity-40"
                      >
                        {isCancellingDownload ? (
                          <Loader2 size={16} className="animate-spin" />
                        ) : (
                          <Trash2 size={16} />
                        )}
                        Hapus
                      </button>
                    </div>
                  </div>
                )}

              {downloadNotice && downloadIsActive && (
                <div className="mt-4 flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-4 py-3 text-sm text-zinc-300">
                  <Loader2
                    size={16}
                    className="animate-spin text-violet-400"
                  />
                  <p>{downloadNotice}</p>
                </div>
              )}

              {downloadError && (
                <div
                  role="alert"
                  className="mt-4 flex items-start gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300"
                >
                  <AlertCircle size={18} className="mt-0.5 shrink-0" />
                  <p>{downloadError}</p>
                </div>
              )}
            </div>
          )}

          {videoInfo && (
            <div
              id="auto-clipping"
              className="mt-4 scroll-mt-6 rounded-2xl border border-white/10 bg-[#09090b] p-4 md:p-5"
            >
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="flex items-start gap-3">
                  <div className="rounded-xl bg-violet-600/20 p-2.5">
                    <Scissors size={18} className="text-violet-400" />
                  </div>
                  <div>
                    <h4 className="font-semibold">Auto Clipping</h4>
                    <p className="mt-1 text-xs text-zinc-500">
                      Potong video menjadi klip pendek.
                    </p>
                  </div>
                </div>

                <span className="inline-flex w-fit items-center rounded-full border border-white/10 bg-white/5 px-3 py-1 text-xs font-medium text-zinc-300">
                  {clipJobs.length} klip
                </span>
              </div>

              {downloadJob?.status !== "completed" ? (
                <div className="mt-4 rounded-xl border border-white/10 bg-white/[0.02] px-4 py-3 text-sm text-zinc-400">
                  Selesaikan download video terlebih dahulu untuk mengaktifkan
                  Auto Clipping.
                </div>
              ) : (
                <>
                  <div className="mt-4 inline-flex rounded-xl border border-white/10 bg-white/5 p-1">
                <button
                  type="button"
                  onClick={() => setClipMode("manual")}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                    clipMode === "manual"
                      ? "bg-violet-600 text-white"
                      : "text-zinc-400 hover:text-white"
                  }`}
                >
                  Manual
                </button>
                <button
                  type="button"
                  onClick={() => setClipMode("auto")}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                    clipMode === "auto"
                      ? "bg-violet-600 text-white"
                      : "text-zinc-400 hover:text-white"
                  }`}
                >
                  Auto Split
                </button>
                <button
                  type="button"
                  onClick={() => setClipMode("framing")}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                    clipMode === "framing"
                      ? "bg-violet-600 text-white"
                      : "text-zinc-400 hover:text-white"
                  }`}
                >
                  Geser Crop
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setClipMode("edit");
                    setEditStage("range");
                  }}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                    clipMode === "edit"
                      ? "bg-violet-600 text-white"
                      : "text-zinc-400 hover:text-white"
                  }`}
                >
                  Edit Multi-Segmen
                </button>
              </div>

              {(clipMode === "manual" ||
                clipMode === "framing" ||
                (clipMode === "edit" && editStage === "range")) && (
                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <label className="text-xs text-zinc-400">
                    Mulai (mm:ss)
                    <input
                      value={clipStart}
                      onChange={(event) => setClipStart(event.target.value)}
                      placeholder="7:29"
                      inputMode="text"
                      className="mt-1 w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2.5 text-sm text-white outline-none focus:border-violet-500"
                    />
                  </label>
                  <label className="text-xs text-zinc-400">
                    Selesai (mm:ss)
                    <input
                      value={clipEnd}
                      onChange={(event) => setClipEnd(event.target.value)}
                      placeholder="20:34"
                      inputMode="text"
                      className="mt-1 w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2.5 text-sm text-white outline-none focus:border-violet-500"
                    />
                  </label>
                </div>
              )}

              {clipMode === "auto" && (
                <div className="mt-4">
                  <label className="text-xs text-zinc-400">
                    Durasi split (detik)
                    <input
                      value={clipSplit}
                      onChange={(event) => setClipSplit(event.target.value)}
                      inputMode="decimal"
                      className="mt-1 w-full rounded-xl border border-white/10 bg-black/30 px-3 py-2.5 text-sm text-white outline-none focus:border-violet-500 sm:max-w-xs"
                    />
                  </label>
                  <p className="mt-1 text-xs text-zinc-500">
                    Video dipotong otomatis setiap {clipSplit || "?"} detik.
                  </p>
                </div>
              )}

              {clipMode === "edit" && editStage === "range" && (
                <button
                  type="button"
                  onClick={handleStartEditStage}
                  className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-violet-600 px-5 py-3 text-sm font-semibold hover:bg-violet-500 sm:w-auto"
                >
                  <Scissors size={17} />
                  Proses &amp; Atur Crop
                </button>
              )}

              {clipMode === "edit" && editStage === "crop" && (
                <div className="mt-4 space-y-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setEditStage("range")}
                      className="rounded-lg border border-white/10 px-3 py-1.5 text-xs text-zinc-300 hover:bg-white/5"
                    >
                      Kembali
                    </button>
                    <button
                      type="button"
                      onClick={handleAddRow}
                      className="rounded-lg border border-violet-500/40 bg-violet-600/20 px-3 py-1.5 text-xs text-violet-200 hover:bg-violet-600/30"
                    >
                      Tambah Baris
                    </button>
                    <span className="text-xs text-zinc-500">
                      {editRows.length} segmen
                    </span>
                  </div>

                  <div
                    className="relative w-full overflow-hidden rounded-xl border border-white/10 bg-black/40"
                    style={{ aspectRatio: "16 / 9" }}
                  >
                    <video
                      ref={videoRef}
                      src={getDownloadFileUrl(downloadJob.job_id)}
                      className="h-full w-full object-contain"
                      controls
                      playsInline
                    />
                    {editRows[activeSegment] && (
                      <div
                        onPointerDown={(event) => {
                          event.currentTarget.setPointerCapture(
                            event.pointerId
                          );
                        }}
                        onPointerMove={(event) => {
                          if (
                            event.buttons !== 1 ||
                            !event.currentTarget.hasPointerCapture(
                              event.pointerId
                            )
                          ) {
                            return;
                          }

                          const parent = event.currentTarget.parentElement;

                          if (!parent) {
                            return;
                          }

                          const rect = parent.getBoundingClientRect();
                          const x = (event.clientX - rect.left) / rect.width;
                          const y = (event.clientY - rect.top) / rect.height;

                          handleUpdateRowCrop(
                            activeSegment,
                            Math.min(100, Math.max(0, x * 100)),
                            Math.min(100, Math.max(0, y * 100))
                          );
                        }}
                        className="absolute top-0 h-full cursor-move touch-none rounded-lg border-2 border-violet-500 bg-violet-500/10"
                        style={{
                          aspectRatio: "9 / 16",
                          left: `${editRows[activeSegment].x || "50"}%`,
                          transform: "translateX(-50%)",
                        }}
                      />
                    )}
                  </div>
                  <p className="text-xs text-zinc-500">
                    Geser bingkai untuk simulasi, atau isi X/Y pada tabel. Y
                    hanya berpengaruh bila sumber lebih tinggi dari 9:16.
                  </p>

                  <div className="space-y-2">
                    {editRows.map((row, index) => (
                      <div
                        key={index}
                        onClick={() => setActiveSegment(index)}
                        className={`grid grid-cols-2 gap-2 rounded-xl border p-3 sm:grid-cols-6 sm:items-end ${
                          index === activeSegment
                            ? "border-violet-500/50 bg-violet-600/10"
                            : "border-white/10 bg-white/[0.02]"
                        }`}
                      >
                        <label className="text-xs text-zinc-400">
                          Mulai
                          <input
                            value={row.start}
                            onChange={(event) =>
                              handleRowFieldChange(
                                index,
                                "start",
                                event.target.value
                              )
                            }
                            placeholder="44:00"
                            inputMode="text"
                            className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none focus:border-violet-500"
                          />
                        </label>
                        <label className="text-xs text-zinc-400">
                          Selesai
                          <input
                            value={row.end}
                            onChange={(event) =>
                              handleRowFieldChange(
                                index,
                                "end",
                                event.target.value
                              )
                            }
                            placeholder="45:45"
                            inputMode="text"
                            className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none focus:border-violet-500"
                          />
                        </label>
                        <label className="text-xs text-zinc-400">
                          X (%)
                          <input
                            value={row.x}
                            onChange={(event) =>
                              handleRowFieldChange(
                                index,
                                "x",
                                event.target.value
                              )
                            }
                            placeholder="45"
                            inputMode="decimal"
                            className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none focus:border-violet-500"
                          />
                        </label>
                        <label className="text-xs text-zinc-400">
                          Y (%)
                          <input
                            value={row.y}
                            onChange={(event) =>
                              handleRowFieldChange(
                                index,
                                "y",
                                event.target.value
                              )
                            }
                            placeholder="60"
                            inputMode="decimal"
                            className="mt-1 w-full rounded-lg border border-white/10 bg-black/30 px-2 py-2 text-sm text-white outline-none focus:border-violet-500"
                          />
                        </label>
                        <button
                          type="button"
                          onClick={(event) => {
                            event.stopPropagation();
                            handleDeleteRow(index);
                          }}
                          disabled={editRows.length <= 1}
                          className="col-span-2 inline-flex items-center justify-center gap-1 rounded-lg border border-white/10 px-3 py-2 text-xs text-zinc-300 hover:bg-white/5 disabled:opacity-40 sm:col-span-1"
                        >
                          <Trash2 size={14} />
                          Hapus
                        </button>
                      </div>
                    ))}
                  </div>

                  <div className="flex flex-col gap-3 rounded-xl border border-white/10 bg-white/[0.02] px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                    <label className="flex items-start gap-3">
                      <input
                        type="checkbox"
                        checked={clipSubtitles}
                        onChange={(event) =>
                          setClipSubtitles(event.target.checked)
                        }
                        className="mt-0.5 h-4 w-4 accent-violet-600"
                      />
                      <span className="text-sm">
                        <span className="font-medium text-zinc-200">
                          Subtitle Otomatis (Burn-in)
                        </span>
                        <span className="mt-0.5 block text-xs text-zinc-500">
                          Transkripsi audio lalu tanam subtitle ke video.
                          Klip panjang bisa beberapa menit.
                        </span>
                      </span>
                    </label>
                    {clipSubtitles && (
                      <select
                        value={clipSubtitleLang}
                        onChange={(event) =>
                          setClipSubtitleLang(event.target.value)
                        }
                        className="rounded-lg border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-violet-500"
                      >
                        <option value="auto">Bahasa: Auto</option>
                        <option value="id">Bahasa: Indonesia</option>
                        <option value="en">Bahasa: Inggris</option>
                      </select>
                    )}
                  </div>

                  <button
                    type="button"
                    onClick={handleStartClips}
                    disabled={isStartingClips}
                    className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-violet-600 px-5 py-3 text-sm font-semibold hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-40 sm:w-auto"
                  >
                    {isStartingClips ? (
                      <Loader2 size={17} className="animate-spin" />
                    ) : (
                      <Scissors size={17} />
                    )}
                    {isStartingClips ? "Memproses..." : "Render Klip 9:16"}
                  </button>
                </div>
              )}

              {clipMode === "framing" && (
                <div className="mt-4">
                  <p className="text-xs text-zinc-400">
                    Geser bingkai 9:16 di atas video untuk memilih area crop.
                  </p>
                  <div
                    className="relative mt-2 w-full overflow-hidden rounded-xl border border-white/10 bg-black/40"
                    style={{ aspectRatio: "16 / 9" }}
                  >
                    <video
                      src={getDownloadFileUrl(downloadJob.job_id)}
                      className="h-full w-full object-contain"
                      controls
                      playsInline
                    />
                    <div
                      onPointerDown={(event) => {
                        event.currentTarget.setPointerCapture(event.pointerId);
                      }}
                      onPointerMove={(event) => {
                        if (
                          event.buttons !== 1 ||
                          !event.currentTarget.hasPointerCapture(
                            event.pointerId
                          )
                        ) {
                          return;
                        }

                        const parent = event.currentTarget.parentElement;

                        if (!parent) {
                          return;
                        }

                        const rect = parent.getBoundingClientRect();
                        const x = (event.clientX - rect.left) / rect.width;
                        const y = (event.clientY - rect.top) / rect.height;

                        setClipCrop({
                          x: Math.min(1, Math.max(0, x)),
                          y: Math.min(1, Math.max(0, y)),
                        });
                      }}
                      className="absolute top-0 h-full cursor-move touch-none rounded-lg border-2 border-violet-500 bg-violet-500/10"
                      style={{
                        aspectRatio: "9 / 16",
                        left: `${clipCrop.x * 100}%`,
                        transform: "translateX(-50%)",
                      }}
                    />
                  </div>
                  <p className="mt-1 text-xs text-zinc-500">
                    Posisi crop: X {Math.round(clipCrop.x * 100)}% · Y{" "}
                    {Math.round(clipCrop.y * 100)}%
                  </p>
                </div>
              )}

              {(clipMode === "manual" || clipMode === "auto") && (
                <label className="mt-4 flex items-start gap-3 rounded-xl border border-white/10 bg-white/[0.02] px-4 py-3">
                  <input
                    type="checkbox"
                    checked={clipTracking}
                    onChange={(event) => setClipTracking(event.target.checked)}
                    className="mt-0.5 h-4 w-4 accent-violet-600"
                  />
                  <span className="text-sm">
                    <span className="font-medium text-zinc-200">
                      AI Speaker Tracking (9:16)
                    </span>
                    <span className="mt-0.5 block text-xs text-zinc-500">
                      Kamera otomatis mengikuti pembicara aktif. Jika gagal,
                      crop tengah aman tetap dipakai.
                    </span>
                  </span>
                </label>
              )}

              {(clipMode === "manual" ||
                clipMode === "auto" ||
                clipMode === "framing") && (
                <div className="mt-3 flex flex-col gap-3 rounded-xl border border-white/10 bg-white/[0.02] px-4 py-3 sm:flex-row sm:items-center sm:justify-between">
                  <label className="flex items-start gap-3">
                    <input
                      type="checkbox"
                      checked={clipSubtitles}
                      onChange={(event) =>
                        setClipSubtitles(event.target.checked)
                      }
                      className="mt-0.5 h-4 w-4 accent-violet-600"
                    />
                    <span className="text-sm">
                      <span className="font-medium text-zinc-200">
                        Subtitle Otomatis (Burn-in)
                      </span>
                      <span className="mt-0.5 block text-xs text-zinc-500">
                        Transkripsi audio lalu tanam subtitle ke video.
                      </span>
                    </span>
                  </label>
                  {clipSubtitles && (
                    <select
                      value={clipSubtitleLang}
                      onChange={(event) =>
                        setClipSubtitleLang(event.target.value)
                      }
                      className="rounded-lg border border-white/10 bg-black/30 px-3 py-2 text-sm text-white outline-none focus:border-violet-500"
                    >
                      <option value="auto">Bahasa: Auto</option>
                      <option value="id">Bahasa: Indonesia</option>
                      <option value="en">Bahasa: Inggris</option>
                    </select>
                  )}
                </div>
              )}

              {(clipMode === "manual" ||
                clipMode === "auto" ||
                clipMode === "framing") && (
                <button
                  type="button"
                  onClick={handleStartClips}
                  disabled={isStartingClips}
                  className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-violet-600 px-5 py-3 text-sm font-semibold hover:bg-violet-500 disabled:cursor-not-allowed disabled:opacity-40 sm:w-auto"
                >
                  {isStartingClips ? (
                    <Loader2 size={17} className="animate-spin" />
                  ) : (
                    <Scissors size={17} />
                  )}
                  {isStartingClips
                    ? "Memproses..."
                    : clipMode === "auto"
                      ? "Split Otomatis"
                      : "Potong Klip"}
                </button>
              )}

              {clipJobs.length > 0 && (
                <div className="mt-5 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <h5 className="text-sm font-semibold">Daftar Klip</h5>
                    <span className="text-xs text-zinc-500">
                      {clipJobs.length} klip
                    </span>
                  </div>

                  {clipJobs.map((job) => (
                    <div
                      key={job.clip_id}
                      className="rounded-xl border border-white/10 bg-white/[0.02] p-3"
                    >
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                        <div className="min-w-0">
                          <p className="text-sm font-medium">
                            {formatDuration(job.start_seconds)} -{" "}
                            {formatDuration(job.end_seconds)}
                          </p>
                          <p className="mt-1 text-xs text-zinc-500">
                            {isClipActive(job)
                              ? CLIP_PHASE_LABELS[job.phase]
                              : CLIP_STATUS_LABELS[job.status]}
                            {isClipActive(job) && job.progress !== null
                              ? ` • ${job.progress.toFixed(1)}%`
                              : ""}
                          </p>
                          {job.error && (
                            <p className="mt-1 text-xs text-red-300">
                              {job.error}
                            </p>
                          )}
                        </div>

                        <div className="flex shrink-0 items-center gap-2">
                          {job.status === "completed" && (
                            <a
                              href={getClipFileUrl(job.clip_id)}
                              className="inline-flex items-center justify-center gap-2 rounded-lg bg-violet-600 px-3 py-2 text-xs font-semibold hover:bg-violet-500"
                            >
                              <Download size={15} />
                              Simpan
                            </a>
                          )}

                          {job.status !== "expired" && (
                            <button
                              type="button"
                              onClick={() => handleDeleteClip(job.clip_id)}
                              className="inline-flex items-center justify-center gap-2 rounded-lg border border-white/10 px-3 py-2 text-xs text-zinc-300 hover:bg-white/5"
                            >
                              {isClipActive(job) ? (
                                <X size={15} />
                              ) : (
                                <Trash2 size={15} />
                              )}
                              {isClipActive(job) ? "Batalkan" : "Hapus"}
                            </button>
                          )}
                        </div>
                      </div>

                      {isClipActive(job) && (
                        <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                          <div
                            className="h-full rounded-full bg-violet-500 transition-all"
                            style={{
                              width: `${Math.min(
                                100,
                                Math.max(0, job.progress ?? 0)
                              )}%`,
                            }}
                          />
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
                </>
              )}

              {clipError && (
                <div
                  role="alert"
                  className="mt-4 flex items-start gap-3 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-300"
                >
                  <AlertCircle size={18} className="mt-0.5 shrink-0" />
                  <p>{clipError}</p>
                </div>
              )}
            </div>
          )}

          <div className="grid md:grid-cols-3 gap-4 mt-8">
            <div className="bg-[#09090b] p-4 rounded-xl">
              <Clock className="text-violet-400 mb-3" />
              <p className="font-medium text-sm">AI Highlight</p>
              <p className="text-xs text-zinc-500 mt-1">
                Mencari bagian menarik.
              </p>
            </div>
            <button
              type="button"
              onClick={focusAutoClipping}
              className="bg-[#09090b] p-4 rounded-xl text-left transition-colors hover:bg-white/5"
            >
              <Scissors className="text-violet-400 mb-3" />
              <p className="font-medium text-sm">Auto Clipping</p>
              <p className="text-xs text-zinc-500 mt-1">
                Memotong video otomatis.
              </p>
            </button>
            <div className="bg-[#09090b] p-4 rounded-xl">
              <Play className="text-violet-400 mb-3" />
              <p className="font-medium text-sm">Auto Subtitle</p>
              <p className="text-xs text-zinc-500 mt-1">
                Membuat subtitle video.
              </p>
            </div>
          </div>
        </div>
      </section>
    </main>
  );
}
