from functools import lru_cache
from pathlib import Path
from typing import Any, List

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Clipora AI"
    app_version: str = "1.0.0"
    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "clipora_ai"
    storage_dir: Path = Path("./storage")
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Upload duration bounds (up to 20 minutes) & YouTube/Stream import limit (up to 3 hours)
    min_video_duration_seconds: float = 10.0
    max_video_duration_seconds: float = 1200.0
    max_youtube_duration_seconds: float = 10800.0
    max_upload_size_mb: int = 2048

    # Authentication (JWT)
    auth_secret_key: str = "clipora-dev-secret-change-in-production"
    auth_token_expire_hours: int = 72

    # AI / ML configuration
    whisper_model_size: str = "base"
    whisper_device: str = "auto"
    whisper_compute_type: str = "auto"
    nlp_embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    translate_to_english: bool = True

    # Shorts generation configuration
    min_shorts_count: int = 5
    max_shorts_count: int = 15
    min_clip_duration_seconds: float = 10.0
    max_clip_duration_seconds: float = 20.0

    # Optional explicit binary overrides
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None

    # Optional yt-dlp network / Instagram session configuration
    ytdlp_proxy: str | None = None
    instagram_cookies_file: Path | None = None

    @field_validator("ffmpeg_path", "ffprobe_path", "ytdlp_proxy", "instagram_cookies_file", mode="before")
    @classmethod
    def _empty_str_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def resolved_storage_dir(self) -> Path:
        return self.storage_dir.resolve()

    @property
    def uploads_dir(self) -> Path:
        return self.resolved_storage_dir / "uploads"

    @property
    def audio_dir(self) -> Path:
        return self.resolved_storage_dir / "audio"

    @property
    def thumbs_dir(self) -> Path:
        return self.resolved_storage_dir / "thumbs"

    @property
    def subtitles_dir(self) -> Path:
        return self.resolved_storage_dir / "subtitles"

    @property
    def renders_dir(self) -> Path:
        return self.resolved_storage_dir / "renders"

    @property
    def exports_dir(self) -> Path:
        return self.resolved_storage_dir / "exports"

    @property
    def instagram_dir(self) -> Path:
        return self.resolved_storage_dir / "instagram"

    @property
    def youtube_downloads_dir(self) -> Path:
        return self.resolved_storage_dir / "youtube_downloads"

    def ensure_dirs(self) -> None:
        for directory in (
            self.resolved_storage_dir,
            self.uploads_dir,
            self.audio_dir,
            self.thumbs_dir,
            self.subtitles_dir,
            self.renders_dir,
            self.exports_dir,
            self.instagram_dir,
            self.youtube_downloads_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings
