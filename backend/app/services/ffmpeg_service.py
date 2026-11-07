import json
import subprocess
from pathlib import Path


class FFmpegError(RuntimeError):
    pass


def probe_video_duration(video_path: Path) -> float:
    """Uses ffprobe to determine the exact duration of the uploaded video in seconds."""
    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json",
        str(video_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise FFmpegError(f"ffprobe failed: {result.stderr.strip()}")
    try:
        info = json.loads(result.stdout)
        return float(info["format"]["duration"])
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        raise FFmpegError(f"Could not parse video duration: {exc}") from exc


def extract_audio_for_whisper(video_path: Path, output_wav_path: Path) -> Path:
    """
    Extracts a 16kHz mono PCM WAV track ideal for faster-whisper transcription.
    """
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
