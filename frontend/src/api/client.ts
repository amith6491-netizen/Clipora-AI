import type {
  AspectRatio,
  AuthResponse,
  BrandingOverlay,
  CleanupRegion,
  Clip,
  ClipUpdatePayload,
  CompositionMode,
  ExportPlatform,
  ExportQuality,
  ExportRecord,
  GamingEvent,
  InstagramDownload,
  MomentCategory,
  ProgressEventPayload,
  SubtitleCue,
  SubtitlePreset,
  SubtitleStyle,
  SystemHealth,
  TranscriptPayload,
  User,
  VideoProject,
  YouTubeDirectDownload,
  YouTubePreview,
  YouTubeShortSuggestions,
} from "../types";

const AUTH_STORAGE_KEY = "clipora_auth_token";
export const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

export function resolveApiUrl(path: string): string {
  if (!path) return path;
  if (/^https?:\/\//i.test(path)) return path;
  return `${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`;
}

export function getAuthToken(): string | null {
  try {
    return window.localStorage.getItem(AUTH_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setAuthToken(token: string | null): void {
  try {
    if (token) {
      window.localStorage.setItem(AUTH_STORAGE_KEY, token);
    } else {
      window.localStorage.removeItem(AUTH_STORAGE_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function formatHttpError(status: number, parsedDetail?: string): string {
  if (parsedDetail) return parsedDetail;
  const isLocalHost =
    typeof window !== "undefined" && ["localhost", "127.0.0.1"].includes(window.location.hostname);
  if (status === 405 && !API_BASE_URL && !isLocalHost) {
    return "API request reached the static frontend host instead of the backend (405 Method Not Allowed). Set VITE_API_BASE_URL to your Render backend URL in Environment Variables and trigger a fresh deploy.";
  }
  return `Request failed with status ${status}`;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const token = getAuthToken();
  const headers = new Headers(init?.headers);
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const res = await fetch(resolveApiUrl(url), { ...init, headers });
  if (!res.ok) {
    let parsedDetail: string | undefined;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") {
        parsedDetail = body.detail;
      } else if (Array.isArray(body?.detail)) {
        parsedDetail = body.detail.map((d: { msg?: string }) => d.msg || JSON.stringify(d)).join("; ");
      }
    } catch {
      // keep default detail
    }
    throw new ApiError(formatHttpError(res.status, parsedDetail), res.status);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export interface UploadProgressInfo {
  loaded: number;
  total: number;
  percent: number;
  speedBytesPerSec: number;
}

export interface UploadVideoOptions {
  file: File;
  title?: string;
  targetShortsCount?: number;
  minClipDurationSec?: number;
  maxClipDurationSec?: number;
  translateToEnglish?: boolean;
  defaultAspectRatio?: AspectRatio;
  defaultQuality?: ExportQuality;
  autoProcess?: boolean;
  onProgress?: (info: UploadProgressInfo) => void;
  signal?: AbortSignal;
}

export function uploadVideoWithProgress(opts: UploadVideoOptions): Promise<VideoProject> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const form = new FormData();
    form.append("file", opts.file);
    if (opts.title?.trim()) form.append("title", opts.title.trim());
    form.append("target_shorts_count", String(opts.targetShortsCount ?? 10));
    form.append("min_clip_duration_seconds", String(opts.minClipDurationSec ?? 10));
    form.append("max_clip_duration_seconds", String(opts.maxClipDurationSec ?? 20));
    form.append("translate_to_english", String(opts.translateToEnglish ?? true));
    form.append("default_aspect_ratio", opts.defaultAspectRatio ?? "9:16");
    form.append("default_quality", opts.defaultQuality ?? "1080p");
    form.append("auto_process", String(opts.autoProcess ?? true));

    const startedAt = Date.now();

    xhr.upload.addEventListener("progress", (ev) => {
      if (!ev.lengthComputable || !opts.onProgress) return;
      const elapsedSec = Math.max(0.1, (Date.now() - startedAt) / 1000);
      opts.onProgress({
        loaded: ev.loaded,
        total: ev.total,
        percent: Math.min(100, Math.round((ev.loaded / ev.total) * 100)),
        speedBytesPerSec: ev.loaded / elapsedSec,
      });
    });

    xhr.addEventListener("load", () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText) as VideoProject);
        } catch {
          reject(new ApiError("Invalid server response after upload.", xhr.status));
        }
      } else {
        let parsedDetail: string | undefined;
        try {
          const parsed = JSON.parse(xhr.responseText);
          if (parsed?.detail) parsedDetail = String(parsed.detail);
        } catch {
          // ignore
        }
        reject(new ApiError(formatHttpError(xhr.status, parsedDetail), xhr.status));
      }
    });

    xhr.addEventListener("error", () => {
      reject(new ApiError("Network error while uploading video. Please verify the backend is running.", 0));
    });

    xhr.addEventListener("abort", () => {
      reject(new ApiError("Upload cancelled by user.", 0));
    });

    if (opts.signal) {
      if (opts.signal.aborted) {
        xhr.abort();
        return;
      }
      opts.signal.addEventListener("abort", () => xhr.abort(), { once: true });
    }

    xhr.open("POST", resolveApiUrl("/api/videos/upload"));
    const token = getAuthToken();
    if (token) {
      xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    }
    xhr.send(form);
  });
}

