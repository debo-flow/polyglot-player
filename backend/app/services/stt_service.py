import logging
from pathlib import Path
from typing import List, Tuple
from faster_whisper import WhisperModel
from app.config import settings, SUPPORTED_LANGUAGES
from app.models import TranscriptSegment, WordTimestamp

logger = logging.getLogger(__name__)

_whisper_model: WhisperModel | None = None


def get_whisper_model() -> WhisperModel:
    """Lazy-loads the Faster-Whisper model as a singleton."""
    global _whisper_model
    if _whisper_model is None:
        logger.info(
            "Loading faster-whisper model '%s' on %s (%s)...",
            settings.whisper_model_size,
            settings.whisper_device,
            settings.whisper_compute_type,
        )
        _whisper_model = WhisperModel(
            settings.whisper_model_size,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
        )
    return _whisper_model


def transcribe_audio(wav_path: Path) -> Tuple[str, List[TranscriptSegment]]:
    """
    Transcribes audio with faster-whisper, returning:
    - detected ISO language code normalized to {'en', 'hi', 'bn'} (defaults to 'en' if outside set)
    - list of TranscriptSegment objects with segment & word timestamps
    """
    model = get_whisper_model()
    segments_gen, info = model.transcribe(
        str(wav_path),
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 400},
    )

    detected_lang = info.language if info.language in SUPPORTED_LANGUAGES else "en"
    logger.info(
        "Detected language: %s (probability %.2f) -> normalized to '%s'",
        info.language,
        info.language_probability,
        detected_lang,
    )

    transcript_segments: List[TranscriptSegment] = []
    for idx, seg in enumerate(segments_gen, start=1):
        text = seg.text.strip()
        if not text:
            continue

        words: List[WordTimestamp] = []
        if seg.words:
            for w in seg.words:
                words.append(
                    WordTimestamp(
                        word=w.word.strip(),
                        start=round(float(w.start), 3),
                        end=round(float(w.end), 3),
                    )
                )

        transcript_segments.append(
            TranscriptSegment(
                id=idx,
                start=round(float(seg.start), 3),
                end=round(float(seg.end), 3),
                text=text,
                words=words,
            )
        )

    return detected_lang, transcript_segments
