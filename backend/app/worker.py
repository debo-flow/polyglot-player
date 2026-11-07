import logging
import time
from app.config import settings
from app.models import JobStatus, VideoMetadata
from app.storage import storage
from app.services.ffmpeg_service import extract_audio_for_whisper, probe_video_duration
from app.services.stt_service import transcribe_audio
from app.services.vtt_service import generate_vtt_content

logger = logging.getLogger(__name__)


def update_state(
    meta: VideoMetadata,
    status: JobStatus,
    message: str,
    error: str | None = None,
) -> None:
    meta.status = status
    meta.progress_message = message
    meta.error_message = error
    storage.save_metadata(meta)


def run_video_pipeline(video_id: str) -> None:
    """
    Executes the video processing pipeline with automatic retry and exponential backoff.
    Stage 1 executes: Audio Extraction -> Whisper Transcription -> Source VTT Generation.
    Hooks for Stage 2 (Translation) and Stage 3 (Dubbing) are structured in-place.
    """
    meta = storage.load_metadata(video_id)
    if not meta:
        logger.error("Metadata not found for video_id=%s", video_id)
        return

    max_retries = settings.pipeline_max_retries
    attempt = 0

    while attempt < max_retries:
        try:
            attempt += 1
            meta.retry_count = attempt - 1
            video_dir = storage.get_video_dir(video_id)
            video_path = storage.get_local_path(meta.video_rel_path)

            # 1. Probe duration & extract 16kHz mono WAV
            update_state(meta, JobStatus.TRANSCRIBING, "Extracting audio track with ffmpeg...")
            meta.duration_seconds = probe_video_duration(video_path)
            wav_path = video_dir / "extracted_audio.wav"
            extract_audio_for_whisper(video_path, wav_path)

            # 2. Transcribe with faster-whisper
            update_state(meta, JobStatus.TRANSCRIBING, "Transcribing speech with Whisper...")
            source_lang, source_segments = transcribe_audio(wav_path)
            meta.source_language = source_lang
            meta.segments_by_lang[source_lang] = source_segments

            # 3. Generate WebVTT (.vtt) for the detected source language
            vtt_content = generate_vtt_content(source_segments)
            vtt_filename = f"captions_{source_lang}.vtt"
            vtt_rel_path = storage.save_text(video_id, vtt_filename, vtt_content)
            meta.caption_rel_paths[source_lang] = vtt_rel_path

            # 4. Stage 2 Hook (Translation into remaining languages)
            if settings.enable_translation:
                update_state(meta, JobStatus.TRANSLATING, "Translating captions (Stage 2)...")
                # Implemented in Stage 2

            # 5. Stage 3 Hook (TTS + ffmpeg time-stretched dubbing)
            if settings.enable_dubbing:
                update_state(meta, JobStatus.DUBBING, "Synthesizing dubbed audio tracks (Stage 3)...")
                # Implemented in Stage 3

            # Cleanup temporary WAV file
            if wav_path.exists():
                wav_path.unlink()

            update_state(meta, JobStatus.DONE, "Processing complete!")
            logger.info("Pipeline succeeded for video_id=%s", video_id)
            return

        except Exception as exc:
            logger.exception("Pipeline error on attempt %d/%d for %s", attempt, max_retries, video_id)
            if attempt < max_retries:
                backoff_sec = 2 ** attempt
                update_state(
                    meta,
                    meta.status,
                    f"Transient error occurred. Retrying ({attempt}/{max_retries}) in {backoff_sec}s...",
                    error=str(exc),
                )
                time.sleep(backoff_sec)
            else:
                update_state(
                    meta,
                    JobStatus.FAILED,
                    "Processing failed after maximum retries.",
                    error=str(exc),
                )
