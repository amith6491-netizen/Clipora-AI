import asyncio
import re
from typing import Literal
import uuid

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import FileResponse

from app.api import serialize_clip
from app.core.config import Settings
from app.core.database import DatabaseManager, utc_now
from app.models.schemas import (
    AspectRatio,
    ClipOut,
    ClipUpdateIn,
    CompositionMode,
    ExportPlatform,
    GamingEvent,
    MomentCategory,
    RenderRequestIn,
    RenderedVariant,
    SubtitleStyle,
    TranscriptSegment,
)
from app.services.audio_service import extract_wav_audio
from app.services.nlp_service import generate_clip_hooks, generate_social_content
from app.services.render_service import (
    build_variant_key,
    compute_render_signature,
    render_clip_mp4,
)
from app.services.storage_service import generate_thumbnail, get_source_video_path
from app.services.transcription_service import (
    build_subtitle_cues_from_segments,
    contains_non_latin_script,
    transcribe_audio_with_whisper,
)

router = APIRouter(tags=["clips"])


def _snapshot_version(doc: dict, label: str) -> dict:
    return {
        "version_id": uuid.uuid4().hex[:8],
        "label": label,
        "created_at": utc_now(),
        "trim_start": float(doc["trim_start"]),
        "trim_end": float(doc["trim_end"]),
        "aspect_ratio": doc.get("aspect_ratio", "9:16"),
        "composition_mode": doc.get("composition_mode", "smart_track"),
        "hook_text": doc.get("hook_text", ""),
        "hook_enabled": bool(doc.get("hook_enabled", True)),
        "captions_enabled": bool(doc.get("captions_enabled", True)),
        "subtitle_style": doc.get("subtitle_style", {}),
        "subtitles": doc.get("subtitles", []),
        "viral_score": float(doc.get("viral_score", doc.get("engagement_score", 0.0))),
    }


@router.get("/api/videos/{video_id}/clips", response_model=list[ClipOut])
async def list_video_clips(
    video_id: str,
    request: Request,
    category: MomentCategory | None = Query(default=None),
    gaming_event: GamingEvent | None = Query(default=None),
    sort_by: Literal["score", "viral_score", "timeline", "duration"] = Query(default="score"),
) -> list[ClipOut]:
    db: DatabaseManager = request.app.state.db
    video = await db.get_video(video_id)
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video project not found.")

    docs = await db.list_clips(video_id)
    if category is not None:
        docs = [d for d in docs if d.get("category") == category or category in d.get("secondary_categories", [])]
    if gaming_event is not None:
        docs = [
            d
            for d in docs
            if d.get("gaming_event") == gaming_event or gaming_event in d.get("secondary_events", [])
        ]

    if sort_by == "timeline":
        docs.sort(key=lambda d: float(d["trim_start"]))
    elif sort_by == "duration":
        docs.sort(key=lambda d: float(d["duration"]), reverse=True)
    else:
        docs.sort(key=lambda d: float(d.get("viral_score", d["engagement_score"])), reverse=True)

    return [serialize_clip(d) for d in docs]


@router.get("/api/clips/{clip_id}", response_model=ClipOut)
async def get_clip(clip_id: str, request: Request) -> ClipOut:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")
    return serialize_clip(doc)


