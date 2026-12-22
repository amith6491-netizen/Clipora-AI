from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


MomentCategory = Literal[
    "interesting",
    "funny",
    "important",
    "motivational",
    "educational",
    "engaging",
]

GamingEvent = Literal[
    "epic_kill_clutch",
    "funny_gameplay",
    "unexpected_accident",
    "explosion_destruction",
    "police_chase_escape",
    "vehicle_crash",
    "streamer_reaction",
    "rage_moment",
    "surprising_discovery",
    "interesting_conversation",
    "epic_sequence",
    "unexpected_ending",
    "general_highlight",
]

AspectRatio = Literal["9:16", "16:9", "1:1"]
ExportQuality = Literal["720p", "1080p"]
ExportPlatform = Literal["youtube_shorts", "instagram_reels", "tiktok", "custom"]
CompositionMode = Literal["smart_track", "gameplay_only", "gameplay_facecam"]
CaptionAnimation = Literal["word_highlight", "pop_bounce", "karaoke_fill", "fade_slide", "none"]
SubtitlePreset = Literal[
    "gaming_viral",
    "neon_gaming",
    "bold_yellow",
    "minimal_clean",
    "professional_creator",
    "bold_pop",
    "neon_box",
    "classic_cinema",
]
SubtitlePosition = Literal["bottom", "center", "top"]
VideoStatus = Literal["uploaded", "queued", "processing", "completed", "failed", "cancelled"]
PipelineStepState = Literal["pending", "running", "completed", "failed", "cancelled"]


