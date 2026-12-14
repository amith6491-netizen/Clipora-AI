from dataclasses import dataclass
from pathlib import Path
import threading

import numpy as np
from scipy.io import wavfile
from scipy.signal import stft

from app.core.config import Settings
from app.core.media_tools import run_ffmpeg_command
from app.models.schemas import AudioSignals


@dataclass
class AudioEnergyProfile:
    sample_rate: int
    duration: float
    hop_seconds: float
    times: np.ndarray
    rms_norm: np.ndarray
    flux_norm: np.ndarray
    zcr_norm: np.ndarray
    excitement_curve: np.ndarray
    avg_energy: float
    peak_count: int


def extract_wav_audio(
    video_path: Path,
    wav_path: Path,
    settings: Settings,
    cancel_event: threading.Event | None = None,
) -> Path:
    """Extract 16kHz mono 16-bit PCM WAV audio from the video via FFmpeg."""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg_command(
        [
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(wav_path),
        ],
        settings=settings,
        cancel_event=cancel_event,
    )
    return wav_path


def _robust_normalize(arr: np.ndarray) -> np.ndarray:
    if arr.size == 0:
        return arr
    lo = float(np.percentile(arr, 5))
    hi = float(np.percentile(arr, 98))
    if hi - lo < 1e-8:
        return np.zeros_like(arr, dtype=np.float32)
    clipped = np.clip((arr - lo) / (hi - lo), 0.0, 1.0)
    return clipped.astype(np.float32)


