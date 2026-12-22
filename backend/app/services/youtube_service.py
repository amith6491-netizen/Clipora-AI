from dataclasses import dataclass
from pathlib import Path
import re
import threading
from typing import Callable
from urllib.parse import parse_qs, urlparse
import uuid

from fastapi import HTTPException, status

from app.core.cancellation import raise_if_cancelled
from app.core.config import Settings
from app.core.media_tools import VideoMetadata, probe_video, resolve_media_binaries, run_ffmpeg_command
from app.models.schemas import YouTubeShortSuggestions
from app.services.nlp_service import detect_game_title, generate_clip_hooks, generate_social_content
from app.services.render_service import make_safe_filename
from app.services.storage_service import format_duration_hms, generate_thumbnail, get_poster_path

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
}
AUTHORIZED_STREAM_HOSTS = {
    *YOUTUBE_HOSTS,
    "twitch.tv",
    "www.twitch.tv",
    "m.twitch.tv",
    "clips.twitch.tv",
    "kick.com",
    "www.kick.com",
}
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,20}$")


@dataclass
class YouTubeMetadata:
    url: str
    video_key: str
    title: str
    channel: str
    duration: float
    thumbnail_url: str | None
    valid_duration: bool
    validation_message: str | None
    is_livestream_replay: bool = False
    source_platform: str = "youtube"
    resolution_label: str | None = None
    view_count: int | None = None


@dataclass
class YouTubeDirectDownloadResult:
    item_id: str
    normalized_url: str
    video_key: str
    title: str
    channel: str
    file_path: Path
    file_name: str
    thumbnail_path: Path
    metadata: VideoMetadata
    suggestions: YouTubeShortSuggestions


def build_youtube_short_suggestions(
    title: str,
    channel: str,
    transcript_text: str = "",
    raw_tags: list[str] | None = None,
) -> YouTubeShortSuggestions:
    """Generate editable captions, descriptions, tags, and hashtags from Short metadata & transcript."""
    context_text = transcript_text.strip() or f"{title} by {channel}"
    detected_game = detect_game_title(context_text, title)
    terms = [w for w in re.findall(r"[A-Za-z0-9]{3,}", f"{title} {context_text}") if w.lower() not in {"shorts", "video", "youtube"}]
    seen_terms: list[str] = []
    for t in terms:
        if t.lower() not in {s.lower() for s in seen_terms}:
            seen_terms.append(t)

    primary_hook, alt_hooks = generate_clip_hooks(
        text=context_text,
        title=title,
        gaming_event="general_highlight",
        detected_game=detected_game,
        top_terms=seen_terms[:6],
    )
    social = generate_social_content(
        title=title,
        text=context_text,
        hook_text=primary_hook,
        gaming_event="general_highlight",
        detected_game=detected_game,
        category="engaging",
        top_terms=seen_terms[:6],
    )
    tag_list: list[str] = []
    for candidate in [*(raw_tags or []), *seen_terms[:8], detected_game or "", "YouTube Shorts", "Viral Shorts"]:
        cleaned = str(candidate).strip()
        if cleaned and cleaned.lower() not in {x.lower() for x in tag_list}:
            tag_list.append(cleaned)

    return YouTubeShortSuggestions(
        caption_headline=primary_hook,
        alternative_captions=alt_hooks[:5],
        description=social.youtube_description,
        tags=tag_list[:12],
        hashtags=social.hashtags[:10],
        engagement_question=social.engagement_question,
    )


