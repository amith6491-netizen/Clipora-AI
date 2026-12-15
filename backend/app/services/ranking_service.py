from dataclasses import dataclass
import re

import numpy as np

from app.core.config import Settings
from app.models.schemas import (
    AudioSignals,
    ClipExplanation,
    FacecamBox,
    GamingEvent,
    MomentCategory,
    ScoreBreakdown,
    SocialMediaContent,
    TranscriptSegment,
    TranscriptWord,
)
from app.services.audio_service import (
    AudioEnergyProfile,
    analyze_audio_intelligence_window,
    score_audio_window,
)
from app.services.nlp_service import (
    GAMING_EVENT_LABELS,
    NlpWindowEvaluation,
    classify_gaming_event,
    evaluate_candidates_nlp,
    generate_clip_hooks,
    generate_social_content,
)
from app.services.scene_service import (
    VisualTimelineProfile,
    analyze_visual_window,
    score_visual_window,
)


@dataclass
class SentenceUnit:
    start: float
    end: float
    text: str
    starts_sentence: bool
    ends_sentence: bool


@dataclass
class RankedClipCandidate:
    start: float
    end: float
    duration: float
    text: str
    title: str
    category: MomentCategory
    secondary_categories: list[MomentCategory]
    engagement_score: float
    score_breakdown: ScoreBreakdown
    ai_reason: str
    preferred_crop_x_ratio: float
    scene_cuts: int
    audio_peaks: int
    embedding: np.ndarray | None
    viral_score: float = 0.0
    gaming_event: GamingEvent = "general_highlight"
    secondary_events: list[GamingEvent] | None = None
    detected_game: str | None = None
    hook_text: str = ""
    alternative_hooks: list[str] | None = None
    explanation: ClipExplanation | None = None
    social_content: SocialMediaContent | None = None
    audio_signals: AudioSignals | None = None
    facecam_box: FacecamBox | None = None
    action_center_x: float = 0.5


def _flatten_words(segments: list[TranscriptSegment]) -> list[TranscriptWord]:
    words: list[TranscriptWord] = []
    for seg in segments:
        if seg.words:
            words.extend(seg.words)
        else:
            tokens = seg.text.split()
            if not tokens:
                continue
            step = max(0.05, (seg.end - seg.start) / len(tokens))
            for idx, tok in enumerate(tokens):
                ws = seg.start + idx * step
                words.append(TranscriptWord(word=tok, start=round(ws, 3), end=round(ws + step, 3)))
    words.sort(key=lambda w: w.start)
    return words


def _build_sentence_units(segments: list[TranscriptSegment]) -> list[SentenceUnit]:
    """Group Whisper words into complete sentences or natural clause chunks."""
    words = _flatten_words(segments)
    if not words:
        return []

    units: list[SentenceUnit] = []
    buf: list[TranscriptWord] = []
    current_starts_sentence = True

    def flush(ends_sentence: bool) -> None:
        nonlocal current_starts_sentence
        if not buf:
            return
        text = " ".join(w.word for w in buf).strip()
        if text:
            units.append(
                SentenceUnit(
                    start=buf[0].start,
                    end=buf[-1].end,
                    text=text,
                    starts_sentence=current_starts_sentence,
                    ends_sentence=ends_sentence,
                )
            )
        buf.clear()
        current_starts_sentence = ends_sentence

    for idx, w in enumerate(words):
        buf.append(w)
        next_gap = (words[idx + 1].start - w.end) if idx + 1 < len(words) else 1.0
        span = w.end - buf[0].start
        terminal_punct = w.word.endswith((".", "?", "!"))
        clause_punct = w.word.endswith((",", ";", ":"))

        if terminal_punct or next_gap >= 0.75:
            flush(ends_sentence=True)
        elif span >= 14.0 and (clause_punct or next_gap >= 0.28):
            flush(ends_sentence=False)
        elif span >= 18.5:
            flush(ends_sentence=False)

    flush(ends_sentence=True)
    return units


def _align_boundary_to_scene(
    target_t: float,
    min_limit: float,
    max_limit: float,
    cut_timestamps: list[float],
    tolerance: float = 0.5,
) -> float:
    best = target_t
    best_dist = tolerance + 1.0
    for cut in cut_timestamps:
        dist = abs(cut - target_t)
        if dist <= tolerance and min_limit <= cut <= max_limit and dist < best_dist:
            best = cut
            best_dist = dist
    return round(best, 3)


