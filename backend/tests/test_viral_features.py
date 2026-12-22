from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
import uuid

from fastapi import HTTPException
from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.core.config import Settings
from app.main import create_app
from app.models.schemas import (
    AudioSignals,
    FacecamBox,
    ScoreBreakdown,
    SubtitleCue,
    SubtitleStyle,
    TranscriptSegment,
    TranscriptWord,
)
from app.services.audio_service import AudioEnergyProfile, analyze_audio_intelligence_window
from app.services.nlp_service import (
    classify_gaming_event,
    detect_game_title,
    generate_clip_hooks,
    generate_social_content,
)
from app.services.ranking_service import RankedClipCandidate, select_and_rank_shorts
from app.services.render_service import build_crop_scale_filter, generate_ass_subtitle_file
from app.services.scene_service import SceneCut, VisualTimelineProfile
from app.services.transcription_service import (
    build_subtitle_cues_from_segments,
    contains_non_latin_script,
    transcribe_audio_with_whisper,
)
from app.services.youtube_service import _classify_source_access_error, validate_stream_source_url


def test_stream_url_validation_and_access_controls():
    norm, key, plat = validate_stream_source_url("https://www.youtube.com/live/abcDEF12345")
    assert plat == "youtube"
    assert key == "abcDEF12345"
    assert "abcDEF12345" in norm

    _, tw_key, tw_plat = validate_stream_source_url("https://www.twitch.tv/videos/2145678901")
    assert tw_plat == "twitch"
    assert tw_key == "twitch_2145678901"

    _, kc_key, kc_plat = validate_stream_source_url("https://kick.com/streamer/videos/clip-xyz12")
    assert kc_plat == "kick"
    assert kc_key.startswith("kick_")

    with pytest.raises(HTTPException) as bad_host:
        validate_stream_source_url("https://example.com/private/video.mp4")
    assert bad_host.value.status_code == 400

    drm_err = _classify_source_access_error(RuntimeError("ERROR: Video requires Widevine DRM license"))
    assert drm_err.status_code == 403
    assert "DRM" in drm_err.detail

    private_err = _classify_source_access_error(RuntimeError("Members-only content: join this channel"))
    assert private_err.status_code == 403

    settings = Settings()
    assert settings.max_video_duration_seconds == 1200.0
    assert settings.max_youtube_duration_seconds == 10800.0


def test_gaming_detection_event_fusion_and_audio_intelligence():
    assert detect_game_title("Grand Theft Auto VI Leonida vice city police chase") == "GTA 6"
    assert detect_game_title("Los Santos heist in GTA V online") == "GTA V"
    assert detect_game_title("Insane Booyah squad wipe clutch in Garena Free Fire") == "Free Fire"
    assert detect_game_title("Finding diamonds inside Minecraft Nether fortress") == "Minecraft"

    times = np.arange(0.0, 20.0, 0.25)
    rms = np.full_like(times, 0.25)
    rms[20:28] = 0.96  # abrupt shout / SFX spike around 5-7s
    flux = np.full_like(times, 0.20)
    flux[20:24] = 0.94
    zcr = np.full_like(times, 0.45)
    exc = np.clip(0.55 * rms + 0.45 * flux, 0.0, 1.0)
    profile = AudioEnergyProfile(
        sample_rate=16000,
        duration=20.0,
        hop_seconds=0.25,
        times=times,
        rms_norm=rms,
        flux_norm=flux,
        zcr_norm=zcr,
        excitement_curve=exc,
        avg_energy=float(np.mean(rms)),
        peak_count=1,
    )
    signals, peak_t = analyze_audio_intelligence_window(
        profile=profile,
        start=2.0,
        end=14.0,
        word_count=26,
        text="No way bro haha watch that massive explosion right there!",
    )
    assert signals.shouting_intensity >= 65.0
    assert signals.unexpected_sound_score >= 60.0
    assert signals.silence_ratio < 0.2
    assert 4.0 <= peak_t <= 8.0

    event, secondary = classify_gaming_event(
        nlp_event_scores={
            "explosion_destruction": 62.0,
            "police_chase_escape": 45.0,
            "rage_moment": 30.0,
        },
        audio_signals=signals,
        visual_surprise_score=78.0,
        detected_game="GTA 6",
    )
    assert event == "explosion_destruction"
    assert isinstance(secondary, list)