def analyze_audio_dynamics(wav_path: Path, hop_seconds: float = 0.25) -> AudioEnergyProfile:
    """Compute acoustic energy, spectral flux, ZCR, and excitement envelope across the full audio."""
    sr, samples = wavfile.read(str(wav_path))
    if samples.ndim > 1:
        samples = samples.mean(axis=1)

    if np.issubdtype(samples.dtype, np.integer):
        max_val = float(np.iinfo(samples.dtype).max)
        signal = samples.astype(np.float32) / max(max_val, 1.0)
    else:
        signal = samples.astype(np.float32)

    duration = float(len(signal)) / float(sr) if sr > 0 else 0.0
    hop_samples = max(1, int(sr * hop_seconds))
    n_frames = max(1, len(signal) // hop_samples)

    trimmed = signal[: n_frames * hop_samples]
    if len(trimmed) < hop_samples:
        trimmed = np.pad(signal, (0, hop_samples - len(signal)))
        n_frames = 1

    frames = trimmed.reshape(n_frames, hop_samples)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-10)

    # Zero-crossing rate detects crisp vocal articulation and energetic laughter/applause
    signs = np.signbit(frames)
    zcr = np.mean(signs[:, 1:] != signs[:, :-1], axis=1).astype(np.float32)

    # Spectral flux via STFT aligned to hop windows
    _, _, zxx = stft(trimmed, fs=sr, nperseg=min(1024, hop_samples), noverlap=min(512, hop_samples // 2))
    mag = np.abs(zxx)
    if mag.shape[1] > 1:
        diff = np.maximum(0.0, mag[:, 1:] - mag[:, :-1])
        flux_raw = np.sqrt(np.mean(diff ** 2, axis=0))
        flux_interp = np.interp(
            np.linspace(0, 1, n_frames),
            np.linspace(0, 1, len(flux_raw)),
            flux_raw,
        )
    else:
        flux_interp = np.zeros(n_frames, dtype=np.float32)

    rms_norm = _robust_normalize(rms)
    flux_norm = _robust_normalize(flux_interp)
    zcr_norm = _robust_normalize(zcr)

    # Combined acoustic excitement signal
    excitement = np.clip(0.50 * rms_norm + 0.35 * flux_norm + 0.15 * zcr_norm, 0.0, 1.0)
    times = (np.arange(n_frames, dtype=np.float32) + 0.5) * hop_seconds

    # Count distinct high-energy spikes above 75th percentile + margin
    threshold = max(0.65, float(np.percentile(excitement, 80)))
    above = excitement >= threshold
    peak_count = int(np.sum(above[1:] & ~above[:-1])) if len(above) > 1 else int(np.any(above))

    return AudioEnergyProfile(
        sample_rate=sr,
        duration=duration,
        hop_seconds=hop_seconds,
        times=times,
        rms_norm=rms_norm,
        flux_norm=flux_norm,
        zcr_norm=zcr_norm,
        excitement_curve=excitement,
        avg_energy=float(np.mean(rms_norm)) if rms_norm.size else 0.0,
        peak_count=peak_count,
    )


def score_audio_window(
    profile: AudioEnergyProfile | None,
    start: float,
    end: float,
) -> tuple[float, float, int]:
    """Return (audio_score_0_100, speech_activity_ratio, excitement_peaks_in_window)."""
    if profile is None or profile.times.size == 0:
        return 45.0, 0.5, 0

    mask = (profile.times >= start) & (profile.times <= end)
    if not np.any(mask):
        idx = int(np.clip(np.searchsorted(profile.times, (start + end) * 0.5), 0, profile.times.size - 1))
        val = float(profile.excitement_curve[idx])
        return round(min(100.0, max(15.0, val * 100.0)), 2), 0.7, 0

    win_exc = profile.excitement_curve[mask]
    win_rms = profile.rms_norm[mask]

    mean_exc = float(np.mean(win_exc))
    peak_exc = float(np.percentile(win_exc, 90))
    dynamic_range = float(np.std(win_exc))
    active_ratio = float(np.mean(win_rms >= 0.18))

    # Reward energetic delivery + dynamic shifts + low dead-air
    raw = (
        0.40 * mean_exc
        + 0.30 * peak_exc
        + 0.15 * min(1.0, dynamic_range * 3.0)
        + 0.15 * active_ratio
    )
    score = round(min(100.0, max(5.0, raw * 100.0)), 2)

    threshold = max(0.65, float(np.percentile(profile.excitement_curve, 82)))
    above = win_exc >= threshold
    peaks = int(np.sum(above[1:] & ~above[:-1])) if len(above) > 1 else int(np.any(above))
    return score, round(active_ratio, 3), peaks


def analyze_audio_intelligence_window(
    profile: AudioEnergyProfile | None,
    start: float,
    end: float,
    word_count: int,
    text: str,
) -> tuple[AudioSignals, float]:
    """Classify shouting, laughter, unexpected sounds, excited reactions, conversation, and silence."""
    mid_time = round(0.5 * (start + end), 2)
    win_dur = max(1.0, end - start)
    words_per_sec = word_count / win_dur

    if profile is None or profile.times.size == 0:
        conv_base = round(min(90.0, max(20.0, words_per_sec * 28.0)), 1)
        return (
            AudioSignals(
                conversation_score=conv_base,
                silence_ratio=0.35 if word_count < 8 else 0.15,
                dominant_signal="conversation" if word_count >= 8 else "quiet",
            ),
            mid_time,
        )

    mask = (profile.times >= start) & (profile.times <= end)
    if not np.any(mask):
        return AudioSignals(silence_ratio=0.4, dominant_signal="quiet"), mid_time

    win_times = profile.times[mask]
    win_rms = profile.rms_norm[mask]
    win_flux = profile.flux_norm[mask]
    win_zcr = profile.zcr_norm[mask]
    win_exc = profile.excitement_curve[mask]

    global_med_rms = max(0.06, float(np.median(profile.rms_norm)))
    silence_ratio = round(float(np.mean(win_rms < 0.15)), 3)
    active_ratio = 1.0 - silence_ratio

    # 1. Sudden shouting intensity (abrupt RMS surge > 2.2x baseline + top 95th percentile energy)
    spike_ratio = float(np.mean(win_rms >= min(0.95, global_med_rms * 2.2)))
    rms_p95 = float(np.percentile(win_rms, 95))
    rms_std = float(np.std(win_rms))
    shouting = round(min(100.0, max(5.0, (0.50 * rms_p95 + 0.35 * min(1.0, spike_ratio * 2.0) + 0.15 * min(1.0, rms_std * 3.0)) * 100.0)), 1)

    # 2. Unexpected sound bursts (sharp spectral flux transient spikes relative to local median)
    flux_p95 = float(np.percentile(win_flux, 95))
    flux_med = float(np.median(win_flux))
    transient_delta = max(0.0, flux_p95 - flux_med)
    unexpected_sound = round(min(100.0, max(5.0, (0.55 * flux_p95 + 0.45 * min(1.0, transient_delta * 2.2)) * 100.0)), 1)

    # 3. Laughter cadence (pulsed RMS modulation + high-ZCR vocal bursts + laugh cues)
    if win_rms.size >= 4:
        rms_diff = np.abs(np.diff(win_rms))
        pulsed_modulation = float(np.mean(rms_diff))
    else:
        pulsed_modulation = 0.0
    zcr_mean = float(np.mean(win_zcr))
    laugh_cues = 1.0 if any(tok in text.lower() for tok in ("haha", "lol", "laugh", "funny", "bro", "dead", "wtf")) else 0.0
    laughter = round(
        min(
            100.0,
            max(5.0, (0.42 * min(1.0, pulsed_modulation * 5.0) + 0.33 * zcr_mean + 0.25 * laugh_cues) * 100.0),
        ),
        1,
    )

    # 4. Excited reaction (sustained high RMS + spectral flux + excitement envelope)
    exc_mean = float(np.mean(win_exc))
    exc_p90 = float(np.percentile(win_exc, 90))
    excited_reaction = round(min(100.0, max(8.0, (0.55 * exc_p90 + 0.45 * exc_mean) * 100.0)), 1)

    # 5. Emotional dialogue (active vocal speech + dynamic modulation without pure silence)
    emotional_dialogue = round(
        min(100.0, max(10.0, (0.45 * active_ratio + 0.35 * min(1.0, rms_std * 3.2) + 0.20 * exc_mean) * 100.0)),
        1,
    )

    # 6. Conversation clarity (consistent 1.6-4.0 wps speech + active ratio + moderate dynamic stability)
    wps_norm = min(1.0, words_per_sec / 3.2) if words_per_sec <= 4.5 else max(0.4, 1.0 - (words_per_sec - 4.5) * 0.15)
    conversation = round(min(100.0, max(8.0, (0.55 * wps_norm + 0.45 * active_ratio) * 100.0)), 1)

    candidates = {
        "shouting": shouting,
        "unexpected_sound": unexpected_sound,
        "laughter": laughter,
        "excited_reaction": excited_reaction,
        "emotional_dialogue": emotional_dialogue,
        "conversation": conversation,
    }
    dominant = max(candidates.items(), key=lambda kv: kv[1])[0]
    if silence_ratio > 0.65 and word_count < 6:
        dominant = "low_engagement"

    peak_idx = int(np.argmax(win_exc))
    peak_time = round(float(win_times[peak_idx]), 2)

    return (
        AudioSignals(
            excited_reaction_score=excited_reaction,
            shouting_intensity=shouting,
            laughter_score=laughter,
            emotional_dialogue_score=emotional_dialogue,
            unexpected_sound_score=unexpected_sound,
            conversation_score=conversation,
            silence_ratio=silence_ratio,
            dominant_signal=dominant,
        ),
        peak_time,
    )
