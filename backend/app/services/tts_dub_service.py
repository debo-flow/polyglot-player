import logging
import shutil
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from google.cloud import texttospeech

from app.config import SUPPORTED_LANGUAGES
from app.models import TranscriptSegment
from app.services.ffmpeg_service import (
    assemble_dubbed_track_mp3,
    probe_audio_duration,
    time_stretch_audio_segment,
)

logger = logging.getLogger(__name__)

# Google Cloud Neural2 voices for Hindi, Bengali, and US English
TTS_VOICE_MAP: Dict[str, Tuple[str, str]] = {
    "hi": ("hi-IN", "hi-IN-Neural2-A"),
    "bn": ("bn-IN", "bn-IN-Neural2-A"),
    "en": ("en-US", "en-US-Neural2-A"),
}

MAX_TTS_ATTEMPTS = 3


class DubbingError(RuntimeError):
    """Raised when TTS synthesis or audio assembly fails."""


def _get_tts_client() -> texttospeech.TextToSpeechClient:
    return texttospeech.TextToSpeechClient()


def synthesize_segment_speech(
    client: texttospeech.TextToSpeechClient,
    text: str,
    lang: str,
    output_mp3_path: Path,
    max_attempts: int = MAX_TTS_ATTEMPTS,
) -> Path:
    """
    Synthesizes a single transcript segment to an MP3 file using Google Cloud TTS
    with 3-attempt exponential backoff.
    """
    language_code, voice_name = TTS_VOICE_MAP.get(lang, ("en-US", "en-US-Neural2-A"))
    synthesis_input = texttospeech.SynthesisInput(text=text)
    voice_params = texttospeech.VoiceSelectionParams(
        language_code=language_code,
        name=voice_name,
    )
    audio_config = texttospeech.AudioConfig(
        audio_encoding=texttospeech.AudioEncoding.MP3,
        speaking_rate=1.0,
    )

    last_exc: Optional[Exception] = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = client.synthesize_speech(
                input=synthesis_input,
                voice=voice_params,
                audio_config=audio_config,
            )
            output_mp3_path.write_bytes(response.audio_content)
            return output_mp3_path
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "TTS synthesis (%s) failed on attempt %d/%d: %s",
                voice_name,
                attempt,
                max_attempts,
                exc,
            )
            if attempt < max_attempts:
                time.sleep(1.0 * (2 ** (attempt - 1)))

    raise DubbingError(
        f"Google TTS failed for language '{lang}' after {max_attempts} attempts: {last_exc}"
    )


def generate_dubbed_tracks_for_video(
    video_dir: Path,
    total_duration_seconds: float,
    segments_by_lang: Dict[str, List[TranscriptSegment]],
    on_progress: Optional[Callable[[int, str], None]] = None,
    tts_client: Optional[texttospeech.TextToSpeechClient] = None,
) -> Dict[str, Path]:
    """
    Generates a full-length synchronized dubbed MP3 file per language:
    1. Synthesizes each segment via Google Cloud TTS.
    2. Time-stretches the segment audio via ffmpeg `atempo` (clamped 0.8x to 1.3x)
       so it fits `[seg.start, seg.end]`.
    3. Places all stretched clips at their exact `seg.start` timestamps on a
       silent track matching `total_duration_seconds` and exports `dub_{lang}.mp3`.
    """
    client = tts_client or _get_tts_client()
    scratch_dir = video_dir / "tts_scratch"
    scratch_dir.mkdir(parents=True, exist_ok=True)

    languages = [lang for lang in SUPPORTED_LANGUAGES.keys() if lang in segments_by_lang]
    total_segments_all_langs = max(
        1, sum(len(segments_by_lang.get(l, [])) for l in languages)
    )
    processed_segments = 0
    output_mp3_paths: Dict[str, Path] = {}

    try:
        for lang in languages:
            lang_name = SUPPORTED_LANGUAGES[lang]
            segments = segments_by_lang.get(lang, [])
            lang_scratch = scratch_dir / lang
            lang_scratch.mkdir(parents=True, exist_ok=True)

            timed_clips: List[Tuple[Path, float]] = []

            for seg in segments:
                clean_text = seg.text.strip()
                if not clean_text:
                    processed_segments += 1
                    continue

                raw_tts_path = lang_scratch / f"seg_{seg.id:04d}_raw.mp3"
                stretched_wav_path = lang_scratch / f"seg_{seg.id:04d}_stretched.wav"

                synthesize_segment_speech(
                    client=client,
                    text=clean_text,
                    lang=lang,
                    output_mp3_path=raw_tts_path,
                )

                raw_duration = probe_audio_duration(raw_tts_path)
                target_duration = max(0.25, seg.end - seg.start)

                time_stretch_audio_segment(
                    input_audio_path=raw_tts_path,
                    output_wav_path=stretched_wav_path,
                    raw_duration=raw_duration,
                    target_duration=target_duration,
                    min_tempo=0.8,
                    max_tempo=1.3,
                )

                timed_clips.append((stretched_wav_path, seg.start))
                processed_segments += 1

                if on_progress:
                    pct = int((processed_segments / total_segments_all_langs) * 100)
                    on_progress(
                        pct,
                        f"Dubbing {lang_name} ({processed_segments}/{total_segments_all_langs} segments)...",
                    )

            final_dub_mp3 = video_dir / f"dub_{lang}.mp3"
            assemble_dubbed_track_mp3(
                timed_clips=timed_clips,
                total_duration_seconds=total_duration_seconds,
                output_mp3_path=final_dub_mp3,
            )
            output_mp3_paths[lang] = final_dub_mp3

        return output_mp3_paths
    finally:
        shutil.rmtree(scratch_dir, ignore_errors=True)
