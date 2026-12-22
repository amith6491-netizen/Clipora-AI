export type MomentCategory =
  | "interesting"
  | "funny"
  | "important"
  | "motivational"
  | "educational"
  | "engaging";

export type GamingEvent =
  | "epic_kill_clutch"
  | "funny_gameplay"
  | "unexpected_accident"
  | "explosion_destruction"
  | "police_chase_escape"
  | "vehicle_crash"
  | "streamer_reaction"
  | "rage_moment"
  | "surprising_discovery"
  | "interesting_conversation"
  | "epic_sequence"
  | "unexpected_ending"
  | "general_highlight";

export type AspectRatio = "9:16" | "16:9" | "1:1";
export type ExportQuality = "720p" | "1080p";
export type ExportPlatform = "youtube_shorts" | "instagram_reels" | "tiktok" | "custom";
export type CompositionMode = "smart_track" | "gameplay_only" | "gameplay_facecam";
export type CaptionAnimation = "word_highlight" | "pop_bounce" | "karaoke_fill" | "fade_slide" | "none";
export type SubtitlePreset =
  | "gaming_viral"
  | "neon_gaming"
  | "bold_yellow"
  | "minimal_clean"
  | "professional_creator"
  | "bold_pop"
  | "neon_box"
  | "classic_cinema";
export type SubtitlePosition = "bottom" | "center" | "top";
export type VideoStatus = "uploaded" | "queued" | "processing" | "completed" | "failed" | "cancelled";
export type PipelineStepState = "pending" | "running" | "completed" | "failed" | "cancelled";

export interface SubtitleStyle {
  preset: SubtitlePreset;
  font_family: string;
  animation: CaptionAnimation;
  text_color: string;
  accent_color: string;
  highlight_color: string;
  background_color: string;
  background_opacity: number;
  outline_color: string;
  font_size: number;
  position: SubtitlePosition;
  uppercase: boolean;
  keyword_highlight: boolean;
  auto_emojis: boolean;
}

export interface TranscriptWord {
  word: string;
  start: number;
  end: number;
  probability?: number;
}

export interface SubtitleCue {
  id: string;
  start: number;
  end: number;
  text: string;
  words?: TranscriptWord[];
}

export interface ScoreBreakdown {
  nlp_score: number;
  audio_score: number;
  visual_score: number;
  hook_score: number;
  completeness_score: number;
  entertainment_score: number;
  unexpectedness_score: number;
  emotional_reaction_score: number;
  visual_excitement_score: number;
}

export interface AudioSignals {
  excited_reaction_score: number;
  shouting_intensity: number;
  laughter_score: number;
  emotional_dialogue_score: number;
  unexpected_sound_score: number;
  conversation_score: number;
  silence_ratio: number;
  dominant_signal: string;
}

