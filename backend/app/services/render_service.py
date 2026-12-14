from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import threading
from typing import Any
import zipfile

from app.core.config import Settings
from app.core.media_tools import run_ffmpeg_command
from app.models.schemas import (
    AspectRatio,
    CompositionMode,
    ExportPlatform,
    ExportQuality,
    SubtitleCue,
    SubtitleStyle,
)
from app.services.transcription_service import suggest_cue_emoji

RESOLUTION_MAP: dict[tuple[AspectRatio, ExportQuality], tuple[int, int]] = {
    ("9:16", "720p"): (720, 1280),
    ("9:16", "1080p"): (1080, 1920),
    ("16:9", "720p"): (1280, 720),
    ("16:9", "1080p"): (1920, 1080),
    ("1:1", "720p"): (720, 720),
    ("1:1", "1080p"): (1080, 1080),
}

IMPORTANT_HIGHLIGHT_WORDS = {
    "wait", "crazy", "insane", "what", "how", "clutch", "boom", "explosion", "police",
    "crash", "secret", "never", "always", "impossible", "bro", "omg", "killed", "escaped",
    "win", "victory", "gta", "minecraft", "free", "fire", "diamond", "lost", "mistake",
}


def hex_to_ass_color(hex_color: str, opacity: float = 1.0) -> str:
    """Convert #RRGGBB + opacity [0..1] to ASS &HAABBGGRR format (00=opaque, FF=transparent)."""
    clean = hex_color.lstrip("#")
    if len(clean) != 6:
        clean = "FFFFFF"
    rr = clean[0:2].upper()
    gg = clean[2:4].upper()
    bb = clean[4:6].upper()
    alpha = int(round((1.0 - max(0.0, min(1.0, opacity))) * 255.0))
    return f"&H{alpha:02X}{bb}{gg}{rr}"