class SubtitleStyle(BaseModel):
    preset: SubtitlePreset = "gaming_viral"
    font_family: str = Field(default="Arial", min_length=2, max_length=60)
    animation: CaptionAnimation = "word_highlight"
    text_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    accent_color: str = Field(default="#A855F7", pattern=r"^#[0-9A-Fa-f]{6}$")
    highlight_color: str = Field(default="#FACC15", pattern=r"^#[0-9A-Fa-f]{6}$")
    background_color: str = Field(default="#0B0F19", pattern=r"^#[0-9A-Fa-f]{6}$")
    background_opacity: float = Field(default=0.72, ge=0.0, le=1.0)
    outline_color: str = Field(default="#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    font_size: int = Field(default=34, ge=18, le=64)
    position: SubtitlePosition = "bottom"
    uppercase: bool = False
    keyword_highlight: bool = True
    auto_emojis: bool = True


class TranscriptWord(BaseModel):
    word: str
    start: float
    end: float
    probability: float = 1.0


class SubtitleCue(BaseModel):
    id: str
    start: float = Field(ge=0.0)
    end: float = Field(gt=0.0)
    text: str = Field(min_length=1, max_length=300)
    words: list[TranscriptWord] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_bounds(self) -> "SubtitleCue":
        if self.end <= self.start:
            raise ValueError("Subtitle cue end time must be greater than start time")
        return self


class TranscriptSegment(BaseModel):
    id: int
    start: float
    end: float
    text: str
    words: list[TranscriptWord] = Field(default_factory=list)


class ScoreBreakdown(BaseModel):
    nlp_score: float = Field(ge=0.0, le=100.0)
    audio_score: float = Field(ge=0.0, le=100.0)
    visual_score: float = Field(ge=0.0, le=100.0)
    hook_score: float = Field(ge=0.0, le=100.0)
    completeness_score: float = Field(ge=0.0, le=100.0)
    entertainment_score: float = Field(default=0.0, ge=0.0, le=100.0)
    unexpectedness_score: float = Field(default=0.0, ge=0.0, le=100.0)
    emotional_reaction_score: float = Field(default=0.0, ge=0.0, le=100.0)
    visual_excitement_score: float = Field(default=0.0, ge=0.0, le=100.0)


class AudioSignals(BaseModel):
    excited_reaction_score: float = Field(default=0.0, ge=0.0, le=100.0)
    shouting_intensity: float = Field(default=0.0, ge=0.0, le=100.0)
    laughter_score: float = Field(default=0.0, ge=0.0, le=100.0)
    emotional_dialogue_score: float = Field(default=0.0, ge=0.0, le=100.0)
    unexpected_sound_score: float = Field(default=0.0, ge=0.0, le=100.0)
    conversation_score: float = Field(default=0.0, ge=0.0, le=100.0)
    silence_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    dominant_signal: str = "dialogue"


class FacecamBox(BaseModel):
    detected: bool = False
    corner: Literal["top_left", "top_right", "bottom_left", "bottom_right", "none"] = "none"
    x: float = Field(default=0.0, ge=0.0, le=1.0)
    y: float = Field(default=0.0, ge=0.0, le=1.0)
    width: float = Field(default=0.25, ge=0.0, le=1.0)
    height: float = Field(default=0.25, ge=0.0, le=1.0)


class SocialMediaContent(BaseModel):
    youtube_titles: list[str] = Field(default_factory=list)
    youtube_description: str = ""
    instagram_caption: str = ""
    hashtags: list[str] = Field(default_factory=list)
    engagement_question: str = ""
    suggested_category: str = "Entertainment"


class ClipExplanation(BaseModel):
    what_happens: str = ""
    why_selected: str = ""
    what_makes_interesting: str = ""
    strongest_moment: str = ""
    viral_score: float = 0.0
    suggested_hook: str = ""


class ClipVersion(BaseModel):
    version_id: str
    label: str
    created_at: datetime
    trim_start: float
    trim_end: float
    aspect_ratio: AspectRatio = "9:16"
    composition_mode: CompositionMode = "smart_track"
    hook_text: str = ""
    hook_enabled: bool = True
    captions_enabled: bool = True
    subtitle_style: SubtitleStyle = Field(default_factory=SubtitleStyle)
    subtitles: list[SubtitleCue] = Field(default_factory=list)
    viral_score: float = 0.0


class PipelineStep(BaseModel):
    key: str
    label: str
    status: PipelineStepState = "pending"
    progress: float = Field(default=0.0, ge=0.0, le=100.0)
    detail: str = ""
    started_at: datetime | None = None
    completed_at: datetime | None = None


class RenderedVariant(BaseModel):
    quality: ExportQuality
    aspect_ratio: AspectRatio
    file_name: str
    file_size_bytes: int
    rendered_at: datetime
    signature: str


class ClipOut(BaseModel):
    id: str
    video_id: str
    index: int
    title: str
    category: MomentCategory
    secondary_categories: list[MomentCategory] = Field(default_factory=list)
    gaming_event: GamingEvent = "general_highlight"
    secondary_events: list[GamingEvent] = Field(default_factory=list)
    detected_game: str | None = None
    engagement_score: float = Field(ge=0.0, le=100.0)
    viral_score: float = Field(default=0.0, ge=0.0, le=100.0)
    score_breakdown: ScoreBreakdown
    ai_reason: str
    explanation: ClipExplanation = Field(default_factory=ClipExplanation)
    hook_text: str = ""
    alternative_hooks: list[str] = Field(default_factory=list)
    hook_enabled: bool = True
    hook_duration_seconds: float = 3.0
    transcript_text: str
    original_start: float
    original_end: float
    trim_start: float
    trim_end: float
    duration: float
    aspect_ratio: AspectRatio = "9:16"
    composition_mode: CompositionMode = "smart_track"
    facecam_box: FacecamBox = Field(default_factory=FacecamBox)
    export_platform: ExportPlatform = "youtube_shorts"
    audio_signals: AudioSignals = Field(default_factory=AudioSignals)
    social_content: SocialMediaContent = Field(default_factory=SocialMediaContent)
    versions: list[ClipVersion] = Field(default_factory=list)
    captions_enabled: bool = True
    subtitle_style: SubtitleStyle = Field(default_factory=SubtitleStyle)
    subtitles: list[SubtitleCue] = Field(default_factory=list)
    rendered_variants: dict[str, RenderedVariant] = Field(default_factory=dict)
    thumbnail_url: str
    preview_url: str
    created_at: datetime
    updated_at: datetime


class ClipUpdateIn(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=140)
    trim_start: float | None = Field(default=None, ge=0.0)
    trim_end: float | None = Field(default=None, gt=0.0)
    aspect_ratio: AspectRatio | None = None
    composition_mode: CompositionMode | None = None
    export_platform: ExportPlatform | None = None
    hook_text: str | None = Field(default=None, max_length=120)
    hook_enabled: bool | None = None
    hook_duration_seconds: float | None = Field(default=None, ge=1.0, le=6.0)
    captions_enabled: bool | None = None
    subtitle_style: SubtitleStyle | None = None
    subtitles: list[SubtitleCue] | None = None
    save_version: bool = False
    version_label: str | None = Field(default=None, max_length=60)


class RenderRequestIn(BaseModel):
    quality: ExportQuality = "1080p"
    aspect_ratio: AspectRatio | None = None
    export_platform: ExportPlatform | None = None
    composition_mode: CompositionMode | None = None
    captions_enabled: bool | None = None
    hook_enabled: bool | None = None
    force: bool = False


class BatchExportIn(BaseModel):
    quality: ExportQuality = "1080p"
    export_platform: ExportPlatform | None = None
    clip_ids: list[str] | None = None


class ExportRecordOut(BaseModel):
    id: str
    video_id: str
    kind: Literal["single", "zip"]
    quality: ExportQuality
    file_name: str
    file_size_bytes: int
    clip_count: int
    download_url: str
    created_at: datetime


class AnalysisSummary(BaseModel):
    language: str = "en"
    word_count: int = 0
    segment_count: int = 0
    scene_count: int = 0
    avg_audio_energy: float = 0.0
    peak_audio_moments: int = 0
    candidate_windows_evaluated: int = 0
    shorts_generated: int = 0
    detected_game: str | None = None
    top_gaming_event: GamingEvent | None = None


class VideoProjectOut(BaseModel):
    id: str
    title: str
    original_filename: str
    format_ext: str
    size_bytes: int
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    source_type: Literal["upload", "youtube", "instagram"] = "upload"
    youtube_url: str | None = None
    instagram_url: str | None = None
    is_livestream_replay: bool = False
    detected_game: str | None = None
    status: VideoStatus
    progress: float = Field(default=0.0, ge=0.0, le=100.0)
    current_stage: str = "uploaded"
    error_message: str | None = None
    target_shorts_count: int = 10
    min_clip_duration_seconds: float = 10.0
    max_clip_duration_seconds: float = 20.0
    translate_to_english: bool = True
    default_aspect_ratio: AspectRatio = "9:16"
    default_quality: ExportQuality = "1080p"
    pipeline_steps: list[PipelineStep] = Field(default_factory=list)
    analysis_summary: AnalysisSummary = Field(default_factory=AnalysisSummary)
    poster_url: str
    source_url: str
    clips_count: int = 0
    created_at: datetime
    updated_at: datetime


class YouTubePreviewIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)


