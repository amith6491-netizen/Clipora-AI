import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  ArrowLeft,
  Check,
  Copy,
  Download,
  Flame,
  History,
  Loader2,
  RefreshCw,
  RotateCcw,
  Save,
  Share2,
  Sparkles,
  Volume2,
} from "lucide-react";
import {
  api,
  normalizeSubtitleStyle,
  PLATFORM_PRESETS,
  resolveApiUrl,
} from "../api/client";
import { ErrorBanner } from "../components/common/ErrorBanner";
import { StyleControls } from "../components/editor/StyleControls";
import { SubtitleEditor } from "../components/editor/SubtitleEditor";
import { TrimTimeline } from "../components/editor/TrimTimeline";
import { CategoryBadge, GamingEventBadge } from "../components/layout/StatusBadge";
import { ClipPreviewPlayer } from "../components/video/ClipPreviewPlayer";
import type {
  AspectRatio,
  Clip,
  CompositionMode,
  ExportPlatform,
  ExportQuality,
  SubtitleCue,
  SubtitleStyle,
  VideoProject,
} from "../types";

export function EditorPage() {
  const { clipId } = useParams<{ clipId: string }>();
  const [clip, setClip] = useState<Clip | null>(null);
  const [video, setVideo] = useState<VideoProject | null>(null);

  const [title, setTitle] = useState("");
  const [trimStart, setTrimStart] = useState(0);
  const [trimEnd, setTrimEnd] = useState(15);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("9:16");
  const [compositionMode, setCompositionMode] = useState<CompositionMode>("smart_track");
  const [exportPlatform, setExportPlatform] = useState<ExportPlatform>("youtube_shorts");
  const [hookText, setHookText] = useState("");
  const [hookEnabled, setHookEnabled] = useState(true);
  const [hookDurationSeconds, setHookDurationSeconds] = useState(3.0);
  const [captionsEnabled, setCaptionsEnabled] = useState(true);
  const [subtitleStyle, setSubtitleStyle] = useState<SubtitleStyle | null>(null);
  const [subtitles, setSubtitles] = useState<SubtitleCue[]>([]);
  const [quality, setQuality] = useState<ExportQuality>("1080p");

  const [seekReq, setSeekReq] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [rendering, setRendering] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
  const [regenHooksBusy, setRegenHooksBusy] = useState(false);
  const [regenSocialBusy, setRegenSocialBusy] = useState(false);
  const [regenClipBusy, setRegenClipBusy] = useState(false);
  const [restoringVersionId, setRestoringVersionId] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [savedToast, setSavedToast] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const applyClipState = (c: Clip) => {
    setClip(c);
    setTitle(c.title);
    setTrimStart(c.trim_start);
    setTrimEnd(c.trim_end);
    setAspectRatio(c.aspect_ratio);
    setCompositionMode(c.composition_mode ?? "smart_track");
    setExportPlatform(c.export_platform ?? "youtube_shorts");
    setHookText(c.hook_text ?? "");
    setHookEnabled(c.hook_enabled ?? true);
    setHookDurationSeconds(c.hook_duration_seconds ?? 3.0);
    setCaptionsEnabled(c.captions_enabled);
    setSubtitleStyle(normalizeSubtitleStyle(c.subtitle_style));
    setSubtitles(c.subtitles);
  };

  useEffect(() => {
    if (!clipId) return;
    setLoading(true);
    api
      .getClip(clipId)
      .then(async (c) => {
        const v = await api.getVideo(c.video_id);
        setVideo(v);
        applyClipState(c);
        setQuality(v.default_quality);
        setError(null);
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Failed to load clip editor.");
      })
      .finally(() => setLoading(false));
  }, [clipId]);

  const copyText = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(null), 1600);
    } catch {
      setError("Clipboard copy failed in this browser context.");
    }
  };

  const handlePlatformChange = (next: ExportPlatform) => {
    setExportPlatform(next);
    if (next !== "custom") {
      const preset = PLATFORM_PRESETS[next];
      setAspectRatio(preset.aspectRatio);
      setQuality(preset.quality);
    }
  };

  const saveEdits = async (saveVersion = false, versionLabel?: string): Promise<Clip | null> => {
    if (!clip || !subtitleStyle) return null;
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateClip(clip.id, {
        title,
        trim_start: trimStart,
        trim_end: trimEnd,
        aspect_ratio: aspectRatio,
        composition_mode: compositionMode,
        export_platform: exportPlatform,
        hook_text: hookText,
        hook_enabled: hookEnabled,
        hook_duration_seconds: hookDurationSeconds,
        captions_enabled: captionsEnabled,
        subtitle_style: subtitleStyle,
        subtitles,
        save_version: saveVersion,
        version_label: versionLabel,
      });
      applyClipState(updated);
      setSavedToast(true);
      window.setTimeout(() => setSavedToast(false), 2000);
      return updated;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save edits.");
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleRegenerateCaptions = async () => {
    if (!clip) return;
    setRegenerating(true);
    setError(null);
    try {
      await saveEdits(false);
      const updated = await api.regenerateAutoCaptions(clip.id);
      applyClipState(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to regenerate auto-captions.");
    } finally {
      setRegenerating(false);
    }
  };

  const handleRegenerateHooks = async () => {
    if (!clip) return;
    setRegenHooksBusy(true);
    setError(null);
    try {
      const updated = await api.regenerateHooks(clip.id);
      applyClipState(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate alternative hooks.");
    } finally {
      setRegenHooksBusy(false);
    }
  };

  const handleRegenerateSocial = async () => {
    if (!clip) return;
    setRegenSocialBusy(true);
    setError(null);
    try {
      const updated = await api.regenerateSocialContent(clip.id);
      applyClipState(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to regenerate social copy.");
    } finally {
      setRegenSocialBusy(false);
    }
  };

  const handleRegenerateClip = async () => {
    if (!clip) return;
    setRegenClipBusy(true);
    setError(null);
    try {
      const updated = await api.regenerateClip(clip.id);
      applyClipState(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to regenerate alternative clip window.");
    } finally {
      setRegenClipBusy(false);
    }
  };

  const handleRestoreVersion = async (versionId: string) => {
    if (!clip) return;
    setRestoringVersionId(versionId);
    setError(null);
    try {
      const updated = await api.restoreClipVersion(clip.id, versionId);
      applyClipState(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to restore clip version.");
    } finally {
      setRestoringVersionId(null);
    }
  };

  const handleRenderAndDownload = async () => {
    if (!clip) return;
    setRendering(true);
    setError(null);
    try {
      const saved = await saveEdits(false);
      if (!saved) return;
      const renderOpts = {
        export_platform: exportPlatform,
        composition_mode: compositionMode,
        captions_enabled: captionsEnabled,
        hook_enabled: hookEnabled,
      };
      const rendered = await api.renderClip(saved.id, quality, aspectRatio, renderOpts);
      applyClipState(rendered);
      const url = api.getClipDownloadUrl(rendered.id, quality, aspectRatio, renderOpts);
      const a = document.createElement("a");
      a.href = url;
      a.download = "";
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to render HD clip.");
    } finally {
      setRendering(false);
    }
  };

  if (loading || !clip || !video || !subtitleStyle) {
    if (error) return <ErrorBanner message={error} />;
    return <div className="h-96 animate-pulse rounded-2xl border border-white/10 bg-[#0d121f]" />;
  }

  return (
    <div className="space-y-6">
      {/* Top Studio Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-white/10 bg-[#0d121f] p-4">
        <div className="flex flex-wrap items-center gap-3 min-w-0 flex-1">
          <Link
            to={video.source_type === "instagram" ? "/instagram" : `/videos/${video.id}/shorts`}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 px-3 py-1.5 text-xs font-medium text-slate-300 hover:bg-white/5"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            {video.source_type === "instagram" ? "Instagram" : "Gallery"}
          </Link>
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="min-w-[220px] flex-1 rounded-xl border border-white/10 bg-[#121829] px-3 py-1.5 text-sm font-semibold text-white focus:border-violet-500 focus:outline-none"
          />
          <CategoryBadge category={clip.category} />
          {clip.gaming_event && <GamingEventBadge event={clip.gaming_event} />}
          {clip.detected_game && (
            <span className="rounded-full border border-emerald-500/35 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-300">
              {clip.detected_game}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {video.source_type !== "instagram" && (
            <button
              type="button"
              disabled={regenClipBusy}
              onClick={handleRegenerateClip}
              title="Find an alternative AI viral moment window"
              className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-500/35 bg-cyan-500/10 px-3 py-2 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
            >
              {regenClipBusy ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              Swap Moment
            </button>
          )}

          <button
            type="button"
            disabled={saving}
            onClick={() => saveEdits(true, `Edit (${Math.round(trimStart)}s-${Math.round(trimEnd)}s)`)}
            title="Save an editable snapshot to Version History"
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-white/10 disabled:opacity-50"
          >
            <History className="h-3.5 w-3.5 text-violet-300" />
            Save Version
          </button>

          <button
            type="button"
            disabled={saving}
            onClick={() => saveEdits(false)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/15 bg-white/5 px-3.5 py-2 text-xs font-semibold text-slate-100 hover:bg-white/10 disabled:opacity-50"
          >
            {savedToast ? <Check className="h-4 w-4 text-emerald-400" /> : <Save className="h-4 w-4" />}
            {saving ? "Saving…" : savedToast ? "Saved" : "Save Edits"}
          </button>

          <select
            value={exportPlatform}
            onChange={(e) => handlePlatformChange(e.target.value as ExportPlatform)}
            className="rounded-xl border border-white/10 bg-[#121829] px-3 py-2 text-xs font-semibold text-white"
            title="Multi-platform export preset"
          >
            {(Object.keys(PLATFORM_PRESETS) as ExportPlatform[]).map((p) => (
              <option key={p} value={p}>
                {PLATFORM_PRESETS[p].label}
              </option>
            ))}
          </select>

          <select
            value={quality}
            onChange={(e) => setQuality(e.target.value as ExportQuality)}
            className="rounded-xl border border-white/10 bg-[#121829] px-3 py-2 text-xs font-semibold text-white"
          >
            <option value="720p">720p HD</option>
            <option value="1080p">1080p Full HD</option>
          </select>

          <button
            type="button"
            disabled={rendering}
            onClick={handleRenderAndDownload}
            className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-violet-600 to-cyan-500 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-violet-600/20 hover:opacity-95 disabled:opacity-50"
          >
            {rendering ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
            {rendering ? "Rendering MP4…" : `Export ${quality} MP4`}
          </button>
        </div>
      </div>

      <ErrorBanner message={error} onDismiss={() => setError(null)} />

      {/* Main Studio Grid */}
      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left: Live Interactive Player + AI Telemetry */}
        <div className="lg:col-span-5 space-y-4">
          <ClipPreviewPlayer
            sourceUrl={resolveApiUrl(video.source_url)}
            fallbackPreviewUrl={resolveApiUrl(clip.preview_url)}
            trimStart={trimStart}
            trimEnd={trimEnd}
            aspectRatio={aspectRatio}
            captionsEnabled={captionsEnabled}
            subtitleStyle={subtitleStyle}
            subtitles={subtitles}
            seekRequestSec={seekReq}
            hookText={hookText}
            hookEnabled={hookEnabled}
            hookDurationSeconds={hookDurationSeconds}
            compositionMode={compositionMode}
            facecamBox={clip.facecam_box}
            exportPlatform={exportPlatform}
          />

          {/* Viral Score Breakdown & AI Clip Explanation */}
          <div className="rounded-2xl border border-white/10 bg-[#0d121f] p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-xs font-semibold text-white">
                <Flame className="h-4 w-4 text-amber-400" />
                {video.source_type === "instagram" ? "Instagram HD Source" : "Viral Potential Score"}
              </div>
              <span className="rounded-lg bg-violet-500/20 px-2.5 py-0.5 font-mono text-sm font-extrabold text-violet-200">
                {video.source_type === "instagram"
                  ? `${video.width}×${video.height}`
                  : `${Math.round(clip.viral_score ?? clip.engagement_score)}/100`}
              </span>
            </div>

            {video.source_type !== "instagram" && (
              <>
                <div className="grid grid-cols-2 gap-2 text-[11px]">
                  {[
                    { label: "Entertainment (25%)", val: clip.score_breakdown?.entertainment_score ?? clip.engagement_score },
                    { label: "Hook Potential (20%)", val: clip.score_breakdown?.hook_score ?? 0 },
                    { label: "Unexpectedness (20%)", val: clip.score_breakdown?.unexpectedness_score ?? 0 },
                    { label: "Emotional React (15%)", val: clip.score_breakdown?.emotional_reaction_score ?? 0 },
                    { label: "Visual Excite (10%)", val: clip.score_breakdown?.visual_excitement_score ?? clip.score_breakdown?.visual_score ?? 0 },
                    { label: "Story Complete (10%)", val: clip.score_breakdown?.completeness_score ?? 0 },
                  ].map((item) => (
                    <div key={item.label} className="rounded-lg bg-[#121829] p-2 space-y-1">
                      <div className="flex justify-between text-slate-300">
                        <span>{item.label}</span>
                        <span className="font-mono font-bold text-white">{Math.round(item.val)}</span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                        <div
                          className="h-full rounded-full bg-gradient-to-r from-violet-500 to-cyan-400"
                          style={{ width: `${Math.min(100, Math.max(0, Math.round(item.val)))}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>

                {clip.explanation && (
                  <div className="space-y-1.5 border-t border-white/10 pt-3 text-xs text-slate-300">
                    <div>
                      <span className="font-semibold text-white">What happens: </span>
                      <span className="text-slate-400">{clip.explanation.what_happens}</span>
                    </div>
                    <div>
                      <span className="font-semibold text-white">Why selected: </span>
                      <span className="text-slate-400">{clip.explanation.why_selected}</span>
                    </div>
                    <div>
                      <span className="font-semibold text-white">Interesting factor: </span>
                      <span className="text-slate-400">{clip.explanation.what_makes_interesting}</span>
                    </div>
                    <div>
                      <span className="font-semibold text-amber-300">Strongest moment: </span>
                      <span className="text-slate-300">{clip.explanation.strongest_moment}</span>
                    </div>
                  </div>
                )}

                {clip.audio_signals && (
                  <div className="border-t border-white/10 pt-3 space-y-2">
                    <div className="flex items-center justify-between text-xs">
                      <span className="inline-flex items-center gap-1.5 font-semibold text-white">
                        <Volume2 className="h-3.5 w-3.5 text-cyan-400" />
                        Audio Intelligence
                      </span>
                      <span className="rounded bg-cyan-500/15 px-2 py-0.5 text-[11px] font-medium capitalize text-cyan-300">
                        Peak: {clip.audio_signals.dominant_signal.replace("_", " ")}
                      </span>
                    </div>
                    <div className="grid grid-cols-3 gap-1.5 text-[10px] text-slate-300">
                      <div className="rounded bg-[#121829] px-2 py-1">
                        Hype: <strong className="text-white">{Math.round(clip.audio_signals.excited_reaction_score)}</strong>
                      </div>
                      <div className="rounded bg-[#121829] px-2 py-1">
                        Shout: <strong className="text-white">{Math.round(clip.audio_signals.shouting_intensity)}</strong>
                      </div>
                      <div className="rounded bg-[#121829] px-2 py-1">
                        Laugh: <strong className="text-white">{Math.round(clip.audio_signals.laughter_score)}</strong>
                      </div>
                      <div className="rounded bg-[#121829] px-2 py-1">
                        Emotion: <strong className="text-white">{Math.round(clip.audio_signals.emotional_dialogue_score)}</strong>
                      </div>
                      <div className="rounded bg-[#121829] px-2 py-1">
                        SFX Burst: <strong className="text-white">{Math.round(clip.audio_signals.unexpected_sound_score)}</strong>
                      </div>
                      <div className="rounded bg-[#121829] px-2 py-1">
                        Silence: <strong className="text-white">{Math.round((clip.audio_signals.silence_ratio ?? 0) * 100)}%</strong>
                      </div>
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </div>

        {/* Right: Trim, Hooks, Aspect Ratio, Styles, Subtitles, Social & Versions */}
        <div className="lg:col-span-7 space-y-4">
          <TrimTimeline
            videoDuration={video.duration}
            originalStart={clip.original_start}
            originalEnd={clip.original_end}
            trimStart={trimStart}
            trimEnd={trimEnd}
            isFullVideo={video.source_type === "instagram"}
            onChange={(s, e) => {
              setTrimStart(s);
              setTrimEnd(e);
            }}
          />

          {/* AI Opening Hook Panel */}
          <div className="rounded-2xl border border-white/10 bg-[#0d121f] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-amber-400" />
                <h3 className="text-sm font-semibold text-white">AI Opening Hook Overlay</h3>
              </div>
              <div className="flex items-center gap-3">
                <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={hookEnabled}
                    onChange={(e) => setHookEnabled(e.target.checked)}
                    className="h-4 w-4 rounded accent-amber-500"
                  />
                  Show hook banner
                </label>
                <button
                  type="button"
                  disabled={regenHooksBusy}
                  onClick={handleRegenerateHooks}
                  className="inline-flex items-center gap-1 rounded-lg border border-amber-500/35 bg-amber-500/15 px-2.5 py-1 text-xs font-semibold text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
                >
                  {regenHooksBusy ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3 w-3" />
                  )}
                  Alternative Hooks
                </button>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-4">
              <div className="sm:col-span-3">
                <input
                  type="text"
                  value={hookText}
                  onChange={(e) => setHookText(e.target.value)}
                  placeholder="Enter punchy opening hook..."
                  className="w-full rounded-xl border border-white/10 bg-[#121829] px-3 py-2 text-xs font-semibold text-white focus:border-amber-400 focus:outline-none"
                />
              </div>
              <div className="space-y-1">
                <div className="flex justify-between text-[11px] text-slate-400">
                  <span>Duration</span>
                  <span className="font-mono text-white">{hookDurationSeconds.toFixed(1)}s</span>
                </div>
                <input
                  type="range"
                  min={1.5}
                  max={5.0}
                  step={0.5}
                  value={hookDurationSeconds}
                  onChange={(e) => setHookDurationSeconds(Number(e.target.value))}
                  className="w-full"
                />
              </div>
            </div>

            {clip.alternative_hooks && clip.alternative_hooks.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {clip.alternative_hooks.map((alt) => (
                  <button
                    key={alt}
                    type="button"
                    onClick={() => {
                      setHookText(alt);
                      setHookEnabled(true);
                    }}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      hookText === alt
                        ? "border-amber-400 bg-amber-500/20 text-amber-200"
                        : "border-white/10 bg-[#121829] text-slate-300 hover:border-white/25"
                    }`}
                  >
                    {alt}
                  </button>
                ))}
              </div>
            )}
          </div>

          <StyleControls
            aspectRatio={aspectRatio}
            onChangeAspectRatio={(ar) => {
              setAspectRatio(ar);
              setExportPlatform("custom");
            }}
            style={subtitleStyle}
            onChangeStyle={setSubtitleStyle}
            compositionMode={compositionMode}
            onChangeCompositionMode={setCompositionMode}
            facecamBox={clip.facecam_box}
          />

          <SubtitleEditor
            captionsEnabled={captionsEnabled}
            onToggleCaptions={setCaptionsEnabled}
            subtitles={subtitles}
            trimStart={trimStart}
            trimEnd={trimEnd}
            onChangeSubtitles={setSubtitles}
            onRegenerateAutoCaptions={handleRegenerateCaptions}
            regenerating={regenerating}
            onSeekToCue={(absSec) => setSeekReq(absSec)}
          />

          {/* AI Social Media Content Pack */}
          {clip.social_content && (
            <div className="rounded-2xl border border-white/10 bg-[#0d121f] p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Share2 className="h-4 w-4 text-cyan-400" />
                  <h3 className="text-sm font-semibold text-white">AI Social Media Pack</h3>
                  <span className="rounded-full bg-white/5 px-2 py-0.5 text-[10px] text-slate-400">
                    {clip.social_content.suggested_category}
                  </span>
                </div>
                <button
                  type="button"
                  disabled={regenSocialBusy}
                  onClick={handleRegenerateSocial}
                  className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/35 bg-cyan-500/15 px-2.5 py-1 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-50"
                >
                  {regenSocialBusy ? (
                    <Loader2 className="h-3 w-3 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3 w-3" />
                  )}
                  Regenerate Copy
                </button>
              </div>

              <div className="space-y-1.5">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  5 YouTube Shorts Title Ideas
                </div>
                <div className="space-y-1">
                  {clip.social_content.youtube_titles.map((t, i) => (
                    <div
                      key={`${i}-${t}`}
                      className="flex items-center justify-between gap-2 rounded-lg border border-white/10 bg-[#121829] px-2.5 py-1.5 text-xs text-slate-200"
                    >
                      <span className="truncate">{t}</span>
                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => setTitle(t)}
                          className="rounded border border-white/10 px-2 py-0.5 text-[10px] text-slate-300 hover:bg-white/10"
                        >
                          Use
                        </button>
                        <button
                          type="button"
                          onClick={() => copyText(`yt-title-${i}`, t)}
                          className="inline-flex items-center gap-1 rounded bg-white/5 px-2 py-0.5 text-[10px] text-cyan-300 hover:bg-white/10"
                        >
                          {copiedKey === `yt-title-${i}` ? (
                            <Check className="h-3 w-3 text-emerald-400" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                          {copiedKey === `yt-title-${i}` ? "Copied" : "Copy"}
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div className="rounded-xl border border-white/10 bg-[#121829] p-3 space-y-1.5">
                  <div className="flex items-center justify-between text-[11px] font-semibold text-slate-300">
                    <span>YouTube Description</span>
                    <button
                      type="button"
                      onClick={() => copyText("yt-desc", clip.social_content.youtube_description)}
                      className="inline-flex items-center gap-1 text-cyan-300 hover:text-cyan-200"
                    >
                      {copiedKey === "yt-desc" ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                      {copiedKey === "yt-desc" ? "Copied" : "Copy"}
                    </button>
                  </div>
                  <p className="whitespace-pre-line text-[11px] text-slate-400">
                    {clip.social_content.youtube_description}
                  </p>
                </div>

                <div className="rounded-xl border border-white/10 bg-[#121829] p-3 space-y-1.5">
                  <div className="flex items-center justify-between text-[11px] font-semibold text-slate-300">
                    <span>Instagram Caption</span>
                    <button
                      type="button"
                      onClick={() => copyText("ig-cap", clip.social_content.instagram_caption)}
                      className="inline-flex items-center gap-1 text-cyan-300 hover:text-cyan-200"
                    >
                      {copiedKey === "ig-cap" ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                      {copiedKey === "ig-cap" ? "Copied" : "Copy"}
                    </button>
                  </div>
                  <p className="whitespace-pre-line text-[11px] text-slate-400">
                    {clip.social_content.instagram_caption}
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/10 bg-[#121829] px-3 py-2 text-xs">
                <div className="text-slate-300">
                  <span className="font-semibold text-white">Engagement Question: </span>
                  {clip.social_content.engagement_question}
                </div>
                <button
                  type="button"
                  onClick={() => copyText("eq", clip.social_content.engagement_question)}
                  className="inline-flex items-center gap-1 text-[11px] text-cyan-300"
                >
                  {copiedKey === "eq" ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                  Copy
                </button>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap gap-1.5">
                  {clip.social_content.hashtags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded-md bg-violet-500/15 px-2 py-0.5 font-mono text-[11px] text-violet-300"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
                <button
                  type="button"
                  onClick={() => copyText("tags", clip.social_content.hashtags.join(" "))}
                  className="inline-flex items-center gap-1 text-xs text-cyan-300 hover:text-cyan-200"
                >
                  {copiedKey === "tags" ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                  Copy Hashtags
                </button>
              </div>
            </div>
          )}

          {/* Compare & Restore Versions */}
          {clip.versions && clip.versions.length > 0 && (
            <div className="rounded-2xl border border-white/10 bg-[#0d121f] p-4 space-y-3">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2 text-sm font-semibold text-white">
                  <History className="h-4 w-4 text-violet-400" />
                  Saved Clip Versions ({clip.versions.length})
                </div>
                <span className="text-[11px] text-slate-400">Compare alternatives or restore anytime</span>
              </div>
              <div className="space-y-2">
                {clip.versions.map((ver) => (
                  <div
                    key={ver.version_id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/10 bg-[#121829] px-3 py-2 text-xs"
                  >
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-white">{ver.label}</span>
                        <span className="rounded bg-violet-500/20 px-1.5 py-0.5 font-mono text-[10px] text-violet-300">
                          Viral {Math.round(ver.viral_score)}
                        </span>
                        <span className="font-mono text-[10px] text-slate-400">
                          {ver.trim_start.toFixed(1)}s–{ver.trim_end.toFixed(1)}s • {ver.aspect_ratio}
                        </span>
                      </div>
                      {ver.hook_text && (
                        <div className="text-[11px] text-slate-400 truncate max-w-md">
                          Hook: {ver.hook_text}
                        </div>
                      )}
                    </div>
                    <button
                      type="button"
                      disabled={restoringVersionId === ver.version_id}
                      onClick={() => handleRestoreVersion(ver.version_id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-white/15 bg-white/5 px-2.5 py-1 text-[11px] font-semibold text-slate-200 hover:bg-white/10 disabled:opacity-50"
                    >
                      {restoringVersionId === ver.version_id ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <RotateCcw className="h-3 w-3" />
                      )}
                      Restore
                    </button>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