def _make_dummy_embedder():
    class _DummyEmbedder:
        def encode(self, texts, normalize_embeddings=True, show_progress_bar=False):
            vecs = np.zeros((len(texts), 32), dtype=np.float32)
            for row_i, txt in enumerate(texts):
                for tok in txt.lower().split():
                    vecs[row_i, sum(ord(ch) for ch in tok) % 32] += 1.0
                norm = float(np.linalg.norm(vecs[row_i]))
                if norm > 0:
                    vecs[row_i] /= norm
                else:
                    vecs[row_i, 0] = 1.0
            return vecs

    return _DummyEmbedder()


def test_hooks_social_content_and_viral_ranking_math(tmp_path: Path, monkeypatch):
    import app.services.nlp_service as nlp_mod

    monkeypatch.setattr(nlp_mod, "get_sentence_embedder", lambda *_a, **_kw: _make_dummy_embedder())

    hook, alts = generate_clip_hooks(
        text="Wait how did he escape five star police chase in that buggy car crash!",
        title="Five Star Escape Crash",
        gaming_event="police_chase_escape",
        detected_game="GTA 6",
        top_terms=["police", "escape", "crash"],
    )
    assert hook
    assert len(alts) >= 3
    assert all(len(a) <= 75 for a in alts)

    social = generate_social_content(
        title="Five Star Escape Crash",
        text="Wait how did he escape five star police chase in that buggy car crash!",
        hook_text=hook,
        gaming_event="police_chase_escape",
        detected_game="GTA 6",
        category="funny",
        top_terms=["police", "escape", "crash"],
    )
    assert len(social.youtube_titles) == 5
    assert len(set(social.youtube_titles)) == 5
    assert "#GTA6" in social.hashtags
    assert "#Gaming" in social.hashtags
    assert social.engagement_question

    settings = Settings(storage_root=tmp_path / "storage", min_shorts_count=2, max_shorts_count=5)
    segments = [
        TranscriptSegment(
            id=0,
            start=0.0,
            end=6.0,
            text="Wait what is happening right now with this five star GTA 6 police chase!",
            words=[
                TranscriptWord(word="Wait", start=0.2, end=0.5),
                TranscriptWord(word="police", start=3.1, end=3.5),
                TranscriptWord(word="chase!", start=3.6, end=4.1),
            ],
        ),
        TranscriptSegment(
            id=1,
            start=6.2,
            end=13.5,
            text="He crashed straight through the roadblock and survived the explosion haha!",
            words=[],
        ),
        TranscriptSegment(
            id=2,
            start=26.0,
            end=33.0,
            text="Meanwhile on the other side of the map we organize inventory calmly.",
            words=[],
        ),
        TranscriptSegment(
            id=3,
            start=33.5,
            end=45.0,
            text="Sorting blocks quietly and planning the base roof layout next.",
            words=[],
        ),
    ]
    visual_prof = VisualTimelineProfile(
        duration=48.0,
        scenes=[SceneCut(start=0.0, end=14.0), SceneCut(start=14.0, end=48.0)],
        cut_timestamps=[14.0, 26.0],
        sample_times=np.arange(0.0, 48.0, 1.0),
        motion_norm=np.full(48, 0.5, dtype=np.float32),
        sharpness_norm=np.full(48, 0.6, dtype=np.float32),
        face_presence=np.ones(48, dtype=np.float32),
        face_center_x=np.full(48, 0.5, dtype=np.float32),
        luminance_spike=np.array([0.85 if i < 14 else 0.15 for i in range(48)], dtype=np.float32),
        action_center_x=np.full(48, 0.55, dtype=np.float32),
        facecam_box=FacecamBox(detected=True, corner="top_left", x=0.02, y=0.02, width=0.22, height=0.24),
    )

    ranked, total_pool = select_and_rank_shorts(
        segments=segments,
        audio_profile=None,
        visual_profile=visual_prof,
        video_duration=48.0,
        target_shorts_count=2,
        settings=settings,
        project_title="GTA 6 Crazy Gameplay Stream",
    )
    assert total_pool >= 2
    assert len(ranked) >= 2
    assert ranked[0].viral_score >= ranked[1].viral_score
    sb = ranked[0].score_breakdown
    expected = round(
        min(
            98.8,
            max(
                16.0,
                0.25 * sb.entertainment_score
                + 0.20 * sb.hook_score
                + 0.20 * sb.unexpectedness_score
                + 0.15 * sb.emotional_reaction_score
                + 0.10 * sb.visual_excitement_score
                + 0.10 * sb.completeness_score,
            ),
        ),
        1,
    )
    assert abs(ranked[0].viral_score - expected) <= 0.2
    assert ranked[0].explanation is not None
    assert ranked[0].explanation.what_happens
    assert ranked[0].explanation.strongest_moment