def validate_youtube_url(raw_url: str) -> tuple[str, str]:
    """Validate that the URL is a valid YouTube video URL and return (normalized_url, video_key)."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Please paste a YouTube video link.")

    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or (parsed.hostname or "").lower() not in YOUTUBE_HOSTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a valid YouTube link (e.g. https://www.youtube.com/watch?v=... or https://youtu.be/...).",
        )

    host = (parsed.hostname or "").lower()
    video_key: str | None = None
    if "youtu.be" in host:
        part = parsed.path.strip("/").split("/")[0]
        if VIDEO_ID_RE.match(part):
            video_key = part
    else:
        qs = parse_qs(parsed.query)
        if qs.get("v") and VIDEO_ID_RE.match(qs["v"][0]):
            video_key = qs["v"][0]
        else:
            segs = [s for s in parsed.path.split("/") if s]
            if len(segs) >= 2 and segs[0] in {"shorts", "live", "embed", "v"} and VIDEO_ID_RE.match(segs[1]):
                video_key = segs[1]

    if not video_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Could not identify a YouTube video ID in this URL.",
        )

    normalized = f"https://www.youtube.com/watch?v={video_key}"
    return normalized, video_key


def validate_stream_source_url(raw_url: str) -> tuple[str, str, str]:
    """Validate a YouTube video, YouTube livestream replay, or authorized gaming stream replay URL."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Please paste a video or stream URL.")

    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in AUTHORIZED_STREAM_HOSTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Please enter a valid YouTube video/livestream URL or authorized public gaming stream "
                "VOD URL (YouTube, Twitch VOD/Clip, or Kick)."
            ),
        )

    if host in YOUTUBE_HOSTS:
        norm, key = validate_youtube_url(cleaned)
        return norm, key, "youtube"

    segs = [s for s in parsed.path.split("/") if s]
    if "twitch.tv" in host:
        if "videos" in segs:
            idx = segs.index("videos")
            if idx + 1 < len(segs) and segs[idx + 1].isdigit():
                return cleaned, f"twitch_{segs[idx + 1]}", "twitch"
        if "clip" in segs or host == "clips.twitch.tv":
            slug = segs[-1] if segs else ""
            if re.match(r"^[A-Za-z0-9_-]{6,80}$", slug):
                return cleaned, f"twitch_{slug[:16]}", "twitch"
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide a completed Twitch VOD (/videos/<id>) or Twitch Clip URL (active streams are not supported).",
        )

    if len(segs) >= 2:
        slug = re.sub(r"[^A-Za-z0-9_-]", "", segs[-1])[:16] or "vod"
        return cleaned, f"kick_{slug}", "kick"
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Could not identify a valid gaming stream recording ID in this URL.",
    )


def _classify_source_access_error(exc: Exception) -> HTTPException:
    """Return clear ToS-respectful access/restriction messages without attempting bypasses."""
    raw = str(exc)
    lowered = raw.lower()
    cleaned = raw.split("; please report this issue")[0].strip()

    if any(m in lowered for m in ("drm", "widevine", "fairplay", "protected")):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This stream is DRM-protected. Clipora respects copyright and access controls and cannot import DRM-protected media.",
        )
    if any(m in lowered for m in ("private video", "members-only", "join this channel", "sign in to confirm", "login required", "subscriber-only")):
        return HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This video or stream replay is restricted (private, members-only, or login-gated). Only publicly accessible authorized sources are supported.",
        )
    if any(m in lowered for m in ("copyright", "blocked in your country", "not available in your country", "unavailable")):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"This video is unavailable due to creator, regional, or copyright restrictions ({cleaned}).",
        )
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=f"Unable to read video metadata from this URL: {cleaned}",
    )


