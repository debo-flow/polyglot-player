import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from google.cloud import texttospeech

from app.config import settings
from app.models import TranscriptSegment

logger = logging.getLogger(__name__)

MAX_TTS_CONCURRENCY = 5
MAX_TTS_ATTEMPTS = 3


class TTSServiceError(RuntimeError):
    """Raised when Google Cloud Text-to-Speech synthesis fails for a language."""


def get_voice_config(lang: str, voice_override: Optional[str] = None) -> Tuple[str, str]:
    """
    Returns (language_code, voice_name) for {'hi', 'bn', 'en'}, honoring
    configurable defaults in settings or an explicit per-job override.
    """
    defaults: Dict[str, Tuple[str, str]] = {
        "hi": ("hi-IN", settings.tts_voice_hi),
        "bn": ("bn-IN", settings.tts_voice_bn),
        "en": ("en-US", settings.tts_voice_en),
    }
    lang_code, default_voice = defaults.get(lang, ("en-US", settings.tts_voice_en))
    return lang_code, (voice_override or default_voice)


def _get_tts_client() -> texttospeech.TextToSpeechClient:
    return texttospeech.TextToSpeechClient()


def _synthesize_single_clip_with_retry(
    client: texttospeech.TextToSpeechClient,
    segment: TranscriptSegment,
    language_code: str,
    voice_name: str,
    dest_path: Path,
    force_refresh: bool = False,
    max_attempts: int = MAX_TTS_ATTEMPTS,
    base_backoff_sec: float = 1.0,
) -> Path:
    """
    Synthesizes one transcript segment to `/data/{video_id}/tts/{lang}/{segment_id}.mp3`.
    Reuses existing cached MP3 if present and non-empty unless `force_refresh=True`.
    Retries up to 3 times with exponential backoff on transient API errors.
    """
    if not force_refresh and dest_path.exists() and dest_path.stat().st_size > 0:
        logger.debug("Reusing cached TTS clip: %s", dest_path)
        return dest_path

    clean_text = segment.text.strip()
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    synthesis_input = texttospeech.SynthesisInput(text=clean_text)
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
            dest_path.write_bytes(response.audio_content)
            return dest_path
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "TTS synthesis failed for seg_id=%d (%s) attempt %d/%d: %s",
                segment.id,
                voice_name,
                attempt,
                max_attempts,
                exc,
            )
            if attempt < max_attempts:
                time.sleep(base_backoff_sec * (2 ** (attempt - 1)))

    raise TTSServiceError(
        f"TTS synthesis failed for segment {segment.id} ({voice_name}) "
        f"after {max_attempts} attempts: {last_exc}"
    )


def synthesize_language_segments(
    video_dir: Path,
    segments: List[TranscriptSegment],
    target_lang: str,
    source_lang: Optional[str] = None,
    voice_override: Optional[str] = None,
    force_refresh: bool = False,
    on_segment_done: Optional[Callable[[int, int], None]] = None,
    client: Optional[texttospeech.TextToSpeechClient] = None,
    max_concurrency: int = MAX_TTS_CONCURRENCY,
) -> Dict[int, Path]:
    """
    Synthesizes all non-empty segments for `target_lang` in parallel (max 5 concurrent).
    Skips synthesis if `target_lang == source_lang` (Original audio is used).
    Caches clips under `/data/{video_id}/tts/{target_lang}/{segment_id}.mp3`.
    Returns a dictionary mapping `segment.id -> clip_path`.
    """
    if source_lang and target_lang == source_lang:
        logger.info(
            "Skipping TTS for source language '%s' (Original audio track used).",
            target_lang,
        )
        return {}

    valid_segments = [s for s in segments if s.text and s.text.strip()]
    total = len(valid_segments)
    if total == 0:
        return {}

    tts_client = client or _get_tts_client()
    language_code, voice_name = get_voice_config(target_lang, voice_override)
    lang_tts_dir = video_dir / "tts" / target_lang
    lang_tts_dir.mkdir(parents=True, exist_ok=True)

    clip_paths: Dict[int, Path] = {}
    completed_count = 0

    with ThreadPoolExecutor(max_workers=max_concurrency) as pool:
        future_to_seg = {
            pool.submit(
                _synthesize_single_clip_with_retry,
                tts_client,
                seg,
                language_code,
                voice_name,
                lang_tts_dir / f"{seg.id}.mp3",
                force_refresh,
            ): seg
            for seg in valid_segments
        }

        for future in as_completed(future_to_seg):
            seg = future_to_seg[future]
            clip_path = future.result()
            clip_paths[seg.id] = clip_path
            completed_count += 1
            if on_segment_done:
                on_segment_done(completed_count, total)

    return dict(sorted(clip_paths.items(), key=lambda kv: kv[0]))