def test_ass_animation_hook_banner_and_facecam_split_filter(tmp_path: Path):
    segs = [
        TranscriptSegment(
            id=0,
            start=10.0,
            end=13.0,
            text="No way that headshot clutch just happened boom",
            words=[
                TranscriptWord(word="No", start=10.0, end=10.3),
                TranscriptWord(word="way", start=10.3, end=10.6),
                TranscriptWord(word="that", start=10.6, end=10.9),
                TranscriptWord(word="headshot", start=10.9, end=11.5),
                TranscriptWord(word="clutch", start=11.5, end=12.1),
            ],
        )
    ]
    cues = build_subtitle_cues_from_segments(
        segments=segs,
        clip_start=10.0,
        clip_end=13.5,
        gaming_event="epic_kill_clutch",
        auto_emojis=True,
    )
    assert len(cues) >= 1
    assert len(cues[0].words) > 0

    ass_path = tmp_path / "animated.ass"
    style = SubtitleStyle(
        preset="gaming_viral",
        font_family="Impact",
        animation="word_highlight",
        keyword_highlight=True,
        auto_emojis=True,
    )
    generate_ass_subtitle_file(
        cues=cues,
        style=style,
        trim_start=10.0,
        trim_end=13.5,
        target_width=1080,
        target_height=1920,
        output_ass_path=ass_path,
        hook_text="HOW DID HE SURVIVE THIS CLUTCH?!",
        hook_enabled=True,
        hook_duration_seconds=3.0,
        export_platform="tiktok",
        gaming_event="epic_kill_clutch",
    )
    ass_text = ass_path.read_text(encoding="utf-8")
    assert "Style: HookBanner" in ass_text
    assert "HOW DID HE SURVIVE THIS CLUTCH?!" in ass_text
    assert "\\t(" in ass_text

    split_filter = build_crop_scale_filter(
        src_width=1920,
        src_height=1080,
        target_width=1080,
        target_height=1920,
        crop_x_ratio=0.55,
        composition_mode="gameplay_facecam",
        facecam_box={"detected": True, "corner": "top_left", "x": 0.02, "y": 0.03, "width": 0.22, "height": 0.25},
    )
    assert "split=2[fg_cam][fg_game]" in split_filter
    assert "vstack=inputs=2" in split_filter


class _InMemoryViralDB:
    def __init__(self, video_doc: dict, clip_docs: list[dict]):
        self._videos = {video_doc["_id"]: dict(video_doc)}
        self._clips = {c["_id"]: dict(c) for c in clip_docs}
        self._artifacts: dict[str, dict] = {
            video_doc["_id"]: {
                "video_id": video_doc["_id"],
                "segments": [
                    {"id": 0, "start": 0.0, "end": 14.0, "text": "Five star police chase escape clip!"}
                ],
                "scenes": [],
            }
        }
        self._exports: dict[str, dict] = {}
        self._yt_downloads: dict[str, dict] = {}

    async def get_video(self, video_id: str):
        return self._videos.get(video_id)

    async def list_clips(self, video_id: str):
        return [dict(c) for c in self._clips.values() if c["video_id"] == video_id]

    async def get_clip(self, clip_id: str):
        c = self._clips.get(clip_id)
        return dict(c) if c else None

    async def update_clip(self, clip_id: str, fields: dict):
        if clip_id not in self._clips:
            return None
        doc = self._clips[clip_id]
        for k, v in fields.items():
            if "." in k:
                root, sub = k.split(".", 1)
                doc.setdefault(root, {})[sub] = v
            else:
                doc[k] = v
        doc["updated_at"] = datetime.now(timezone.utc)
        return dict(doc)

    async def get_analysis_artifacts(self, video_id: str):
        return self._artifacts.get(video_id)

    async def insert_export(self, doc: dict):
        self._exports[doc["_id"]] = dict(doc)

    async def insert_youtube_download(self, doc: dict):
        self._yt_downloads[doc["_id"]] = dict(doc)

    async def list_youtube_downloads(self, limit: int = 50, user_id: str | None = None):
        docs = [dict(d) for d in self._yt_downloads.values() if not user_id or d.get("user_id") == user_id]
        return docs[:limit]

    async def get_youtube_download(self, item_id: str):
        d = self._yt_downloads.get(item_id)
        return dict(d) if d else None

    async def update_youtube_download(self, item_id: str, fields: dict):
        if item_id not in self._yt_downloads:
            return None
        self._yt_downloads[item_id].update(fields)
        return dict(self._yt_downloads[item_id])

    async def delete_youtube_download(self, item_id: str):
        self._yt_downloads.pop(item_id, None)

    async def connect(self):
        return None

    async def close(self):
        return None