@router.patch("/api/clips/{clip_id}", response_model=ClipOut)
async def update_clip(clip_id: str, payload: ClipUpdateIn, request: Request) -> ClipOut:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")

    video = await db.get_video(doc["video_id"])
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent video project not found.")

    video_duration = float(video["duration"])
    new_start = float(payload.trim_start) if payload.trim_start is not None else float(doc["trim_start"])
    new_end = float(payload.trim_end) if payload.trim_end is not None else float(doc["trim_end"])

    if new_start < 0.0 or new_end > video_duration:
        raise HTTPException(
            status_code=422,
            detail=f"Trim range [{new_start:.2f}s, {new_end:.2f}s] must lie within video duration (0s – {video_duration:.2f}s).",
        )
    if new_end <= new_start:
        raise HTTPException(
            status_code=422,
            detail="Trim end time must be greater than trim start time.",
        )

    is_full_video = video.get("source_type") == "instagram"
    configured_max = float(video.get("max_clip_duration_seconds") or 60.0)
    min_dur = min(1.0, video_duration) if is_full_video else 3.0
    max_dur = max(65.0, configured_max + 5.0, video_duration if is_full_video else 65.0)
    new_dur = round(new_end - new_start, 3)
    if new_dur < min_dur or new_dur > max_dur:
        raise HTTPException(
            status_code=422,
            detail=f"Clip duration after trimming must be between {min_dur:.1f} and {max_dur:.1f} seconds.",
        )

    updates: dict = {
        "trim_start": round(new_start, 3),
        "trim_end": round(new_end, 3),
        "duration": new_dur,
    }
    if payload.title is not None:
        updates["title"] = payload.title.strip()
    if payload.aspect_ratio is not None:
        updates["aspect_ratio"] = payload.aspect_ratio
    if payload.composition_mode is not None:
        updates["composition_mode"] = payload.composition_mode
    if payload.export_platform is not None:
        updates["export_platform"] = payload.export_platform
    if payload.hook_text is not None:
        updates["hook_text"] = payload.hook_text.strip()
    if payload.hook_enabled is not None:
        updates["hook_enabled"] = payload.hook_enabled
    if payload.hook_duration_seconds is not None:
        updates["hook_duration_seconds"] = round(float(payload.hook_duration_seconds), 2)
    if payload.captions_enabled is not None:
        updates["captions_enabled"] = payload.captions_enabled
    if payload.subtitle_style is not None:
        updates["subtitle_style"] = payload.subtitle_style.model_dump()
    if payload.subtitles is not None:
        updates["subtitles"] = [c.model_dump() for c in payload.subtitles]

    if payload.save_version:
        existing_versions = list(doc.get("versions") or [])
        label = (payload.version_label or "").strip() or f"Edit v{len(existing_versions) + 1}"
        # Snapshot the new target state into version history for clean side-by-side comparison
        snap_src = {**doc, **updates}
        existing_versions.append(_snapshot_version(snap_src, label))
        updates["versions"] = existing_versions[-8:]

    updated = await db.update_clip(clip_id, updates)
    assert updated is not None
    return serialize_clip(updated)


def _transcribe_video_on_demand(
    video: dict,
    settings: Settings,
) -> tuple[list[dict], str]:
    """Extract WAV and run Faster-Whisper on demand for videos imported without pre-analysis."""
    source_path = get_source_video_path(settings, video["_id"], video["format_ext"])
    if not source_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source video file missing.")
    wav_path = settings.audio_dir / f"{video['_id']}.wav"
    if not wav_path.exists():
        extract_wav_audio(source_path, wav_path, settings)
    translate_to_en = bool(video.get("translate_to_english", settings.translate_to_english))
    segments, language = transcribe_audio_with_whisper(
        wav_path,
        float(video["duration"]),
        settings,
        translate_to_english=translate_to_en,
    )
    return [s.model_dump() for s in segments], language


@router.post("/api/clips/{clip_id}/auto-captions", response_model=ClipOut)
async def regenerate_auto_captions(clip_id: str, request: Request) -> ClipOut:
    db: DatabaseManager = request.app.state.db
    settings: Settings = request.app.state.settings
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")

    video = await db.get_video(doc["video_id"])
    artifacts = await db.get_analysis_artifacts(doc["video_id"])
    raw_segments = artifacts.get("segments") if artifacts else None
    should_translate = bool((video or {}).get("translate_to_english", settings.translate_to_english))
    stale_non_english = bool(
        should_translate
        and raw_segments
        and not (artifacts or {}).get("translated_to_english", False)
        and (
            (artifacts or {}).get("language", "en") not in ("en", "")
            or any(contains_non_latin_script(str(s.get("text", ""))) for s in raw_segments)
        )
    )
    if not raw_segments or stale_non_english:
        if not video:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent video project not found.")
        if not video.get("has_audio", True):
            raise HTTPException(
                status_code=422,
                detail="This video has no audio track to generate captions from.",
            )
        raw_segments, language = await asyncio.to_thread(_transcribe_video_on_demand, video, settings)
        await db.save_analysis_artifacts(
            doc["video_id"],
            {
                "language": language,
                "translated_to_english": should_translate,
                "segments": raw_segments,
                "scenes": (artifacts or {}).get("scenes", []),
            },
        )
        if not raw_segments:
            raise HTTPException(
                status_code=422,
                detail="No spoken dialogue was detected in this video for auto-captions.",
            )

    style_obj = SubtitleStyle.model_validate(doc.get("subtitle_style", {}))
    segments = [TranscriptSegment.model_validate(s) for s in raw_segments]
    cues = build_subtitle_cues_from_segments(
        segments=segments,
        clip_start=float(doc["trim_start"]),
        clip_end=float(doc["trim_end"]),
        gaming_event=doc.get("gaming_event"),
        auto_emojis=style_obj.auto_emojis,
    )
    updated = await db.update_clip(
        clip_id,
        {
            "captions_enabled": True,
            "subtitles": [c.model_dump() for c in cues],
        },
    )
    assert updated is not None
    return serialize_clip(updated)


