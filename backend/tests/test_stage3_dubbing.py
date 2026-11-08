import logging
from pathlib import Path
from typing import List
from pydub import AudioSegment
from pydub.generators import Sine
import pytest

from app.models import TranscriptSegment
from app.services.align import (
    align_language_clips,
    build_atempo_filter_chain,
    compute_segment_alignment_params,
)
from app.services.assemble import assemble_language_dub_track
from app.services.ffmpeg_service import probe_media_duration
from app.services.tts import synthesize_language_segments


class FakeTTSResponse:
    def __init__(self, audio_content: bytes):
        self.audio_content = audio_content


class FakeTTSClient:
    """Deterministic fake Google Cloud TTS client that counts calls and returns valid MP3 bytes."""

    def __init__(self, mp3_bytes: bytes):
        self.mp3_bytes = mp3_bytes
        self.call_count = 0

    def synthesize_speech(self, input, voice, audio_config):
        self.call_count += 1
        return FakeTTSResponse(self.mp3_bytes)


def _make_sine_mp3(path: Path, duration_ms: int) -> Path:
    tone = Sine(440).to_audio_segment(duration=duration_ms).set_frame_rate(24000).set_channels(1)
    tone.export(str(path), format="mp3")
    return path


def test_atempo_filter_chaining():
    # Inside [0.5, 2.0] -> single atempo filter
    assert build_atempo_filter_chain(1.0) == "atempo=1.0"
    assert build_atempo_filter_chain(1.25) == "atempo=1.25"
    assert build_atempo_filter_chain(0.8) == "atempo=0.8"

    # Above 2.0 -> chains 2.0 multipliers
    chain_high = build_atempo_filter_chain(2.5)
    assert chain_high == "atempo=2.0,atempo=1.25"

    chain_very_high = build_atempo_filter_chain(5.0)
    assert chain_very_high == "atempo=2.0,atempo=2.0,atempo=1.25"

    # Below 0.5 -> chains 0.5 multipliers
    chain_low = build_atempo_filter_chain(0.25)
    assert chain_low == "atempo=0.5,atempo=0.5"


def test_clip_fitting_rules_shorter_longer_overflow_and_extra_speedup(caplog):
    # 1. Shorter clip than slot (1.4s clip in 2.0s slot) -> stays at 1.0x (never slowed down)
    factor, win, overflowed, exceeded = compute_segment_alignment_params(
        segment_id=1,
        seg_start=0.0,
        seg_end=2.0,
        next_seg_start=3.0,
        clip_duration=1.4,
    )
    assert factor == 1.0
    assert overflowed is False
    assert exceeded is False

    # 2. Longer clip than slot, fits within 1.3x (2.4s clip in 2.0s slot -> 1.2x)
    factor, win, overflowed, exceeded = compute_segment_alignment_params(
        segment_id=2,
        seg_start=2.0,
        seg_end=4.0,
        next_seg_start=5.0,
        clip_duration=2.4,
    )
    assert factor == pytest.approx(1.2, rel=1e-3)
    assert win == pytest.approx(2.0, rel=1e-3)
    assert overflowed is False
    assert exceeded is False

    # 3. Still too long at 1.3x for slot (3.0s clip in 2.0s slot), but next segment starts at 5.0s
    # (available window = 3.0s -> overflows into silence at 1.0x without overlapping next clip)
    factor, win, overflowed, exceeded = compute_segment_alignment_params(
        segment_id=3,
        seg_start=2.0,
        seg_end=4.0,
        next_seg_start=5.0,
        clip_duration=3.0,
    )
    assert factor == pytest.approx(1.0, rel=1e-3)
    assert win == pytest.approx(3.0, rel=1e-3)
    assert overflowed is True
    assert exceeded is False

    # 4. Not enough silence room even at 1.3x (2.9s clip in 2.0s slot, next segment immediately at 4.0s)
    # -> applies gentler extra speed-up up to 1.5x (2.9 / 2.0 = 1.45x) and logs a warning
    with caplog.at_level(logging.WARNING):
        factor, win, overflowed, exceeded = compute_segment_alignment_params(
            segment_id=4,
            seg_start=2.0,
            seg_end=4.0,
            next_seg_start=4.0,
            clip_duration=2.9,
        )
    assert factor == pytest.approx(1.45, rel=1e-3)
    assert overflowed is True
    assert exceeded is True
    assert "applying extra speed-up" in caplog.text


def test_final_assembled_track_duration_matches_video_within_50ms(tmp_path: Path):
    video_dir = tmp_path / "vid_dur_test"
    video_dir.mkdir(parents=True, exist_ok=True)

    clip1 = _make_sine_mp3(video_dir / "c1.mp3", duration_ms=1200)
    clip2 = _make_sine_mp3(video_dir / "c2.mp3", duration_ms=1800)

    segments = [
        TranscriptSegment(id=1, start=0.5, end=2.0, text="First segment"),
        TranscriptSegment(id=2, start=2.5, end=4.0, text="Second segment"),
    ]
    raw_clips = {1: clip1, 2: clip2}
    target_video_duration = 6.25

    aligned = align_language_clips(
        video_dir=video_dir,
        lang="en",
        segments=segments,
        raw_clip_paths=raw_clips,
        video_duration_seconds=target_video_duration,
    )

    dub_mp3 = assemble_language_dub_track(
        video_dir=video_dir,
        lang="en",
        aligned_clips=aligned,
        video_duration_seconds=target_video_duration,
    )

    assert dub_mp3.exists()
    actual_duration = probe_media_duration(dub_mp3)
    # Must match video duration within 50 ms (0.050s)
    assert abs(actual_duration - target_video_duration) <= 0.050


def test_tts_cache_reuse_on_rerun_and_source_language_skip(tmp_path: Path):
    video_dir = tmp_path / "vid_cache_test"
    video_dir.mkdir(parents=True, exist_ok=True)

    sample_mp3 = _make_sine_mp3(tmp_path / "sample.mp3", duration_ms=600)
    fake_client = FakeTTSClient(sample_mp3.read_bytes())

    segments = [
        TranscriptSegment(id=1, start=0.0, end=1.0, text="Hello world"),
        TranscriptSegment(id=2, start=1.2, end=2.5, text="Testing cache"),
        TranscriptSegment(id=3, start=2.8, end=4.0, text="Third line"),
    ]

    # 1. Source language ('hi') must be skipped completely
    skipped = synthesize_language_segments(
        video_dir=video_dir,
        segments=segments,
        target_lang="hi",
        source_lang="hi",
        client=fake_client,
    )
    assert skipped == {}
    assert fake_client.call_count == 0

    # 2. First run for 'bn' synthesizes all 3 segments and caches them under /tts/bn/{id}.mp3
    first_paths = synthesize_language_segments(
        video_dir=video_dir,
        segments=segments,
        target_lang="bn",
        source_lang="hi",
        client=fake_client,
    )
    assert len(first_paths) == 3
    assert fake_client.call_count == 3
    assert (video_dir / "tts" / "bn" / "1.mp3").exists()

    # 3. Second run for 'bn' reuses cached MP3s with 0 new TTS API calls
    second_paths = synthesize_language_segments(
        video_dir=video_dir,
        segments=segments,
        target_lang="bn",
        source_lang="hi",
        force_refresh=False,
        client=fake_client,
    )
    assert len(second_paths) == 3
    assert fake_client.call_count == 3