class YouTubePreviewOut(BaseModel):
    url: str
    video_key: str
    title: str
    channel: str
    duration: float
    thumbnail_url: str | None = None
    valid_duration: bool
    validation_message: str | None = None
    is_livestream_replay: bool = False
    source_platform: str = "youtube"
    resolution_label: str | None = None
    view_count: int | None = None


class YouTubeImportIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    title: str | None = Field(default=None, max_length=120)
    target_shorts_count: int = Field(default=10, ge=5, le=15)
    min_clip_duration_seconds: float = Field(default=10.0, ge=5.0, le=60.0)
    max_clip_duration_seconds: float = Field(default=20.0, ge=5.0, le=60.0)
    translate_to_english: bool = True
    default_aspect_ratio: AspectRatio = "9:16"
    default_quality: ExportQuality = "1080p"
    auto_process: bool = True


class InstagramDownloadIn(BaseModel):
    url: str = Field(min_length=10, max_length=500)


class InstagramDownloadOut(BaseModel):
    id: str
    url: str
    shortcode: str
    title: str
    author: str
    duration: float
    width: int
    height: int
    file_name: str
    file_size_bytes: int
    preview_url: str
    download_url: str
    thumbnail_url: str
    video_id: str | None = None
    clip_id: str | None = None
    edit_url: str | None = None
    created_at: datetime


class YouTubeDirectDownloadIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)


OverlayCleanupPreset = Literal[
    "none",
    "top_banner",
    "bottom_banner",
    "bottom_right_sticker",
    "top_left_sticker",
    "top_and_bottom_crop",
    "custom_box",
]
OverlayCleanupMode = Literal["delogo", "blur", "crop"]
BrandingPosition = Literal["top", "bottom", "top_left", "top_right", "bottom_left", "bottom_right"]


class CleanupRegion(BaseModel):
    enabled: bool = False
    preset: OverlayCleanupPreset = "none"
    mode: OverlayCleanupMode = "delogo"
    x_pct: float = Field(default=0.05, ge=0.0, le=0.95)
    y_pct: float = Field(default=0.76, ge=0.0, le=0.95)
    w_pct: float = Field(default=0.90, ge=0.05, le=1.0)
    h_pct: float = Field(default=0.14, ge=0.03, le=0.60)


class BrandingOverlay(BaseModel):
    channel_name: str = Field(default="", max_length=60)
    instagram_handle: str = Field(default="", max_length=60)
    position: BrandingPosition = "bottom"
    show_pill: bool = True
    text_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    font_size: int = Field(default=28, ge=16, le=56)


class YouTubeShortSuggestions(BaseModel):
    caption_headline: str = ""
    alternative_captions: list[str] = Field(default_factory=list)
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    engagement_question: str = ""


class YouTubeDirectUpdateIn(BaseModel):
    cleanup: CleanupRegion | None = None
    branding: BrandingOverlay | None = None
    suggestions: YouTubeShortSuggestions | None = None
    captions_enabled: bool | None = None
    subtitles: list[SubtitleCue] | None = None


class YouTubeDirectRenderIn(BaseModel):
    cleanup: CleanupRegion | None = None
    branding: BrandingOverlay | None = None
    suggestions: YouTubeShortSuggestions | None = None
    captions_enabled: bool | None = None
    burn_caption_headline: bool = False


class YouTubeDirectDownloadOut(BaseModel):
    id: str
    url: str
    video_key: str
    title: str
    channel: str
    duration: float
    width: int
    height: int
    file_name: str
    file_size_bytes: int
    preview_url: str
    download_url: str
    thumbnail_url: str
    cleanup: CleanupRegion = Field(default_factory=CleanupRegion)
    branding: BrandingOverlay = Field(default_factory=BrandingOverlay)
    suggestions: YouTubeShortSuggestions = Field(default_factory=YouTubeShortSuggestions)
    captions_enabled: bool = False
    subtitles: list[SubtitleCue] = Field(default_factory=list)
    rendered_file_name: str | None = None
    rendered_download_url: str | None = None
    rendered_file_size_bytes: int | None = None
    created_at: datetime


class UserRegisterIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(min_length=5, max_length=160)
    password: str = Field(min_length=6, max_length=128)


class UserLoginIn(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    created_at: datetime


class AuthTokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


class SystemHealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    mongodb_connected: bool
    ffmpeg_available: bool
    ffprobe_available: bool
    faster_whisper_available: bool
    scenedetect_available: bool
    opencv_available: bool
    nlp_model_available: bool
    yt_dlp_available: bool = False
    min_video_duration_seconds: float
    max_video_duration_seconds: float
    max_youtube_duration_seconds: float = 10800.0
