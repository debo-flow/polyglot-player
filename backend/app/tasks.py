import logging
import uuid
from pathlib import Path
from typing import List, Optional
from celery import Task, chain

from app.celery_app import celery_app, record_dead_letter_entry
from app.config import SUPPORTED_LANGUAGES, settings
from app.db import SessionLocal
from app.db_models import Job, Video, VideoLanguageStatus
from app.models import JobStatus, VideoMetadata
from app.services.cost_service import (
    calculate_translation_characters,
    estimate_cost_usd,
)
from app.services.demucs_service import separate_vocals_and_background
from app.services.diarization_service import diarize_and_detect_speaker_gender
from app.services.ffmpeg_service import (
    extract_audio_for_whisper,
    extract_full_quality_audio,
    probe_video_duration,
)
from app.services.retention_service import cleanup_expired_videos
from app.services.stt_service import transcribe_audio
from app.services.translate import translate_segments
from app.services.tts_dub_service import generate_dubbed_tracks_for_video
from app.services.vtt_service import generate_vtt_content
from app.storage import storage

logger = logging.getLogger(__name__)


def _sync_job_and_lang_status(
    video_id: str,
    stage: str,
    queue_name: str,
    celery_task_id: Optional[str],
    job_status: str,
    attempts: int,
    error_message: Optional[str] = None,
) -> None:
    db = SessionLocal()
    try:
        video = db.query(Video).filter(Video.id == video_id).first()
        if not video:
            return

        job_row = (
            db.query(Job)
            .filter(Job.video_id == video_id, Job.stage == stage)
            .order_by(Job.created_at.desc())
            .first()
        )
        if not job_row:
            job_row = Job(
                id=uuid.uuid4().hex,
                video_id=video_id,
                user_id=video.user_id,
                celery_task_id=celery_task_id,
                stage=stage,
                queue_name=queue_name,
                status=job_status,
                attempts=attempts,
                error_message=error_message,
            )
            db.add(job_row)
        else:
            job_row.celery_task_id = celery_task_id or job_row.celery_task_id
            job_row.status = job_status
            job_row.attempts = attempts
            job_row.error_message = error_message

        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning("Could not sync Job row for %s: %s", video_id, exc)
    finally:
        db.close()


def _upsert_language_statuses(meta: VideoMetadata, stage: str, state: str) -> None:
    db = SessionLocal()
    try:
        for lang in SUPPORTED_LANGUAGES.keys():
            row = (
                db.query(VideoLanguageStatus)
                .filter(
                    VideoLanguageStatus.video_id == meta.video_id,
                    VideoLanguageStatus.language_code == lang,
                )
                .first()
            )
            if not row:
                row = VideoLanguageStatus(
                    video_id=meta.video_id,
                    language_code=lang,
                )
                db.add(row)

            if stage == "translate":
                row.translation_status = state
                row.caption_rel_path = meta.caption_rel_paths.get(lang)
            elif stage == "dub":
                row.dubbing_status = state
                row.dub_audio_rel_path = meta.dub_audio_rel_paths.get(lang)

        db.commit()
    except Exception as exc:
        db.rollback()
        logger.warning(
            "Failed updating VideoLanguageStatus for %s: %s", meta.video_id, exc
        )
    finally:
        db.close()