def _format_ass_timestamp(seconds: float) -> str:
    sec = max(0.0, seconds)
    hrs = int(sec // 3600)
    mins = int((sec % 3600) // 60)
    rem = sec % 60
    whole_secs = int(rem)
    centis = int(round((rem - whole_secs) * 100))
    if centis >= 100:
        whole_secs += 1
        centis -= 100
    return f"{hrs}:{mins:02d}:{whole_secs:02d}.{centis:02d}"


def _hex_to_ass_bgr(hex_color: str) -> str:
    clean = hex_color.lstrip("#")
    if len(clean) != 6:
        clean = "FFFFFF"
    rr, gg, bb = clean[0:2].upper(), clean[2:4].upper(), clean[4:6].upper()
    return f"&H{bb}{gg}{rr}&"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def _format_animated_cue_ass(
    cue: SubtitleCue,
    style: SubtitleStyle,
    cue_abs_start: float,
    gaming_event: str | None = None,
) -> str:
    """Format cue text with ASS animation tags, word-level highlighting, keyword emphasis & emojis."""
    display_text = cue.text.upper() if style.uppercase else cue.text
    if style.auto_emojis and not any(ord(ch) > 0x2600 for ch in display_text):
        emoji = suggest_cue_emoji(cue.text, gaming_event)
        if emoji:
            display_text = f"{display_text} {emoji}"

    prefix_tags = ""
    if style.animation == "fade_slide":
        prefix_tags = r"{\fad(140,110)}"
    elif style.animation == "pop_bounce":
        prefix_tags = r"{\fscx92\fscy92\t(0,110,\fscx104\fscy104)\t(110,200,\fscx100\fscy100)}"

    if style.animation == "none" or not cue.words:
        return f"{prefix_tags}{_escape_ass_text(display_text)}"

    primary_bgr = _hex_to_ass_bgr(style.text_color)
    highlight_bgr = _hex_to_ass_bgr(style.highlight_color)
    accent_bgr = _hex_to_ass_bgr(style.accent_color)

    if style.animation == "karaoke_fill":
        parts: list[str] = [prefix_tags] if prefix_tags else []
        for w in cue.words:
            centis = max(12, int(round(max(0.12, w.end - w.start) * 100)))
            word_txt = w.word.upper() if style.uppercase else w.word
            parts.append(f"{{\\kf{centis}}}{_escape_ass_text(word_txt)} ")
        return "".join(parts).strip()

    # word_highlight / pop_bounce: highlight each spoken word in real time + emphasize keywords
    parts = [prefix_tags] if prefix_tags else []
    for w in cue.words:
        t1 = max(0, int(round((w.start - cue_abs_start) * 1000)))
        t2 = max(t1 + 60, int(round((w.end - cue_abs_start) * 1000)))
        word_raw = w.word.strip()
        word_txt = word_raw.upper() if style.uppercase else word_raw
        clean_tok = "".join(ch for ch in word_raw.lower() if ch.isalnum())
        is_key = style.keyword_highlight and (
            clean_tok in IMPORTANT_HIGHLIGHT_WORDS or len(clean_tok) >= 7 or word_raw.endswith(("!", "?"))
        )
        base_col = accent_bgr if is_key else primary_bgr
        scale_in = r"\fscx110\fscy110" if style.animation == "pop_bounce" or is_key else r"\fscx104\fscy104"
        tag = (
            f"{{\\1c{base_col}"
            f"\\t({t1},{t1 + 20},\\1c{highlight_bgr}{scale_in})"
            f"\\t({t2},{t2 + 30},\\1c{base_col}\\fscx100\\fscy100)}}"
        )
        parts.append(f"{tag}{_escape_ass_text(word_txt)} ")

    # Append trailing suggested emoji cleanly if not already present
    if style.auto_emojis:
        emoji = suggest_cue_emoji(cue.text, gaming_event)
        if emoji and emoji not in cue.text:
            parts.append(f"{{\\1c{primary_bgr}}}{emoji}")

    return "".join(parts).strip()


def generate_ass_subtitle_file(
    cues: list[SubtitleCue],
    style: SubtitleStyle,
    trim_start: float,
    trim_end: float,
    target_width: int,
    target_height: int,
    output_ass_path: Path,
    hook_text: str = "",
    hook_enabled: bool = False,
    hook_duration_seconds: float = 3.0,
    export_platform: ExportPlatform = "youtube_shorts",
    gaming_event: str | None = None,
) -> Path:
    """Build an Advanced SubStation Alpha (.ass) subtitle + hook file calibrated to canvas & platform."""
    scale_factor = target_height / 1280.0
    font_size = max(18, int(round(style.font_size * scale_factor * (1.15 if target_width >= target_height else 1.32))))
    hook_font_size = max(24, int(round(36 * scale_factor * (1.05 if target_width >= target_height else 1.25))))
    safe_font = "".join(ch for ch in (style.font_family or "Arial") if ch.isalnum() or ch in (" ", "-", "_")).strip() or "Arial"

    alignment = {"bottom": 2, "center": 5, "top": 8}[style.position]
    if style.position == "bottom":
        bottom_ratio = 0.17 if (target_height > target_width and export_platform in ("tiktok", "instagram_reels")) else (
            0.14 if target_height > target_width else 0.09
        )
        margin_v = int(round(target_height * bottom_ratio))
    else:
        margin_v = int(round(target_height * 0.09))
    margin_lr = int(round(target_width * 0.08))

    boxed_presets = {"neon_box", "neon_gaming", "bold_pop", "gaming_viral", "professional_creator"}
    use_box = style.preset in boxed_presets and style.background_opacity > 0.05
    border_style = 3 if use_box else 1
    outline_px = 4 if style.preset in {"gaming_viral", "bold_yellow", "bold_pop"} else (3 if style.preset != "minimal_clean" else 2)
    shadow_px = 2 if not use_box else 0

    primary_col = hex_to_ass_color(style.text_color, 1.0)
    secondary_col = hex_to_ass_color(style.highlight_color, 1.0)
    outline_col = hex_to_ass_color(style.outline_color, 0.95)
    back_col = hex_to_ass_color(
        style.background_color if use_box else style.outline_color,
        style.background_opacity if use_box else 0.55,
    )
    bold_flag = -1 if style.preset in {"gaming_viral", "neon_gaming", "bold_yellow", "professional_creator", "bold_pop", "neon_box"} else 0

    hook_primary = hex_to_ass_color("#FFFFFF", 1.0)
    hook_outline = hex_to_ass_color("#000000", 0.95)
    hook_back = hex_to_ass_color("#111827", 0.88)
    hook_margin_v = int(round(target_height * (0.11 if export_platform in ("tiktok", "instagram_reels") else 0.08)))

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {target_width}",
        f"PlayResY: {target_height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{safe_font},{font_size},{primary_col},{secondary_col},{outline_col},{back_col},"
        f"{bold_flag},0,0,0,100,100,0,0,{border_style},{outline_px},{shadow_px},{alignment},{margin_lr},{margin_lr},{margin_v},1",
        f"Style: HookBanner,{safe_font},{hook_font_size},{hook_primary},{secondary_col},{hook_outline},{hook_back},"
        f"-1,0,0,0,100,100,0,0,3,3,0,8,{margin_lr},{margin_lr},{hook_margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    clip_duration = max(0.2, trim_end - trim_start)
    if hook_enabled and hook_text.strip():
        hook_end = min(clip_duration, max(1.2, hook_duration_seconds))
        lines.append(
            f"Dialogue: 1,0:00:00.00,{_format_ass_timestamp(hook_end)},HookBanner,,0,0,0,,"
            f"{{\\fad(120,250)}}{_escape_ass_text(hook_text.strip())}"
        )

    for cue in cues:
        if cue.end <= trim_start or cue.start >= trim_end:
            continue
        rel_start = max(0.0, cue.start - trim_start)
        rel_end = min(clip_duration, cue.end - trim_start)
        if rel_end - rel_start < 0.12:
            continue
        formatted_txt = _format_animated_cue_ass(cue, style, cue.start, gaming_event)
        lines.append(
            f"Dialogue: 0,{_format_ass_timestamp(rel_start)},{_format_ass_timestamp(rel_end)},Default,,0,0,0,,{formatted_txt}"
        )

    output_ass_path.parent.mkdir(parents=True, exist_ok=True)
    output_ass_path.write_text("\n".join(lines), encoding="utf-8")
    return output_ass_path


def compute_render_signature(
    clip_doc: dict[str, Any],
    quality: ExportQuality,
    aspect_ratio: AspectRatio,
    export_platform: ExportPlatform | None = None,
    composition_mode: CompositionMode | None = None,
    captions_enabled: bool | None = None,
    hook_enabled: bool | None = None,
) -> str:
    payload = {
        "trim_start": round(float(clip_doc["trim_start"]), 3),
        "trim_end": round(float(clip_doc["trim_end"]), 3),
        "quality": quality,
        "aspect_ratio": aspect_ratio,
        "export_platform": export_platform or clip_doc.get("export_platform", "youtube_shorts"),
        "composition_mode": composition_mode or clip_doc.get("composition_mode", "smart_track"),
        "facecam_box": clip_doc.get("facecam_box", {}),
        "captions_enabled": bool(clip_doc.get("captions_enabled", True)) if captions_enabled is None else captions_enabled,
        "hook_enabled": bool(clip_doc.get("hook_enabled", True)) if hook_enabled is None else hook_enabled,
        "hook_text": clip_doc.get("hook_text", ""),
        "hook_duration_seconds": float(clip_doc.get("hook_duration_seconds", 3.0)),
        "subtitle_style": clip_doc.get("subtitle_style", {}),
        "subtitles": clip_doc.get("subtitles", []),
    }
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def build_crop_scale_filter(
    src_width: int,
    src_height: int,
    target_width: int,
    target_height: int,
    crop_x_ratio: float = 0.5,
    composition_mode: CompositionMode = "smart_track",
    facecam_box: dict[str, Any] | None = None,
) -> str:
    """Construct exact FFmpeg crop+scale filter supporting smart action tracking or facecam+gameplay split."""
    if (
        composition_mode == "gameplay_facecam"
        and target_height > target_width
        and facecam_box
        and facecam_box.get("detected")
    ):
        cam_h = int(round(target_height * 0.34))
        cam_h -= cam_h % 2
        game_h = target_height - cam_h

        fx = float(facecam_box.get("x", 0.0))
        fy = float(facecam_box.get("y", 0.0))
        fw = max(0.15, float(facecam_box.get("width", 0.25)))
        fh = max(0.15, float(facecam_box.get("height", 0.25)))
        c_w = max(4, int(round(fw * src_width)) - (int(round(fw * src_width)) % 2))
        c_h = max(4, int(round(fh * src_height)) - (int(round(fh * src_height)) % 2))
        c_x = max(0, min(src_width - c_w, int(round(fx * src_width))))
        c_y = max(0, min(src_height - c_h, int(round(fy * src_height))))

        top_filter = (
            f"crop={c_w}:{c_h}:{c_x}:{c_y},"
            f"scale={target_width}:{cam_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={target_width}:{cam_h}"
        )
        bot_filter = build_crop_scale_filter(
            src_width=src_width,
            src_height=src_height,
            target_width=target_width,
            target_height=game_h,
            crop_x_ratio=crop_x_ratio,
            composition_mode="gameplay_only",
            facecam_box=facecam_box,
        )
        return f"split=2[fg_cam][fg_game];[fg_cam]{top_filter}[top];[fg_game]{bot_filter}[bot];[top][bot]vstack=inputs=2,setsar=1"

    effective_x = crop_x_ratio
    if composition_mode == "gameplay_only" and facecam_box and facecam_box.get("detected"):
        # Nudge horizontal crop slightly away from detected corner facecam so gameplay isn't occluded
        cam_cx = float(facecam_box.get("x", 0.0)) + float(facecam_box.get("width", 0.25)) * 0.5
        if cam_cx < 0.35 and effective_x < 0.45:
            effective_x = 0.52
        elif cam_cx > 0.65 and effective_x > 0.55:
            effective_x = 0.48

    src_ar = src_width / max(1, src_height)
    tgt_ar = target_width / max(1, target_height)

    if abs(src_ar - tgt_ar) < 0.01:
        return f"scale={target_width}:{target_height}:flags=lanczos,setsar=1"

    if src_ar > tgt_ar:
        crop_h = src_height - (src_height % 2)
        crop_w = int(round(crop_h * tgt_ar))
        crop_w -= crop_w % 2
        crop_w = max(2, min(src_width - (src_width % 2), crop_w))
        max_x = max(0, src_width - crop_w)
        desired_x = int(round(effective_x * src_width - crop_w * 0.5))
        crop_x = max(0, min(max_x, desired_x))
        crop_y = max(0, (src_height - crop_h) // 2)
    else:
        crop_w = src_width - (src_width % 2)
        crop_h = int(round(crop_w / tgt_ar))
        crop_h -= crop_h % 2
        crop_h = max(2, min(src_height - (src_height % 2), crop_h))
        crop_x = max(0, (src_width - crop_w) // 2)
        crop_y = max(0, (src_height - crop_h) // 2)

    return f"crop={crop_w}:{crop_h}:{crop_x}:{crop_y},scale={target_width}:{target_height}:flags=lanczos,setsar=1"


def render_clip_mp4(
    source_video_path: Path,
    src_width: int,
    src_height: int,
    has_audio: bool,
    clip_doc: dict[str, Any],
    quality: ExportQuality,
    aspect_ratio: AspectRatio,
    settings: Settings,
    cancel_event: threading.Event | None = None,
    export_platform: ExportPlatform | None = None,
    composition_mode: CompositionMode | None = None,
    captions_enabled_override: bool | None = None,
    hook_enabled_override: bool | None = None,
) -> tuple[Path, str, int]:
    """Render an HD MP4 clip using FFmpeg with smart framing, hook overlay, and animated ASS captions."""
    target_w, target_h = RESOLUTION_MAP[(aspect_ratio, quality)]
    trim_start = float(clip_doc["trim_start"])
    trim_end = float(clip_doc["trim_end"])
    clip_duration = max(1.0, trim_end - trim_start)
    crop_x = float(clip_doc.get("preferred_crop_x_ratio", 0.5))

    active_platform: ExportPlatform = export_platform or clip_doc.get("export_platform", "youtube_shorts")
    active_comp: CompositionMode = composition_mode or clip_doc.get("composition_mode", "smart_track")
    facecam_box = clip_doc.get("facecam_box") or {}

    captions_enabled = (
        bool(clip_doc.get("captions_enabled", True))
        if captions_enabled_override is None
        else captions_enabled_override
    )
    hook_enabled = (
        bool(clip_doc.get("hook_enabled", True))
        if hook_enabled_override is None
        else hook_enabled_override
    )
    hook_text = str(clip_doc.get("hook_text", "") or "")
    hook_dur = float(clip_doc.get("hook_duration_seconds", 3.0))

    signature = compute_render_signature(
        clip_doc,
        quality,
        aspect_ratio,
        export_platform=active_platform,
        composition_mode=active_comp,
        captions_enabled=captions_enabled,
        hook_enabled=hook_enabled,
    )
    clip_id = str(clip_doc["_id"])
    video_id = str(clip_doc["video_id"])
    out_name = f"{video_id}_{clip_id}_{aspect_ratio.replace(':', 'x')}_{quality}_{signature}.mp4"
    out_path = settings.renders_dir / out_name
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if out_path.exists() and out_path.stat().st_size > 1024:
        return out_path, signature, out_path.stat().st_size

    vf_parts = [
        build_crop_scale_filter(
            src_width,
            src_height,
            target_w,
            target_h,
            crop_x_ratio=crop_x,
            composition_mode=active_comp,
            facecam_box=facecam_box,
        )
    ]

    raw_cues = clip_doc.get("subtitles", [])
    ass_filename: str | None = None
    should_burn_ass = (captions_enabled and bool(raw_cues)) or (hook_enabled and bool(hook_text.strip()))

    if should_burn_ass:
        cues = [SubtitleCue.model_validate(c) for c in raw_cues] if captions_enabled else []
        style = SubtitleStyle.model_validate(clip_doc.get("subtitle_style", {}))
        ass_filename = f"{video_id}_{clip_id}_{signature}.ass"
        ass_path = settings.subtitles_dir / ass_filename
        generate_ass_subtitle_file(
            cues=cues,
            style=style,
            trim_start=trim_start,
            trim_end=trim_end,
            target_width=target_w,
            target_height=target_h,
            output_ass_path=ass_path,
            hook_text=hook_text,
            hook_enabled=hook_enabled,
            hook_duration_seconds=hook_dur,
            export_platform=active_platform,
            gaming_event=clip_doc.get("gaming_event"),
        )
        # Running FFmpeg with cwd=subtitles_dir avoids Windows drive-letter escaping bugs in libass
        vf_parts.append(f"subtitles={ass_filename}")

    vf_chain = ",".join(vf_parts)
    crf_val = "18" if quality == "1080p" else "20"
    args = [
        "-y",
        "-ss",
        f"{trim_start:.3f}",
        "-i",
        str(source_video_path.resolve()),
        "-t",
        f"{clip_duration:.3f}",
        "-vf",
        vf_chain,
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        crf_val,
        "-pix_fmt",
        "yuv420p",
    ]
    if has_audio:
        args.extend(["-c:a", "aac", "-b:a", "192k", "-ar", "48000"])
    else:
        args.append("-an")
    args.extend(["-movflags", "+faststart", str(out_path.resolve())])

    run_ffmpeg_command(
        args,
        settings=settings,
        cwd=settings.subtitles_dir.resolve() if ass_filename else None,
        cancel_event=cancel_event,
    )

    return out_path, signature, out_path.stat().st_size


def build_variant_key(quality: ExportQuality, aspect_ratio: AspectRatio) -> str:
    return f"{quality}_{aspect_ratio}"


def make_safe_filename(title: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in title.strip())
    while "__" in safe:
        safe = safe.replace("__", "_")
    return safe.strip("_")[:60] or "short_clip"


def create_clips_zip_archive(
    video_id: str,
    video_title: str,
    rendered_entries: list[tuple[str, Path]],
    quality: ExportQuality,
    settings: Settings,
) -> tuple[Path, str, int]:
    """Bundle rendered HD MP4 clips into a single downloadable ZIP file."""
    settings.exports_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safe_proj = make_safe_filename(video_title)
    zip_name = f"{video_id}_{safe_proj}_{quality}_{ts}.zip"
    zip_path = settings.exports_dir / zip_name

    with zipfile.ZipFile(zip_path, mode="w", compression=zipfile.ZIP_STORED) as zf:
        for arcname, file_path in rendered_entries:
            if file_path.exists():
                zf.write(file_path, arcname=arcname)

    return zip_path, zip_name, zip_path.stat().st_size
