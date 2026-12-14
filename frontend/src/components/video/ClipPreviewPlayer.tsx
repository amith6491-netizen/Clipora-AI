import { useEffect, useMemo, useRef, useState } from "react";
import { Pause, Play, RotateCcw, Volume2, VolumeX } from "lucide-react";
import type {
  AspectRatio,
  CompositionMode,
  ExportPlatform,
  FacecamBox,
  SubtitleCue,
  SubtitleStyle,
} from "../../types";

const EMPHASIS_KEYWORDS = new Set([
  "clutch",
  "insane",
  "crazy",
  "bro",
  "wait",
  "what",
  "wasted",
  "crash",
  "boom",
  "headshot",
  "escape",
  "wtf",
  "lol",
  "omg",
  "dead",
  "never",
  "impossible",
  "destroyed",
  "no",
]);

interface ClipPreviewPlayerProps {
  sourceUrl: string;
  fallbackPreviewUrl?: string;
  trimStart: number;
  trimEnd: number;
  aspectRatio: AspectRatio;
  captionsEnabled: boolean;
  subtitleStyle: SubtitleStyle;
  subtitles: SubtitleCue[];
  seekRequestSec?: number | null;
  hookText?: string;
  hookEnabled?: boolean;
  hookDurationSeconds?: number;
  compositionMode?: CompositionMode;
  facecamBox?: FacecamBox;
  exportPlatform?: ExportPlatform;
}

export function ClipPreviewPlayer({
  sourceUrl,
  fallbackPreviewUrl,
  trimStart,
  trimEnd,
  aspectRatio,
  captionsEnabled,
  subtitleStyle,
  subtitles,
  seekRequestSec,
  hookText,
  hookEnabled = false,
  hookDurationSeconds = 3.0,
  compositionMode = "smart_track",
  facecamBox,
  exportPlatform = "youtube_shorts",
}: ClipPreviewPlayerProps) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [useFallback, setUseFallback] = useState(false);
  const [currentTime, setCurrentTime] = useState(trimStart);

  useEffect(() => {
    setUseFallback(false);
  }, [sourceUrl, fallbackPreviewUrl]);

  const activeStart = useFallback ? 0 : trimStart;
  const activeEnd = useFallback ? Math.max(0.5, trimEnd - trimStart) : trimEnd;
  const clipDuration = Math.max(0.5, trimEnd - trimStart);

  useEffect(() => {
    const vid = videoRef.current;
    if (!vid) return;
    if (vid.currentTime < activeStart || vid.currentTime > activeEnd) {
      vid.currentTime = activeStart;
      setCurrentTime(trimStart);
    }
  }, [activeStart, activeEnd, trimStart]);

  useEffect(() => {
    if (seekRequestSec === null || seekRequestSec === undefined) return;
    const vid = videoRef.current;
    if (!vid) return;
    const clampedAbs = Math.max(trimStart, Math.min(trimEnd - 0.05, seekRequestSec));
    vid.currentTime = useFallback ? clampedAbs - trimStart : clampedAbs;
    setCurrentTime(clampedAbs);
  }, [seekRequestSec, trimStart, trimEnd, useFallback]);

  useEffect(() => {
    if (!playing) return;
    let rafId = 0;
    const tick = () => {
      const vid = videoRef.current;
      if (vid && !vid.paused) {
        const mapped = useFallback ? trimStart + vid.currentTime : vid.currentTime;
        setCurrentTime(mapped);
      }
      rafId = window.requestAnimationFrame(tick);
    };
    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, [playing, useFallback, trimStart]);

  const activeCue = useMemo(() => {
    if (!captionsEnabled || useFallback) return null;
    return subtitles.find((c) => currentTime >= c.start && currentTime <= c.end) ?? null;
  }, [captionsEnabled, subtitles, currentTime, useFallback]);

  const showHookBanner = useMemo(() => {
    if (!hookEnabled || useFallback || !hookText?.trim()) return false;
    const endWindow = trimStart + Math.max(1.0, hookDurationSeconds);
    return currentTime >= trimStart && currentTime <= endWindow;
  }, [hookEnabled, useFallback, hookText, trimStart, hookDurationSeconds, currentTime]);

  const togglePlay = () => {
    const vid = videoRef.current;
    if (!vid) return;
    if (vid.paused) {
      if (vid.currentTime < activeStart || vid.currentTime >= activeEnd - 0.05) {
        vid.currentTime = activeStart;
      }
      vid.play().catch(() => { });
    } else {
      vid.pause();
    }
  };

  const handleTimeUpdate = () => {
    const vid = videoRef.current;
    if (!vid) return;
    if (vid.currentTime >= activeEnd) {
      vid.currentTime = activeStart;
      setCurrentTime(trimStart);
      if (!vid.paused) {
        vid.play().catch(() => { });
      }
    } else if (vid.currentTime < activeStart) {
      vid.currentTime = activeStart;
      setCurrentTime(trimStart);
    } else {
      setCurrentTime(useFallback ? trimStart + vid.currentTime : vid.currentTime);
    }
  };

  const relProgress = Math.max(0, Math.min(100, ((currentTime - trimStart) / clipDuration) * 100));

  const frameAspectClass =
    aspectRatio === "9:16"
      ? "aspect-[9/16] max-h-[520px]"
      : aspectRatio === "1:1"
        ? "aspect-square max-h-[460px]"
        : "aspect-video w-full max-h-[420px]";

  const posClass =
    subtitleStyle.position === "top"
      ? "top-12"
      : subtitleStyle.position === "center"
        ? "top-1/2 -translate-y-1/2"
        : exportPlatform !== "custom"
          ? "bottom-11"
          : "bottom-7";

  const hexToRgba = (hex: string, alpha: number) => {
    const clean = hex.replace("#", "");
    if (clean.length !== 6) return `rgba(0,0,0,${alpha})`;
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  };

  const useBox =
    subtitleStyle.preset === "neon_box" ||
    subtitleStyle.preset === "bold_pop" ||
    subtitleStyle.preset === "gaming_viral" ||
    subtitleStyle.preset === "neon_gaming" ||
    subtitleStyle.preset === "professional_creator";
  const scaledFontPx = Math.max(13, Math.round(subtitleStyle.font_size * 0.56));
  const highlightColor = subtitleStyle.highlight_color || subtitleStyle.accent_color || "#FACC15";
  const animType = subtitleStyle.animation ?? "word_highlight";
  const isFacecamSplit =
    aspectRatio === "9:16" && compositionMode === "gameplay_facecam" && Boolean(facecamBox?.detected);

  return (
    <div className="flex flex-col items-center gap-3">
      <div
        onClick={togglePlay}
        className={`relative mx-auto overflow-hidden rounded-2xl border border-white/15 bg-black shadow-2xl shadow-black/60 cursor-pointer flex items-center justify-center ${frameAspectClass}`}
      >
        <video
          ref={videoRef}
          src={useFallback && fallbackPreviewUrl ? fallbackPreviewUrl : sourceUrl}
          muted={muted}
          playsInline
          onLoadedMetadata={() => {
            if (videoRef.current) {
              videoRef.current.currentTime = activeStart;
              setCurrentTime(trimStart);
            }
          }}
          onError={() => {
            if (!useFallback && fallbackPreviewUrl) {
              setUseFallback(true);
            }
          }}
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onTimeUpdate={handleTimeUpdate}
          className="h-full w-full object-cover"
        />

        {/* Aspect ratio & framing badge */}
        <span className="pointer-events-none absolute top-3 left-3 rounded-md bg-black/65 px-2 py-0.5 text-[11px] font-mono font-medium text-slate-200 backdrop-blur-sm">
          {aspectRatio}
          {isFacecamSplit
            ? " • Cam+Game Split"
            : compositionMode === "gameplay_only"
              ? " • Gameplay Focus"
              : ""}
        </span>

        {isFacecamSplit && (
          <div className="pointer-events-none absolute inset-x-0 top-[30%] border-t border-dashed border-emerald-400/50">
            <span className="ml-2 rounded bg-emerald-500/20 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-emerald-200 backdrop-blur-sm">
              FFmpeg Top Facecam Split Zone ({facecamBox?.corner.replace("_", " ")})
            </span>
          </div>
        )}

        {/* Opening Viral Hook Overlay */}
        {showHookBanner && (
          <div className="pointer-events-none absolute inset-x-3 top-10 flex justify-center">
            <div
              className="max-w-[92%] rounded-xl px-3 py-1.5 text-center text-xs font-extrabold uppercase tracking-wide text-white shadow-xl backdrop-blur-sm"
              style={{
                backgroundColor: hexToRgba("#090D16", 0.85),
                border: `1.5px solid ${highlightColor}`,
                boxShadow: `0 6px 20px ${hexToRgba(subtitleStyle.accent_color, 0.35)}`,
              }}
            >
              {hookText}
            </div>
          </div>
        )}

        {/* Live Animated Word-by-Word Subtitle Overlay */}
        {activeCue && (
          <div className={`pointer-events-none absolute inset-x-4 flex justify-center ${posClass}`}>
            <div
              className="max-w-[94%] rounded-lg px-3 py-1.5 text-center leading-snug transition-all duration-150"
              style={{
                fontFamily: subtitleStyle.font_family || "DejaVu Sans",
                color: subtitleStyle.text_color,
                backgroundColor: useBox
                  ? hexToRgba(subtitleStyle.background_color, subtitleStyle.background_opacity)
                  : subtitleStyle.background_opacity > 0.05
                    ? hexToRgba(subtitleStyle.background_color, subtitleStyle.background_opacity * 0.6)
                    : "transparent",
                fontSize: `${scaledFontPx}px`,
                fontWeight: subtitleStyle.preset === "minimal_clean" ? 600 : 800,
                textTransform: subtitleStyle.uppercase ? "uppercase" : "none",
                textShadow: `0 2px 4px ${subtitleStyle.outline_color}, 0 0 3px ${subtitleStyle.outline_color}`,
                border:
                  subtitleStyle.preset === "neon_box" || subtitleStyle.preset === "neon_gaming"
                    ? `1.5px solid ${subtitleStyle.accent_color}`
                    : "none",
                boxShadow:
                  subtitleStyle.preset === "neon_gaming"
                    ? `0 0 14px ${hexToRgba(subtitleStyle.accent_color, 0.45)}`
                    : undefined,
              }}
            >
              {activeCue.words && activeCue.words.length > 0 ? (
                <span className="inline-flex flex-wrap items-center justify-center gap-x-1.5">
                  {activeCue.words.map((w, idx) => {
                    const isActive = currentTime >= w.start && currentTime <= w.end;
                    const isSpoken = currentTime >= w.start;
                    const cleanToken = w.word.replace(/[^a-zA-Z0-9]/g, "").toLowerCase();
                    const isKeyword =
                      Boolean(subtitleStyle.keyword_highlight) && EMPHASIS_KEYWORDS.has(cleanToken);

                    const highlighted =
                      animType === "karaoke_fill"
                        ? isSpoken
                        : animType === "none"
                          ? false
                          : isActive;

                    const color = highlighted
                      ? highlightColor
                      : isKeyword
                        ? subtitleStyle.accent_color
                        : subtitleStyle.text_color;

                    const scaleClass =
                      isActive && (animType === "pop_bounce" || animType === "word_highlight")
                        ? "scale-110 font-black"
                        : isKeyword
                          ? "font-black"
                          : "";

                    return (
                      <span
                        key={`${idx}-${w.start}`}
                        className={`inline-block transition-transform duration-75 ${scaleClass}`}
                        style={{ color }}
                      >
                        {w.word}
                      </span>
                    );
                  })}
                </span>
              ) : (
                activeCue.text
              )}
            </div>
          </div>
        )}

        {!playing && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/25">
            <div className="flex h-14 w-14 items-center justify-center rounded-full bg-violet-600/90 text-white shadow-lg">
              <Play className="ml-0.5 h-6 w-6 fill-current" />
            </div>
          </div>
        )}
      </div>

      {/* Transport & Scrub Controls */}
      <div className="w-full rounded-xl border border-white/10 bg-[#0d121f] px-3.5 py-2.5 space-y-2">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={togglePlay}
            className="flex h-8 w-8 items-center justify-center rounded-lg bg-violet-600 text-white hover:bg-violet-500 transition-colors"
            aria-label={playing ? "Pause preview" : "Play preview"}
          >
            {playing ? <Pause className="h-4 w-4" /> : <Play className="ml-0.5 h-4 w-4" />}
          </button>

          <button
            type="button"
            onClick={() => {
              if (videoRef.current) {
                videoRef.current.currentTime = activeStart;
                setCurrentTime(trimStart);
              }
            }}
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-white/10 text-slate-300 hover:bg-white/5"
            aria-label="Restart clip"
          >
            <RotateCcw className="h-3.5 w-3.5" />
          </button>

          <div className="flex-1">
            <input
              type="range"
              min={0}
              max={100}
              step={0.5}
              value={relProgress}
              onChange={(e) => {
                const pct = parseFloat(e.target.value);
                const relTarget = (pct / 100) * clipDuration;
                if (videoRef.current) {
                  videoRef.current.currentTime = useFallback ? relTarget : trimStart + relTarget;
                  setCurrentTime(trimStart + relTarget);
                }
              }}
              className="w-full cursor-pointer"
            />
          </div>

          <span className="font-mono text-xs text-slate-300">
            {(currentTime - trimStart).toFixed(1)}s / {clipDuration.toFixed(1)}s
          </span>

          <button
            type="button"
            onClick={() => setMuted((m) => !m)}
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-white/10 text-slate-300 hover:bg-white/5"
            aria-label={muted ? "Unmute" : "Mute"}
          >
            {muted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
          </button>
        </div>
      </div>
    </div>
  );
}
