import subprocess
from pathlib import Path
import numpy as np
import soundfile as sf

from app.models import TranscriptSegment
from app.services.ffmpeg_service import (
    build_ducking_enable_expression,
    mix_dub_with_ducked_background,
)
from app.services.tts_dub_service import assign_voices_to_speakers, get_voice_option


def test_speaker_to_voice_assignment_consistency_and_gender_pools():
    segments = [
        TranscriptSegment(
            id=1,
            start=0.0,
            end=2.5,
            text="नमस्ते, मैं पहली वक्ता हूँ।",
            speaker_id="SPEAKER_00",
            speaker_gender="female",
        ),
        TranscriptSegment(
            id=2,
            start=2.8,
            end=5.0,
            text="नमस्ते, मैं दूसरा वक्ता हूँ।",
            speaker_id="SPEAKER_01",
            speaker_gender="male",
        ),
        TranscriptSegment(
            id=3,
            start=5.5,
            end=8.0,
            text="और मैं तीसरी वक्ता हूँ।",
            speaker_id="SPEAKER_02",
            speaker_gender="female",
        ),
        TranscriptSegment(
            id=4,
            start=8.5,
            end=11.0,
            text="मैं फिर से बोल रही हूँ।",
            speaker_id="SPEAKER_00",
            speaker_gender="female",
        ),
        TranscriptSegment(
            id=5,
            start=11.2,
            end=14.0,
            text="मैं भी दोबारा बोल रहा हूँ।",
            speaker_id="SPEAKER_01",
            speaker_gender="male",
        ),
    ]

    voice_map_hi = assign_voices_to_speakers(
        segments=segments,
        lang="hi",
        preferred_voice_id="hi-IN-Neural2-D",
    )

    assert set(voice_map_hi.keys()) == {"SPEAKER_00", "SPEAKER_01", "SPEAKER_02"}
    assert voice_map_hi["SPEAKER_00"] == "hi-IN-Neural2-D"
    assert voice_map_hi["SPEAKER_00"] != voice_map_hi["SPEAKER_02"]
    assert get_voice_option(voice_map_hi["SPEAKER_00"]).gender == "female"
    assert get_voice_option(voice_map_hi["SPEAKER_02"]).gender == "female"
    assert get_voice_option(voice_map_hi["SPEAKER_01"]).gender == "male"

    voice_map_hi_second_run = assign_voices_to_speakers(
        segments=segments,
        lang="hi",
        preferred_voice_id="hi-IN-Neural2-D",
    )
    assert voice_map_hi == voice_map_hi_second_run


def test_build_ducking_enable_expression_merges_overlapping_windows():
    intervals = [(1.0, 2.5), (2.45, 4.0), (7.0, 8.5)]
    expr = build_ducking_enable_expression(intervals, padding_sec=0.0)
    assert expr == "between(t,1.00,4.00)+between(t,7.00,8.50)"


def test_background_ducking_mix_attenuates_background_by_6db(tmp_path: Path):
    sr = 44100
    duration = 3.0
    t = np.linspace(0, duration, int(sr * duration), endpoint=False)

    bg_wave = 0.4 * np.sin(2 * np.pi * 440.0 * t)
    bg_path = tmp_path / "background_stem.wav"
    sf.write(str(bg_path), bg_wave, sr)

    dub_wave = np.zeros_like(t)
    dub_path = tmp_path / "dub_voice_only.wav"
    sf.write(str(dub_path), dub_wave, sr)

    mixed_mp3_path = tmp_path / "dub_hi.mp3"
    mix_dub_with_ducked_background(
        dub_voice_path=dub_path,
        background_stem_path=bg_path,
        speech_intervals=[(1.0, 2.0)],
        output_mp3_path=mixed_mp3_path,
        duck_db=-6.0,
    )

    assert mixed_mp3_path.exists()
    assert mixed_mp3_path.stat().st_size > 1000

    decoded_wav = tmp_path / "decoded_mix.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(mixed_mp3_path), str(decoded_wav)],
        check=True,
        capture_output=True,
    )
    mixed_audio, mixed_sr = sf.read(str(decoded_wav))
    if mixed_audio.ndim > 1:
        mixed_audio = mixed_audio[:, 0]

    unducked_slice = mixed_audio[int(0.2 * mixed_sr) : int(0.7 * mixed_sr)]
    ducked_slice = mixed_audio[int(1.25 * mixed_sr) : int(1.75 * mixed_sr)]

    rms_unducked = float(np.sqrt(np.mean(unducked_slice**2)))
    rms_ducked = float(np.sqrt(np.mean(ducked_slice**2)))

    ratio = rms_ducked / rms_unducked
    assert 0.44 <= ratio <= 0.56
