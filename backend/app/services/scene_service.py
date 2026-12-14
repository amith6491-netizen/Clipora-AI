from dataclasses import dataclass
from pathlib import Path
import threading
from typing import Any, Callable

import cv2
import numpy as np
from scenedetect import ContentDetector, SceneManager, open_video

from app.core.cancellation import raise_if_cancelled
from app.models.schemas import FacecamBox

_FACE_CASCADE: Any = None


def _get_face_cascade() -> Any:
    global _FACE_CASCADE
    if _FACE_CASCADE is not None:
        return _FACE_CASCADE
    cascade_cls = getattr(cv2, "CascadeClassifier", None)
    haarcascades_dir = getattr(getattr(cv2, "data", None), "haarcascades", None)
    if cascade_cls is None or not haarcascades_dir:
        return None
    cascade_path = Path(haarcascades_dir) / "haarcascade_frontalface_default.xml"
    if cascade_path.exists():
        classifier = cascade_cls(str(cascade_path))
        if not classifier.empty():
            _FACE_CASCADE = classifier
    return _FACE_CASCADE


@dataclass
class SceneCut:
    start: float
    end: float


@dataclass
class VisualTimelineProfile:
    duration: float
    scenes: list[SceneCut]
    cut_timestamps: list[float]
    sample_times: np.ndarray
    motion_norm: np.ndarray
    sharpness_norm: np.ndarray
    face_presence: np.ndarray
    face_center_x: np.ndarray
    luminance_spike: np.ndarray | None = None
    action_center_x: np.ndarray | None = None
    facecam_box: FacecamBox | None = None


@dataclass
class VisualWindowAnalysis:
    visual_score: float
    scene_cuts: int
    crop_x: float
    action_center_x: float
    visual_surprise_score: float
    facecam_box: FacecamBox
    peak_visual_time_sec: float


def _detect_corner_label(cx: float, cy: float) -> str:
    horiz = "left" if cx < 0.5 else "right"
    vert = "top" if cy < 0.5 else "bottom"
    return f"{vert}_{horiz}"


