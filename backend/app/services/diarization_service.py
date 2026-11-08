import logging
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import numpy as np
import soundfile as sf

from app.config import SUPPORTED_LANGUAGES, settings
from app.models import SpeakerGender, TranscriptSegment, VoiceOption

logger = logging.getLogger(__name__)

# Curated Google Cloud TTS Voice Pool (Chirp HD, Studio & Neural2 voices)
VOICE_CATALOG: Dict[str, List[VoiceOption]] = {
    "hi": [
        VoiceOption(
            voice_id="hi-IN-Neural2-A",
            language="hi",
            name="Aditi (Neural2 Female)",
            gender=SpeakerGender.FEMALE,
            tier="Neural2",
        ),
        VoiceOption(
            voice_id="hi-IN-Neural2-D",
            language="hi",
            name="Kavya (Neural2 Female)",
            gender=SpeakerGender.FEMALE,
            tier="Neural2",
        ),
        VoiceOption(
            voice_id="hi-IN-Neural2-B",
            language="hi",
            name="Aarav (Neural2 Male)",
            gender=SpeakerGender.MALE,
            tier="Neural2",
        ),
        VoiceOption(
            voice_id="hi-IN-Neural2-C",
            language="hi",
            name="Rohan (Neural2 Male)",
            gender=SpeakerGender.MALE,
            tier="Neural2",
        ),
    ],
    "bn": [
        VoiceOption(
            voice_id="bn-IN-Wavenet-A",
            language="bn",
            name="Ananya (WaveNet Female)",
            gender=SpeakerGender.FEMALE,
            tier="WaveNet",
        ),
        VoiceOption(
            voice_id="bn-IN-Wavenet-C",
            language="bn",
            name="Moumita (WaveNet Female)",
            gender=SpeakerGender.FEMALE,
            tier="WaveNet",
        ),
        VoiceOption(
            voice_id="bn-IN-Wavenet-B",
            language="bn",
            name="Debashish (WaveNet Male)",
            gender=SpeakerGender.MALE,
            tier="WaveNet",
        ),
        VoiceOption(
            voice_id="bn-IN-Wavenet-D",
            language="bn",
            name="Sagnik (WaveNet Male)",
            gender=SpeakerGender.MALE,
            tier="WaveNet",
        ),
    ],
    "en": [
        VoiceOption(
            voice_id="en-US-Journey-F",
            language="en",
            name="Clara (Chirp Journey Female)",
            gender=SpeakerGender.FEMALE,
            tier="Chirp",
        ),
        VoiceOption(
            voice_id="en-US-Studio-O",
            language="en",
            name="Maya (Studio Female)",
            gender=SpeakerGender.FEMALE,
            tier="Studio",
        ),
        VoiceOption(
            voice_id="en-US-Journey-D",
            language="en",
            name="Marcus (Chirp Journey Male)",
            gender=SpeakerGender.MALE,
            tier="Chirp",
        ),
        VoiceOption(
            voice_id="en-US-Studio-Q",
            language="en",
            name="Liam (Studio Male)",
            gender=SpeakerGender.MALE,
            tier="Studio",
        ),
    ],
}

# Pitch threshold in Hz separating typical adult male (<165 Hz) and female (>=165 Hz) F0
MALE_FEMALE_PITCH_HZ_THRESHOLD = 165.0


def get_voice_catalog() -> Dict[str, List[VoiceOption]]:
    return VOICE_CATALOG