def test_viral_clip_management_and_export_endpoints(tmp_path: Path, monkeypatch):
    settings = Settings(storage_root=tmp_path / "api_storage")
    settings.ensure_dirs()
    source_file = settings.uploads_dir / "vid1.mp4"
    source_file.write_bytes(b"fake-mp4")

    now = datetime.now(timezone.utc)
    video_doc = {
        "_id": "vid1",
        "title": "GTA 6 Stream Highlights",
        "original_filename": "gta6.mp4",
        "format_ext": ".mp4",
        "size_bytes": 1000,
        "duration": 120.0,
        "width": 1920,
        "height": 1080,
        "fps": 30.0,
        "has_audio": True,
        "source_type": "youtube",
        "youtube_url": "https://www.youtube.com/watch?v=abcDEF12345",
        "is_livestream_replay": True,
        "detected_game": "GTA 6",
        "status": "completed",
        "progress": 100.0,
        "current_stage": "completed",
        "target_shorts_count": 5,
        "default_aspect_ratio": "9:16",
        "default_quality": "1080p",
        "pipeline_steps": [],
        "analysis_summary": {"detected_game": "GTA 6", "top_gaming_event": "police_chase_escape"},
        "clips_count": 2,
        "created_at": now,
        "updated_at": now,
    }
    base_score = {
        "nlp_score": 80.0,
        "audio_score": 82.0,
        "visual_score": 78.0,
        "hook_score": 85.0,
        "completeness_score": 88.0,
        "entertainment_score": 86.0,
        "unexpectedness_score": 84.0,
        "emotional_reaction_score": 81.0,
        "visual_excitement_score": 79.0,
    }
    clip1 = {
        "_id": "clip1",
        "video_id": "vid1",
        "index": 1,
        "title": "Police Chase Crash",
        "category": "funny",
        "gaming_event": "police_chase_escape",
        "secondary_events": ["vehicle_crash"],
        "detected_game": "GTA 6",
        "engagement_score": 84.5,
        "viral_score": 84.5,
        "score_breakdown": base_score,
        "ai_reason": "Police chase peak",
        "explanation": {
            "what_happens": "Crashed past police barricade",
            "why_selected": "High viral spike",
            "what_makes_interesting": "Unexpected getaway",
            "strongest_moment": "00:12 (acoustic reaction peak)",
            "viral_score": 84.5,
            "suggested_hook": "HOW DID HE ESCAPE?! 🚨",
        },
        "hook_text": "HOW DID HE ESCAPE?! 🚨",
        "alternative_hooks": ["WAIT FOR THAT CRASH! 💥"],
        "hook_enabled": True,
        "hook_duration_seconds": 3.0,
        "transcript_text": "Wait how did he escape that five star chase!",
        "original_start": 10.0,
        "original_end": 25.0,
        "trim_start": 10.0,
        "trim_end": 25.0,
        "duration": 15.0,
        "aspect_ratio": "9:16",
        "composition_mode": "gameplay_facecam",
        "facecam_box": {"detected": True, "corner": "top_left", "x": 0.02, "y": 0.02, "width": 0.22, "height": 0.24},
        "export_platform": "youtube_shorts",
        "audio_signals": {"dominant_signal": "shouting", "shouting_intensity": 82.0},
        "social_content": {
            "youtube_titles": ["T1", "T2", "T3", "T4", "T5"],
            "youtube_description": "Desc",
            "instagram_caption": "IG",
            "hashtags": ["#Shorts"],
            "engagement_question": "Q?",
            "suggested_category": "Gaming",
        },
        "versions": [
            {
                "version_id": "v0orig01",
                "label": "AI Original",
                "created_at": now.isoformat(),
                "trim_start": 10.0,
                "trim_end": 25.0,
                "aspect_ratio": "9:16",
                "composition_mode": "gameplay_facecam",
                "hook_text": "HOW DID HE ESCAPE?! 🚨",
                "hook_enabled": True,
                "captions_enabled": True,
                "subtitle_style": {"preset": "gaming_viral"},
                "subtitles": [],
                "viral_score": 84.5,
            }
        ],
        "captions_enabled": True,
        "subtitle_style": {"preset": "gaming_viral"},
        "subtitles": [],
        "rendered_variants": {},
        "created_at": now,
        "updated_at": now,
    }
    clip2 = {
        **clip1,
        "_id": "clip2",
        "index": 2,
        "title": "Quiet Setup",
        "gaming_event": "interesting_conversation",
        "viral_score": 52.0,
        "engagement_score": 52.0,
        "trim_start": 40.0,
        "trim_end": 52.0,
        "duration": 12.0,
    }

    app = create_app(settings)
    fake_db = _InMemoryViralDB(video_doc, [clip1, clip2])

    with TestClient(app) as client:
        app.state.db = fake_db
        app.state.settings = settings

        # Filter by gaming_event + sort by viral_score
        res = client.get("/api/videos/vid1/clips?gaming_event=police_chase_escape&sort_by=viral_score")
        assert res.status_code == 200
        data = res.json()
        assert len(data) == 1
        assert data[0]["id"] == "clip1"

        # Save manual snapshot & edit hook, then restore original version
        patch_res = client.patch(
            "/api/clips/clip1",
            json={
                "hook_text": "CUSTOM TEST HOOK",
                "trim_start": 11.0,
                "trim_end": 24.0,
                "save_version": True,
                "version_label": "Manual Cut",
            },
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["hook_text"] == "CUSTOM TEST HOOK"
        assert len(patch_res.json()["versions"]) == 2

        restore_res = client.post("/api/clips/clip1/versions/v0orig01/restore")
        assert restore_res.status_code == 200
        assert restore_res.json()["hook_text"] == "HOW DID HE ESCAPE?! 🚨"
        assert restore_res.json()["trim_start"] == 10.0

        # Regenerate hooks & social pack
        hooks_res = client.post("/api/clips/clip1/hooks")
        assert hooks_res.status_code == 200
        assert len(hooks_res.json()["alternative_hooks"]) >= 3

        soc_res = client.post("/api/clips/clip1/social-content")
        assert soc_res.status_code == 200
        assert len(soc_res.json()["social_content"]["youtube_titles"]) == 5

        # Regenerate individual clip window
        fake_cand = RankedClipCandidate(
            start=65.0,
            end=81.0,
            duration=16.0,
            text="Crazy clutch explosion at the vault door!",
            title="Vault Door Clutch",
            category="engaging",
            secondary_categories=["funny"],
            engagement_score=89.0,
            viral_score=89.0,
            score_breakdown=ScoreBreakdown.model_validate(clip1["score_breakdown"]),
            ai_reason="Huge vault explosion clutch",
            preferred_crop_x_ratio=0.5,
            scene_cuts=1,
            audio_peaks=2,
            embedding=None,
            gaming_event="epic_kill_clutch",
            secondary_events=["explosion_destruction"],
            detected_game="GTA 6",
            facecam_box=FacecamBox(detected=True, corner="top_left", x=0.02, y=0.02, width=0.22, height=0.24),
            audio_signals=AudioSignals(dominant_signal="shouting", shouting_intensity=91.0),
            hook_text="NO ONE EXPECTED THIS CLUTCH! 💀",
            alternative_hooks=["WAIT FOR THAT ENDING!"],
        )
        import app.api.routes_clips as rc_mod

        monkeypatch.setattr(
            rc_mod,
            "_compute_replacement_candidate_sync",
            lambda *_args, **_kwargs: (
                fake_cand,
                [TranscriptSegment(id=0, start=65.0, end=81.0, text="Crazy clutch explosion!")],
                source_file,
            ),
        )
        monkeypatch.setattr(rc_mod, "generate_thumbnail", lambda *_args, **_kwargs: None)

        regen_res = client.post("/api/clips/clip1/regenerate")
        assert regen_res.status_code == 200
        assert regen_res.json()["trim_start"] == 65.0
        assert regen_res.json()["title"] == "Vault Door Clutch"
        assert regen_res.json()["gaming_event"] == "epic_kill_clutch"

        # Verify platform/composition/captions/hook render parameters forward cleanly
        recorded_calls: list[dict] = []

        def _fake_render(*args, **kwargs):
            out_file = settings.renders_dir / f"test_{uuid.uuid4().hex[:6]}.mp4"
            out_file.write_bytes(b"rendered-mp4")
            recorded_calls.append({"args": args, "kwargs": kwargs})
            return out_file, "sig123", 12

        monkeypatch.setattr(rc_mod, "render_clip_mp4", _fake_render)
        render_res = client.post(
            "/api/clips/clip1/render",
            json={
                "quality": "1080p",
                "aspect_ratio": "9:16",
                "export_platform": "tiktok",
                "composition_mode": "gameplay_facecam",
                "captions_enabled": False,
                "hook_enabled": True,
            },
        )
        assert render_res.status_code == 200
        assert len(recorded_calls) == 1
        call_args = recorded_calls[0]["args"]
        # export_platform, composition_mode, captions_enabled, hook_enabled are positional tail args 9..12
        assert call_args[9] == "tiktok"
        assert call_args[10] == "gameplay_facecam"
        assert call_args[11] is False
        assert call_args[12] is True

        # Verify 55s clip trim is accepted when configured for up to 60s shorts
        long_trim = client.patch(
            "/api/clips/clip1",
            json={"trim_start": 10.0, "trim_end": 65.0},
        )
        assert long_trim.status_code == 200
        assert long_trim.json()["duration"] == 55.0


def test_custom_clip_duration_and_english_translation(tmp_path: Path, monkeypatch):
    import app.services.nlp_service as nlp_mod

    monkeypatch.setattr(nlp_mod, "get_sentence_embedder", lambda *_a, **_kw: _make_dummy_embedder())
    assert contains_non_latin_script("یہ بہت زبردست ہے") is True
    assert contains_non_latin_script("यह बहुत बढ़िया है") is True
    assert contains_non_latin_script("Bro did not expect this clutch!") is False

    import app.services.transcription_service as ts_mod

    captured_kwargs: dict = {}

    class _FakeModel:
        model = SimpleNamespace(is_multilingual=True)

        def transcribe(self, _audio, **kwargs):
            captured_kwargs.update(kwargs)
            seg = SimpleNamespace(
                start=0.0,
                end=3.2,
                text="This moment was completely unexpected!",
                words=[SimpleNamespace(word="This", start=0.1, end=0.4, probability=0.98)],
            )
            info = SimpleNamespace(language="ur", duration=12.0)
            return iter([seg]), info

    monkeypatch.setattr(ts_mod, "get_whisper_model", lambda _s: _FakeModel())

    dummy_mp3 = tmp_path / "sample.mp3"
    dummy_mp3.write_bytes(b"fake")
    segs, out_lang = transcribe_audio_with_whisper(
        dummy_mp3,
        total_duration=12.0,
        settings=Settings(storage_root=tmp_path / "s"),
        translate_to_english=True,
    )
    assert captured_kwargs.get("task") == "translate"
    assert captured_kwargs.get("multilingual") is True
    assert out_lang == "en"
    assert segs[0].text == "This moment was completely unexpected!"

    # Verify custom 25-45s short duration setting is honored by ranking
    long_segs = [
        TranscriptSegment(id=0, start=0.0, end=12.0, text="Here comes a huge squad wipe clutch!"),
        TranscriptSegment(id=1, start=12.2, end=27.5, text="Nobody saw that grenade coming right at the gate!"),
        TranscriptSegment(id=2, start=28.0, end=41.0, text="That whole escape sequence blew everybody away!"),
        TranscriptSegment(id=3, start=50.0, end=66.0, text="Another crazy stunt chase down the highway!"),
        TranscriptSegment(id=4, start=66.5, end=84.0, text="Wait how did he survive jumping that bridge?!"),
    ]
    ranked, _ = select_and_rank_shorts(
        segments=long_segs,
        audio_profile=None,
        visual_profile=None,
        video_duration=90.0,
        target_shorts_count=2,
        settings=Settings(storage_root=tmp_path / "r", min_shorts_count=2, max_shorts_count=5),
        project_title="GTA V Stream",
        min_clip_duration=25.0,
        max_clip_duration=45.0,
    )
    assert len(ranked) >= 1
    assert 24.8 <= ranked[0].duration <= 45.2


def test_youtube_direct_short_download_endpoints(tmp_path: Path, monkeypatch):
    from app.core.media_tools import VideoMetadata
    from app.models.schemas import BrandingOverlay, CleanupRegion, YouTubeShortSuggestions
    import app.api.routes_youtube_downloads as ryd_mod
    from app.services.render_service import build_youtube_cleanup_graph, generate_youtube_short_ass_file
    from app.services.youtube_service import YouTubeDirectDownloadResult, build_youtube_short_suggestions

    # Verify overlay cleanup filter generation (delogo, blur, crop) and ASS branding generation
    delogo_graph, split_delogo = build_youtube_cleanup_graph(
        1080, 1920, CleanupRegion(enabled=True, preset="bottom_banner", mode="delogo")
    )
    assert delogo_graph and "delogo=" in delogo_graph and split_delogo is False

    blur_graph, split_blur = build_youtube_cleanup_graph(
        1080, 1920, CleanupRegion(enabled=True, preset="bottom_right_sticker", mode="blur")
    )
    assert blur_graph and "boxblur=" in blur_graph and split_blur is True

    crop_graph, _ = build_youtube_cleanup_graph(
        1080, 1920, CleanupRegion(enabled=True, preset="top_and_bottom_crop", mode="crop")
    )
    assert crop_graph and "crop=" in crop_graph

    ass_out = generate_youtube_short_ass_file(
        duration=22.5,
        target_width=1080,
        target_height=1920,
        output_ass_path=tmp_path / "yt_brand.ass",
        branding=BrandingOverlay(channel_name="@MyChannel", instagram_handle="@my.insta", position="bottom"),
        cues=[],
        captions_enabled=False,
        headline_text="WAIT FOR THE CLUTCH!",
        burn_headline=True,
    )
    assert ass_out and ass_out.exists()
    ass_txt = ass_out.read_text(encoding="utf-8")
    assert "BrandWatermark" in ass_txt
    assert "@MyChannel" in ass_txt
    assert "IG: @my.insta" in ass_txt
    assert "WAIT FOR THE CLUTCH!" in ass_txt

    settings = Settings(storage_root=tmp_path / "yt_dl_storage")
    settings.ensure_dirs()
    mp4_path = settings.youtube_downloads_dir / "ytitem1.mp4"
    mp4_path.write_bytes(b"fake-yt-short-mp4")
    thumb_path = settings.thumbs_dir / "yt_ytitem1.jpg"
    thumb_path.write_bytes(b"fake-jpg")

    fake_res = YouTubeDirectDownloadResult(
        item_id="ytitem1",
        normalized_url="https://www.youtube.com/watch?v=shortId9876",
        video_key="shortId9876",
        title="Crazy Clutch YouTube Short",
        channel="ProGamer",
        file_path=mp4_path,
        file_name="Crazy_Clutch_YouTube_Short_shortId9876_1920p.mp4",
        thumbnail_path=thumb_path,
        metadata=VideoMetadata(
            duration=22.5,
            width=1080,
            height=1920,
            fps=60.0,
            video_codec="h264",
            audio_codec="aac",
            has_audio=True,
            format_name="mov,mp4,m4a,3gp,3g2,mj2",
            size_bytes=len(b"fake-yt-short-mp4"),
        ),
        suggestions=build_youtube_short_suggestions("Crazy Clutch YouTube Short", "ProGamer"),
    )

    monkeypatch.setattr(ryd_mod, "download_youtube_direct_high_quality", lambda _url, _s: fake_res)

    now = datetime.now(timezone.utc)
    dummy_vid = {
        "_id": "v0",
        "title": "Dummy",
        "original_filename": "d.mp4",
        "format_ext": ".mp4",
        "size_bytes": 1,
        "duration": 20.0,
        "width": 1280,
        "height": 720,
        "fps": 30.0,
        "status": "completed",
        "created_at": now,
        "updated_at": now,
    }
    app = create_app(settings)
    fake_db = _InMemoryViralDB(dummy_vid, [])

    with TestClient(app) as client:
        app.state.db = fake_db
        app.state.settings = settings

        dl_res = client.post(
            "/api/youtube-downloads/download",
            json={"url": "https://www.youtube.com/shorts/shortId9876"},
        )
        assert dl_res.status_code == 201
        data = dl_res.json()
        assert data["video_key"] == "shortId9876"
        assert data["width"] == 1080 and data["height"] == 1920
        assert data["download_url"] == "/api/youtube-downloads/ytitem1/file?download=true"
        assert len(data["suggestions"]["hashtags"]) >= 1
        assert len(data["suggestions"]["tags"]) >= 1

        # Test PATCH updates (branding & cleanup)
        patch_res = client.patch(
            "/api/youtube-downloads/ytitem1",
            json={
                "cleanup": {"enabled": True, "preset": "bottom_banner", "mode": "blur"},
                "branding": {"channel_name": "@CustomChan", "instagram_handle": "custom.ig"},
            },
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["branding"]["channel_name"] == "@CustomChan"

        # Test /suggest endpoint
        sug_stub = (
            YouTubeShortSuggestions(
                caption_headline="SPOKEN CLUTCH MOMENT!",
                alternative_captions=["ALT 1"],
                description="Spoken description",
                tags=["clutch", "shorts"],
                hashtags=["#Shorts", "#Clutch"],
            ).model_dump(),
            [{"id": "c1", "start": 0.0, "end": 2.0, "text": "Insane clutch!"}],
        )
        monkeypatch.setattr(ryd_mod, "_generate_suggestions_and_captions_sync", lambda *_a: sug_stub)
        sug_res = client.post("/api/youtube-downloads/ytitem1/suggest")
        assert sug_res.status_code == 200
        assert sug_res.json()["suggestions"]["caption_headline"] == "SPOKEN CLUTCH MOMENT!"
        assert len(sug_res.json()["subtitles"]) == 1

        # Test /render endpoint and custom MP4 download
        def _fake_custom_render(*_args, **_kwargs):
            out_c = settings.youtube_downloads_dir / "ytitem1_custom.mp4"
            out_c.write_bytes(b"custom-cleaned-branded-mp4")
            return out_c, 26

        monkeypatch.setattr(ryd_mod, "render_youtube_short_custom", _fake_custom_render)
        rnd_res = client.post(
            "/api/youtube-downloads/ytitem1/render",
            json={
                "cleanup": {"enabled": True, "preset": "bottom_banner", "mode": "delogo"},
                "branding": {"channel_name": "@CustomChan", "instagram_handle": "@custom.ig"},
                "captions_enabled": True,
                "burn_caption_headline": True,
            },
        )
        assert rnd_res.status_code == 200
        assert rnd_res.json()["rendered_download_url"] == "/api/youtube-downloads/ytitem1/file?variant=custom&download=true"
        custom_file_res = client.get(rnd_res.json()["rendered_download_url"])
        assert custom_file_res.status_code == 200
        assert custom_file_res.content == b"custom-cleaned-branded-mp4"

        list_res = client.get("/api/youtube-downloads")
        assert list_res.status_code == 200
        assert len(list_res.json()) == 1

        file_res = client.get(data["download_url"])
        assert file_res.status_code == 200
        assert "attachment" in file_res.headers["content-disposition"]

        thumb_res = client.get(data["thumbnail_url"])
        assert thumb_res.status_code == 200

        del_res = client.delete(f"/api/youtube-downloads/{data['id']}")
        assert del_res.status_code == 204
        assert client.get(data["download_url"]).status_code == 404
