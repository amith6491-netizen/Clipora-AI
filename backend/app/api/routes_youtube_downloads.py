import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse

from app.core.config import Settings
from app.core.database import DatabaseManager, utc_now
from app.models.schemas import (
    BrandingOverlay,
    CleanupRegion,
    SubtitleCue,
    YouTubeDirectDownloadIn,
    YouTubeDirectDownloadOut,
    YouTubeDirectRenderIn,
    YouTubeDirectUpdateIn,
    YouTubeShortSuggestions,
)
from app.services.audio_service import extract_wav_audio
from app.services.auth_service import get_optional_user
from app.services.render_service import make_safe_filename, render_youtube_short_custom
from app.services.transcription_service import build_subtitle_cues_from_segments, transcribe_audio_with_whisper
from app.services.youtube_service import (
    build_youtube_short_suggestions,
    download_youtube_direct_high_quality,
)

router = APIRouter(prefix="/api/youtube-downloads", tags=["youtube-downloads"])


def _serialize_youtube_download(doc: dict) -> YouTubeDirectDownloadOut:
    item_id = str(doc["_id"])
    rendered_name = doc.get("rendered_file_name")
    rendered_path = doc.get("rendered_file_path")
    has_rendered = bool(rendered_name and rendered_path and Path(rendered_path).exists())
    return YouTubeDirectDownloadOut(
        id=item_id,
        url=doc["url"],
        video_key=doc["video_key"],
        title=doc["title"],
        channel=doc["channel"],
        duration=float(doc["duration"]),
        width=int(doc["width"]),
        height=int(doc["height"]),
        file_name=doc["file_name"],
        file_size_bytes=int(doc["file_size_bytes"]),
        preview_url=f"/api/youtube-downloads/{item_id}/file",
        download_url=f"/api/youtube-downloads/{item_id}/file?download=true",
        thumbnail_url=f"/api/youtube-downloads/{item_id}/thumbnail",
        cleanup=CleanupRegion.model_validate(doc.get("cleanup") or {}),
        branding=BrandingOverlay.model_validate(doc.get("branding") or {}),
        suggestions=YouTubeShortSuggestions.model_validate(doc.get("suggestions") or {}),
        captions_enabled=bool(doc.get("captions_enabled", False)),
        subtitles=[SubtitleCue.model_validate(c) for c in (doc.get("subtitles") or [])],
        rendered_file_name=rendered_name if has_rendered else None,
        rendered_download_url=(
            f"/api/youtube-downloads/{item_id}/file?variant=custom&download=true" if has_rendered else None
        ),
        rendered_file_size_bytes=int(doc["rendered_file_size_bytes"]) if has_rendered and doc.get("rendered_file_size_bytes") else None,
        created_at=doc["created_at"],
    )


@router.get("", response_model=list[YouTubeDirectDownloadOut])
async def list_youtube_downloads(
    request: Request,
    current_user: dict | None = Depends(get_optional_user),
) -> list[YouTubeDirectDownloadOut]:
    db: DatabaseManager = request.app.state.db
    user_id = str(current_user["_id"]) if current_user else None
    docs = await db.list_youtube_downloads(user_id=user_id)
    return [_serialize_youtube_download(d) for d in docs]


@router.post("/download", response_model=YouTubeDirectDownloadOut, status_code=status.HTTP_201_CREATED)
async def fetch_youtube_direct_video(
    payload: YouTubeDirectDownloadIn,
    request: Request,
    current_user: dict | None = Depends(get_optional_user),
) -> YouTubeDirectDownloadOut:
    settings: Settings = request.app.state.settings
    db: DatabaseManager = request.app.state.db

    res = await asyncio.to_thread(download_youtube_direct_high_quality, payload.url, settings)
    user_id = str(current_user["_id"]) if current_user else None
    now = utc_now()
    duration = round(max(0.5, float(res.metadata.duration)), 3)

    doc = {
        "_id": res.item_id,
        "user_id": user_id,
        "url": res.normalized_url,
        "video_key": res.video_key,
        "title": res.title,
        "channel": res.channel,
        "duration": duration,
        "width": res.metadata.width,
        "height": res.metadata.height,
        "has_audio": res.metadata.has_audio,
        "file_name": res.file_name,
        "file_path": str(res.file_path),
        "thumbnail_path": str(res.thumbnail_path),
        "file_size_bytes": res.metadata.size_bytes,
        "cleanup": CleanupRegion().model_dump(),
        "branding": BrandingOverlay().model_dump(),
        "suggestions": res.suggestions.model_dump(),
        "captions_enabled": False,
        "subtitles": [],
        "created_at": now,
    }
    await db.insert_youtube_download(doc)
    return _serialize_youtube_download(doc)


@router.patch("/{item_id}", response_model=YouTubeDirectDownloadOut)
async def update_youtube_download_settings(
    item_id: str,
    payload: YouTubeDirectUpdateIn,
    request: Request,
) -> YouTubeDirectDownloadOut:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_youtube_download(item_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="YouTube download not found.")

    updates: dict = {}
    if payload.cleanup is not None:
        updates["cleanup"] = payload.cleanup.model_dump()
    if payload.branding is not None:
        updates["branding"] = payload.branding.model_dump()
    if payload.suggestions is not None:
        updates["suggestions"] = payload.suggestions.model_dump()
    if payload.captions_enabled is not None:
        updates["captions_enabled"] = payload.captions_enabled
    if payload.subtitles is not None:
        updates["subtitles"] = [c.model_dump() for c in payload.subtitles]

    if updates:
        updated = await db.update_youtube_download(item_id, updates)
        assert updated is not None
        return _serialize_youtube_download(updated)
    return _serialize_youtube_download(doc)


