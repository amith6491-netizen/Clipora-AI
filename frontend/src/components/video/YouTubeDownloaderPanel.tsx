import { useEffect, useState } from "react";
import {
  Check,
  CheckCircle2,
  Copy,
  Download,
  Eraser,
  Film,
  Hash,
  Instagram,
  Link2,
  Loader2,
  Play,
  Sparkles,
  Trash2,
  UserCheck,
  Wand2,
  Youtube,
} from "lucide-react";
import { api, formatBytes, formatDuration, resolveApiUrl } from "../../api/client";
import type {
  BrandingOverlay,
  BrandingPosition,
  CleanupRegion,
  OverlayCleanupMode,
  OverlayCleanupPreset,
  YouTubeDirectDownload,
  YouTubeShortSuggestions,
} from "../../types";
import { ErrorBanner } from "../common/ErrorBanner";

const CLEANUP_PRESETS: {
  id: OverlayCleanupPreset;
  label: string;
  x_pct: number;
  y_pct: number;
  w_pct: number;
  h_pct: number;
  defaultMode: OverlayCleanupMode;
}[] = [
  { id: "bottom_banner", label: "Bottom Channel/Text", x_pct: 0.04, y_pct: 0.76, w_pct: 0.92, h_pct: 0.15, defaultMode: "delogo" },
  { id: "top_banner", label: "Top Text/Caption", x_pct: 0.04, y_pct: 0.04, w_pct: 0.92, h_pct: 0.14, defaultMode: "delogo" },
  { id: "bottom_right_sticker", label: "Bottom-Right Sticker", x_pct: 0.62, y_pct: 0.76, w_pct: 0.34, h_pct: 0.14, defaultMode: "delogo" },
  { id: "top_left_sticker", label: "Top-Left Watermark", x_pct: 0.04, y_pct: 0.05, w_pct: 0.40, h_pct: 0.12, defaultMode: "delogo" },
  { id: "top_and_bottom_crop", label: "Crop Top & Bottom Bars", x_pct: 0.0, y_pct: 0.0, w_pct: 1.0, h_pct: 0.14, defaultMode: "crop" },
  { id: "custom_box", label: "Custom Region Box", x_pct: 0.10, y_pct: 0.40, w_pct: 0.80, h_pct: 0.15, defaultMode: "blur" },
];

const DEFAULT_CLEANUP: CleanupRegion = {
  enabled: false,
  preset: "none",
  mode: "delogo",
  x_pct: 0.04,
  y_pct: 0.76,
  w_pct: 0.92,
  h_pct: 0.15,
};

const DEFAULT_BRANDING: BrandingOverlay = {
  channel_name: "",
  instagram_handle: "",
  position: "bottom",
  show_pill: true,
  text_color: "#FFFFFF",
  font_size: 28,
};

const DEFAULT_SUGGESTIONS: YouTubeShortSuggestions = {
  caption_headline: "",
  alternative_captions: [],
  description: "",
  tags: [],
  hashtags: [],
  engagement_question: "",
};