@router.post("/api/clips/{clip_id}/hooks", response_model=ClipOut)
async def regenerate_clip_hooks(clip_id: str, request: Request) -> ClipOut:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")

    tokens = [w for w in re.findall(r"[a-zA-Z0-9']+", doc.get("transcript_text", "").lower()) if len(w) > 3]
    primary_hook, alt_hooks = generate_clip_hooks(
        text=doc.get("transcript_text", ""),
        title=doc.get("title", ""),
        gaming_event=doc.get("gaming_event", "general_highlight"),
        detected_game=doc.get("detected_game"),
        top_terms=tokens[:5],
    )
    existing = list(doc.get("alternative_hooks") or [])
    merged = []
    for h in [primary_hook, *alt_hooks, *existing]:
        if h and h not in merged:
            merged.append(h)

    explanation = dict(doc.get("explanation") or {})
    explanation["suggested_hook"] = primary_hook
    updated = await db.update_clip(
        clip_id,
        {
            "hook_text": primary_hook,
            "alternative_hooks": merged[:6],
            "explanation": explanation,
        },
    )
    assert updated is not None
    return serialize_clip(updated)


@router.post("/api/clips/{clip_id}/social-content", response_model=ClipOut)
async def regenerate_clip_social_content(clip_id: str, request: Request) -> ClipOut:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")

    tokens = [w for w in re.findall(r"[a-zA-Z0-9']+", doc.get("transcript_text", "").lower()) if len(w) > 3]
    social = generate_social_content(
        title=doc.get("title", ""),
        text=doc.get("transcript_text", ""),
        hook_text=doc.get("hook_text") or doc.get("title", ""),
        gaming_event=doc.get("gaming_event", "general_highlight"),
        detected_game=doc.get("detected_game"),
        category=doc.get("category", "engaging"),
        top_terms=tokens[:5],
    )
    updated = await db.update_clip(clip_id, {"social_content": social.model_dump()})
    assert updated is not None
    return serialize_clip(updated)


def _compute_replacement_candidate_sync(
    video: dict,
    doc: dict,
    sibling_docs: list[dict],
    raw_segments: list[dict],
    settings: Settings,
):
    from app.services.audio_service import analyze_audio_dynamics
    from app.services.ranking_service import pick_replacement_candidate
    from app.services.scene_service import detect_scenes_and_visual_dynamics

    source_path = get_source_video_path(settings, video["_id"], video["format_ext"])
    if not source_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source video file missing.")

    wav_path = settings.audio_dir / f"{video['_id']}.wav"
    audio_profile = None
    if bool(video.get("has_audio", True)):
        if not wav_path.exists():
            extract_wav_audio(source_path, wav_path, settings)
        if wav_path.exists():
            audio_profile = analyze_audio_dynamics(wav_path)

    visual_profile = detect_scenes_and_visual_dynamics(source_path, float(video["duration"]))
    segments = [TranscriptSegment.model_validate(s) for s in raw_segments]
    existing_spans = [(float(d["trim_start"]), float(d["trim_end"])) for d in sibling_docs]
    current_span = (float(doc["trim_start"]), float(doc["trim_end"]))

    cand = pick_replacement_candidate(
        segments=segments,
        audio_profile=audio_profile,
        visual_profile=visual_profile,
        video_duration=float(video["duration"]),
        settings=settings,
        existing_spans=existing_spans,
        current_span=current_span,
        project_title=video.get("title", ""),
        min_clip_duration=video.get("min_clip_duration_seconds"),
        max_clip_duration=video.get("max_clip_duration_seconds"),
    )
    return cand, segments, source_path