def estimate_fundamental_freq_hz(samples: np.ndarray, sample_rate: int) -> float:
    """
    Estimates median fundamental frequency (F0 in Hz) of a speech waveform segment
    using frame-level autocorrelation over voiced frames (75 Hz - 350 Hz).
    """
    if samples.ndim > 1:
        samples = np.mean(samples, axis=1)

    frame_len = int(0.04 * sample_rate)  # 40ms window
    hop_len = int(0.02 * sample_rate)    # 20ms hop
    if len(samples) < frame_len:
        return 140.0

    min_lag = max(1, int(sample_rate / 350.0))
    max_lag = int(sample_rate / 75.0)
    f0_estimates: List[float] = []

    for start in range(0, len(samples) - frame_len, hop_len):
        frame = samples[start : start + frame_len]
        rms = float(np.sqrt(np.mean(frame ** 2)))
        if rms < 0.015:  # Skip unvoiced / silent frames
            continue

        frame = frame - np.mean(frame)
        windowed = frame * np.hanning(len(frame))
        corr = np.correlate(windowed, windowed, mode="full")
        corr = corr[len(corr) // 2 :]

        if max_lag >= len(corr):
            continue

        search_region = corr[min_lag:max_lag]
        if len(search_region) == 0:
            continue

        peak_offset = int(np.argmax(search_region))
        best_lag = min_lag + peak_offset
        if corr[0] > 0 and (corr[best_lag] / corr[0]) >= 0.25:
            f0_estimates.append(float(sample_rate / best_lag))

    if not f0_estimates:
        return 140.0
    return float(np.median(f0_estimates))


def classify_gender_from_pitch(pitch_hz: float) -> SpeakerGender:
    """Classifies speaker gender from median F0 fundamental frequency in Hz."""
    if pitch_hz >= MALE_FEMALE_PITCH_HZ_THRESHOLD:
        return SpeakerGender.FEMALE
    return SpeakerGender.MALE


def _run_pyannote_diarization(
    wav_path: Path,
) -> Optional[List[Tuple[float, float, str]]]:
    """
    Attempts neural speaker diarization using `pyannote.audio` if `HF_AUTH_TOKEN` is set.
    Returns a list of `(turn_start, turn_end, speaker_label)` tuples, or None to trigger
    acoustic pitch clustering fallback.
    """
    if not settings.hf_auth_token:
        return None
    try:
        from pyannote.audio import Pipeline

        pipeline = Pipeline.from_pretrained(
            settings.pyannote_model,
            use_auth_token=settings.hf_auth_token,
        )
        diarization = pipeline(str(wav_path))
        turns: List[Tuple[float, float, str]] = []
        for turn, _, speaker in diarization.itertracks(yield_label=True):
            turns.append((float(turn.start), float(turn.end), str(speaker)))
        return turns
    except Exception as exc:
        logger.warning(
            "pyannote.audio diarization unavailable (%s); falling back to pitch clustering.",
            exc,
        )
        return None


def diarize_segments_with_pitch(
    wav_path: Path,
    segments: List[TranscriptSegment],
) -> Tuple[List[TranscriptSegment], Dict[str, SpeakerGender]]:
    """
    Assigns a consistent `speaker_id` (e.g. `SPEAKER_00`, `SPEAKER_01`) and
    detected `speaker_gender` (`male` / `female`) to every transcript segment.
    """
    if not segments:
        return [], {}

    samples, sr = sf.read(str(wav_path), dtype="float32")
    if samples.ndim > 1:
        samples = np.mean(samples, axis=1)

    pyannote_turns = _run_pyannote_diarization(wav_path)
    segment_pitches: Dict[int, float] = {}

    for seg in segments:
        s_idx = max(0, int(seg.start * sr))
        e_idx = min(len(samples), int(seg.end * sr))
        clip = samples[s_idx:e_idx]
        segment_pitches[seg.id] = estimate_fundamental_freq_hz(clip, sr)

    speaker_pitches: Dict[str, List[float]] = {}
    updated_segments: List[TranscriptSegment] = []

    for seg in segments:
        pitch = segment_pitches[seg.id]
        assigned_speaker: Optional[str] = None

        if pyannote_turns:
            # Find pyannote turn with maximum temporal overlap with [seg.start, seg.end]
            best_overlap = 0.0
            for t_start, t_end, spk_label in pyannote_turns:
                overlap = max(0.0, min(seg.end, t_end) - max(seg.start, t_start))
                if overlap > best_overlap:
                    best_overlap = overlap
                    assigned_speaker = spk_label

        if not assigned_speaker:
            # Acoustic F0 clustering fallback: group speakers by pitch band & gender
            assigned_speaker = (
                "SPEAKER_00" if pitch < MALE_FEMALE_PITCH_HZ_THRESHOLD else "SPEAKER_01"
            )

        speaker_pitches.setdefault(assigned_speaker, []).append(pitch)
        seg_copy = seg.model_copy(deep=True)
        seg_copy.speaker_id = assigned_speaker
        updated_segments.append(seg_copy)

    # Normalize speaker IDs in order of first appearance (SPEAKER_00, SPEAKER_01, ...)
    appearance_order: Dict[str, str] = {}
    for seg in updated_segments:
        raw_spk = seg.speaker_id or "SPEAKER_00"
        if raw_spk not in appearance_order:
            appearance_order[raw_spk] = f"SPEAKER_{len(appearance_order):02d}"
        seg.speaker_id = appearance_order[raw_spk]

    speaker_genders: Dict[str, SpeakerGender] = {}
    for raw_spk, norm_spk in appearance_order.items():
        median_f0 = float(np.median(speaker_pitches.get(raw_spk, [140.0])))
        speaker_genders[norm_spk] = classify_gender_from_pitch(median_f0)

    for seg in updated_segments:
        seg.speaker_gender = speaker_genders.get(
            seg.speaker_id or "SPEAKER_00", SpeakerGender.MALE
        )

    return updated_segments, speaker_genders


def assign_voices_to_speakers(
    segments: List[TranscriptSegment],
    speaker_genders: Optional[Dict[str, SpeakerGender]] = None,
    preferred_voices: Optional[Dict[str, str]] = None,
) -> Dict[str, Dict[str, str]]:
    """
    Deterministically maps each `speaker_id` to a specific TTS voice per language:
      `{lang: {speaker_id: voice_id}}`
    Guarantees:
    1. The same speaker always receives the exact same voice throughout the video.
    2. Different speakers receive distinct voices from the language's gender voice pool.
    3. If `preferred_voices[lang]` is specified by the user, the primary speaker
       (`SPEAKER_00`) uses that preferred voice, and other speakers get distinct voices.
    """
    