def detect_scenes_and_visual_dynamics(
    video_path: Path,
    duration: float,
    progress_callback: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> VisualTimelineProfile:
    """Detect shot boundaries via PySceneDetect and sample motion/sharpness/faces/facecam via OpenCV."""
    raise_if_cancelled(cancel_event)
    if progress_callback:
        progress_callback(5.0, "Opening video stream for PySceneDetect shot analysis")

    video = open_video(str(video_path))
    scene_manager = SceneManager()
    scene_manager.add_detector(ContentDetector(threshold=27.0, min_scene_len=15))
    scene_manager.detect_scenes(video=video, show_progress=False)
    scene_list = scene_manager.get_scene_list()

    scenes: list[SceneCut] = []
    cut_timestamps: list[float] = []
    for start_tc, end_tc in scene_list:
        s_sec = round(float(start_tc.seconds), 3)
        e_sec = round(float(end_tc.seconds), 3)
        scenes.append(SceneCut(start=s_sec, end=e_sec))
        if s_sec > 0.2:
            cut_timestamps.append(s_sec)

    if not scenes:
        scenes.append(SceneCut(start=0.0, end=round(duration, 3)))

    if progress_callback:
        progress_callback(55.0, f"Detected {len(scenes)} scenes; analyzing OpenCV visual pacing & facecam")

    cap = cv2.VideoCapture(str(video_path))
    sample_interval = (
        4.0
        if duration >= 5400.0
        else (3.0 if duration >= 2700.0 else (1.5 if duration >= 900.0 else (1.0 if duration >= 120.0 else 0.5)))
    )
    sample_times_list: list[float] = []
    motion_vals: list[float] = []
    sharp_vals: list[float] = []
    lum_spike_vals: list[float] = []
    face_present_vals: list[float] = []
    face_x_vals: list[float] = []
    action_x_vals: list[float] = []
    corner_face_hits: dict[str, list[tuple[float, float, float, float]]] = {
        "top_left": [],
        "top_right": [],
        "bottom_left": [],
        "bottom_right": [],
    }

    face_cascade = _get_face_cascade()
    prev_gray: np.ndarray | None = None
    prev_mean_lum: float | None = None

    t = 0.25
    total_steps = max(1, int(duration / sample_interval))
    step_idx = 0

    try:
        while t < duration:
            raise_if_cancelled(cancel_event)
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000.0)
            ok, frame = cap.read()
            if not ok or frame is None:
                break

            small = cv2.resize(frame, (320, 180))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

            lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            sharp_vals.append(lap_var)

            mean_lum = float(np.mean(gray))
            if prev_gray is not None:
                diff = float(np.mean(cv2.absdiff(gray, prev_gray)))
                lum_jump = abs(mean_lum - (prev_mean_lum if prev_mean_lum is not None else mean_lum))
            else:
                diff = 0.0
                lum_jump = 0.0
            motion_vals.append(diff)
            lum_spike_vals.append(lum_jump + diff * 0.65)
            prev_gray = gray
            prev_mean_lum = mean_lum

            has_face = 0.0
            center_x = 0.5
            h_img, w_img = gray.shape[:2]
            if face_cascade is not None:
                faces = face_cascade.detectMultiScale(
                    gray,
                    scaleFactor=1.15,
                    minNeighbors=4,
                    minSize=(18, 18),
                )
                if len(faces) > 0:
                    largest = max(faces, key=lambda rect: rect[2] * rect[3])
                    fx, fy, fw, fh = largest
                    center_x = float(np.clip((fx + fw * 0.5) / w_img, 0.15, 0.85))
                    has_face = 1.0

                    # Record small localized corner webcam candidates (typical streamer overlay)
                    for r_x, r_y, r_w, r_h in faces:
                        nx, ny = r_x / w_img, r_y / h_img
                        nw, nh = r_w / w_img, r_h / h_img
                        fcx, fcy = nx + nw * 0.5, ny + nh * 0.5
                        in_horiz_corner = fcx <= 0.36 or fcx >= 0.64
                        in_vert_corner = fcy <= 0.42 or fcy >= 0.58
                        if nw <= 0.36 and nh <= 0.42 and in_horiz_corner and in_vert_corner:
                            c_label = _detect_corner_label(fcx, fcy)
                            # Expand slightly to include head/shoulders webcam border
                            box_w = min(0.38, max(0.18, nw * 2.1))
                            box_h = min(0.40, max(0.20, nh * 2.1))
                            box_x = float(np.clip(fcx - box_w * 0.5, 0.0, 1.0 - box_w))
                            box_y = float(np.clip(fcy - box_h * 0.42, 0.0, 1.0 - box_h))
                            corner_face_hits[c_label].append((box_x, box_y, box_w, box_h))

            # Track gameplay / main visual action saliency ignoring static top/bottom HUD strips
            edges = np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0))
            gameplay_band = edges[int(h_img * 0.08) : int(h_img * 0.88), :]
            col_energy = np.sum(gameplay_band, axis=0)
            total_energy = float(np.sum(col_energy))
            action_cx = 0.5
            if total_energy > 1e-3:
                xs = np.arange(w_img, dtype=np.float32)
                centroid = float(np.sum(xs * col_energy) / total_energy)
                action_cx = float(np.clip(centroid / w_img, 0.2, 0.8))

            if has_face < 0.5:
                center_x = action_cx

            face_present_vals.append(has_face)
            face_x_vals.append(center_x)
            action_x_vals.append(action_cx)
            sample_times_list.append(t)

            step_idx += 1
            if progress_callback and step_idx % 20 == 0:
                pct = min(98.0, 55.0 + (step_idx / total_steps) * 42.0)
                progress_callback(pct, f"Analyzed {step_idx} visual frames across {len(scenes)} scenes")

            t += sample_interval
    finally:
        cap.release()

    # Determine whether a persistent streamer corner facecam exists (>= 20% of frames in same corner)
    detected_facecam = FacecamBox(detected=False, corner="none", x=0.0, y=0.0, width=0.25, height=0.25)
    min_hits = max(3, int(len(sample_times_list) * 0.20))
    best_corner = max(corner_face_hits.items(), key=lambda kv: len(kv[1]))
    if len(best_corner[1]) >= min_hits:
        arr = np.asarray(best_corner[1], dtype=np.float32)
        detected_facecam = FacecamBox(
            detected=True,
            corner=best_corner[0],  # type: ignore[arg-type]
            x=round(float(np.median(arr[:, 0])), 3),
            y=round(float(np.median(arr[:, 1])), 3),
            width=round(float(np.median(arr[:, 2])), 3),
            height=round(float(np.median(arr[:, 3])), 3),
        )

    def _norm(vals: list[float]) -> np.ndarray:
        arr = np.asarray(vals, dtype=np.float32)
        if arr.size == 0:
            return arr
        lo = float(np.percentile(arr, 5))
        hi = float(np.percentile(arr, 95))
        if hi - lo < 1e-6:
            return np.full_like(arr, 0.5, dtype=np.float32)
        return np.clip((arr - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)

    if progress_callback:
        progress_callback(100.0, f"Scene & OpenCV analysis complete ({len(scenes)} scenes)")

    return VisualTimelineProfile(
        duration=duration,
        scenes=scenes,
        cut_timestamps=cut_timestamps,
        sample_times=np.asarray(sample_times_list, dtype=np.float32),
        motion_norm=_norm(motion_vals),
        sharpness_norm=_norm(sharp_vals),
        face_presence=np.asarray(face_present_vals, dtype=np.float32),
        face_center_x=np.asarray(face_x_vals, dtype=np.float32),
        luminance_spike=_norm(lum_spike_vals),
        action_center_x=np.asarray(action_x_vals, dtype=np.float32),
        facecam_box=detected_facecam,
    )


def score_visual_window(
    profile: VisualTimelineProfile | None,
    start: float,
    end: float,
) -> tuple[float, int, float]:
    """Return (visual_score_0_100, scene_cuts_in_window, preferred_face_x_ratio)."""
    analysis = analyze_visual_window(profile, start, end)
    return analysis.visual_score, analysis.scene_cuts, analysis.crop_x


def analyze_visual_window(
    profile: VisualTimelineProfile | None,
    start: float,
    end: float,
) -> VisualWindowAnalysis:
    """Detailed visual analysis including action focus, flash/explosion surprise, and facecam box."""
    mid_t = round(0.5 * (start + end), 2)
    default_cam = FacecamBox()
    if profile is None or profile.sample_times.size == 0:
        return VisualWindowAnalysis(50.0, 0, 0.5, 0.5, 25.0, default_cam, mid_t)

    facecam = profile.facecam_box or default_cam
    cuts_inside = sum(1 for c in profile.cut_timestamps if start <= c <= end)
    mask = (profile.sample_times >= start) & (profile.sample_times <= end)

    if not np.any(mask):
        pacing_bonus = min(1.0, cuts_inside / 3.0)
        return VisualWindowAnalysis(
            round(45.0 + pacing_bonus * 30.0, 2),
            cuts_inside,
            0.5,
            0.5,
            round(25.0 + pacing_bonus * 25.0, 1),
            facecam,
            mid_t,
        )

    win_times = profile.sample_times[mask]
    motion = float(np.mean(profile.motion_norm[mask]))
    sharp = float(np.mean(profile.sharpness_norm[mask]))
    face_mask = profile.face_presence[mask]
    face_ratio = float(np.mean(face_mask))

    if profile.action_center_x is not None and profile.action_center_x.size == profile.sample_times.size:
        action_x = float(np.median(profile.action_center_x[mask]))
    else:
        action_x = 0.5

    if np.any(face_mask > 0.5):
        valid_xs = profile.face_center_x[mask][face_mask > 0.5]
        crop_x = action_x if facecam.detected else float(np.median(valid_xs))
    else:
        crop_x = action_x

    if profile.luminance_spike is not None and profile.luminance_spike.size == profile.sample_times.size:
        win_spikes = profile.luminance_spike[mask]
        surprise_peak = float(np.percentile(win_spikes, 92))
        peak_idx = int(np.argmax(win_spikes))
        peak_t = round(float(win_times[peak_idx]), 2)
    else:
        win_m = profile.motion_norm[mask]
        surprise_peak = float(np.percentile(win_m, 92))
        peak_t = round(float(win_times[int(np.argmax(win_m))]), 2)

    cut_pacing = min(1.0, cuts_inside / 3.0) if cuts_inside <= 6 else 0.7
    visual_surprise = round(min(100.0, max(12.0, (0.60 * surprise_peak + 0.40 * cut_pacing) * 100.0)), 1)

    raw = 0.35 * motion + 0.25 * sharp + 0.25 * cut_pacing + 0.15 * face_ratio
    score = round(min(100.0, max(15.0, raw * 100.0)), 2)
    return VisualWindowAnalysis(
        visual_score=score,
        scene_cuts=cuts_inside,
        crop_x=round(crop_x, 3),
        action_center_x=round(action_x, 3),
        visual_surprise_score=visual_surprise,
        facecam_box=facecam,
        peak_visual_time_sec=peak_t,
    )
