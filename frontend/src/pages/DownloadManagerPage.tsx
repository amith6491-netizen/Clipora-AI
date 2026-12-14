import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Archive, CheckCircle2, Download, Film, Loader2 } from "lucide-react";
import { api, formatBytes, GAMING_EVENT_META, PLATFORM_PRESETS, resolveApiUrl } from "../api/client";
import { EmptyState } from "../components/common/EmptyState";
import { ErrorBanner } from "../components/common/ErrorBanner";
import type {
  AspectRatio,
  Clip,
  ExportPlatform,
  ExportQuality,
  ExportRecord,
  VideoProject,
} from "../types";

export function DownloadManagerPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const selectedVideoId = searchParams.get("video") || "";

  const [videos, setVideos] = useState<VideoProject[]>([]);
  const [clips, setClips] = useState<Clip[]>([]);
  const [exportsList, setExportsList] = useState<ExportRecord[]>([]);
  const [quality, setQuality] = useState<ExportQuality>("1080p");
  const [exportPlatform, setExportPlatform] = useState<ExportPlatform>("youtube_shorts");
  const [aspectOverride, setAspectOverride] = useState<AspectRatio | "clip">("9:16");
  const [captionsEnabled, setCaptionsEnabled] = useState<boolean>(true);
  const [hookEnabled, setHookEnabled] = useState<boolean>(true);
  const [buildingZip, setBuildingZip] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    api
      .listVideos()
      .then((list) => {
        const completed = list.filter((v) => v.clips_count > 0);
        setVideos(completed);
        if (!selectedVideoId && completed.length > 0) {
          setSearchParams({ video: completed[0].id }, { replace: true });
        }
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load projects."))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!selectedVideoId) {
      setClips([]);
      setExportsList([]);
      return;
    }
    Promise.all([api.listClips(selectedVideoId), api.listExports(selectedVideoId)])
      .then(([c, ex]) => {
        setClips(c);
        setExportsList(ex);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load project exports."));
  }, [selectedVideoId]);

  const handlePlatformSelect = (p: ExportPlatform) => {
    setExportPlatform(p);
    if (p !== "custom") {
      setAspectOverride(PLATFORM_PRESETS[p].aspectRatio);
      setQuality(PLATFORM_PRESETS[p].quality);
    } else {
      setAspectOverride("clip");
    }
  };

  const handleExportZip = async () => {
    if (!selectedVideoId) return;
    setBuildingZip(true);
    setError(null);
    try {
      const record = await api.exportZip(selectedVideoId, quality, undefined, exportPlatform);
      setExportsList((prev) => [record, ...prev]);
      const a = document.createElement("a");
      a.href = resolveApiUrl(record.download_url);
      a.download = record.file_name;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate ZIP archive.");
    } finally {
      setBuildingZip(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">HD Download Manager</h1>
          <p className="mt-1 text-sm text-slate-400">
            Render and download individual 720p / 1080p MP4 shorts or package an entire project as a ZIP archive.
          </p>
        </div>
      </div>

      <ErrorBanner message={error} onDismiss={() => setError(null)} />

      {loading ? (
        <div className="h-56 animate-pulse rounded-2xl border border-white/10 bg-[#0d121f]" />
      ) : videos.length === 0 ? (
        <EmptyState
          icon={<Film className="h-6 w-6" />}
          title="No completed projects ready for download"
          description="Upload and process a video (up to 20 minutes) first, then return here to download HD MP4s or ZIP bundles."
          action={
            <Link
              to="/upload"
              className="inline-flex items-center gap-2 rounded-xl bg-violet-600 px-4 py-2 text-sm font-semibold text-white"
            >
              Upload Video
            </Link>
          }
        />
      ) : (
        <>
          {/* Batch Controls */}
          <div className="space-y-3 rounded-2xl border border-white/10 bg-[#0d121f] p-4">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="flex flex-wrap items-center gap-3">
                <label className="text-xs font-medium text-slate-400">Project:</label>
                <select
                  value={selectedVideoId}
                  onChange={(e) => setSearchParams({ video: e.target.value })}
                  className="rounded-xl border border-white/10 bg-[#121829] px-3 py-2 text-sm text-white"
                >
                  {videos.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.title} ({v.clips_count} shorts)
                    </option>
                  ))}
                </select>

                <div className="flex items-center rounded-xl border border-white/10 bg-[#121829] p-1">
                  {(["720p", "1080p"] as ExportQuality[]).map((q) => (
                    <button
                      key={q}
                      type="button"
                      onClick={() => setQuality(q)}
                      className={`rounded-lg px-3 py-1 text-xs font-semibold transition-colors ${
                        quality === q ? "bg-violet-600 text-white" : "text-slate-400 hover:text-white"
                      }`}
                    >
                      {q} HD
                    </button>
                  ))}
                </div>
              </div>

              <button
                type="button"
                disabled={buildingZip || clips.length === 0}
                onClick={handleExportZip}
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-cyan-500 px-5 py-2.5 text-sm font-semibold text-white shadow-lg shadow-violet-600/20 hover:opacity-95 disabled:opacity-50"
              >
                {buildingZip ? <Loader2 className="h-4 w-4 animate-spin" /> : <Archive className="h-4 w-4" />}
                {buildingZip ? `Rendering & Zipping ${clips.length} Shorts…` : `Download All as ZIP (${quality})`}
              </button>
            </div>

            {/* Platform Optimization Bar */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-white/10 pt-3 text-xs">
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-slate-400 mr-1">Platform Preset:</span>
                {(Object.keys(PLATFORM_PRESETS) as ExportPlatform[]).map((p) => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => handlePlatformSelect(p)}
                    className={`rounded-lg px-3 py-1 font-semibold transition-colors ${
                      exportPlatform === p
                        ? "bg-cyan-500/20 text-cyan-200 border border-cyan-500/40"
                        : "bg-white/5 text-slate-400 border border-white/10 hover:text-white"
                    }`}
                  >
                    {PLATFORM_PRESETS[p].label}
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-4">
                <select
                  value={aspectOverride}
                  onChange={(e) => setAspectOverride(e.target.value as AspectRatio | "clip")}
                  className="rounded-lg border border-white/10 bg-[#121829] px-2.5 py-1 text-xs text-slate-200"
                >
                  <option value="clip">Per-Clip Ratio</option>
                  <option value="9:16">9:16 Vertical</option>
                  <option value="16:9">16:9 Widescreen</option>
                  <option value="1:1">1:1 Square</option>
                </select>

                <label className="inline-flex cursor-pointer items-center gap-1.5 text-slate-300">
                  <input
                    type="checkbox"
                    checked={captionsEnabled}
                    onChange={(e) => setCaptionsEnabled(e.target.checked)}
                    className="h-3.5 w-3.5 rounded accent-violet-500"
                  />
                  Burn captions
                </label>

                <label className="inline-flex cursor-pointer items-center gap-1.5 text-slate-300">
                  <input
                    type="checkbox"
                    checked={hookEnabled}
                    onChange={(e) => setHookEnabled(e.target.checked)}
                    className="h-3.5 w-3.5 rounded accent-amber-500"
                  />
                  Show hook banner
                </label>
              </div>
            </div>
          </div>

          {/* Individual Clips Table */}
          <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#0d121f]">
            <div className="border-b border-white/10 px-5 py-3.5 text-sm font-semibold text-white">
              Individual Shorts ({clips.length})
            </div>
            <div className="divide-y divide-white/10">
              {clips.map((clip) => {
                const targetAspect = aspectOverride === "clip" ? clip.aspect_ratio : aspectOverride;
                const key720 = `720p_${targetAspect}`;
                const key1080 = `1080p_${targetAspect}`;
                const varSelected = clip.rendered_variants[quality === "1080p" ? key1080 : key720];
                const eventMeta = GAMING_EVENT_META[clip.gaming_event ?? "general_highlight"];
                const dlOptions = {
                  export_platform: exportPlatform,
                  composition_mode: clip.composition_mode,
                  captions_enabled: captionsEnabled,
                  hook_enabled: hookEnabled,
                };
                return (
                  <div
                    key={clip.id}
                    className="flex flex-wrap items-center justify-between gap-4 px-5 py-3.5 hover:bg-white/[0.02]"
                  >
                    <div className="flex items-center gap-3.5 min-w-0">
                      <img
                        src={resolveApiUrl(clip.thumbnail_url)}
                        alt={clip.title}
                        className="h-12 w-16 shrink-0 rounded-lg border border-white/10 object-cover"
                      />
                      <div className="min-w-0">
                        <div className="truncate text-sm font-semibold text-white">
                          #{clip.index} • {clip.title}
                        </div>
                        <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400">
                          <span>{clip.duration.toFixed(1)}s</span>
                          <span>•</span>
                          <span>{targetAspect}</span>
                          <span>•</span>
                          <span className="text-violet-300 font-semibold">
                            Viral {Math.round(clip.viral_score ?? clip.engagement_score)}
                          </span>
                          <span>•</span>
                          <span>{eventMeta.icon} {eventMeta.label}</span>
                          {varSelected && (
                            <>
                              <span>•</span>
                              <span className="inline-flex items-center gap-1 text-emerald-300">
                                <CheckCircle2 className="h-3 w-3" />
                                Cached ({formatBytes(varSelected.file_size_bytes)})
                              </span>
                            </>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      <Link
                        to={`/clips/${clip.id}/edit`}
                        className="rounded-lg border border-white/10 px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-white/5"
                      >
                        Edit
                      </Link>
                      <a
                        href={api.getClipDownloadUrl(clip.id, "720p", targetAspect, dlOptions)}
                        className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-white/10"
                      >
                        <Download className="h-3.5 w-3.5" />
                        720p
                      </a>
                      <a
                        href={api.getClipDownloadUrl(clip.id, "1080p", targetAspect, dlOptions)}
                        className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25"
                      >
                        <Download className="h-3.5 w-3.5" />
                        1080p
                      </a>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Export History */}
          {exportsList.length > 0 && (
            <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#0d121f]">
              <div className="border-b border-white/10 px-5 py-3.5 text-sm font-semibold text-white">
                Recent Exports
              </div>
              <div className="divide-y divide-white/10">
                {exportsList.map((ex) => (
                  <div key={ex.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-xs">
                    <div>
                      <span className="font-mono font-semibold text-white">{ex.file_name}</span>
                      <span className="ml-2 text-slate-400">
                        ({ex.kind.toUpperCase()} • {ex.quality} • {ex.clip_count} clips • {formatBytes(ex.file_size_bytes)})
                      </span>
                    </div>
                    <a
                      href={resolveApiUrl(ex.download_url)}
                      className="inline-flex items-center gap-1 rounded-lg bg-white/5 px-3 py-1.5 font-medium text-cyan-300 hover:bg-white/10"
                    >
                      <Download className="h-3.5 w-3.5" />
                      Download
                    </a>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