def _update_meta_state(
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


class PipelineBaseTask(Task):
    abstract = True

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        video_id = args[0] if args else kwargs.get("video_id", "unknown")
        stage_name = getattr(self, "stage_name", self.name)
        queue_name = getattr(self, "queue_name", "default")
        attempts = (self.request.retries or 0) + 1

        meta = storage.load_metadata(video_id)
        user_id = meta.user_id if meta else None
        if meta:
            meta.retry_count = attempts
            _update_meta_state(
                meta,
                JobStatus.FAILED,
                f"Stage '{stage_name}' failed after {attempts} attempts.",
                error=str(exc),
            )

        _sync_job_and_lang_status(
            video_id=video_id,
            stage=stage_name,
            queue_name=queue_name,
            celery_task_id=task_id,
            job_status="failed",
            attempts=attempts,
            error_message=str(exc),
        )

        record_dead_letter_entry(
            video_id=video_id,
            user_id=user_id,
            task_name=self.name,
            queue_name=queue_name,
            celery_task_id=task_id,
            attempts=attempts,
            error_message=str(exc),
            payload={"args": list(args), "kwargs": dict(kwargs)},
        )


@celery_app.task(
    bind=True,
    base=PipelineBaseTask,
    name="app.tasks.transcribe_video_task",
    max_retries=settings.pipeline_max_retries - 1,
)
def transcribe_video_task(self, video_id: str) -> str:
    self.stage_name = "transcribe"
    self.queue_name = "transcribe"
    attempt = (self.request.retries or 0) + 1

    meta = storage.load_metadata(video_id)
    if not meta:
        raise RuntimeError(f"VideoMetadata not found for {video_id}")

    try:
        meta.retry_count = attempt - 1
        _sync_job_and_lang_status(
            video_id, "transcribe", "transcribe", self.request.id, "running", attempt
        )

        video_dir = storage.get_video_dir(video_id)
        video_path = storage.ensure_local_file(meta.video_rel_path)

        _update_meta_state(
            meta,
            JobStatus.TRANSCRIBING,
            "Extracting audio track with ffmpeg...",
            progress_percent=10,
        )
        meta.duration_seconds = probe_video_duration(video_path)
        wav_path = video_dir / "extracted_audio.wav"
        extract_audio_for_whisper(video_path, wav_path)

        if meta.preserve_background:
            _update_meta_state(
                meta,
                JobStatus.TRANSCRIBING,
                "Separating vocals & background stems with Demucs (htdemucs)...",
                progress_percent=18,
            )
            stereo_wav = video_dir / "full_stereo.wav"
            try:
                extract_full_quality_audio(video_path, stereo_wav)
                vocals_path, bg_path = separate_vocals_and_background(
                    stereo_wav, video_dir
                )
                meta.vocals_stem_rel_path = storage.persist_local_file(
                    video_id, vocals_path.name, content_type="audio/wav"
                )
                meta.background_stem_rel_path = storage.persist_local_file(
                    video_id, bg_path.name, content_type="audio/wav"
                )
            finally:
                stereo_wav.unlink(missing_ok=True)

        _update_meta_state(
            meta,
            JobStatus.TRANSCRIBING,
            "Transcribing speech with Faster-Whisper...",
            progress_percent=26,
        )
        source_lang, source_segments = transcribe_audio(wav_path)

        _update_meta_state(
            meta,
            JobStatus.TRANSCRIBING,
            "Running speaker diarization & vocal pitch analysis...",
            progress_percent=35,
        )
        diarization_audio = (
            video_dir / "vocals_stem.wav"
            if (video_dir / "vocals_stem.wav").exists()
            else wav_path
        )
        source_segments = diarize_and_detect_speaker_gender(
            diarization_audio, source_segments
        )
        wav_path.unlink(missing_ok=True)

        meta.detected_speakers_count = max(
            1, len({s.speaker_id for s in source_segments})
        )
        meta.source_language = source_lang
        meta.segments_by_lang[source_lang] = source_segments

        source_vtt = generate_vtt_content(source_segments)
        meta.caption_rel_paths[source_lang] = storage.save_text(
            video_id, f"captions_{source_lang}.vtt", source_vtt
        )
        _update_meta_state(
            meta,
            JobStatus.TRANSCRIBING,
            f"Transcription complete ({SUPPORTED_LANGUAGES.get(source_lang, source_lang)})",
            progress_percent=40,
        )
        _sync_job_and_lang_status(
            video_id, "transcribe", "transcribe", self.request.id, "done", attempt
        )
        return video_id

    except Exception as exc:
        if self.request.retries < self.max_retries:
            backoff = 2 ** (self.request.retries + 1)
            _update_meta_state(
                meta,
                JobStatus.TRANSCRIBING,
                f"Transcription error; retrying in {backoff}s...",
                error=str(exc),
            )
            raise self.retry(exc=exc, countdown=backoff)
        raise


@celery_app.task(
    bind=True,
    base=PipelineBaseTask,
    name="app.tasks.translate_video_task",
    max_retries=settings.pipeline_max_retries - 1,
)
def translate_video_task(self, video_id: str, force_refresh: bool = False) -> str:
    self.stage_name = "translate"
    self.queue_name = "translate"
    attempt = (self.request.retries or 0) + 1

    meta = storage.load_metadata(video_id)
    if not meta:
        raise RuntimeError(f"VideoMetadata not found for {video_id}")

    if not settings.enable_translation:
        return video_id

    try:
        _sync_job_and_lang_status(
            video_id, "translate", "translate", self.request.id, "running", attempt
        )
        _upsert_language_statuses(meta, "translate", "running")

        video_dir = storage.get_video_dir(video_id)
        source_lang = meta.source_language or "en"
        source_segments = meta.segments_by_lang.get(source_lang, [])

        _update_meta_state(
            meta,
            JobStatus.TRANSLATING,
            "Translating captions (Hindi, Bengali, English)...",
            progress_percent=45,
        )

        cache_path = video_dir / "translations.json"
        had_cache = cache_path.exists() and not force_refresh

        def _on_progress(pct: int, msg: str) -> None:
            mapped = 45 + int(pct * 0.20)
            _update_meta_state(
                meta, JobStatus.TRANSLATING, msg, progress_percent=mapped
            )

        all_lang_segments = translate_segments(
            segments=source_segments,
            source_language=source_lang,
            cache_path=cache_path,
            force_refresh=force_refresh,
            on_progress=_on_progress,
        )

        # Log translation character count and update estimated cost
        if not had_cache:
            num_targets = len(
                [lang for lang in SUPPORTED_LANGUAGES.keys() if lang != source_lang]
            )
            meta.translation_chars += calculate_translation_characters(
                source_segments, num_target_languages=num_targets
            )
            meta.estimated_cost_usd = estimate_cost_usd(
                meta.translation_chars, meta.tts_chars_billed
            )

        speaker_by_id = {
            s.id: (s.speaker_id, s.speaker_gender) for s in source_segments
        }
        for lang, segs in all_lang_segments.items():
            for seg in segs:
                if seg.id in speaker_by_id:
                    seg.speaker_id, seg.speaker_gender = speaker_by_id[seg.id]

        meta.segments_by_lang = all_lang_segments

        for lang in SUPPORTED_LANGUAGES.keys():
            segs = all_lang_segments.get(lang, [])
            vtt_content = generate_vtt_content(segs)
            vtt_filename = f"captions_{lang}.vtt"
            meta.caption_rel_paths[lang] = storage.save_text(
                video_id, vtt_filename, vtt_content
            )

        _update_meta_state(
            meta,
            JobStatus.TRANSLATING,
            "Captions translated into Hindi, Bengali, and English",
            progress_percent=66,
        )
        _upsert_language_statuses(meta, "translate", "done")
        _sync_job_and_lang_status(
            video_id, "translate", "translate", self.request.id, "done", attempt
        )
        return video_id

    except Exception as exc:
        _upsert_language_statuses(meta, "translate", "failed")
        if self.request.retries < self.max_retries:
            backoff = 2 ** (self.request.retries + 1)
            _update_meta_state(
                meta,
                JobStatus.TRANSLATING,
                f"Translation error; retrying in {backoff}s...",
                error=str(exc),
            )
            raise self.retry(exc=exc, countdown=backoff)
        raise


@celery_app.task(
    bind=True,
    base=PipelineBaseTask,
    name="app.tasks.dub_video_task",
    max_retries=settings.pipeline_max_retries - 1,
)
def dub_video_task(self, video_id: str) -> str:
    self.stage_name = "dub"
    self.queue_name = "dub"
    attempt = (self.request.retries or 0) + 1

    meta = storage.load_metadata(video_id)
    if not meta:
        raise RuntimeError(f"VideoMetadata not found for {video_id}")

    if not settings.enable_dubbing:
        _update_meta_state(
            meta,
            JobStatus.DONE,
            "Captions ready in Hindi, Bengali, and English!",
            progress_percent=100,
        )
        return video_id

    try:
        _sync_job_and_lang_status(
            video_id, "dub", "dub", self.request.id, "running", attempt
        )
        _upsert_language_statuses(meta, "dub", "running")

        video_dir = storage.get_video_dir(video_id)
        bg_stem_path: Optional[Path] = None

        if meta.preserve_background:
            if meta.background_stem_rel_path:
                bg_stem_path = storage.ensure_local_file(meta.background_stem_rel_path)
            else:
                video_path = storage.ensure_local_file(meta.video_rel_path)
                stereo_wav = video_dir / "full_stereo.wav"
                try:
                    extract_full_quality_audio(video_path, stereo_wav)
                    vocals_path, bg_path = separate_vocals_and_background(
                        stereo_wav, video_dir
                    )
                    meta.vocals_stem_rel_path = storage.persist_local_file(
                        video_id, vocals_path.name, content_type="audio/wav"
                    )
                    meta.background_stem_rel_path = storage.persist_local_file(
                        video_id, bg_path.name, content_type="audio/wav"
                    )
                    bg_stem_path = bg_path
                finally:
                    stereo_wav.unlink(missing_ok=True)

        _update_meta_state(
            meta,
            JobStatus.DUBBING,
            "Synthesizing multi-speaker dubbed audio (Hindi, Bengali, English)...",
            progress_percent=70,
        )

        def _on_dub_progress(pct: int, msg: str) -> None:
            mapped = 70 + int(pct * 0.28)
            _update_meta_state(meta, JobStatus.DUBBING, msg, progress_percent=mapped)

        (
            dub_paths,
            speaker_voice_map,
            billed_chars,
            cached_chars,
        ) = generate_dubbed_tracks_for_video(
            video_dir=video_dir,
            total_duration_seconds=meta.duration_seconds,
            segments_by_lang=meta.segments_by_lang,
            preferred_voices=meta.preferred_voices,
            preserve_background=meta.preserve_background,
            background_stem_path=bg_stem_path,
            on_progress=_on_dub_progress,
        )

        meta.speaker_voice_map = speaker_voice_map
        meta.tts_chars_billed += billed_chars
        meta.tts_chars_cached += cached_chars
        meta.estimated_cost_usd = estimate_cost_usd(
            meta.translation_chars, meta.tts_chars_billed
        )

        for lang, mp3_path in dub_paths.items():
            meta.dub_audio_rel_paths[lang] = storage.persist_local_file(
                video_id, mp3_path.name, content_type="audio/mpeg"
            )

        logger.info(
            "Dubbing finished for video_id=%s (translation_chars=%d, tts_billed=%d, tts_cached=%d, cost_usd=%.6f)",
            video_id,
            meta.translation_chars,
            meta.tts_chars_billed,
            meta.tts_chars_cached,
            meta.estimated_cost_usd,
            extra={
                "video_id": video_id,
                "user_id": meta.user_id,
                "cost_usd": meta.estimated_cost_usd,
            },
        )

        _update_meta_state(
            meta,
            JobStatus.DONE,
            "All captions and multi-speaker dubbed tracks ready!",
            progress_percent=100,
        )
        _upsert_language_statuses(meta, "dub", "done")
        _sync_job_and_lang_status(
            video_id, "dub", "dub", self.request.id, "done", attempt
        )
        return video_id

    except Exception as exc:
        _upsert_language_statuses(meta, "dub", "failed")
        if self.request.retries < self.max_retries:
            backoff = 2 ** (self.request.retries + 1)
            _update_meta_state(
                meta,
                JobStatus.DUBBING,
                f"Dubbing error; retrying in {backoff}s...",
                error=str(exc),
            )
            raise self.retry(exc=exc, countdown=backoff)
        raise


@celery_app.task(name="app.tasks.cleanup_expired_videos_task")
def cleanup_expired_videos_task() -> List[str]:
    """Scheduled Celery Beat task that deletes videos older than VIDEO_RETENTION_DAYS."""
    db = SessionLocal()
    try:
        return cleanup_expired_videos(db=db, storage_backend=storage)
    finally:
        db.close()


def enqueue_full_video_pipeline(video_id: str) -> None:
    workflow = chain(
        transcribe_video_task.si(video_id).set(queue="transcribe"),
        translate_video_task.si(video_id, False).set(queue="translate"),
        dub_video_task.si(video_id).set(queue="dub"),
    )
    workflow.apply_async()


def enqueue_retranslate_pipeline(video_id: str) -> None:
    workflow = chain(
        translate_video_task.si(video_id, True).set(queue="translate"),
        dub_video_task.si(video_id).set(queue="dub"),
    )
    workflow.apply_async()


def enqueue_redub_pipeline(video_id: str) -> None:
    dub_video_task.apply_async(args=[video_id], queue="dub")
