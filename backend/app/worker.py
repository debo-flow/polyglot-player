import logging
import time
from app.config import SUPPORTED_LANGUAGES, settings
from app.models import JobStatus, VideoMetadata
from app.storage import storage
from app.services.ffmpeg_service import extract_audio_for_whisper, probe_video_duration
from app.services.stt_service import transcribe_audio
from app.services.translate import translate_segments
from app.services.vtt_service import generate_vtt_content

logger = logging.getLogger(__name__)


def update_state(
    meta: VideoMetadata,
    status: JobStatus,
    message: str,
    progress_percent: int | None = None,
    error: str | None = None,
) -> None:
    meta.status = status
    meta.progress_message = message
    if progress_percent is not None:
        meta.progress_percent = max(0, min(100, progress_percent))
    meta.error_message = error
    storage.save_metadata(meta)


def _run_translation_and_vtt_step(
    meta: VideoMetadata,
    force_refresh: bool = False,
) -> None:
    """
    Translates source segments into the remaining supported languages (hi, bn, en),
    caches in /data/{video_id}/translations.json, and writes UTF-8 WebVTT files:
    captions_hi.vtt, captions_bn.vtt, captions_en.vtt.
    """
    video_id = meta.video_id
    video_dir = storage.get_video_dir(video_id)
    source_lang = meta.source_language or "en"
    source_segments = meta.segments_by_lang.get(source_lang, [])

    update_state(
        meta,
        JobStatus.TRANSLATING,
        "Starting caption translation (Hindi, Bengali, English)...",
        progress_percent=50,
    )

    cache_path = video_dir / "translations.json"

    def _on_translate_progress(pct: int, msg: str) -> None:
        mapped_pct = 50 + int(pct * 0.42)
        update_state(meta, JobStatus.TRANSLATING, msg, progress_percent=mapped_pct)

    all_lang_segments = translate_segments(
        segments=source_segments,
        source_language=source_lang,
        cache_path=cache_path,
        force_refresh=force_refresh,
        on_progress=_on_translate_progress,
    )

    meta.segments_by_lang = all_lang_segments

    for lang in SUPPORTED_LANGUAGES.keys():
        segs = all_lang_segments.get(lang, [])
        vtt_content = generate_vtt_content(segs)
        vtt_filename = f"captions_{lang}.vtt"
        vtt_rel_path = storage.save_text(video_id, vtt_filename, vtt_content)
        meta.caption_rel_paths[lang] = vtt_rel_path


def _run_dubbing_step(meta: VideoMetadata) -> None:
    """
    Optional Stage 3 Dubbing step (runs when ENABLE_DUBBING=true in .env).
    """
    from app.services.tts_dub_service import generate_dubbed_tracks_for_video

    video_id = meta.video_id
    video_dir = storage.get_video_dir(video_id)

    update_state(
        meta,
        JobStatus.DUBBING,
        "Synthesizing neural dubbed audio (Hindi, Bengali, English)...",
        progress_percent=92,
    )

    def _on_dub_progress(pct: int, msg: str) -> None:
        mapped_pct = 92 + int(pct * 0.07)
        update_state(meta, JobStatus.DUBBING, msg, progress_percent=mapped_pct)

    dub_paths = generate_dubbed_tracks_for_video(
        video_dir=video_dir,
        total_duration_seconds=meta.duration_seconds,
        segments_by_lang=meta.segments_by_lang,
        on_progress=_on_dub_progress,
    )

    for lang, mp3_path in dub_paths.items():
        meta.dub_audio_rel_paths[lang] = f"{video_id}/{mp3_path.name}"


def run_video_pipeline(video_id: str) -> None:
    """
    Executes the full processing pipeline with automatic retry and exponential backoff:
    queued -> transcribing -> translating -> (optional dubbing) -> done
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

            # 1. Extract 16kHz mono WAV with ffmpeg
            update_state(
                meta,
                JobStatus.TRANSCRIBING,
                "Extracting audio track with ffmpeg...",
                progress_percent=10,
            )
            meta.duration_seconds = probe_video_duration(video_path)
            wav_path = video_dir / "extracted_audio.wav"
            extract_audio_for_whisper(video_path, wav_path)

            # 2. Transcribe with faster-whisper
            update_state(
                meta,
                JobStatus.TRANSCRIBING,
                "Transcribing speech with Whisper...",
                progress_percent=25,
            )
            source_lang, source_segments = transcribe_audio(wav_path)
            meta.source_language = source_lang
            meta.segments_by_lang[source_lang] = source_segments

            # Save source language .vtt immediately
            source_vtt = generate_vtt_content(source_segments)
            meta.caption_rel_paths[source_lang] = storage.save_text(
                video_id, f"captions_{source_lang}.vtt", source_vtt
            )
            update_state(
                meta,
                JobStatus.TRANSCRIBING,
                f"Transcription complete ({SUPPORTED_LANGUAGES.get(source_lang, source_lang)})",
                progress_percent=45,
            )

            # 3. Translate into remaining target languages & generate UTF-8 VTTs
            if settings.enable_translation:
                _run_translation_and_vtt_step(meta, force_refresh=False)

            # 4. Stage 3 Dubbing (only runs if ENABLE_DUBBING=true)
            if settings.enable_dubbing:
                _run_dubbing_step(meta)

            if wav_path.exists():
                wav_path.unlink()

            update_state(
                meta,
                JobStatus.DONE,
                "Captions ready in Hindi, Bengali, and English!",
                progress_percent=100,
            )
            logger.info("Pipeline succeeded for video_id=%s", video_id)
            return

        except Exception as exc:
            logger.exception(
                "Pipeline error on attempt %d/%d for %s", attempt, max_retries, video_id
            )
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


def run_retranslate_pipeline(video_id: str) -> None:
    """
    Reruns ONLY the translation & WebVTT generation step for an existing video,
    refreshing /data/{video_id}/translations.json and captions_hi/bn/en.vtt.
    """
    meta = storage.load_metadata(video_id)
    if not meta:
        logger.error("Metadata not found for retranslate video_id=%s", video_id)
        return

    try:
        source_lang = meta.source_language
        if not source_lang or source_lang not in meta.segments_by_lang:
            raise RuntimeError(
                "Original transcript segments are missing; cannot retranslate without transcription."
            )

        _run_translation_and_vtt_step(meta, force_refresh=True)
        if settings.enable_dubbing:
            _run_dubbing_step(meta)

        update_state(
            meta,
            JobStatus.DONE,
            "Re-translation complete for Hindi, Bengali, and English!",
            progress_percent=100,
        )
    except Exception as exc:
        logger.exception("Re-translation failed for video_id=%s", video_id)
        update_state(
            meta,
            JobStatus.FAILED,
            "Re-translation failed.",
            error=str(exc),
        )
