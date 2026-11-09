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
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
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


def inspect_video_for_drm_and_duration(video_path: Path) -> Tuple[float, bool]:
    """
    Runs ffprobe to verify that `video_path` contains at least one readable video stream,
    extracts its duration in seconds, and checks whether any stream or format metadata
    indicates DRM / CENC encryption (`is_encrypted`).
    """
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(video_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"ffprobe container inspection failed: {result.stderr.strip()}")

    try:
        info = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise FFmpegError("Invalid JSON from ffprobe.") from exc

    streams = info.get("streams", [])
    fmt = info.get("format", {})

    has_video_stream = any(s.get("codec_type") == "video" for s in streams)
    if not has_video_stream:
        raise FFmpegError("File does not contain a valid video stream.")

    raw_dump = json.dumps(info).lower()
    is_encrypted = any(
        marker in raw_dump
        for marker in (
            "drm",
            "cenc",
            "widevine",
            "playready",
            "fairplay",
            "encryption_scheme",
            "encv",
            "enca",
        )
    )

    try:
        duration = float(fmt.get("duration", 0.0))
    except (TypeError, ValueError) as exc:
        raise FFmpegError("Could not determine video duration.") from exc

    return duration, is_encrypted


def probe_audio_duration(audio_path: Path) -> float:
    return probe_video_duration(audio_path)


def extract_audio_for_whisper(video_path: Path, output_wav_path: Path) -> Path:
    """Extracts a 16kHz mono PCM WAV track ideal for faster-whisper transcription."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "16000",
        "-ac",
        "1",
        str(output_wav_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"Audio extraction failed: {result.stderr.strip()}")
    return output_wav_path


def extract_full_quality_audio(video_path: Path, output_wav_path: Path) -> Path:
    """Extracts stereo 44.1kHz WAV audio for Demucs vocal/background separation."""
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(video_path),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        "44100",
        "-ac",
        "2",
        str(output_wav_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(
            f"Full quality audio extraction failed: {result.stderr.strip()}"
        )
    return output_wav_path


def compute_clamped_atempo(
    raw_duration: float,
    target_duration: float,
    min_tempo: float = 0.8,
    max_tempo: float = 1.3,
) -> float:
    """Computes the ffmpeg `atempo` multiplier clamped strictly to [0.8, 1.3]."""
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
    """Time-stretches a TTS clip using ffmpeg `atempo` (0.8x to 1.3x)."""
    tempo = compute_clamped_atempo(
        raw_duration=raw_duration,
        target_duration=target_duration,
        min_tempo=min_tempo,
        max_tempo=max_tempo,
    )
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_audio_path),
        "-filter:a",
        f"atempo={tempo}",
        "-ar",
        "24000",
        "-ac",
        "1",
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
        cmd = [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=24000:cl=mono:d={safe_duration}",
            "-c:a",
            "libmp3lame",
            "-q:a",
            "4",
            str(output_mp3_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise FFmpegError(f"Silent MP3 generation failed: {res.stderr.strip()}")
        return output_mp3_path

    inputs_args: List[str] = [
        "-f",
        "lavfi",
        "-i",
        f"anullsrc=r=24000:cl=mono:d={safe_duration}",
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
        "-filter_complex",
        filter_complex,
        "-map",
        "[outa]",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        str(output_mp3_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"Dubbed MP3 assembly failed: {result.stderr.strip()}")
    return output_mp3_path


def build_ducking_enable_expression(
    speech_intervals: List[Tuple[float, float]],
    padding_sec: float = 0.08,
) -> str:
    """
    Builds an ffmpeg timeline `enable` expression that activates the -6 dB ducking
    filter whenever a dubbed voice segment is speaking.
    """
    if not speech_intervals:
        return "0"

    sorted_iv = sorted(
        (max(0.0, s - padding_sec), max(0.0, e + padding_sec))
        for s, e in speech_intervals
        if e > s
    )
    if not sorted_iv:
        return "0"

    merged: List[Tuple[float, float]] = [sorted_iv[0]]
    for cur_s, cur_e in sorted_iv[1:]:
        prev_s, prev_e = merged[-1]
        if cur_s <= prev_e + 0.15:
            merged[-1] = (prev_s, max(prev_e, cur_e))
        else:
            merged.append((cur_s, cur_e))

    terms = [f"between(t,{s:.2f},{e:.2f})" for s, e in merged]
    return "+".join(terms)


def mix_dub_with_ducked_background(
    dub_voice_path: Path,
    background_stem_path: Path,
    speech_intervals: List[Tuple[float, float]],
    output_mp3_path: Path,
    duck_db: float = -6.0,
) -> Path:
    """
    Mixes the assembled dub speech track over the Demucs background stem (`no_vocals.wav`),
    ducking the background stem by `duck_db` (-6.0 dB) whenever the dub speaks.
    """
    linear_duck_gain = round(10 ** (duck_db / 20.0), 4)
    enable_expr = build_ducking_enable_expression(speech_intervals)

    filter_complex = (
        f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,"
        f"volume=volume={linear_duck_gain}:enable='{enable_expr}'[bg_ducked];"
        f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo[dub_voice];"
        f"[bg_ducked][dub_voice]amix=inputs=2:duration=first:"
        f"dropout_transition=0:normalize=0[mixed]"
    )

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(background_stem_path),
        "-i",
        str(dub_voice_path),
        "-filter_complex",
        filter_complex,
        "-map",
        "[mixed]",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "192k",
        str(output_mp3_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"Background ducking mix failed: {result.stderr.strip()}")
    return output_mp3_path
