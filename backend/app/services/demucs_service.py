import logging
import shutil
import subprocess
from pathlib import Path
from typing import Tuple

from app.config import settings

logger = logging.getLogger(__name__)


class StemSeparationError(RuntimeError):
    """Raised when Demucs 2-stem separation fails."""


def separate_vocals_and_background(
    input_audio_path: Path,
    output_dir: Path,
    model_name: str | None = None,
) -> Tuple[Path, Path]:
    """
    Runs Demucs in 2-stem mode (`htdemucs --two-stems=vocals`) on `input_audio_path`.
    Returns `(vocals_wav_path, background_wav_path)` where `background_wav_path`
    contains the isolated original background music and sound effects (`no_vocals.wav`).
    """
    demucs_model = model_name or settings.demucs_model
    scratch_out = output_dir / "demucs_out"
    scratch_out.mkdir(parents=True, exist_ok=True)

    cmd = [
        "python3",
        "-m",
        "demucs.separate",
        "-n",
        demucs_model,
        "--two-stems",
        "vocals",
        "-o",
        str(scratch_out),
        str(input_audio_path),
    ]

    logger.info("Running Demucs 2-stem separation (%s) on %s...", demucs_model, input_audio_path.name)
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise StemSeparationError(
            f"Demucs stem separation failed: {result.stderr.strip() or result.stdout.strip()}"
        )

    track_folder = scratch_out / demucs_model / input_audio_path.stem
    raw_vocals = track_folder / "vocals.wav"
    raw_no_vocals = track_folder / "no_vocals.wav"

    if not raw_vocals.exists() or not raw_no_vocals.exists():
        raise StemSeparationError(
            f"Demucs completed but expected stems were not found in {track_folder}"
        )

    final_vocals = output_dir / "stem_vocals.wav"
    final_background = output_dir / "stem_background.wav"

    shutil.move(str(raw_vocals), str(final_vocals))
    shutil.move(str(raw_no_vocals), str(final_background))
    shutil.rmtree(scratch_out, ignore_errors=True)

    return final_vocals, final_background