function triggerBrowserDownload(url: string, filename: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export function YouTubeDownloaderPanel() {
  const [url, setUrl] = useState("");
  const [autoDownload, setAutoDownload] = useState(false);
  const [fetching, setFetching] = useState(false);
  const [loadingList, setLoadingList] = useState(true);
  const [items, setItems] = useState<YouTubeDirectDownload[]>([]);
  const [activeItem, setActiveItem] = useState<YouTubeDirectDownload | null>(null);
  const [previewVariant, setPreviewVariant] = useState<"original" | "custom">("original");
  const [studioTab, setStudioTab] = useState<"clean_brand" | "suggestions">("clean_brand");

  // Local editable studio state for activeItem
  const [cleanup, setCleanup] = useState<CleanupRegion>(DEFAULT_CLEANUP);
  const [branding, setBranding] = useState<BrandingOverlay>(DEFAULT_BRANDING);
  const [suggestions, setSuggestions] = useState<YouTubeShortSuggestions>(DEFAULT_SUGGESTIONS);
  const [captionsEnabled, setCaptionsEnabled] = useState(false);
  const [burnHeadline, setBurnHeadline] = useState(false);
  const [tagsDraft, setTagsDraft] = useState("");
  const [hashtagsDraft, setHashtagsDraft] = useState("");

  const [suggestingBusy, setSuggestingBusy] = useState(false);
  const [renderingBusy, setRenderingBusy] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadItemIntoEditor = (item: YouTubeDirectDownload | null) => {
    setActiveItem(item);
    if (!item) return;
    setCleanup(item.cleanup ?? DEFAULT_CLEANUP);
    setBranding(item.branding ?? DEFAULT_BRANDING);
    const sug = item.suggestions ?? DEFAULT_SUGGESTIONS;
    setSuggestions(sug);
    setTagsDraft((sug.tags ?? []).join(", "));
    setHashtagsDraft((sug.hashtags ?? []).join(" "));
    setCaptionsEnabled(Boolean(item.captions_enabled));
    setPreviewVariant(item.rendered_download_url ? "custom" : "original");
  };

  useEffect(() => {
    api
      .listYouTubeDownloads()
      .then((list) => {
        setItems(list);
        if (list.length > 0) loadItemIntoEditor(list[0]);
      })
      .catch(() => {})
      .finally(() => setLoadingList(false));
  }, []);

  const syncItemInList = (updated: YouTubeDirectDownload) => {
    setItems((prev) => [updated, ...prev.filter((i) => i.id !== updated.id)]);
    loadItemIntoEditor(updated);
  };

  const handleFetchShort = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!url.trim()) {
      setError("Please paste a YouTube Short or video link first.");
      return;
    }
    setError(null);
    setFetching(true);
    try {
      const created = await api.downloadYouTubeDirectVideo(url.trim());
      syncItemInList(created);
      setUrl("");
      if (autoDownload) {
        triggerBrowserDownload(resolveApiUrl(created.download_url), created.file_name);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch YouTube video.");
    } finally {
      setFetching(false);
    }
  };

  const handleSelectCleanupPreset = (presetId: OverlayCleanupPreset) => {
    const found = CLEANUP_PRESETS.find((p) => p.id === presetId);
    if (!found) {
      setCleanup({ ...DEFAULT_CLEANUP, enabled: false, preset: "none" });
      return;
    }
    setCleanup({
      enabled: true,
      preset: found.id,
      mode: found.defaultMode,
      x_pct: found.x_pct,
      y_pct: found.y_pct,
      w_pct: found.w_pct,
      h_pct: found.h_pct,
    });
  };

  const parsedTags = tagsDraft
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);
  const parsedHashtags = hashtagsDraft
    .split(/[\s,]+/)
    .map((h) => h.trim())
    .filter(Boolean)
    .map((h) => (h.startsWith("#") ? h : `#${h}`));

  const handleGenerateSuggestions = async () => {
    if (!activeItem) return;
    setSuggestingBusy(true);
    setError(null);
    try {
      const updated = await api.generateYouTubeSuggestions(activeItem.id);
      syncItemInList(updated);
      setStudioTab("suggestions");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate AI suggestions.");
    } finally {
      setSuggestingBusy(false);
    }
  };

  const handleRenderAndDownloadCustom = async () => {
    if (!activeItem) return;
    setRenderingBusy(true);
    setError(null);
    try {
      const payloadSuggestions: YouTubeShortSuggestions = {
        ...suggestions,
        tags: parsedTags,
        hashtags: parsedHashtags,
      };
      const updated = await api.renderYouTubeDownload(activeItem.id, {
        cleanup,
        branding,
        suggestions: payloadSuggestions,
        captions_enabled: captionsEnabled,
        burn_caption_headline: burnHeadline,
      });
      syncItemInList(updated);
      setPreviewVariant("custom");
      if (updated.rendered_download_url) {
        triggerBrowserDownload(
          resolveApiUrl(updated.rendered_download_url),
          updated.rendered_file_name || updated.file_name
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to render custom YouTube Short.");
    } finally {
      setRenderingBusy(false);
    }
  };

  const handleDelete = async (itemId: string) => {
    try {
      await api.deleteYouTubeDownload(itemId);
      const next = items.filter((i) => i.id !== itemId);
      setItems(next);
      if (activeItem?.id === itemId) {
        loadItemIntoEditor(next[0] ?? null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove item.");
    }
  };

  const copyValue = async (key: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(null), 1600);
    } catch {
      setError("Clipboard copy failed in this browser.");
    }
  };

  const brandPreviewParts: string[] = [];
  if (branding.channel_name.trim()) brandPreviewParts.push(branding.channel_name.trim());
  if (branding.instagram_handle.trim()) {
    brandPreviewParts.push(`IG: @${branding.instagram_handle.trim().replace(/^@+/, "")}`);
  }
  const brandPreviewText = brandPreviewParts.join("  •  ");

  const brandPosClass = {
    top: "top-3 left-1/2 -translate-x-1/2",
    bottom: "bottom-12 left-1/2 -translate-x-1/2",
    top_left: "top-3 left-3",
    top_right: "top-3 right-3",
    bottom_left: "bottom-12 left-3",
    bottom_right: "bottom-12 right-3",
  }[branding.position];

  const previewSrc =
    activeItem && previewVariant === "custom" && activeItem.rendered_download_url
      ? resolveApiUrl(activeItem.rendered_download_url)
      : activeItem
        ? resolveApiUrl(activeItem.preview_url)
        : "";

  return (
    <div className="space-y-6">
      <ErrorBanner message={error} onDismiss={() => setError(null)} />

      {/* Paste Link Form */}
      <form
        onSubmit={handleFetchShort}
        className="rounded-2xl border border-white/10 bg-[#0d121f] p-5 sm:p-6 space-y-4"
      >
        <div className="flex items-start gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-rose-600/30 to-red-500/30 text-rose-300 ring-1 ring-white/10">
            <Youtube className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-white">
              YouTube Short Direct Downloader, Overlay Cleaner & Branding Studio
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Paste a YouTube Short URL to download immediately without editing—or clean up unwanted channel stickers/text, add your own Channel Name / Instagram handle, and copy AI captions, descriptions, tags & hashtags first.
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
                Fetching Short…
              </>
            ) : (
              <>
                <Download className="h-4 w-4" />
                {autoDownload ? "Download Short MP4" : "Fetch & Customize Short"}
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
          Auto-download original MP4 right away without editing
        </label>
      </form>

      {/* Active Studio Card: Live Preview + Overlay Cleanup + Branding + AI Suggestions */}
      {activeItem && (
        <div className="rounded-2xl border border-emerald-500/30 bg-[#0d121f] p-5 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 pb-4">
            <div className="space-y-0.5">
              <div className="flex items-center gap-2 text-xs font-medium text-emerald-300">
                <CheckCircle2 className="h-4 w-4" />
                <span>
                  Loaded ({activeItem.width}×{activeItem.height} • {formatDuration(activeItem.duration)})
                </span>
              </div>
              <h3 className="text-sm font-semibold text-white">{activeItem.title}</h3>
              <p className="text-xs text-slate-400">Source Channel: {activeItem.channel}</p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              <a
                href={resolveApiUrl(activeItem.download_url)}
                download={activeItem.file_name}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3.5 py-2 text-xs font-semibold text-slate-200 hover:bg-white/10"
              >
                <Download className="h-4 w-4" />
                Original MP4 ({formatBytes(activeItem.file_size_bytes)})
              </a>
              <button
                type="button"
                disabled={renderingBusy}
                onClick={handleRenderAndDownloadCustom}
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-cyan-500 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 hover:opacity-95 disabled:opacity-50"
              >
                {renderingBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Wand2 className="h-4 w-4" />}
                {renderingBusy ? "Rendering Custom MP4…" : "Apply Edits & Download Custom MP4"}
              </button>
            </div>
          </div>

          <div className="grid gap-6 lg:grid-cols-12 items-start">
            {/* Left: Video Player + Live Cleanup Box & Branding Overlay Preview */}
            <div className="lg:col-span-5 space-y-3">
              {activeItem.rendered_download_url && (
                <div className="inline-flex rounded-xl border border-white/10 bg-[#121829] p-1 text-xs">
                  <button
                    type="button"
                    onClick={() => setPreviewVariant("original")}
                    className={`rounded-lg px-3 py-1 font-semibold ${
                      previewVariant === "original" ? "bg-white/15 text-white" : "text-slate-400"
                    }`}
                  >
                    Original Preview
                  </button>
                  <button
                    type="button"
                    onClick={() => setPreviewVariant("custom")}
                    className={`rounded-lg px-3 py-1 font-semibold ${
                      previewVariant === "custom" ? "bg-violet-600 text-white" : "text-slate-400"
                    }`}
                  >
                    Rendered Custom MP4
                  </button>
                </div>
              )}

              <div className="relative mx-auto overflow-hidden rounded-xl border border-white/15 bg-black">
                <video
                  key={`${activeItem.id}-${previewVariant}-${activeItem.rendered_file_size_bytes ?? 0}`}
                  src={previewSrc}
                  poster={resolveApiUrl(activeItem.thumbnail_url)}
                  controls
                  playsInline
                  className="max-h-[460px] w-full object-contain"
                />

                {/* Live Cleanup Region Overlay (shown on Original Preview before render) */}
                {previewVariant === "original" && cleanup.enabled && cleanup.preset !== "none" && (
                  cleanup.preset === "top_and_bottom_crop" ? (
                    <>
                      <div className="pointer-events-none absolute inset-x-0 top-0 h-[12%] border-b-2 border-dashed border-rose-400 bg-rose-500/25 flex items-center justify-center">
                        <span className="rounded bg-black/75 px-2 py-0.5 text-[10px] font-bold text-rose-200">
                          Cropped Top Area
                        </span>
                      </div>
                      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-[14%] border-t-2 border-dashed border-rose-400 bg-rose-500/25 flex items-center justify-center">
                        <span className="rounded bg-black/75 px-2 py-0.5 text-[10px] font-bold text-rose-200">
                          Cropped Bottom Area
                        </span>
                      </div>
                    </>
                  ) : (
                    <div
                      className="pointer-events-none absolute border-2 border-dashed border-rose-400 bg-rose-500/20 backdrop-blur-[2px] flex items-center justify-center"
                      style={{
                        left: `${cleanup.x_pct * 100}%`,
                        top: `${cleanup.y_pct * 100}%`,
                        width: `${cleanup.w_pct * 100}%`,
                        height: `${cleanup.h_pct * 100}%`,
                      }}
                    >
                      <span className="rounded bg-black/80 px-1.5 py-0.5 text-[10px] font-bold text-rose-200">
                        {cleanup.mode === "blur" ? "Blur Patch" : cleanup.mode === "crop" ? "Crop Edge" : "Delogo Remove"}
                      </span>
                    </div>
                  )
                )}

                {/* Live Custom Branding Watermark Preview */}
                {previewVariant === "original" && brandPreviewText && (
                  <div
                    className={`pointer-events-none absolute z-10 max-w-[90%] rounded-lg px-2.5 py-1 text-xs font-extrabold shadow ${brandPosClass}`}
                    style={{
                      color: branding.text_color,
                      backgroundColor: branding.show_pill ? "rgba(11, 15, 25, 0.82)" : "transparent",
                      textShadow: "0 1px 3px #000",
                    }}
                  >
                    {brandPreviewText}
                  </div>
                )}

                {/* Live Headline Banner Preview */}
                {previewVariant === "original" && burnHeadline && suggestions.caption_headline.trim() && (
                  <div className="pointer-events-none absolute inset-x-4 top-10 flex justify-center">
                    <div className="rounded-lg border border-amber-400/70 bg-black/80 px-3 py-1 text-center text-xs font-extrabold text-white shadow">
                      {suggestions.caption_headline}
                    </div>
                  </div>
                )}
              </div>

              {activeItem.rendered_download_url && (
                <div className="flex items-center justify-between rounded-xl border border-violet-500/30 bg-violet-500/10 px-3 py-2 text-xs">
                  <span className="text-violet-200 truncate">
                    Custom MP4 ready ({formatBytes(activeItem.rendered_file_size_bytes || 0)})
                  </span>
                  <a
                    href={resolveApiUrl(activeItem.rendered_download_url)}
                    download={activeItem.rendered_file_name || activeItem.file_name}
                    className="font-semibold text-cyan-300 hover:underline shrink-0 ml-2"
                  >
                    Save Custom MP4
                  </a>
                </div>
              )}
            </div>

            {/* Right: Studio Tabs (Clean & Brand / AI Suggestions) */}
            <div className="lg:col-span-7 space-y-4">
              <div className="inline-flex rounded-xl border border-white/10 bg-[#121829] p-1">
                <button
                  type="button"
                  onClick={() => setStudioTab("clean_brand")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
                    studioTab === "clean_brand"
                      ? "bg-violet-600 text-white"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  <Eraser className="h-3.5 w-3.5" />
                  Remove Text/Stickers & Your Brand
                </button>
                <button
                  type="button"
                  onClick={() => setStudioTab("suggestions")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition-colors ${
                    studioTab === "suggestions"
                      ? "bg-cyan-600 text-white"
                      : "text-slate-400 hover:text-white"
                  }`}
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  Captions, Description, Tags & Hashtags
                </button>
              </div>

              {studioTab === "clean_brand" ? (
                <div className="space-y-4">
                  {/* Cleanup Section */}
                  <div className="rounded-2xl border border-white/10 bg-[#121829] p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold text-white">
                        <Eraser className="h-4 w-4 text-rose-400" />
                        Remove Old Channel Name, Stickers, or Text Overlay
                      </div>
                      <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                        <input
                          type="checkbox"
                          checked={cleanup.enabled}
                          onChange={(e) =>
                            setCleanup((prev) => ({
                              ...prev,
                              enabled: e.target.checked,
                              preset: e.target.checked && prev.preset === "none" ? "bottom_banner" : prev.preset,
                            }))
                          }
                          className="h-4 w-4 rounded accent-rose-500"
                        />
                        Enable cleanup
                      </label>
                    </div>

                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                      {CLEANUP_PRESETS.map((p) => {
                        const active = cleanup.enabled && cleanup.preset === p.id;
                        return (
                          <button
                            key={p.id}
                            type="button"
                            onClick={() => handleSelectCleanupPreset(p.id)}
                            className={`rounded-xl border px-2.5 py-2 text-left text-xs transition-colors ${
                              active
                                ? "border-rose-500 bg-rose-500/20 text-white font-semibold"
                                : "border-white/10 bg-[#0d121f] text-slate-300 hover:border-white/25"
                            }`}
                          >
                            {p.label}
                          </button>
                        );
                      })}
                    </div>

                    {cleanup.enabled && (
                      <div className="space-y-3 pt-2 border-t border-white/10">
                        <div className="flex flex-wrap items-center gap-2 text-xs">
                          <span className="text-slate-400">Removal Method:</span>
                          {(
                            [
                              { id: "delogo", label: "Smart Delogo (Inpaint)" },
                              { id: "blur", label: "Soft Blur Patch" },
                              { id: "crop", label: "Crop Out Region" },
                            ] as { id: OverlayCleanupMode; label: string }[]
                          ).map((m) => (
                            <button
                              key={m.id}
                              type="button"
                              onClick={() => setCleanup({ ...cleanup, mode: m.id })}
                              className={`rounded-lg px-2.5 py-1 font-medium border ${
                                cleanup.mode === m.id
                                  ? "border-rose-400 bg-rose-500/20 text-rose-200"
                                  : "border-white/10 bg-[#0d121f] text-slate-400"
                              }`}
                            >
                              {m.label}
                            </button>
                          ))}
                        </div>

                        {cleanup.preset !== "top_and_bottom_crop" && (
                          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-[11px]">
                            <label className="space-y-1 text-slate-300">
                              <span>Left X ({Math.round(cleanup.x_pct * 100)}%)</span>
                              <input
                                type="range"
                                min={0}
                                max={0.9}
                                step={0.01}
                                value={cleanup.x_pct}
                                onChange={(e) =>
                                  setCleanup({ ...cleanup, preset: "custom_box", x_pct: Number(e.target.value) })
                                }
                                className="w-full"
                              />
                            </label>
                            <label className="space-y-1 text-slate-300">
                              <span>Top Y ({Math.round(cleanup.y_pct * 100)}%)</span>
                              <input
                                type="range"
                                min={0}
                                max={0.92}
                                step={0.01}
                                value={cleanup.y_pct}
                                onChange={(e) =>
                                  setCleanup({ ...cleanup, preset: "custom_box", y_pct: Number(e.target.value) })
                                }
                                className="w-full"
                              />
                            </label>
                            <label className="space-y-1 text-slate-300">
                              <span>Width ({Math.round(cleanup.w_pct * 100)}%)</span>
                              <input
                                type="range"
                                min={0.05}
                                max={1}
                                step={0.01}
                                value={cleanup.w_pct}
                                onChange={(e) =>
                                  setCleanup({ ...cleanup, preset: "custom_box", w_pct: Number(e.target.value) })
                                }
                                className="w-full"
                              />
                            </label>
                            <label className="space-y-1 text-slate-300">
                              <span>Height ({Math.round(cleanup.h_pct * 100)}%)</span>
                              <input
                                type="range"
                                min={0.03}
                                max={0.55}
                                step={0.01}
                                value={cleanup.h_pct}
                                onChange={(e) =>
                                  setCleanup({ ...cleanup, preset: "custom_box", h_pct: Number(e.target.value) })
                                }
                                className="w-full"
                              />
                            </label>
                          </div>
                        )}
                      </div>
                    )}
                    <p className="text-[11px] text-slate-500">
                      Position the highlighted box over any sticker, channel handle, or text bar on your own/authorized clip before clicking Apply Edits & Download.
                    </p>
                  </div>

                  {/* Custom Channel / Instagram Branding Section */}
                  <div className="rounded-2xl border border-white/10 bg-[#121829] p-4 space-y-3">
                    <div className="flex items-center gap-2 text-xs font-semibold text-white">
                      <UserCheck className="h-4 w-4 text-cyan-400" />
                      Customize Your Own Channel Name & Instagram Handle
                    </div>

                    <div className="grid gap-3 sm:grid-cols-2">
                      <label className="space-y-1 text-xs text-slate-300">
                        <span className="inline-flex items-center gap-1">
                          <Youtube className="h-3.5 w-3.5 text-rose-400" /> Your Channel Name
                        </span>
                        <input
                          type="text"
                          value={branding.channel_name}
                          onChange={(e) => setBranding({ ...branding, channel_name: e.target.value })}
                          placeholder="e.g. @YourChannelName"
                          className="w-full rounded-xl border border-white/10 bg-[#0d121f] px-3 py-2 text-xs text-white focus:border-cyan-500 focus:outline-none"
                        />
                      </label>

                      <label className="space-y-1 text-xs text-slate-300">
                        <span className="inline-flex items-center gap-1">
                          <Instagram className="h-3.5 w-3.5 text-fuchsia-400" /> Your Instagram Handle
                        </span>
                        <input
                          type="text"
                          value={branding.instagram_handle}
                          onChange={(e) => setBranding({ ...branding, instagram_handle: e.target.value })}
                          placeholder="e.g. @your.instagram"
                          className="w-full rounded-xl border border-white/10 bg-[#0d121f] px-3 py-2 text-xs text-white focus:border-fuchsia-500 focus:outline-none"
                        />
                      </label>
                    </div>

                    <div className="grid gap-3 sm:grid-cols-4 items-end">
                      <label className="space-y-1 text-xs text-slate-300 sm:col-span-2">
                        <span>Watermark Position</span>
                        <select
                          value={branding.position}
                          onChange={(e) =>
                            setBranding({ ...branding, position: e.target.value as BrandingPosition })
                          }
                          className="w-full rounded-lg border border-white/10 bg-[#0d121f] px-2.5 py-2 text-xs text-white"
                        >
                          <option value="bottom">Bottom Center</option>
                          <option value="top">Top Center</option>
                          <option value="top_left">Top Left</option>
                          <option value="top_right">Top Right</option>
                          <option value="bottom_left">Bottom Left</option>
                          <option value="bottom_right">Bottom Right</option>
                        </select>
                      </label>

                      <label className="space-y-1 text-xs text-slate-300">
                        <span>Text Color</span>
                        <div className="flex items-center gap-2 rounded-lg border border-white/10 bg-[#0d121f] p-1.5">
                          <input
                            type="color"
                            value={branding.text_color}
                            onChange={(e) => setBranding({ ...branding, text_color: e.target.value })}
                            className="h-5 w-6 cursor-pointer bg-transparent"
                          />
                          <span className="font-mono text-[10px]">{branding.text_color}</span>
                        </div>
                      </label>

                      <label className="inline-flex cursor-pointer items-center gap-2 pb-2 text-xs text-slate-300">
                        <input
                          type="checkbox"
                          checked={branding.show_pill}
                          onChange={(e) => setBranding({ ...branding, show_pill: e.target.checked })}
                          className="h-4 w-4 rounded accent-cyan-500"
                        />
                        Dark pill box
                      </label>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="rounded-2xl border border-white/10 bg-[#121829] p-4 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-white">
                      AI Post Suggestions & Video Captions
                    </span>
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        disabled={suggestingBusy}
                        onClick={handleGenerateSuggestions}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50"
                      >
                        {suggestingBusy ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Sparkles className="h-3.5 w-3.5" />
                        )}
                        {suggestingBusy ? "Transcribing & Analyzing…" : "Analyze Speech for Suggestions & Captions"}
                      </button>

                      <button
                        type="button"
                        onClick={() =>
                          copyValue(
                            "all-pack",
                            `${suggestions.caption_headline}\n\n${suggestions.description}\n\nTags: ${parsedTags.join(", ")}\n\n${parsedHashtags.join(" ")}`
                          )
                        }
                        className="inline-flex items-center gap-1 rounded-lg bg-white/5 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-white/10"
                      >
                        {copiedKey === "all-pack" ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                        {copiedKey === "all-pack" ? "Copied All" : "Copy All"}
                      </button>
                    </div>
                  </div>

                  {/* Caption Headline + Video Burn Toggles */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-xs text-slate-300">
                      <span>Caption Headline Suggestion</span>
                      <button
                        type="button"
                        onClick={() => copyValue("cap", suggestions.caption_headline)}
                        className="inline-flex items-center gap-1 text-[11px] text-cyan-300"
                      >
                        {copiedKey === "cap" ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                        Copy
                      </button>
                    </div>
                    <input
                      type="text"
                      value={suggestions.caption_headline}
                      onChange={(e) => setSuggestions({ ...suggestions, caption_headline: e.target.value })}
                      className="w-full rounded-xl border border-white/10 bg-[#0d121f] px-3 py-2 text-xs font-semibold text-white focus:border-cyan-500 focus:outline-none"
                    />
                    {suggestions.alternative_captions && suggestions.alternative_captions.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {suggestions.alternative_captions.map((alt) => (
                          <button
                            key={alt}
                            type="button"
                            onClick={() => setSuggestions({ ...suggestions, caption_headline: alt })}
                            className="rounded-lg border border-white/10 bg-[#0d121f] px-2 py-1 text-[11px] text-slate-300 hover:border-cyan-400"
                          >
                            {alt}
                          </button>
                        ))}
                      </div>
                    )}
                    <div className="flex flex-wrap gap-4 pt-1">
                      <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                        <input
                          type="checkbox"
                          checked={burnHeadline}
                          onChange={(e) => setBurnHeadline(e.target.checked)}
                          className="h-3.5 w-3.5 rounded accent-amber-500"
                        />
                        Burn headline banner on exported MP4
                      </label>
                      <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                        <input
                          type="checkbox"
                          checked={captionsEnabled}
                          disabled={activeItem.subtitles.length === 0}
                          onChange={(e) => setCaptionsEnabled(e.target.checked)}
                          className="h-3.5 w-3.5 rounded accent-violet-500"
                        />
                        Burn speech subtitles ({activeItem.subtitles.length} cues)
                      </label>
                    </div>
                  </div>

                  {/* Description */}
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between text-xs text-slate-300">
                      <span>Description</span>
                      <button
                        type="button"
                        onClick={() => copyValue("desc", suggestions.description)}
                        className="inline-flex items-center gap-1 text-[11px] text-cyan-300"
                      >
                        {copiedKey === "desc" ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                        Copy
                      </button>
                    </div>
                    <textarea
                      rows={3}
                      value={suggestions.description}
                      onChange={(e) => setSuggestions({ ...suggestions, description: e.target.value })}
                      className="w-full rounded-xl border border-white/10 bg-[#0d121f] px-3 py-2 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
                    />
                  </div>

                  {/* Tags & Hashtags */}
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs text-slate-300">
                        <span>Tags (comma-separated)</span>
                        <button
                          type="button"
                          onClick={() => copyValue("tags", parsedTags.join(", "))}
                          className="inline-flex items-center gap-1 text-[11px] text-cyan-300"
                        >
                          {copiedKey === "tags" ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                          Copy Tags
                        </button>
                      </div>
                      <input
                        type="text"
                        value={tagsDraft}
                        onChange={(e) => setTagsDraft(e.target.value)}
                        className="w-full rounded-xl border border-white/10 bg-[#0d121f] px-3 py-2 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
                      />
                    </div>

                    <div className="space-y-1.5">
                      <div className="flex items-center justify-between text-xs text-slate-300">
                        <span className="inline-flex items-center gap-1">
                          <Hash className="h-3.5 w-3.5 text-violet-400" /> Hashtags
                        </span>
                        <button
                          type="button"
                          onClick={() => copyValue("hashes", parsedHashtags.join(" "))}
                          className="inline-flex items-center gap-1 text-[11px] text-cyan-300"
                        >
                          {copiedKey === "hashes" ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                          Copy Hashtags
                        </button>
                      </div>
                      <input
                        type="text"
                        value={hashtagsDraft}
                        onChange={(e) => setHashtagsDraft(e.target.value)}
                        className="w-full rounded-xl border border-white/10 bg-[#0d121f] px-3 py-2 text-xs text-violet-300 focus:border-violet-500 focus:outline-none"
                      />
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* History List */}
      {!loadingList && items.length > 0 && (
        <div className="overflow-hidden rounded-2xl border border-white/10 bg-[#0d121f]">
          <div className="border-b border-white/10 px-5 py-3.5 text-sm font-semibold text-white">
            Fetched YouTube Shorts & Videos ({items.length})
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
                    onClick={() => loadItemIntoEditor(item)}
                    className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/5 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-white/10"
                  >
                    <Play className="h-3.5 w-3.5" />
                    Preview / Customize
                  </button>
                  <a
                    href={resolveApiUrl(item.rendered_download_url || item.download_url)}
                    download={item.rendered_file_name || item.file_name}
                    className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25"
                  >
                    <Download className="h-3.5 w-3.5" />
                    {item.rendered_download_url ? "Custom MP4" : "Original MP4"}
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

      {!loadingList && items.length === 0 && !activeItem && (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-white/10 bg-[#0d121f]/60 py-10 text-center">
          <Film className="h-7 w-7 text-slate-500" />
          <p className="mt-2 text-sm text-slate-400">
            No YouTube Shorts loaded yet. Paste a Short link above to download directly, clean overlays, add your handle, and get AI metadata suggestions.
          </p>
        </div>
      )}
    </div>
  );
}
