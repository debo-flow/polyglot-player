import logging
import shutil
import subprocess
from pathlib import Path
from typing import List
from pydub import AudioSegment

from app.services.align import AlignedClip
from app.services.ffmpeg_service import FFmpegError, probe_media_duration

logger = logging.getLogger(__name__)


def assemble_language_dub_track(
    video_dir: Path,
    lang: str,
    aligned_clips: List[AlignedClip],
    video_duration_seconds: float,
) -> Path:
    """
    Assembles all aligned clips for `lang` onto a silent base track matching
    `video_duration_seconds`, normalizes loudness (`loudnorm`), and exports
    `/data/{video_id}/dub_{lang}.mp3` whose duration matches `video_duration_seconds`
    within 50 ms.
    """
    target_ms = max(100, int(round(video_duration_seconds * 1000)))
    target_sec = target_ms / 1000.0

    # 1. Create a silent 24kHz mono base track of exact `target_ms` duration using pydub
    base_track = AudioSegment.silent(duration=target_ms, frame_rate=24000).set_channels(1)

    # 2. Overlay each aligned WAV clip at its exact `start` timestamp
    for clip in aligned_clips:
        if not clip.wav_path.exists():
            continue
        seg_audio = AudioSegment.from_wav(str(clip.wav_path)).set_frame_rate(24000).set_channels(1)
        position_ms = max(0, int(round(clip.start * 1000)))
        base_track = base_track.overlay(seg_audio, position=position_ms)

    # Strictly enforce exact millisecond length before loudness normalization
    if len(base_track) > target_ms:
        base_track = base_track[:target_ms]
    elif len(base_track) < target_ms:
        pad = AudioSegment.silent(duration=target_ms - len(base_track), frame_rate=24000)
        base_track = base_track + pad

    raw_assembled_wav = video_dir / f"_assembled_raw_{lang}.wav"
    final_mp3_path = video_dir / f"dub_{lang}.mp3"

    base_track.export(str(raw_assembled_wav), format="wav")

    try:
        # 3. Apply EBU R128 loudness normalization (loudnorm) if there are spoken clips,
        # followed by apad + exact atrim so the final MP3 duration is within 50ms of video_duration
        if aligned_clips:
            audio_filter = (
                f"loudnorm=I=-16:TP=-1.5:LRA=11,"
                f"aresample=24000,"
                f"apad=whole_dur={target_sec:.4f},"
                f"atrim=0:{target_sec:.4f},"
                f"asetpts=PTS-STARTPTS"
            )
        else:
            audio_filter = (
                f"aresample=24000,"
                f"apad=whole_dur={target_sec:.4f},"
                f"atrim=0:{target_sec:.4f},"
                f"asetpts=PTS-STARTPTS"
            )

        cmd = [
            "ffmpeg",
            "-y",
            "-i", str(raw_assembled_wav),
            "-filter:a", audio_filter,
            "-ar", "24000",
            "-ac", "1",
            "-c:a", "libmp3lame",
            "-b:a", "128k",
            str(final_mp3_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise FFmpegError(
                f"ffmpeg loudnorm & MP3 export failed for {lang}: {res.stderr.strip()}"
            )

        actual_duration = probe_media_duration(final_mp3_path)
        drift_ms = abs(actual_duration - video_duration_seconds) * 1000.0
        logger.info(
            "Exported %s: target=%.3fs, actual=%.3fs (drift=%.1fms)",
            final_mp3_path.name,
            video_duration_seconds,
            actual_duration,
            drift_ms,
        )
        return final_mp3_path
    finally:
        raw_assembled_wav.unlink(missing_ok=True)
        shutil.rmtree(video_dir / "tts_aligned" / lang, ignore_errors=True)