def fetch_youtube_metadata(raw_url: str, settings: Settings) -> YouTubeMetadata:
    """Inspect YouTube video, livestream replay, or authorized stream VOD metadata."""
    import yt_dlp

    normalized_url, video_key, platform = validate_stream_source_url(raw_url)
    ydl_opts: dict[str, object] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "extract_flat": False,
        "socket_timeout": 20,
    }
    if settings.ytdlp_proxy and settings.ytdlp_proxy.strip():
        ydl_opts["proxy"] = settings.ytdlp_proxy.strip()

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(normalized_url, download=False)
    except Exception as exc:
        raise _classify_source_access_error(exc) from exc

    if not info:
        raise HTTPException(status_code=422, detail="Could not retrieve metadata for this video.")

    min_dur = settings.min_video_duration_seconds
    max_dur = settings.max_youtube_duration_seconds

    if info.get("is_live"):
        raise HTTPException(
            status_code=422,
            detail=(
                "Active live streams are not supported until finished. "
                f"Please paste a completed video or livestream replay URL up to {format_duration_hms(max_dur)}."
            ),
        )

    duration = float(info.get("duration") or 0.0)
    if duration <= 0:
        raise HTTPException(status_code=422, detail="Could not determine the duration of this video or replay.")

    valid = min_dur <= duration <= max_dur
    msg = None
    if not valid:
        msg = (
            f"Video duration is {format_duration_hms(duration)} ({duration:.0f}s). "
            f"YouTube videos must be up to {format_duration_hms(max_dur)} (at least {format_duration_hms(min_dur)})."
        )

    height = info.get("height")
    res_label = f"{int(height)}p" if isinstance(height, (int, float)) and height > 0 else None
    views = info.get("view_count")

    return YouTubeMetadata(
        url=normalized_url,
        video_key=video_key,
        title=str(info.get("title") or f"Video {video_key}")[:120],
        channel=str(info.get("channel") or info.get("uploader") or platform.capitalize()),
        duration=duration,
        thumbnail_url=info.get("thumbnail"),
        valid_duration=valid,
        validation_message=msg,
        is_livestream_replay=bool(info.get("was_live", False)) or "/live/" in raw_url.lower(),
        source_platform=platform,
        resolution_label=res_label,
        view_count=int(views) if isinstance(views, (int, float)) else None,
    )