export interface YouTubeImportOptions {
  url: string;
  title?: string;
  targetShortsCount?: number;
  minClipDurationSec?: number;
  maxClipDurationSec?: number;
  translateToEnglish?: boolean;
  defaultAspectRatio?: AspectRatio;
  defaultQuality?: ExportQuality;
  autoProcess?: boolean;
}

export const api = {
  getHealth: () => requestJson<SystemHealth>("/api/health"),

  register: (name: string, email: string, password: string) =>
    requestJson<AuthResponse>("/api/auth/register", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, email, password }),
    }),
  login: (email: string, password: string) =>
    requestJson<AuthResponse>("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    }),
  me: () => requestJson<User>("/api/auth/me"),

  previewYoutube: (url: string) =>
    requestJson<YouTubePreview>("/api/videos/youtube/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    }),
  importYoutube: (opts: YouTubeImportOptions) =>
    requestJson<VideoProject>("/api/videos/youtube", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: opts.url,
        title: opts.title?.trim() || undefined,
        target_shorts_count: opts.targetShortsCount ?? 10,
        min_clip_duration_seconds: opts.minClipDurationSec ?? 10,
        max_clip_duration_seconds: opts.maxClipDurationSec ?? 20,
        translate_to_english: opts.translateToEnglish ?? true,
        default_aspect_ratio: opts.defaultAspectRatio ?? "9:16",
        default_quality: opts.defaultQuality ?? "1080p",
        auto_process: opts.autoProcess ?? true,
      }),
    }),

  listVideos: () => requestJson<VideoProject[]>("/api/videos"),
  getVideo: (videoId: string) => requestJson<VideoProject>(`/api/videos/${videoId}`),
  startProcessing: (videoId: string) =>
    requestJson<VideoProject>(`/api/videos/${videoId}/process`, { method: "POST" }),
  cancelProcessing: (videoId: string) =>
    requestJson<VideoProject>(`/api/videos/${videoId}/cancel`, { method: "POST" }),
  deleteVideo: (videoId: string) =>
    requestJson<void>(`/api/videos/${videoId}`, { method: "DELETE" }),
  getTranscript: (videoId: string) =>
    requestJson<TranscriptPayload>(`/api/videos/${videoId}/transcript`),

  listClips: (
    videoId: string,
    category?: MomentCategory | "all",
    sortBy: "viral_score" | "score" | "timeline" | "duration" = "viral_score",
    gamingEvent?: GamingEvent | "all"
  ) => {
    const params = new URLSearchParams({ sort_by: sortBy });
    if (category && category !== "all") params.set("category", category);
    if (gamingEvent && gamingEvent !== "all") params.set("gaming_event", gamingEvent);
    return requestJson<Clip[]>(`/api/videos/${videoId}/clips?${params.toString()}`);
  },
  getClip: (clipId: string) => requestJson<Clip>(`/api/clips/${clipId}`),
  updateClip: (clipId: string, payload: ClipUpdatePayload) =>
    requestJson<Clip>(`/api/clips/${clipId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  regenerateAutoCaptions: (clipId: string) =>
    requestJson<Clip>(`/api/clips/${clipId}/auto-captions`, { method: "POST" }),
  regenerateHooks: (clipId: string) =>
    requestJson<Clip>(`/api/clips/${clipId}/hooks`, { method: "POST" }),
  regenerateSocialContent: (clipId: string) =>
    requestJson<Clip>(`/api/clips/${clipId}/social-content`, { method: "POST" }),
  regenerateClip: (clipId: string) =>
    requestJson<Clip>(`/api/clips/${clipId}/regenerate`, { method: "POST" }),
  restoreClipVersion: (clipId: string, versionId: string) =>
    requestJson<Clip>(`/api/clips/${clipId}/versions/${versionId}/restore`, { method: "POST" }),
  renderClip: (
    clipId: string,
    quality: ExportQuality,
    aspectRatio?: AspectRatio,
    options?: {
      export_platform?: ExportPlatform;
      composition_mode?: CompositionMode;
      captions_enabled?: boolean;
      hook_enabled?: boolean;
    }
  ) =>
    requestJson<Clip>(`/api/clips/${clipId}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        quality,
        aspect_ratio: aspectRatio,
        export_platform: options?.export_platform,
        composition_mode: options?.composition_mode,
        captions_enabled: options?.captions_enabled,
        hook_enabled: options?.hook_enabled,
      }),
    }),

  listExports: (videoId?: string) =>
    requestJson<ExportRecord[]>(videoId ? `/api/videos/${videoId}/exports` : "/api/exports"),
  exportZip: (
    videoId: string,
    quality: ExportQuality,
    clipIds?: string[],
    exportPlatform?: ExportPlatform
  ) =>
    requestJson<ExportRecord>(`/api/videos/${videoId}/export-zip`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        quality,
        clip_ids: clipIds,
        export_platform: exportPlatform,
      }),
    }),
  getClipDownloadUrl: (
    clipId: string,
    quality: ExportQuality,
    aspectRatio?: AspectRatio,
    options?: {
      export_platform?: ExportPlatform;
      composition_mode?: CompositionMode;
      captions_enabled?: boolean;
      hook_enabled?: boolean;
    }
  ) => {
    const params = new URLSearchParams({ quality });
    if (aspectRatio) params.set("aspect_ratio", aspectRatio);
    if (options?.export_platform) params.set("export_platform", options.export_platform);
    if (options?.composition_mode) params.set("composition_mode", options.composition_mode);
    if (options?.captions_enabled !== undefined) {
      params.set("captions_enabled", String(options.captions_enabled));
    }
    if (options?.hook_enabled !== undefined) {
      params.set("hook_enabled", String(options.hook_enabled));
    }
    return resolveApiUrl(`/api/clips/${clipId}/download?${params.toString()}`);
  },

  listInstagramDownloads: () => requestJson<InstagramDownload[]>("/api/instagram"),
  downloadInstagramVideo: (url: string) =>
    requestJson<InstagramDownload>("/api/instagram/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    }),
  deleteInstagramDownload: (itemId: string) =>
    requestJson<void>(`/api/instagram/${itemId}`, { method: "DELETE" }),

  listYouTubeDownloads: () => requestJson<YouTubeDirectDownload[]>("/api/youtube-downloads"),
  downloadYouTubeDirectVideo: (url: string) =>
    requestJson<YouTubeDirectDownload>("/api/youtube-downloads/download", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    }),
  updateYouTubeDownload: (
    itemId: string,
    payload: {
      cleanup?: CleanupRegion;
      branding?: BrandingOverlay;
      suggestions?: YouTubeShortSuggestions;
      captions_enabled?: boolean;
      subtitles?: SubtitleCue[];
    }
  ) =>
    requestJson<YouTubeDirectDownload>(`/api/youtube-downloads/${itemId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  generateYouTubeSuggestions: (itemId: string) =>
    requestJson<YouTubeDirectDownload>(`/api/youtube-downloads/${itemId}/suggest`, {
      method: "POST",
    }),
  renderYouTubeDownload: (
    itemId: string,
    payload: {
      cleanup?: CleanupRegion;
      branding?: BrandingOverlay;
      suggestions?: YouTubeShortSuggestions;
      captions_enabled?: boolean;
      burn_caption_headline?: boolean;
    }
  ) =>
    requestJson<YouTubeDirectDownload>(`/api/youtube-downloads/${itemId}/render`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  deleteYouTubeDownload: (itemId: string) =>
    requestJson<void>(`/api/youtube-downloads/${itemId}`, { method: "DELETE" }),
};

export function subscribeToProgress(
  videoId: string,
  onEvent: (payload: ProgressEventPayload) => void,
  onError?: () => void
): () => void {
  const es = new EventSource(resolveApiUrl(`/api/videos/${videoId}/progress`));
  es.onmessage = (ev) => {
    try {
      const parsed = JSON.parse(ev.data) as ProgressEventPayload;
      onEvent(parsed);
      if (parsed.status === "completed" || parsed.status === "failed" || parsed.status === "cancelled") {
        es.close();
      }
    } catch {
      // ignore malformed heartbeat
    }
  };
  es.onerror = () => {
    es.close();
    onError?.();
  };
  return () => es.close();
}

export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hrs > 0) {
    return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

export function formatTimestampPrecise(seconds: number): string {
  const safe = Math.max(0, seconds);
  const mins = Math.floor(safe / 60);
  const rem = (safe % 60).toFixed(1).padStart(4, "0");
  return `${mins}:${rem}`;
}

export function formatBytes(bytes: number): string {
  if (bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const idx = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  return `${(bytes / Math.pow(1024, idx)).toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

export const CATEGORY_META: Record<
  MomentCategory,
  { label: string; colorClass: string; bgClass: string; borderClass: string }
> = {
  interesting: {
    label: "Interesting",
    colorClass: "text-cyan-300",
    bgClass: "bg-cyan-500/15",
    borderClass: "border-cyan-500/30",
  },
  funny: {
    label: "Funny",
    colorClass: "text-amber-300",
    bgClass: "bg-amber-500/15",
    borderClass: "border-amber-500/30",
  },
  important: {
    label: "Important",
    colorClass: "text-rose-300",
    bgClass: "bg-rose-500/15",
    borderClass: "border-rose-500/30",
  },
  motivational: {
    label: "Motivational",
    colorClass: "text-emerald-300",
    bgClass: "bg-emerald-500/15",
    borderClass: "border-emerald-500/30",
  },
  educational: {
    label: "Educational",
    colorClass: "text-indigo-300",
    bgClass: "bg-indigo-500/15",
    borderClass: "border-indigo-500/30",
  },
  engaging: {
    label: "Engaging",
    colorClass: "text-violet-300",
    bgClass: "bg-violet-500/15",
    borderClass: "border-violet-500/30",
  },
};

export const GAMING_EVENT_META: Record<
  GamingEvent,
  {
    label: string;
    icon: string;
    colorClass: string;
    bgClass: string;
    borderClass: string;
  }
> = {
  epic_kill_clutch: {
    label: "Epic Kill / Clutch",
    icon: "🎯",
    colorClass: "text-rose-300",
    bgClass: "bg-rose-500/15",
    borderClass: "border-rose-500/30",
  },
  funny_gameplay: {
    label: "Funny Gameplay",
    icon: "😂",
    colorClass: "text-amber-300",
    bgClass: "bg-amber-500/15",
    borderClass: "border-amber-500/30",
  },
  unexpected_accident: {
    label: "Unexpected Fail",
    icon: "💥",
    colorClass: "text-orange-300",
    bgClass: "bg-orange-500/15",
    borderClass: "border-orange-500/30",
  },
  explosion_destruction: {
    label: "Explosion & Chaos",
    icon: "🔥",
    colorClass: "text-red-300",
    bgClass: "bg-red-500/15",
    borderClass: "border-red-500/30",
  },
  police_chase_escape: {
    label: "Police Chase",
    icon: "🚨",
    colorClass: "text-sky-300",
    bgClass: "bg-sky-500/15",
    borderClass: "border-sky-500/30",
  },
  vehicle_crash: {
    label: "Vehicle Crash",
    icon: "🏎️",
    colorClass: "text-yellow-300",
    bgClass: "bg-yellow-500/15",
    borderClass: "border-yellow-500/30",
  },
  streamer_reaction: {
    label: "Streamer Reaction",
    icon: "😱",
    colorClass: "text-fuchsia-300",
    bgClass: "bg-fuchsia-500/15",
    borderClass: "border-fuchsia-500/30",
  },
  rage_moment: {
    label: "Rage Moment",
    icon: "🤬",
    colorClass: "text-pink-300",
    bgClass: "bg-pink-500/15",
    borderClass: "border-pink-500/30",
  },
  surprising_discovery: {
    label: "Surprise Discovery",
    icon: "🤯",
    colorClass: "text-cyan-300",
    bgClass: "bg-cyan-500/15",
    borderClass: "border-cyan-500/30",
  },
  interesting_conversation: {
    label: "Dialogue / Banter",
    icon: "🎙️",
    colorClass: "text-indigo-300",
    bgClass: "bg-indigo-500/15",
    borderClass: "border-indigo-500/30",
  },
  epic_sequence: {
    label: "Epic Sequence",
    icon: "⚡",
    colorClass: "text-emerald-300",
    bgClass: "bg-emerald-500/15",
    borderClass: "border-emerald-500/30",
  },
  unexpected_ending: {
    label: "Plot Twist Ending",
    icon: "💀",
    colorClass: "text-violet-300",
    bgClass: "bg-violet-500/15",
    borderClass: "border-violet-500/30",
  },
  general_highlight: {
    label: "Highlight",
    icon: "✨",
    colorClass: "text-slate-300",
    bgClass: "bg-slate-500/15",
    borderClass: "border-slate-500/30",
  },
};

export const PLATFORM_PRESETS: Record<
  ExportPlatform,
  {
    label: string;
    aspectRatio: AspectRatio;
    quality: ExportQuality;
    description: string;
  }
> = {
  youtube_shorts: {
    label: "YouTube Shorts",
    aspectRatio: "9:16",
    quality: "1080p",
    description: "9:16 vertical HD with Shorts-safe bottom caption margin",
  },
  instagram_reels: {
    label: "Instagram Reels",
    aspectRatio: "9:16",
    quality: "1080p",
    description: "9:16 Reels framing clear of bottom caption overlay",
  },
  tiktok: {
    label: "TikTok",
    aspectRatio: "9:16",
    quality: "1080p",
    description: "9:16 TikTok framing clear of right-side icons & UI",
  },
  custom: {
    label: "Custom Export",
    aspectRatio: "9:16",
    quality: "1080p",
    description: "Use your manual aspect ratio & resolution controls",
  },
};

export const PRIMARY_SUBTITLE_PRESETS: SubtitlePreset[] = [
  "gaming_viral",
  "neon_gaming",
  "bold_yellow",
  "minimal_clean",
  "professional_creator",
];

export const SUBTITLE_PRESETS: Record<
  SubtitlePreset,
  { label: string; description: string; defaults: Partial<SubtitleStyle> }
> = {
  gaming_viral: {
    label: "Gaming Viral",
    description: "Word-pop gaming highlights with vibrant yellow word sweep",
    defaults: {
      preset: "gaming_viral",
      font_family: "Impact",
      animation: "pop_bounce",
      text_color: "#FFFFFF",
      accent_color: "#A855F7",
      highlight_color: "#FACC15",
      background_color: "#090D16",
      background_opacity: 0.72,
      outline_color: "#000000",
      font_size: 38,
      uppercase: true,
      keyword_highlight: true,
      auto_emojis: true,
    },
  },
  neon_gaming: {
    label: "Neon Gaming",
    description: "Cyber-cyan glow with neon karaoke highlighting",
    defaults: {
      preset: "neon_gaming",
      font_family: "Arial Black",
      animation: "word_highlight",
      text_color: "#F8FAFC",
      accent_color: "#22D3EE",
      highlight_color: "#38BDF8",
      background_color: "#3B0764",
      background_opacity: 0.8,
      outline_color: "#020617",
      font_size: 36,
      uppercase: true,
      keyword_highlight: true,
      auto_emojis: true,
    },
  },
  bold_yellow: {
    label: "Bold Yellow",
    description: "Classic viral punchy yellow captions with heavy dark stroke",
    defaults: {
      preset: "bold_yellow",
      font_family: "Impact",
      animation: "karaoke_fill",
      text_color: "#FDE047",
      accent_color: "#F97316",
      highlight_color: "#FFFFFF",
      background_color: "#000000",
      background_opacity: 0.45,
      outline_color: "#000000",
      font_size: 38,
      uppercase: true,
      keyword_highlight: true,
      auto_emojis: true,
    },
  },
  minimal_clean: {
    label: "Minimal Clean",
    description: "Subtle editorial captions with crisp outline & smooth fade",
    defaults: {
      preset: "minimal_clean",
      font_family: "DejaVu Sans",
      animation: "fade_slide",
      text_color: "#F8FAFC",
      accent_color: "#38BDF8",
      highlight_color: "#38BDF8",
      background_color: "#000000",
      background_opacity: 0.0,
      outline_color: "#0F172A",
      font_size: 30,
      uppercase: false,
      keyword_highlight: false,
      auto_emojis: false,
    },
  },
  professional_creator: {
    label: "Professional Creator",
    description: "Balanced studio creator look with subtle highlight clarity",
    defaults: {
      preset: "professional_creator",
      font_family: "DejaVu Sans",
      animation: "word_highlight",
      text_color: "#FFFFFF",
      accent_color: "#8B5CF6",
      highlight_color: "#A78BFA",
      background_color: "#0B0F19",
      background_opacity: 0.68,
      outline_color: "#090D16",
      font_size: 34,
      uppercase: false,
      keyword_highlight: true,
      auto_emojis: false,
    },
  },
  bold_pop: {
    label: "Bold Pop",
    description: "High-contrast social hook style with punchy background box",
    defaults: {
      preset: "bold_pop",
      font_family: "DejaVu Sans",
      animation: "pop_bounce",
      text_color: "#FFFFFF",
      accent_color: "#A855F7",
      highlight_color: "#FACC15",
      background_color: "#0B0F19",
      background_opacity: 0.78,
      outline_color: "#000000",
      font_size: 36,
      uppercase: true,
      keyword_highlight: true,
      auto_emojis: true,
    },
  },
  neon_box: {
    label: "Neon Pill",
    description: "Vibrant studio badge behind bold kinetic captions",
    defaults: {
      preset: "neon_box",
      font_family: "DejaVu Sans",
      animation: "word_highlight",
      text_color: "#FFFFFF",
      accent_color: "#22D3EE",
      highlight_color: "#22D3EE",
      background_color: "#5B21B6",
      background_opacity: 0.85,
      outline_color: "#090D16",
      font_size: 34,
      uppercase: false,
      keyword_highlight: true,
      auto_emojis: true,
    },
  },
  classic_cinema: {
    label: "Classic Cinema",
    description: "Warm broadcast subtitle look with strong drop shadow",
    defaults: {
      preset: "classic_cinema",
      font_family: "DejaVu Sans",
      animation: "fade_slide",
      text_color: "#FEF08A",
      accent_color: "#FBBF24",
      highlight_color: "#FBBF24",
      background_color: "#000000",
      background_opacity: 0.45,
      outline_color: "#111827",
      font_size: 32,
      uppercase: false,
      keyword_highlight: false,
      auto_emojis: false,
    },
  },
};

export function normalizeSubtitleStyle(style?: Partial<SubtitleStyle> | null): SubtitleStyle {
  return {
    preset: style?.preset ?? "gaming_viral",
    font_family: style?.font_family ?? "DejaVu Sans",
    animation: style?.animation ?? "word_highlight",
    font_size: style?.font_size ?? 36,
    text_color: style?.text_color ?? "#FFFFFF",
    accent_color: style?.accent_color ?? "#A855F7",
    highlight_color: style?.highlight_color ?? "#FACC15",
    background_color: style?.background_color ?? "#0B0F19",
    background_opacity: style?.background_opacity ?? 0.72,
    outline_color: style?.outline_color ?? "#000000",
    position: style?.position ?? "bottom",
    uppercase: style?.uppercase ?? true,
    keyword_highlight: style?.keyword_highlight ?? true,
    auto_emojis: style?.auto_emojis ?? true,
  };
}