export interface FacecamBox {
  detected: boolean;
  corner: "top_left" | "top_right" | "bottom_left" | "bottom_right" | "none";
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface SocialMediaContent {
  youtube_titles: string[];
  youtube_description: string;
  instagram_caption: string;
  hashtags: string[];
  engagement_question: string;
  suggested_category: string;
}

export interface ClipExplanation {
  what_happens: string;
  why_selected: string;
  what_makes_interesting: string;
  strongest_moment: string;
  viral_score: number;
  suggested_hook: string;
}

export interface ClipVersion {
  version_id: string;
  label: string;
  created_at: string;
  trim_start: number;
  trim_end: number;
  aspect_ratio: AspectRatio;
  composition_mode: CompositionMode;
  hook_text: string;
  hook_enabled: boolean;
  captions_enabled: boolean;
  subtitle_style: SubtitleStyle;
  subtitles: SubtitleCue[];
  viral_score: number;
}

export interface RenderedVariant {
  quality: ExportQuality;
  aspect_ratio: AspectRatio;
  file_name: string;
  file_size_bytes: number;
  rendered_at: string;
  signature: string;
}

export interface Clip {
  id: string;
  video_id: string;
  index: number;
  title: string;
  category: MomentCategory;
  secondary_categories: MomentCategory[];
  gaming_event: GamingEvent;
  secondary_events: GamingEvent[];
  detected_game: string | null;
  engagement_score: number;
  viral_score: number;
  score_breakdown: ScoreBreakdown;
  ai_reason: string;
  explanation: ClipExplanation;
  hook_text: string;
  alternative_hooks: string[];
  hook_enabled: boolean;
  hook_duration_seconds: number;
  transcript_text: string;
  original_start: number;
  original_end: number;
  trim_start: number;
  trim_end: number;
  duration: number;
  aspect_ratio: AspectRatio;
  composition_mode: CompositionMode;
  facecam_box: FacecamBox;
  export_platform: ExportPlatform;
  audio_signals: AudioSignals;
  social_content: SocialMediaContent;
  versions: ClipVersion[];
  captions_enabled: boolean;
  subtitle_style: SubtitleStyle;
  subtitles: SubtitleCue[];
  rendered_variants: Record<string, RenderedVariant>;
  thumbnail_url: string;
  preview_url: string;
  created_at: string;
  updated_at: string;
}

export interface ClipUpdatePayload {
  title?: string;
  trim_start?: number;
  trim_end?: number;
  aspect_ratio?: AspectRatio;
  composition_mode?: CompositionMode;
  export_platform?: ExportPlatform;
  hook_text?: string;
  hook_enabled?: boolean;
  hook_duration_seconds?: number;
  captions_enabled?: boolean;
  subtitle_style?: SubtitleStyle;
  subtitles?: SubtitleCue[];
  save_version?: boolean;
  version_label?: string;
}

export interface PipelineStep {
  key: string;
  label: string;
  status: PipelineStepState;
  progress: number;
  detail: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface AnalysisSummary {
  language: string;
  word_count: number;
  segment_count: number;
  scene_count: number;
  avg_audio_energy: number;
  peak_audio_moments: number;
  candidate_windows_evaluated: number;
  shorts_generated: number;
  detected_game?: string | null;
  top_gaming_event?: GamingEvent | null;
}

export interface VideoProject {
  id: string;
  title: string;
  original_filename: string;
  format_ext: string;
  size_bytes: number;
  duration: number;
  width: number;
  height: number;
  fps: number;
  has_audio: boolean;
  source_type: "upload" | "youtube" | "instagram";
  youtube_url?: string | null;
  instagram_url?: string | null;
  is_livestream_replay?: boolean;
  detected_game?: string | null;
  status: VideoStatus;
  progress: number;
  current_stage: string;
  error_message: string | null;
  target_shorts_count: number;
  min_clip_duration_seconds?: number;
  max_clip_duration_seconds?: number;
  translate_to_english?: boolean;
  default_aspect_ratio: AspectRatio;
  default_quality: ExportQuality;
  pipeline_steps: PipelineStep[];
  analysis_summary: AnalysisSummary;
  poster_url: string;
  source_url: string;
  clips_count: number;
  created_at: string;
  updated_at: string;
}

export interface ExportRecord {
  id: string;
  video_id: string;
  kind: "single" | "zip";
  quality: ExportQuality;
  file_name: string;
  file_size_bytes: number;
  clip_count: number;
  download_url: string;
  created_at: string;
}

export interface SystemHealth {
  status: "ok" | "degraded";
  mongodb_connected: boolean;
  ffmpeg_available: boolean;
  ffprobe_available: boolean;
  faster_whisper_available: boolean;
  scenedetect_available: boolean;
  opencv_available: boolean;
  nlp_model_available: boolean;
  yt_dlp_available: boolean;
  min_video_duration_seconds: number;
  max_video_duration_seconds: number;
  max_youtube_duration_seconds?: number;
}

export interface YouTubePreview {
  url: string;
  video_key: string;
  title: string;
  channel: string;
  duration: number;
  thumbnail_url: string | null;
  valid_duration: boolean;
  validation_message: string | null;
  is_livestream_replay?: boolean;
  source_platform?: string;
  resolution_label?: string | null;
  view_count?: number | null;
}

export interface User {
  id: string;
  name: string;
  email: string;
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: "bearer";
  user: User;
}

export interface InstagramDownload {
  id: string;
  url: string;
  shortcode: string;
  title: string;
  author: string;
  duration: number;
  width: number;
  height: number;
  file_name: string;
  file_size_bytes: number;
  preview_url: string;
  download_url: string;
  thumbnail_url: string;
  video_id?: string | null;
  clip_id?: string | null;
  edit_url?: string | null;
  created_at: string;
}

export type OverlayCleanupPreset =
  | "none"
  | "top_banner"
  | "bottom_banner"
  | "bottom_right_sticker"
  | "top_left_sticker"
  | "top_and_bottom_crop"
  | "custom_box";

export type OverlayCleanupMode = "delogo" | "blur" | "crop";
export type BrandingPosition =
  | "top"
  | "bottom"
  | "top_left"
  | "top_right"
  | "bottom_left"
  | "bottom_right";

export interface CleanupRegion {
  enabled: boolean;
  preset: OverlayCleanupPreset;
  mode: OverlayCleanupMode;
  x_pct: number;
  y_pct: number;
  w_pct: number;
  h_pct: number;
}

export interface BrandingOverlay {
  channel_name: string;
  instagram_handle: string;
  position: BrandingPosition;
  show_pill: boolean;
  text_color: string;
  font_size: number;
}

export interface YouTubeShortSuggestions {
  caption_headline: string;
  alternative_captions: string[];
  description: string;
  tags: string[];
  hashtags: string[];
  engagement_question: string;
}

export interface YouTubeDirectDownload {
  id: string;
  url: string;
  video_key: string;
  title: string;
  channel: string;
  duration: number;
  width: number;
  height: number;
  file_name: string;
  file_size_bytes: number;
  preview_url: string;
  download_url: string;
  thumbnail_url: string;
  cleanup: CleanupRegion;
  branding: BrandingOverlay;
  suggestions: YouTubeShortSuggestions;
  captions_enabled: boolean;
  subtitles: SubtitleCue[];
  rendered_file_name?: string | null;
  rendered_download_url?: string | null;
  rendered_file_size_bytes?: number | null;
  created_at: string;
}

export interface TranscriptSegment {
  id: number;
  start: number;
  end: number;
  text: string;
}

export interface TranscriptPayload {
  video_id: string;
  language: string;
  segments: TranscriptSegment[];
  scenes: { start: number; end: number }[];
}

export interface ProgressEventPayload {
  video_id: string;
  status: VideoStatus;
  progress: number;
  current_stage: string;
  detail?: string;
  pipeline_steps: PipelineStep[];
  error_message?: string | null;
}