def _build_candidate_windows(
    segments: list[TranscriptSegment],
    video_duration: float,
    visual_profile: VisualTimelineProfile | None,
    min_clip: float,
    max_clip: float,
) -> list[tuple[float, float, str, float]]:
    """Return list of (start, end, text, completeness_score)."""
    units = _build_sentence_units(segments)
    cuts = visual_profile.cut_timestamps if visual_profile else []
    candidates: list[tuple[float, float, str, float]] = []
    seen_spans: set[tuple[int, int]] = set()

    if units:
        n = len(units)
        for i in range(n):
            acc_texts: list[str] = []
            for j in range(i, n):
                acc_texts.append(units[j].text)
                raw_start = units[i].start
                raw_end = units[j].end
                raw_dur = raw_end - raw_start

                if raw_dur > max_clip + 0.6:
                    break

                # Pad cleanly around speech while keeping within [min_clip, max_clip]
                max_pad = max(3.5, min_clip * 0.25)
                if raw_dur < min_clip:
                    needed = min_clip - raw_dur
                    if needed > max_pad and j + 1 < n:
                        continue
                    if needed <= max_pad:
                        left_pad = min(raw_start, needed * 0.35 + 0.2)
                        right_pad = min(video_duration - raw_end, needed - left_pad + 0.25)
                        start_t = max(0.0, raw_start - left_pad)
                        end_t = min(video_duration, raw_end + right_pad)
                        if end_t - start_t < min_clip:
                            end_t = min(video_duration, start_t + min_clip)
                        if end_t - start_t < min_clip:
                            start_t = max(0.0, end_t - min_clip)
                    else:
                        continue
                else:
                    start_t = max(0.0, raw_start - 0.2)
                    end_t = min(video_duration, raw_end + 0.3)
                    if end_t - start_t > max_clip:
                        end_t = start_t + max_clip

                dur = end_t - start_t
                if dur < min_clip - 0.05 or dur > max_clip + 0.05:
                    continue

                # Gentle scene-cut snap that preserves the spoken words inside [raw_start, raw_end]
                start_t = _align_boundary_to_scene(
                    start_t,
                    max(0.0, end_t - max_clip),
                    min(raw_start, end_t - min_clip),
                    cuts,
                    tolerance=0.45,
                )
                end_t = _align_boundary_to_scene(
                    end_t,
                    max(raw_end, start_t + min_clip),
                    min(video_duration, start_t + max_clip),
                    cuts,
                    tolerance=0.45,
                )

                span_key = (int(round(start_t * 2)), int(round(end_t * 2)))
                if span_key in seen_spans:
                    continue
                seen_spans.add(span_key)

                completeness = 72.0
                if units[i].starts_sentence:
                    completeness += 14.0
                if units[j].ends_sentence:
                    completeness += 14.0

                candidates.append((round(start_t, 3), round(end_t, 3), " ".join(acc_texts).strip(), completeness))

    # Fallback coverage when video has sparse speech or uncovered timeline gaps
    if video_duration >= min_clip:
        covered_bins = [False] * max(1, int(video_duration) + 1)
        for s_t, e_t, _, _ in candidates:
            for sec in range(max(0, int(s_t)), min(len(covered_bins), int(e_t) + 1)):
                covered_bins[sec] = True

        uncovered_ratio = sum(1 for c in covered_bins if not c) / len(covered_bins)
        if len(candidates) < 12 or uncovered_ratio > 0.25:
            win_lengths = (
                min_clip,
                min(max_clip, max(min_clip + 2.0, round((min_clip + max_clip) * 0.5, 1))),
            )
            step = max(max(4.0, min_clip * 0.5), video_duration / 360.0)
            t = 0.0
            while t + min_clip <= video_duration + 0.01:
                for win_len in win_lengths:
                    s = round(t, 3)
                    e = round(min(video_duration, s + win_len), 3)
                    if e - s < min_clip:
                        continue
                    # Only add fallback if this interval isn't already well-covered by speech candidates
                    mid_sec = min(len(covered_bins) - 1, max(0, int((s + e) * 0.5)))
                    if len(candidates) >= 12 and covered_bins[mid_sec]:
                        continue
                    span_key = (int(round(s * 2)), int(round(e * 2)))
                    if span_key in seen_spans:
                        continue
                    seen_spans.add(span_key)
                    nearby_text = " ".join(seg.text for seg in segments if seg.end >= s and seg.start <= e).strip()
                    if not nearby_text:
                        nearby_text = f"Visual highlight sequence from {s:.0f}s to {e:.0f}s."
                    candidates.append((s, e, nearby_text, 65.0))
                t += step

    return candidates