def download_youtube_video(
    normalized_url: str,
    video_id: str,
    settings: Settings,
    progress_callback: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[Path, VideoMetadata]:
    """Download a validated YouTube video as MP4 using yt-dlp + FFmpeg and probe metadata."""
    import yt_dlp

    raise_if_cancelled(cancel_event)
    settings.ensure_dirs()
    bins = resolve_media_binaries(settings)
    out_template = str(settings.uploads_dir / f"{video_id}.%(ext)s")
    target_mp4 = settings.uploads_dir / f"{video_id}.mp4"

    def _hook(d: dict) -> None:
        raise_if_cancelled(cancel_event)
        if progress_callback is None:
            return
        status_str = d.get("status")
        if status_str == "downloading":
            total = float(d.get("total_bytes") or d.get("total_bytes_estimate") or 0.0)
            downloaded = float(d.get("downloaded_bytes") or 0.0)
            if total > 0:
                pct = min(92.0, max(3.0, (downloaded / total) * 90.0))
                mb_done = downloaded / (1024 * 1024)
                mb_total = total / (1024 * 1024)
                progress_callback(pct, f"Downloading YouTube video: {mb_done:.1f} / {mb_total:.1f} MB")
            else:
                progress_callback(25.0, "Downloading YouTube video stream…")
        elif status_str == "finished":
            progress_callback(94.0, "Merging video and audio streams with FFmpeg…")

    ydl_opts: dict[str, object] = {
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/bestvideo[height<=1080]+bestaudio/best",
        "outtmpl": out_template,
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 25,
        "ffmpeg_location": str(Path(bins.ffmpeg).parent),
        "progress_hooks": [_hook],
    }
    if settings.ytdlp_proxy and settings.ytdlp_proxy.strip():
        ydl_opts["proxy"] = settings.ytdlp_proxy.strip()

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([normalized_url])

    if not target_mp4.exists():
        # Fallback if yt-dlp produced another container
        candidates = list(settings.uploads_dir.glob(f"{video_id}.*"))
        if not candidates:
            raise RuntimeError("YouTube download completed without producing a media file.")
        target_mp4 = candidates[0]

    metadata = probe_video(target_mp4, settings)
    poster_path = get_poster_path(settings, video_id)
    generate_thumbnail(
        target_mp4,
        poster_path,
        min(max(metadata.duration * 0.1, 1.0), metadata.duration * 0.5),
        settings,
    )
    if progress_callback:
        progress_callback(100.0, "YouTube video imported successfully")
    return target_mp4, metadata


def download_youtube_direct_high_quality(raw_url: str, settings: Settings) -> YouTubeDirectDownloadResult:
    """Download a YouTube Short or video directly as a high-quality MP4 without AI splitting or editing."""
    import yt_dlp

    normalized_url, video_key = validate_youtube_url(raw_url)
    settings.ensure_dirs()
    bins = resolve_media_binaries(settings)
    item_id = uuid.uuid4().hex[:14]
    out_template = str(settings.youtube_downloads_dir / f"{item_id}.%(ext)s")
    target_mp4 = settings.youtube_downloads_dir / f"{item_id}.mp4"

    base_opts: dict[str, object] = {
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 25,
        "ffmpeg_location": str(Path(bins.ffmpeg).parent),
    }
    if settings.ytdlp_proxy and settings.ytdlp_proxy.strip():
        base_opts["proxy"] = settings.ytdlp_proxy.strip()

    try:
        with yt_dlp.YoutubeDL({**base_opts, "skip_download": True, "extract_flat": False}) as ydl:
            info = ydl.extract_info(normalized_url, download=False)
    except Exception as exc:
        raise _classify_source_access_error(exc) from exc

    if not info:
        raise HTTPException(status_code=422, detail="Could not retrieve metadata for this YouTube link.")

    if info.get("is_live"):
        raise HTTPException(
            status_code=422,
            detail="Active live streams cannot be downloaded directly until the stream finishes.",
        )

    duration = float(info.get("duration") or 0.0)
    if duration > settings.max_youtube_duration_seconds:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Video duration is {format_duration_hms(duration)}. "
                f"Direct downloads must be up to {format_duration_hms(settings.max_youtube_duration_seconds)}."
            ),
        )

    dl_opts: dict[str, object] = {
        **base_opts,
        "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/bestvideo[height<=1080]+bestaudio/best",
        "outtmpl": out_template,
        "merge_output_format": "mp4",
    }
    try:
        with yt_dlp.YoutubeDL(dl_opts) as ydl:
            ydl.download([normalized_url])
    except Exception as exc:
        raise _classify_source_access_error(exc) from exc

    if not target_mp4.exists():
        candidates = [p for p in settings.youtube_downloads_dir.glob(f"{item_id}.*") if p.is_file()]
        if not candidates:
            raise HTTPException(status_code=422, detail="YouTube download completed without producing a video file.")
        src_file = candidates[0]
        if src_file.suffix.lower() != ".mp4":
            run_ffmpeg_command(
                [
                    "-y",
                    "-i",
                    str(src_file),
                    "-c:v",
                    "libx264",
                    "-preset",
                    "medium",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    str(target_mp4),
                ],
                settings=settings,
            )
            src_file.unlink(missing_ok=True)
        else:
            src_file.rename(target_mp4)

    try:
        metadata = probe_video(target_mp4, settings)
    except ValueError as exc:
        target_mp4.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail=f"Downloaded YouTube file is not a valid video: {exc}") from exc

    thumb_path = settings.thumbs_dir / f"yt_{item_id}.jpg"
    generate_thumbnail(
        target_mp4,
        thumb_path,
        min(max(metadata.duration * 0.15, 0.2), max(0.2, metadata.duration * 0.5)),
        settings,
    )

    raw_title = str(info.get("title") or f"YouTube Short {video_key}").strip()[:140]
    channel = str(info.get("channel") or info.get("uploader") or "YouTube Creator").strip()[:80]
    raw_tags = [str(t) for t in (info.get("tags") or []) if str(t).strip()][:8]
    raw_desc = str(info.get("description") or "").strip()[:300]
    suggestions = build_youtube_short_suggestions(
        title=raw_title or f"YouTube Short {video_key}",
        channel=channel,
        transcript_text=raw_desc,
        raw_tags=raw_tags,
    )
    safe_name = make_safe_filename(raw_title)
    download_name = f"{safe_name}_{video_key}_{metadata.height}p.mp4"

    return YouTubeDirectDownloadResult(
        item_id=item_id,
        normalized_url=normalized_url,
        video_key=video_key,
        title=raw_title or f"YouTube Short {video_key}",
        channel=channel,
        file_path=target_mp4,
        file_name=download_name,
        thumbnail_path=thumb_path,
        metadata=metadata,
        suggestions=suggestions,
    )