@router.post("/api/clips/{clip_id}/regenerate", response_model=ClipOut)
async def regenerate_individual_clip(clip_id: str, request: Request) -> ClipOut:
    db: DatabaseManager = request.app.state.db
    settings: Settings = request.app.state.settings
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")
    video = await db.get_video(doc["video_id"])
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent video project not found.")

    artifacts = await db.get_analysis_artifacts(doc["video_id"])
    raw_segments = (artifacts or {}).get("segments", [])
    sibling_docs = await db.list_clips(doc["video_id"])

    cand, segments, source_path = await asyncio.to_thread(
        _compute_replacement_candidate_sync,
        video,
        doc,
        sibling_docs,
        raw_segments,
        settings,
    )
    if cand is None:
        raise HTTPException(status_code=422, detail="Could not find another alternative clip window in this video.")

    versions = list(doc.get("versions") or [])
    if not versions:
        versions.append(_snapshot_version(doc, "Previous Version"))
    else:
        versions.append(_snapshot_version(doc, f"Before Regen v{len(versions) + 1}"))

    style_obj = SubtitleStyle.model_validate(doc.get("subtitle_style", {}))
    cues = build_subtitle_cues_from_segments(
        segments=segments,
        clip_start=cand.start,
        clip_end=cand.end,
        gaming_event=cand.gaming_event,
        auto_emojis=style_obj.auto_emojis,
    )
    cues_dump = [c.model_dump() for c in cues]

    thumb_path = settings.thumbs_dir / f"{doc['video_id']}_{clip_id}.jpg"
    await asyncio.to_thread(
        generate_thumbnail,
        source_path,
        thumb_path,
        min(cand.end - 0.2, cand.start + min(2.0, cand.duration * 0.25)),
        settings,
    )

    new_state = {
        "title": cand.title,
        "category": cand.category,
        "secondary_categories": cand.secondary_categories,
        "gaming_event": cand.gaming_event,
        "secondary_events": cand.secondary_events or [],
        "detected_game": cand.detected_game,
        "engagement_score": cand.engagement_score,
        "viral_score": cand.viral_score,
        "score_breakdown": cand.score_breakdown.model_dump(),
        "ai_reason": cand.ai_reason,
        "explanation": cand.explanation.model_dump() if cand.explanation else {},
        "hook_text": cand.hook_text,
        "alternative_hooks": cand.alternative_hooks or [],
        "transcript_text": cand.text,
        "original_start": cand.start,
        "original_end": cand.end,
        "trim_start": cand.start,
        "trim_end": cand.end,
        "duration": cand.duration,
        "preferred_crop_x_ratio": cand.preferred_crop_x_ratio,
        "facecam_box": cand.facecam_box.model_dump() if cand.facecam_box else doc.get("facecam_box", {}),
        "audio_signals": cand.audio_signals.model_dump() if cand.audio_signals else {},
        "social_content": cand.social_content.model_dump() if cand.social_content else {},
        "subtitles": cues_dump,
        "captions_enabled": True,
    }
    versions.append(_snapshot_version({**doc, **new_state}, f"Regenerated v{len(versions) + 1}"))
    new_state["versions"] = versions[-8:]

    updated = await db.update_clip(clip_id, new_state)
    assert updated is not None
    return serialize_clip(updated)


@router.post("/api/clips/{clip_id}/versions/{version_id}/restore", response_model=ClipOut)
async def restore_clip_version(clip_id: str, version_id: str, request: Request) -> ClipOut:
    db: DatabaseManager = request.app.state.db
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")

    versions = list(doc.get("versions") or [])
    target = next((v for v in versions if v.get("version_id") == version_id), None)
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Saved clip version not found.")

    versions.append(_snapshot_version(doc, f"Backup before {target.get('label', 'restore')}"))
    new_start = float(target["trim_start"])
    new_end = float(target["trim_end"])
    updated = await db.update_clip(
        clip_id,
        {
            "trim_start": new_start,
            "trim_end": new_end,
            "duration": round(max(0.5, new_end - new_start), 3),
            "aspect_ratio": target.get("aspect_ratio", doc.get("aspect_ratio", "9:16")),
            "composition_mode": target.get("composition_mode", doc.get("composition_mode", "smart_track")),
            "hook_text": target.get("hook_text", doc.get("hook_text", "")),
            "hook_enabled": bool(target.get("hook_enabled", True)),
            "captions_enabled": bool(target.get("captions_enabled", True)),
            "subtitle_style": target.get("subtitle_style", doc.get("subtitle_style", {})),
            "subtitles": target.get("subtitles", doc.get("subtitles", [])),
            "versions": versions[-8:],
        },
    )
    assert updated is not None
    return serialize_clip(updated)


