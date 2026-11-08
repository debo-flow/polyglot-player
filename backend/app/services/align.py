import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from app.models import TranscriptSegment
from app.services.ffmpeg_service import FFmpegError, probe_media_duration

logger = logging.getLogger(__name__)

NORMAL_MAX_ATEMPO = 1.3
HARD_MAX_ATEMPO = 1.5


@dataclass
class AlignedClip:
    segment_id: int
    start: float
    slot_end: float
    effective_end: float
    original_duration: float
    aligned_duration: float
    atempo_factor: float
    overflowed_into_silence: bool
    exceeded_normal_cap: bool
    wav_path: Path


def build_atempo_filter_chain(factor: float) -> str:
    """
    Builds a valid ffmpeg `atempo` filter string for any positive speed factor.
    Since ffmpeg's `atempo` filter only accepts values in [0.5, 2.0], factors
    outside that range are chained (e.g., 2.5 -> "atempo=2.0,atempo=1.25",
    0.25 -> "atempo=0.5,atempo=0.5").
    """
    if factor <= 0:
        raise ValueError("atempo factor must be positive")

    if abs(factor - 1.0) < 1e-4:
        return "atempo=1.0"

    filters: List[str] = []
    remaining = factor

    while remaining > 2.0 + 1e-6:
        filters.append("atempo=2.0")
        remaining /= 2.0

    while remaining < 0.5 - 1e-6:
        filters.append("atempo=0.5")
        remaining /= 0.5

    filters.append(f"atempo={round(remaining, 4)}")
    return ",".join(filters)


def compute_segment_alignment_params(
    segment_id: int,
    seg_start: float,
    seg_end: float,
    next_seg_start: float,
    clip_duration: float,
) -> Tuple_Params := tuple[float, float, bool, bool]:
    """
    Applies the Stage 3 clip-fitting rules:
    1. Measure clip_duration vs segment slot (seg_end - seg_start).
    2. If clip_duration <= slot_duration: keep natural speed (1.0x, never slow down).
    3. If clip_duration > slot_duration:
       a) If speeding up within [1.0x, 1.3x] fits inside `slot_duration`, use `clip_duration / slot_duration`.
       b) If still too long at 1.3x, allow overflowing into the silence before `next_seg_start`
          (`available_window = next_seg_start - seg_start`, never overlapping the next clip).
          If `clip_duration / available_window <= 1.3`, use `max(1.0, clip_duration / available_window)`.
       c) If there isn't enough room even at 1.3x (`clip_duration / available_window > 1.3`),
          apply a gentler extra speed-up up to 1.5x (`min(1.5, clip_duration / available_window)`)
          and log a warning for that segment.

    Returns:
      (atempo_factor, max_allowed_duration, overflowed_into_silence, exceeded_normal_cap)
    """
    slot_duration = max(0.1, seg_end - seg_start)
    available_window = max(slot_duration, next_seg_start - seg_start)

    # Rule 1: Shorter than or equal to slot -> natural speed 1.0x (never slow down)
    if clip_duration <= slot_duration + 1e-3:
        return 1.0, slot_duration, False, False

    # Rule 2: Fits within original slot at <= 1.3x
    needed_for_slot = clip_duration / slot_duration
    if needed_for_slot <= NORMAL_MAX_ATEMPO + 1e-6:
        return round(needed_for_slot, 4), slot_duration, False, False

    # Rule 3: Overflow into silence before next_seg_start at up to 1.3x
    needed_for_window = clip_duration / available_window
    if needed_for_window <= NORMAL_MAX_ATEMPO + 1e-6:
        factor = max(1.0, round(needed_for_window, 4))
        return factor, available_window, True, False

    # Rule 4: Not enough silence gap even at 1.3x -> gentler extra speed-up up to 1.5x + log warning
    clamped_extra = min(HARD_MAX_ATEMPO, round(needed_for_window, 4))
    logger.warning(
        "Segment %d TTS clip (%.2fs) exceeds slot (%.2fs) and available window (%.2fs) at 1.3x; "
        "applying extra speed-up %.2fx (capped at 1.5x).",
        segment_id,
        clip_duration,
        slot_duration,
        available_window,
        clamped_extra,
    )
    return clamped_extra, available_window, True, True


def render_aligned_clip_wav(
    input_mp3_path: Path,
    output_wav_path: Path,
    atempo_factor: float,
    max_allowed_duration: float,
) -> Path:
    """
    Runs ffmpeg to apply the chained `atempo` filter and trims strictly to
    `max_allowed_duration` so a clip never overlaps the next segment.
    Outputs a 24kHz mono PCM WAV ready for track assembly.
    """
    output_wav_path.parent.mkdir(parents=True, exist_ok=True)
    filter_chain = build_atempo_filter_chain(atempo_factor)
    # Guard against any micro-overlap into the next segment
    full_filter = f"{filter_chain},atrim=0:{round(max_allowed_duration, 4)},asetpts=PTS-STARTPTS"

    cmd = [
        "ffmpeg",
        "-y",
        "-i", str(input_mp3_path),
        "-filter:a", full_filter,
        "-ar", "24000",
        "-ac", "1",
        "-c:a", "pcm_s16le",
        str(output_wav_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise FFmpegError(
            f"ffmpeg alignment failed for {input_mp3_path.name}: {res.stderr.strip()}"
        )
    return output_wav_path


def align_language_clips(
    video_dir: Path,
    lang: str,
    segments: List[TranscriptSegment],
    raw_clip_paths: Dict[int, Path],
    video_duration_seconds: float,
) -> List[AlignedClip]:
    """
    Measures and aligns every synthesized segment clip for `lang` according
    to the Stage 3 timing & silence-overflow rules.
    """
    align_dir = video_dir / "tts_aligned" / lang
    align_dir.mkdir(parents=True, exist_ok=True)

    sorted_segs = sorted(segments, key=lambda s: s.start)
    aligned_clips: List[AlignedClip] = []

    for idx, seg in enumerate(sorted_segs):
        raw_mp3 = raw_clip_paths.get(seg.id)
        if not raw_mp3 or not raw_mp3.exists():
            continue

        next_start = (
            sorted_segs[idx + 1].start
            if idx + 1 < len(sorted_segs)
            else max(video_duration_seconds, seg.end)
        )
        # Ensure next_start is at least seg.end
        next_start = max(seg.end, next_start)

        raw_duration = probe_media_duration(raw_mp3)
        factor, max_win, overflowed, exceeded_cap = compute_segment_alignment_params(
            segment_id=seg.id,
            seg_start=seg.start,
            seg_end=seg.end,
            next_seg_start=next_start,
            clip_duration=raw_duration,
        )

        out_wav = align_dir / f"{seg.id}_aligned.wav"
        render_aligned_clip_wav(
            input_mp3_path=raw_mp3,
            output_wav_path=out_wav,
            atempo_factor=factor,
            max_allowed_duration=max_win,
        )
        aligned_dur = probe_media_duration(out_wav)

        aligned_clips.append(
            AlignedClip(
                segment_id=seg.id,
                start=seg.start,
                slot_end=seg.end,
                effective_end=round(seg.start + aligned_dur, 4),
                original_duration=round(raw_duration, 4),
                aligned_duration=round(aligned_dur, 4),
                atempo_factor=factor,
                overflowed_into_silence=overflowed,
                exceeded_normal_cap=exceeded_cap,
                wav_path=out_wav,
            )
        )

    return aligned_clips
