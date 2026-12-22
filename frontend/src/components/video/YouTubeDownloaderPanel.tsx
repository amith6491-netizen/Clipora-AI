import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Download,
  Film,
  Link2,
  Loader2,
  Play,
  Trash2,
  Youtube,
} from "lucide-react";
import { api, formatBytes, formatDuration, resolveApiUrl } from "../../api/client";
import type { YouTubeDirectDownload } from "../../types";
import { ErrorBanner } from "../common/ErrorBanner";

export function YouTubeDownloaderPanel() {
  const [url, setUrl] = useState("");
  const [autoDownload, setAutoDownload] = useState(true);
  const [fetching, setFetching] = useState(false);
  const [loadingList, setLoadingList] = useState(true);
  const [items, setItems] = useState<YouTubeDirectDownload[]>([]);
  const [activePreview, setActivePreview] = useState<YouTubeDirectDownload | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .listYouTubeDownloads()
      .then((list) => {
        setItems(list);
        if (list.length > 0) setActivePreview(list[0]);
      })
      .catch(() => {})
      .finally(() => setLoadingList(false));
  }, []);

  const triggerFileDownload = (item: YouTubeDirectDownload) => {
    const a = document.createElement("a");
    a.href = resolveApiUrl(item.download_url);
    a.download = item.file_name;
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  const handleDownloadShort = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!url.trim()) {
      setError("Please paste a YouTube Short or video link first.");
      return;
    }
    setError(null);
    setFetching(true);
    try {
      const created = await api.downloadYouTubeDirectVideo(url.trim());
      setItems((prev) => [created, ...prev.filter((i) => i.id !== created.id)]);
      setActivePreview(created);
      setUrl("");
      if (autoDownload) {
        triggerFileDownload(created);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to download YouTube video.");
    } finally {
      setFetching(false);
    }
  };

  const handleDelete = async (itemId: string) => {
    try {
      await api.deleteYouTubeDownload(itemId);
      setItems((prev) => prev.filter((i) => i.id !== itemId));
      if (activePreview?.id === itemId) {
        setActivePreview(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove item.");
    }
  };

  return (
    <div className="space-y-6">
      <ErrorBanner message={error} onDismiss={() => setError(null)} />

      {/* Paste Link Form */}
      <form
        onSubmit={handleDownloadShort}
        className="rounded-2xl border border-white/10 bg-[#0d121f] p-5 sm:p-6 space-y-4"
      >
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-rose-600/30 to-red-500/30 text-rose-300 ring-1 ring-white/10">
            <Youtube className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-white">
              Direct YouTube Short & Video HD Downloader
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Paste a YouTube Short or video URL to download it directly in original high-quality MP4 without AI splitting or editing.
            </p>
          </div>
        </div>

        <div className="flex flex-col gap-3 sm:flex-row">
          <div className="relative flex-1">
            <Link2 className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-500" />
            <input
              type="url"
              disabled={fetching}
              value={url}
              onChange={(e) => {
                setUrl(e.target.value);
                setError(null);
              }}
              placeholder="https://www.youtube.com/shorts/... or https://youtu.be/..."
              className="w-full rounded-xl border border-white/10 bg-[#121829] py-2.5 pl-10 pr-3 text-sm text-white placeholder:text-slate-500 focus:border-rose-500 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            disabled={fetching || !url.trim()}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-rose-600 to-red-500 px-5 py-2.5 text-sm font-semibold text-white shadow-lg shadow-rose-600/20 hover:opacity-95 disabled:opacity-40"
          >
            {fetching ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Downloading HD MP4…
              </>
            ) : (
              <>
                <Download className="h-4 w-4" />
                Download Short MP4
              </>
            )}
          </button>
        </div>

        <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300">
          <input
            type="checkbox"
            checked={autoDownload}
            onChange={(e) => setAutoDownload(e.target.checked)}
            className="h-4 w-4 rounded accent-rose-500"
          />
          Automatically start saving MP4 file as soon as it finishes downloading
        </label>
      </form>

      {/* Active Preview & Direct Download Card */}
      {activePreview && (
        <div className="rounded-2xl border border-emerald-500/30 bg-[#0d121f] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-xs font-medium text-emerald-300">
              <CheckCircle2 className="h-4 w-4" />
              <span>Downloaded Ready in HD ({activePreview.width}×{activePreview.height})</span>
            </div>
            <a
              href={resolveApiUrl(activePreview.download_url)}
              download={activePreview.file_name}
              className="inline-flex items-center gap-2 rounded-xl border border-emerald-500/40 bg-emerald-500/15 px-4 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25"
            >
              <Download className="h-4 w-4" />
              Download HD MP4 ({formatBytes(activePreview.file_size_bytes)})
            </a>
          </div>

          <div className="grid gap-5 md:grid-cols-12 items-start">
            <div className="md:col-span-5 overflow-hidden rounded-xl border border-white/10 bg-black">
              <video
                key={activePreview.id}
                src={resolveApiUrl(activePreview.preview_url)}
                poster={resolveApiUrl(activePreview.thumbnail_url)}
                controls
                playsInline
                className="max-h-96 w-full object-contain"
              />
            </div>

            <div className="md:col-span-7 space-y-3">
              <h3 className="text-base font-semibold text-white">{activePreview.title}</h3>
              <p className="text-xs text-slate-400">Channel: {activePreview.channel}</p>
              <div className="grid grid-cols-3 gap-2 rounded-xl border border-white/10 bg-[#121829] p-3 text-xs">
                <div>
                  <div className="text-slate-400">Resolution</div>
                  <div className="font-mono font-semibold text-white">
                    {activePreview.width}×{activePreview.height}
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">Duration</div>
                  <div className="font-mono font-semibold text-white">
                    {formatDuration(activePreview.duration)}
                  </div>
                </div>
                <div>
                  <div className="text-slate-400">File Size</div>
                  <div className="font-mono font-semibold text-white">
                    {formatBytes(activePreview.file_size_bytes)}
                  </div>
                </div>
              </div>
              <p className="truncate font-mono text-[11px] text-slate-500">{activePreview.file_name}</p>
            </div>
          </div>
        </div>
      )}

      {/* History List */}
      {!loadingList && items.length > 0 && (
        <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#0d121f]">
          <div className="border-b border-white/10 px-5 py-3.5 text-sm font-semibold text-white">
            Downloaded YouTube Shorts & Videos ({items.length})
          </div>
          <div className="divide-y divide-white/10">
            {items.map((item) => (
              <div
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-4 px-5 py-3.5 hover:bg-white/[0.02]"
              >
                <div className="flex items-center gap-3.5 min-w-0">
                  <img
                    src={resolveApiUrl(item.thumbnail_url)}
                    alt={item.title}
                    className="h-14 w-12 shrink-0 rounded-lg border border-white/10 bg-black object-cover"
                  />
                  <div className="min-w-0">
                    <div className="truncate text-sm font-semibold text-white">{item.title}</div>
                    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
                      <span>{item.channel}</span>
                      <span>•</span>
                      <span>{item.width}×{item.height}</span>
                      <span>•</span>
                      <span>{formatDuration(item.duration)}</span>
                      <span>•</span>
                      <span>{formatBytes(item.file_size_bytes)}</span>
                    </div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setActivePreview(item)}
                    className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-white/10"
                  >
                    <Play className="h-3.5 w-3.5" />
                    Preview
                  </button>
                  <a
                    href={resolveApiUrl(item.download_url)}
                    download={item.file_name}
                    className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25"
                  >
                    <Download className="h-3.5 w-3.5" />
                    Download MP4
                  </a>
                  <button
                    type="button"
                    onClick={() => handleDelete(item.id)}
                    className="rounded-lg p-1.5 text-slate-400 hover:bg-rose-500/15 hover:text-rose-300"
                    aria-label="Delete YouTube download"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {!loadingList && items.length === 0 && !activePreview && (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-white/10 bg-[#0d121f]/60 py-10 text-center">
          <Film className="h-7 w-7 text-slate-500" />
          <p className="mt-2 text-sm text-slate-400">
            No YouTube Shorts downloaded yet. Paste any YouTube Short link above to download it directly in HD MP4.
          </p>
        </div>
      )}
    </div>
  );
}