def _generate_suggestions_and_captions_sync(doc: dict, settings: Settings) -> tuple[dict, list[dict]]:
    src = Path(doc["file_path"])
    if not src.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video file no longer exists on disk.")

    duration = float(doc.get("duration", 15.0))
    cues_dump: list[dict] = list(doc.get("subtitles") or [])
    transcript_text = ""
    if bool(doc.get("has_audio", True)):
        wav_path = settings.audio_dir / f"yt_{doc['_id']}.wav"
        if not wav_path.exists():
            extract_wav_audio(src, wav_path, settings)
        segments, _ = transcribe_audio_with_whisper(
            wav_path,
            duration,
            settings,
            translate_to_english=settings.translate_to_english,
        )
        transcript_text = " ".join(s.text for s in segments).strip()
        cues = build_subtitle_cues_from_segments(
            segments=segments,
            clip_start=0.0,
            clip_end=duration,
            auto_emojis=True,
        )
        cues_dump = [c.model_dump() for c in cues]

    suggestions = build_youtube_short_suggestions(
        title=doc.get("title", ""),
        channel=doc.get("channel", ""),
        transcript_text=transcript_text,
    )
    return suggestions.model_dump(), cues_dump


@router.post("/{item_id}/suggest", response_model=YouTubeDirectDownloadOut)
async def generate_youtube_short_suggestions_endpoint(
    item_id: str,
    request: Request,
) -> YouTubeDirectDownloadOut:
    db: DatabaseManager = request.app.state.db
    settings: Settings = request.app.state.settings
    doc = await db.get_youtube_download(item_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="YouTube download not found.")

    suggestions_dump, cues_dump = await asyncio.to_thread(_generate_suggestions_and_captions_sync, doc, settings)
    updated = await db.update_youtube_download(
        item_id,
        {
            "suggestions": suggestions_dump,
            "subtitles": cues_dump,
            "captions_enabled": bool(cues_dump),
        },
    )
    assert updated is not None
    return _serialize_youtube_download(updated)


@router.post("/{item_id}/render", response_model=YouTubeDirectDownloadOut)
async def render_youtube_short_custom_endpoint(
    item_id: str,
    payload: YouTubeDirectRenderIn,
    request: Request,
) -> YouTubeDirectDownloadOut:
    db: DatabaseManager = request.app.state.db
    settings: Settings = request.app.state.settings
    doc = await db.get_youtube_download(item_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="YouTube download not found.")

    src = Path(doc["file_path"])
    if not src.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video file no longer exists on disk.")

    cleanup = payload.cleanup or CleanupRegion.model_validate(doc.get("cleanup") or {})
    branding = payload.branding or BrandingOverlay.model_validate(doc.get("branding") or {})
    suggestions = payload.suggestions or YouTubeShortSuggestions.model_validate(doc.get("suggestions") or {})
    captions_enabled = (
        payload.captions_enabled if payload.captions_enabled is not None else bool(doc.get("captions_enabled", False))
    )
    cues = [SubtitleCue.model_validate(c) for c in (doc.get("subtitles") or [])]

    safe_title = make_safe_filename(doc.get("title", "youtube_short"))
    brand_tag = make_safe_filename(branding.channel_name or branding.instagram_handle or "custom")
    out_file_name = f"{safe_title}_{brand_tag}_{doc.get('height', 1080)}p.mp4"
    out_path = settings.youtube_downloads_dir / f"{item_id}_custom.mp4"

    rendered_path, size_bytes = await asyncio.to_thread(
        render_youtube_short_custom,
        src,
        int(doc["width"]),
        int(doc["height"]),
        float(doc["duration"]),
        bool(doc.get("has_audio", True)),
        out_path,
        settings.subtitles_dir,
        item_id,
        cleanup,
        branding,
        cues,
        captions_enabled,
        suggestions.caption_headline,
        payload.burn_caption_headline,
        settings,
    )

    updated = await db.update_youtube_download(
        item_id,
        {
            "cleanup": cleanup.model_dump(),
            "branding": branding.model_dump(),
            "suggestions": suggestions.model_dump(),
            "captions_enabled": captions_enabled,
            "rendered_file_name": out_file_name,
            "rendered_file_path": str(rendered_path),
            "rendered_file_size_bytes": size_bytes,
        },
    )
    assert updated is not None
    return _serialize_youtube_download(updated)


@router.get("/{item_id}/file")
async def serve_youtube_download_file(
    item_id: str,
    request: Request,
    download: bool = Query(default=False),
    variant: str = Query(default="original"),
) -> FileResponse:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_youtube_download(item_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="YouTube download not found.")

    if variant == "custom" and doc.get("rendered_file_path"):
        file_path = Path(doc["rendered_file_path"])
        out_name = doc.get("rendered_file_name") or doc["file_name"]
    else:
        file_path = Path(doc["file_path"])
        out_name = doc["file_name"]

    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video file no longer exists on disk.")

    if download:
        return FileResponse(file_path, media_type="video/mp4", filename=out_name)
    return FileResponse(file_path, media_type="video/mp4")


@router.get("/{item_id}/thumbnail")
async def serve_youtube_download_thumbnail(item_id: str, request: Request) -> FileResponse:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_youtube_download(item_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="YouTube download not found.")

    thumb_path = Path(doc["thumbnail_path"])
    if not thumb_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail not found.")
    return FileResponse(thumb_path, media_type="image/jpeg")


@router.delete("/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_youtube_download(item_id: str, request: Request) -> None:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_youtube_download(item_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="YouTube download not found.")

    Path(doc["file_path"]).unlink(missing_ok=True)
    if doc.get("rendered_file_path"):
        Path(doc["rendered_file_path"]).unlink(missing_ok=True)
    Path(doc["thumbnail_path"]).unlink(missing_ok=True)
    await db.delete_youtube_download(item_id)
