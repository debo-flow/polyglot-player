import json
import subprocess
from pathlib import Path
from typing import List, Tuple


class FFmpegError(RuntimeError):
    pass


def probe_video_duration(media_path: Path) -> float:
    """Uses ffprobe to determine the exact duration of a video or audio file in seconds."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json",
        str(media_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"ffprobe failed: {result.stderr.strip()}")
    try:
        info = json.loads(result.stdout)
        return float(info["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        raise FFmpegError(f"Could not parse media duration: {exc}") from exc


def probe_audio_duration(audio_path: Path) -> float:
    return probe_video_duration(audio_path)


def extract_audio_for_whisper(video_path: Path, output_wav_path: Path) -> Path:
    """Extracts a 16kHz mono PCM WAV track ideal for faster-whisper transcription."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i", str(video_path),
        "-vn",
        "-acodec", "pcm_s16le",
        "-ar", "16000",
        "-ac", "1",
        str(output_wav_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"Audio extraction failed: {result.stderr.strip()}")
    return output_wav_path


def compute_clamped_atempo(
    raw_duration: float,
    target_duration: float,
    min_tempo: float = 0.8,
    max_tempo: float = 1.3,
) -> float:
    """
    Computes the ffmpeg `atempo` multiplier needed to fit `raw_duration` into
    `target_duration`, clamped strictly to [0.8, 1.3].
    """
    if target_duration <= 0 or raw_duration <= 0:
        return 1.0
    ratio = raw_duration / target_duration
    clamped = max(min_tempo, min(max_tempo, ratio))
    return round(clamped, 3)


def time_stretch_audio_segment(
    input_audio_path: Path,
    output_wav_path: Path,
    raw_duration: float,
    target_duration: float,
    min_tempo: float = 0.8,
    max_tempo: float = 1.3,
) -> Path:
    """
    Time-stretches a synthesized TTS clip using ffmpeg `atempo` (0.8x to 1.3x)
    and outputs a normalized 24kHz mono WAV segment.
    """
    tempo = compute_clamped_atempo(
        raw_duration=raw_duration,
        target_duration=target_duration,
        min_tempo=min_tempo,
        max_tempo=max_tempo,
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-i", str(input_audio_path),
        "-filter:a", f"atempo={tempo}",
        "-ar", "24000",
        "-ac", "1",
        str(output_wav_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"ffmpeg atempo time-stretch failed: {result.stderr.strip()}")
    return output_wav_path


def assemble_dubbed_track_mp3(
    timed_clips: List[Tuple[Path, float]],
    total_duration_seconds: float,
    output_mp3_path: Path,
) -> Path:
    """
    Places each time-stretched segment clip at its exact `start` timestamp
    on a silent base track of length `total_duration_seconds`, and exports a single MP3.
    """
    safe_duration = max(1.0, round(total_duration_seconds, 3))

    if not timed_clips:
        # Export a silent MP3 if there are no spoken segments
        cmd = [
            "ffmpeg",
            "-y",
            "-f", "lavfi",
            "-i", f"anullsrc=r=24000:cl=mono:d={safe_duration}",
            "-c:a", "libmp3lame",
            "-q:a", "4",
            str(output_mp3_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise FFmpegError(f"Silent MP3 generation failed: {res.stderr.strip()}")
        return output_mp3_path

    # Build ffmpeg filter_complex: input 0 is silent base track, inputs 1..N are segments
    inputs_args: List[str] = [
        "-f", "lavfi",
        "-i", f"anullsrc=r=24000:cl=mono:d={safe_duration}",
    ]
    filter_parts: List[str] = []
    mix_labels: List[str] = ["[0:a]"]

    for idx, (clip_path, start_sec) in enumerate(timed_clips, start=1):
        inputs_args.extend(["-i", str(clip_path)])
        delay_ms = max(0, int(round(start_sec * 1000)))
        label = f"[s{idx}]"
        filter_parts.append(f"[{idx}:a]adelay={delay_ms}|{delay_ms}{label}")
        mix_labels.append(label)

    num_inputs = len(mix_labels)
    amix_filter = (
        f"{''.join(mix_labels)}amix=inputs={num_inputs}:duration=first:"
        f"dropout_transition=0:normalize=0[outa]"
    )
    filter_parts.append(amix_filter)
    filter_complex = ";".join(filter_parts)

    cmd = [
        "ffmpeg",
        "-y",
        *inputs_args,
        "-filter_complex", filter_complex,
        "-map", "[outa]",
        "-c:a", "libmp3lame",
        "-b:a", "128k",
        str(output_mp3_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"Dubbed MP3 assembly failed: {result.stderr.strip()}")
    return output_mp3_path