@router.post("/api/clips/{clip_id}/render", response_model=ClipOut)
async def render_clip_endpoint(
    clip_id: str,
    payload: RenderRequestIn,
    request: Request,
) -> ClipOut:
    db: DatabaseManager = request.app.state.db
    settings: Settings = request.app.state.settings
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")
    video = await db.get_video(doc["video_id"])
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent video project not found.")

    source_path = get_source_video_path(settings, video["_id"], video["format_ext"])
    if not source_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source video file missing.")

    target_ar = payload.aspect_ratio or doc.get("aspect_ratio", "9:16")
    out_path, sig, size_bytes = await asyncio.to_thread(
        render_clip_mp4,
        source_path,
        int(video["width"]),
        int(video["height"]),
        bool(video.get("has_audio", True)),
        doc,
        payload.quality,
        target_ar,
        settings,
        None,
        payload.export_platform,
        payload.composition_mode,
        payload.captions_enabled,
        payload.hook_enabled,
    )
    v_key = build_variant_key(payload.quality, target_ar)
    variant = RenderedVariant(
        quality=payload.quality,
        aspect_ratio=target_ar,
        file_name=out_path.name,
        file_size_bytes=size_bytes,
        rendered_at=utc_now(),
        signature=sig,
    ).model_dump()
    updated = await db.update_clip(clip_id, {f"rendered_variants.{v_key}": variant})
    assert updated is not None
    return serialize_clip(updated)


@router.get("/api/clips/{clip_id}/thumbnail")
async def get_clip_thumbnail(clip_id: str, request: Request) -> FileResponse:
    db: DatabaseManager = request.app.state.db
    settings: Settings = request.app.state.settings
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")

    thumb = settings.thumbs_dir / f"{doc['video_id']}_{clip_id}.jpg"
    if not thumb.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip thumbnail not found.")
    return FileResponse(thumb, media_type="image/jpeg")


@router.get("/api/clips/{clip_id}/preview")
async def stream_clip_preview(clip_id: str, request: Request) -> FileResponse:
    """Stream an MP4 preview matching the clip's current trim & aspect ratio (rendered on demand if stale)."""
    db: DatabaseManager = request.app.state.db
    settings: Settings = request.app.state.settings
    doc = await db.get_clip(clip_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Clip not found.")
    video = await db.get_video(doc["video_id"])
    if not video:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent video project not found.")

    aspect_ratio = doc.get("aspect_ratio", "9:16")
    quality = "720p"
    sig = compute_render_signature(doc, quality, aspect_ratio)
    expected_name = f"{doc['video_id']}_{clip_id}_{aspect_ratio.replace(':', 'x')}_{quality}_{sig}.mp4"
    rendered_path = settings.renders_dir / expected_name

    if not rendered_path.exists():
        source_path = get_source_video_path(settings, video["_id"], video["format_ext"])
        if not source_path.exists():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source video file missing.")
        rendered_path, sig, size_bytes = await asyncio.to_thread(
            render_clip_mp4,
            source_path,
            int(video["width"]),
            int(video["height"]),
            bool(video.get("has_audio", True)),
            doc,
            quality,
            aspect_ratio,
            settings,
        )
        v_key = build_variant_key(quality, aspect_ratio)
        variant = RenderedVariant(
            quality=quality,
            aspect_ratio=aspect_ratio,
            file_name=rendered_path.name,
            file_size_bytes=size_bytes,
            rendered_at=utc_now(),
            signature=sig,
        ).model_dump()
        await db.update_clip(clip_id, {f"rendered_variants.{v_key}": variant})

    return FileResponse(rendered_path, media_type="video/mp4")