def _token_jaccard(a: str, b: str) -> float:
    ta = set(re.findall(r"[a-zA-Z0-9]+", a.lower()))
    tb = set(re.findall(r"[a-zA-Z0-9]+", b.lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _format_mmss(sec: float) -> str:
    m = int(max(0.0, sec) // 60)
    s = max(0.0, sec) % 60
    return f"{m}:{s:04.1f}"


def build_and_score_all_candidates(
    segments: list[TranscriptSegment],
    audio_profile: AudioEnergyProfile | None,
    visual_profile: VisualTimelineProfile | None,
    video_duration: float,
    settings: Settings,
    project_title: str = "",
    min_clip_duration: float | None = None,
    max_clip_duration: float | None = None,
) -> list[RankedClipCandidate]:
    """Evaluate and score all candidate windows using the 6-part viral formula + multimodal intelligence."""
    min_clip = float(min_clip_duration) if min_clip_duration is not None else settings.min_clip_duration_seconds
    max_clip = float(max_clip_duration) if max_clip_duration is not None else settings.max_clip_duration_seconds
    if max_clip < min_clip:
        max_clip = min_clip
    if video_duration < min_clip:
        min_clip = max(4.0, min(min_clip, round(video_duration * 0.65, 1)))
        max_clip = max(min_clip, min(max_clip, round(video_duration, 1)))

    raw_windows = _build_candidate_windows(
        segments=segments,
        video_duration=video_duration,
        visual_profile=visual_profile,
        min_clip=min_clip,
        max_clip=max_clip,
    )
    if not raw_windows:
        return []

    full_text = " ".join(seg.text for seg in segments).strip() or "Video highlight transcript"
    nlp_evals = evaluate_candidates_nlp(
        candidate_texts=[w[2] for w in raw_windows],
        full_transcript_text=full_text,
        settings=settings,
        project_title=project_title,
    )

    scored: list[RankedClipCandidate] = []
    for (start_t, end_t, text, completeness), nlp_ev in zip(raw_windows, nlp_evals):
        audio_score, speech_ratio, audio_peaks = score_audio_window(audio_profile, start_t, end_t)
        vis = analyze_visual_window(visual_profile, start_t, end_t)
        word_count = len(re.findall(r"[a-zA-Z0-9']+", text))
        audio_signals, peak_audio_t = analyze_audio_intelligence_window(
            audio_profile, start_t, end_t, word_count, text
        )

        # Penalize largely silent gaps / low-engagement sections
        silence_penalty = max(0.55, 1.0 - max(0.0, audio_signals.silence_ratio - 0.35) * 0.65)
        effective_audio = audio_score * (0.75 + 0.25 * speech_ratio) * silence_penalty

        gaming_event, secondary_events = classify_gaming_event(
            nlp_ev.gaming_event_scores,
            audio_signals,
            vis.visual_surprise_score,
            nlp_ev.detected_game,
        )

        # 6-Factor Viral Scoring System:
        # Entertainment 25% + Hook 20% + Unexpectedness 20% + Emotional reaction 15% + Visual excitement 10% + Story completeness 10%
        entertainment = round(
            min(
                100.0,
                max(
                    10.0,
                    (
                        0.55 * nlp_ev.nlp_score
                        + 0.25 * max(audio_signals.laughter_score, audio_signals.excited_reaction_score)
                        + 0.20 * effective_audio
                    )
                    * silence_penalty,
                ),
            ),
            2,
        )
        hook_val = round(nlp_ev.hook_score, 2)
        unexpectedness = round(
            min(
                100.0,
                max(
                    10.0,
                    0.40 * nlp_ev.unexpectedness_text_score
                    + 0.35 * audio_signals.unexpected_sound_score
                    + 0.25 * vis.visual_surprise_score,
                ),
            ),
            2,
        )
        emotional_reaction = round(
            min(
                100.0,
                max(
                    10.0,
                    0.45 * max(audio_signals.excited_reaction_score, audio_signals.shouting_intensity, audio_signals.laughter_score)
                    + 0.30 * audio_signals.emotional_dialogue_score
                    + 0.25 * nlp_ev.sentiment_intensity,
                ),
            ),
            2,
        )
        visual_excitement = round(
            min(100.0, max(12.0, 0.65 * vis.visual_score + 0.35 * vis.visual_surprise_score)),
            2,
        )
        story_completeness = round(completeness, 2)

        viral_score = round(
            min(
                98.8,
                max(
                    16.0,
                    0.25 * entertainment
                    + 0.20 * hook_val
                    + 0.20 * unexpectedness
                    + 0.15 * emotional_reaction
                    + 0.10 * visual_excitement
                    + 0.10 * story_completeness,
                ),
            ),
            1,
        )

        top_terms = nlp_ev.top_terms or []
        hook_text, alt_hooks = generate_clip_hooks(
            text=text,
            title=nlp_ev.title,
            gaming_event=gaming_event,
            detected_game=nlp_ev.detected_game,
            top_terms=top_terms,
        )
        social_content = generate_social_content(
            title=nlp_ev.title,
            text=text,
            hook_text=hook_text,
            gaming_event=gaming_event,
            detected_game=nlp_ev.detected_game,
            category=nlp_ev.primary_category,
            top_terms=top_terms,
        )

        event_label = GAMING_EVENT_LABELS.get(gaming_event, "Highlight Moment")
        reasons: list[str] = [f"{event_label} ({viral_score:.0f}/100 viral score)"]
        if unexpectedness >= 60:
            reasons.append("high unexpectedness spike")
        if audio_signals.dominant_signal not in ("quiet", "low_engagement"):
            reasons.append(f"strong {audio_signals.dominant_signal.replace('_', ' ')} audio")
        if vis.scene_cuts > 0:
            reasons.append(f"{vis.scene_cuts} dynamic scene transition{'s' if vis.scene_cuts > 1 else ''}")

        # Pick strongest timestamp between audio excitement peak and visual flash/motion peak
        strongest_abs = peak_audio_t if audio_signals.excited_reaction_score >= vis.visual_surprise_score else vis.peak_visual_time_sec
        strongest_rel = max(0.0, strongest_abs - start_t)
        strongest_desc = (
            f"{_format_mmss(strongest_abs)} ({strongest_rel:.1f}s into clip) — "
            f"Peak {audio_signals.dominant_signal.replace('_', ' ')} & visual intensity"
        )
        snippet_clean = " ".join(text.split()[:26])
        if len(text.split()) > 26:
            snippet_clean += "…"

        explanation = ClipExplanation(
            what_happens=f"{event_label}: \"{snippet_clean}\"",
            why_selected=(
                f"Ranked at {viral_score}/100 combining Entertainment ({entertainment:.0f}), "
                f"Hook ({hook_val:.0f}), Unexpectedness ({unexpectedness:.0f}), "
                f"and Emotional Reaction ({emotional_reaction:.0f})."
            ),
            what_makes_interesting=(
                f"Features {audio_signals.dominant_signal.replace('_', ' ')} audio cues"
                f"{' paired with visual burst/action spikes' if vis.visual_surprise_score >= 55 else ''}"
                f"{f' in {nlp_ev.detected_game}' if nlp_ev.detected_game else ''}."
            ),
            strongest_moment=strongest_desc,
            viral_score=viral_score,
            suggested_hook=hook_text,
        )

        scored.append(
            RankedClipCandidate(
                start=start_t,
                end=end_t,
                duration=round(end_t - start_t, 3),
                text=text,
                title=nlp_ev.title,
                category=nlp_ev.primary_category,
                secondary_categories=nlp_ev.secondary_categories,
                engagement_score=viral_score,
                viral_score=viral_score,
                score_breakdown=ScoreBreakdown(
                    nlp_score=nlp_ev.nlp_score,
                    audio_score=round(effective_audio, 2),
                    visual_score=vis.visual_score,
                    hook_score=hook_val,
                    completeness_score=story_completeness,
                    entertainment_score=entertainment,
                    unexpectedness_score=unexpectedness,
                    emotional_reaction_score=emotional_reaction,
                    visual_excitement_score=visual_excitement,
                ),
                ai_reason="; ".join(reasons).capitalize() + ".",
                preferred_crop_x_ratio=vis.crop_x,
                scene_cuts=vis.scene_cuts,
                audio_peaks=audio_peaks,
                embedding=nlp_ev.embedding,
                gaming_event=gaming_event,
                secondary_events=secondary_events,
                detected_game=nlp_ev.detected_game,
                hook_text=hook_text,
                alternative_hooks=alt_hooks,
                explanation=explanation,
                social_content=social_content,
                audio_signals=audio_signals,
                facecam_box=vis.facecam_box,
                action_center_x=vis.action_center_x,
            )
        )

    scored.sort(key=lambda c: c.viral_score, reverse=True)
    return scored


def select_and_rank_shorts(
    segments: list[TranscriptSegment],
    audio_profile: AudioEnergyProfile | None,
    visual_profile: VisualTimelineProfile | None,
    video_duration: float,
    target_shorts_count: int,
    settings: Settings,
    project_title: str = "",
    min_clip_duration: float | None = None,
    max_clip_duration: float | None = None,
) -> tuple[list[RankedClipCandidate], int]:
    """Generate 5-15 non-overlapping ranked clips with user-configured duration bounds & viral scoring."""
    pool = build_and_score_all_candidates(
        segments=segments,
        audio_profile=audio_profile,
        visual_profile=visual_profile,
        video_duration=video_duration,
        settings=settings,
        project_title=project_title,
        min_clip_duration=min_clip_duration,
        max_clip_duration=max_clip_duration,
    )
    if not pool:
        return [], 0

    desired = max(settings.min_shorts_count, min(settings.max_shorts_count, target_shorts_count))
    selected: list[RankedClipCandidate] = []
    category_counts: dict[MomentCategory, int] = {}

    def _conflicts_with_selected(cand: RankedClipCandidate, min_gap: float) -> bool:
        for chosen in selected:
            if not (cand.end + min_gap <= chosen.start or cand.start >= chosen.end + min_gap):
                return True
            if cand.embedding is not None and chosen.embedding is not None:
                cos_sim = float(np.dot(cand.embedding, chosen.embedding))
                if cos_sim >= 0.78:
                    return True
            if _token_jaccard(cand.text, chosen.text) >= 0.60:
                return True
        return False

    # Pass 1: strict non-overlap with >= 2.0s gap and category diversity bonus
    remaining = list(pool)
    while len(selected) < desired and remaining:
        best_idx = -1
        best_adj = -1.0
        for idx, cand in enumerate(remaining):
            if _conflicts_with_selected(cand, min_gap=2.0):
                continue
            cat_seen = category_counts.get(cand.category, 0)
            diversity_bonus = 3.5 if cat_seen == 0 else (-1.5 * max(0, cat_seen - 2))
            adj = cand.viral_score + diversity_bonus
            if adj > best_adj:
                best_adj = adj
                best_idx = idx
        if best_idx < 0:
            break
        chosen = remaining.pop(best_idx)
        selected.append(chosen)
        category_counts[chosen.category] = category_counts.get(chosen.category, 0) + 1

    # Pass 2: if fewer than min_shorts_count, relax temporal gap to 0.0s (still zero overlap!)
    if len(selected) < settings.min_shorts_count:
        for cand in pool:
            if len(selected) >= settings.min_shorts_count:
                break
            if cand in selected:
                continue
            overlap = any(not (cand.end <= s.start or cand.start >= s.end) for s in selected)
            if not overlap:
                selected.append(cand)

    selected.sort(key=lambda c: c.viral_score, reverse=True)
    return selected[: settings.max_shorts_count], len(pool)


def pick_replacement_candidate(
    segments: list[TranscriptSegment],
    audio_profile: AudioEnergyProfile | None,
    visual_profile: VisualTimelineProfile | None,
    video_duration: float,
    settings: Settings,
    existing_spans: list[tuple[float, float]],
    current_span: tuple[float, float],
    project_title: str = "",
    min_clip_duration: float | None = None,
    max_clip_duration: float | None = None,
) -> RankedClipCandidate | None:
    """Pick the highest-scoring alternative window when regenerating a single clip."""
    pool = build_and_score_all_candidates(
        segments=segments,
        audio_profile=audio_profile,
        visual_profile=visual_profile,
        video_duration=video_duration,
        settings=settings,
        project_title=project_title,
        min_clip_duration=min_clip_duration,
        max_clip_duration=max_clip_duration,
    )
    if not pool:
        return None

    other_spans = [sp for sp in existing_spans if abs(sp[0] - current_span[0]) > 0.5 or abs(sp[1] - current_span[1]) > 0.5]
    # First try finding a window that doesn't overlap other clips AND isn't identical to current_span
    for cand in pool:
        same_as_current = abs(cand.start - current_span[0]) < 1.2 and abs(cand.end - current_span[1]) < 1.2
        if same_as_current:
            continue
        if not any(not (cand.end <= s or cand.start >= e) for s, e in other_spans):
            return cand

    # Fallback: next highest window distinct from current_span
    for cand in pool:
        if abs(cand.start - current_span[0]) >= 1.5 or abs(cand.end - current_span[1]) >= 1.5:
            return cand
    return pool[0]
