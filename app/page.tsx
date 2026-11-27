"use client";

import { useEffect, useState, type FormEvent } from "react";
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
  cancelDownload,
  fetchVideoInfo,
  getDownloadFileUrl,
  getDownloadStatus,
  startDownload,
  type DownloadJob,
  type DownloadStatus,
  type VideoInfo,
} from "@/lib/api";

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

function isDownloadActive(job: DownloadJob | null) {
  return Boolean(
    job && ACTIVE_DOWNLOAD_STATUSES.includes(job.status)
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

        if (isDownloadActive(nextJob)) {
          timer = setTimeout(poll, 1500);
        }
      } catch (caughtError) {
        if (cancelled) {
          return;
        }

        if (caughtError instanceof ApiError && caughtError.status === 404) {
          setDownloadJob(null);
          setDownloadError(
            "Job download tidak ditemukan. Silakan mulai download ulang."
          );
          return;
        }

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

    try {
      const job = await startDownload(targetUrl);
      setDownloadJob(job);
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

    try {
      const updatedJob = await cancelDownload(downloadJob.job_id);

      if (updatedJob) {
        setDownloadJob(updatedJob);
      } else {
        setDownloadJob(null);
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

          <div className="grid md:grid-cols-3 gap-4 mt-8">
            <div className="bg-[#09090b] p-4 rounded-xl">
              <Clock className="text-violet-400 mb-3" />
              <p className="font-medium text-sm">AI Highlight</p>
              <p className="text-xs text-zinc-500 mt-1">
                Mencari bagian menarik.
              </p>
            </div>
            <div className="bg-[#09090b] p-4 rounded-xl">
              <Scissors className="text-violet-400 mb-3" />
              <p className="font-medium text-sm">Auto Clipping</p>
              <p className="text-xs text-zinc-500 mt-1">
                Memotong video otomatis.
              </p>
            </div>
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
