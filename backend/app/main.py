import json
import logging
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
from fastapi import (
    BackgroundTasks,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import ALLOWED_VIDEO_EXTENSIONS, SUPPORTED_LANGUAGES, settings
from app.models import (
    JobStatus,
    RedubRequest,
    StatusResponse,
    UploadResponse,
    UrlImportRequest,
    VideoDetailResponse,
    VideoMetadata,
    VoiceOption,
    VoicePreviewResponse,
)
from app.services.ffmpeg_service import (
    FFmpegError,
    inspect_video_for_drm_and_duration,
)
from app.services.tts_dub_service import (
    list_voices_by_language,
    synthesize_or_get_voice_preview,
)
from app.services.url_import_service import (
    UrlImportError,
    download_and_validate_url_video,
)
from app.storage import storage
from app.worker import (
    run_redub_pipeline,
    run_retranslate_pipeline,
    run_video_pipeline,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

app = FastAPI(
    title="Polyglot Video Dubbing & Captioning API",
    version="4.0.0-partB",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/media", StaticFiles(directory=str(settings.data_dir)), name="media")


def _to_detail_response(meta: VideoMetadata) -> VideoDetailResponse:
    video_url = (
        storage.get_public_url(meta.video_rel_path) if meta.video_rel_path else ""
    )
    captions = {
        lang: storage.get_public_url(meta.caption_rel_paths[lang])
        for lang in SUPPORTED_LANGUAGES.keys()
        if lang in meta.caption_rel_paths
    }
    dubbed_audio = {
        lang: storage.get_public_url(meta.dub_audio_rel_paths[lang])
        for lang in SUPPORTED_LANGUAGES.keys()
        if lang in meta.dub_audio_rel_paths
    }
    return VideoDetailResponse(
        video_id=meta.video_id,
        title=meta.title,
        status=meta.status,
        created_at=meta.created_at,
        duration_seconds=meta.duration_seconds,
        video_url=video_url,
        source_url=meta.source_url,
        source_language=meta.source_language,
        preserve_background=meta.preserve_background,
        preferred_voices=meta.preferred_voices,
        speaker_voice_map=meta.speaker_voice_map,
        detected_speakers_count=meta.detected_speakers_count,
        captions=captions,
        dubbed_audio=dubbed_audio,
        error_message=meta.error_message,
    )


@app.get("/voices", response_model=Dict[str, List[VoiceOption]])
async def get_available_voices():
    """Returns the catalog of Chirp, Studio, and Neural2 male/female voices per language."""
    return list_voices_by_language()


@app.get("/voices/preview", response_model=VoicePreviewResponse)
async def preview_voice(
    lang: str = Query(..., description="Language code: hi, bn, or en"),
    voice_id: str = Query(..., description="Google TTS voice ID"),
):
    """Synthesizes (or serves from cache) a short audio preview for the chosen TTS voice."""
    if lang not in SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail=f"Unsupported language '{lang}'.")

    previews_dir = settings.data_dir / "_voice_previews"
    try:
        preview_path, sample_text = synthesize_or_get_voice_preview(
            previews_dir=previews_dir,
            lang=lang,
            voice_id=voice_id,
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Failed to generate voice preview: {exc}",
        ) from exc

    rel_path = f"_voice_previews/{preview_path.name}"
    return VoicePreviewResponse(
        lang=lang,
        voice_id=voice_id,
        sample_text=sample_text,
        preview_url=storage.get_public_url(rel_path),
    )


@app.post("/videos", response_model=UploadResponse, status_code=201)
async def upload_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    preserve_background: bool = Form(False),
    preferred_voices_json: Optional[str] = Form(None),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename in upload.")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}",
        )

    preferred_voices: Dict[str, str] = {}
    if preferred_voices_json:
        try:
            parsed = json.loads(preferred_voices_json)
            if isinstance(parsed, dict):
                preferred_voices = {
                    str(k): str(v)
                    for k, v in parsed.items()
                    if k in SUPPORTED_LANGUAGES and v
                }
        except json.JSONDecodeError:
            raise HTTPException(
                status_code=400, detail="Invalid preferred_voices_json format."
            )

    video_id = uuid.uuid4().hex[:12]
    safe_filename = f"original{ext}"

    rel_path = await storage.save_upload(video_id, safe_filename, file)
    saved_file = storage.get_local_path(rel_path)
    video_dir = storage.get_video_dir(video_id)
    file_size_mb = saved_file.stat().st_size / (1024 * 1024)

    if file_size_mb > settings.max_upload_size_mb:
        shutil.rmtree(video_dir, ignore_errors=True)
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.max_upload_size_mb} MB maximum limit.",
        )

    # Verify container is readable, unencrypted, and within max duration (30 minutes)
    try:
        duration_sec, is_encrypted = inspect_video_for_drm_and_duration(saved_file)
    except FFmpegError:
        shutil.rmtree(video_dir, ignore_errors=True)
        raise HTTPException(
            status_code=400,
            detail="Uploaded file is corrupted or is not a valid video container.",
        )

    if is_encrypted:
        shutil.rmtree(video_dir, ignore_errors=True)
        raise HTTPException(
            status_code=400,
            detail="DRM-protected or encrypted video files cannot be processed.",
        )

    max_duration_sec = float(settings.max_video_duration_minutes * 60)
    if duration_sec > max_duration_sec:
        shutil.rmtree(video_dir, ignore_errors=True)
        raise HTTPException(
            status_code=400,
            detail=(
                f"Video is {duration_sec / 60.0:.1f} minutes long, which exceeds the "
                f"{settings.max_video_duration_minutes}-minute limit."
            ),
        )

    title = (
        Path(file.filename).stem.replace("_", " ").replace("-", " ").strip()
        or f"Video {video_id}"
    )
    meta = VideoMetadata(
        video_id=video_id,
        title=title,
        original_filename=file.filename,
        created_at=datetime.now(timezone.utc).isoformat(),
        status=JobStatus.QUEUED,
        progress_percent=0,
        progress_message="Queued for processing",
        duration_seconds=duration_sec,
        preserve_background=preserve_background,
        preferred_voices=preferred_voices,
        video_rel_path=rel_path,
    )
    storage.save_metadata(meta)

    background_tasks.add_task(run_video_pipeline, video_id)
    return UploadResponse(video_id=video_id, status=meta.status)


@app.post("/videos/import-url", response_model=UploadResponse, status_code=201)
async def import_video_from_url(
    payload: UrlImportRequest,
    background_tasks: BackgroundTasks,
):
    """
    Imports a video from a direct file URL (.mp4, .mov, .m4v, .webm, .mkv).
    Enforces a 500 MB download cap, 30-minute duration cap, and rejects DRM or
    streaming platforms with a clear, friendly error.
    """
    video_id = uuid.uuid4().hex[:12]
    video_dir = storage.get_video_dir(video_id)

    try:
        saved_path, title, duration_sec = await download_and_validate_url_video(
            url=payload.url,
            dest_dir=video_dir,
            video_id=video_id,
            max_size_mb=settings.max_url_import_size_mb,
            max_duration_minutes=settings.max_video_duration_minutes,
        )
    except UrlImportError as exc:
        shutil.rmtree(video_dir, ignore_errors=True)
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    preferred_voices = {
        str(k): str(v)
        for k, v in (payload.preferred_voices or {}).items()
        if k in SUPPORTED_LANGUAGES and v
    }

    rel_path = f"{video_id}/{saved_path.name}"
    meta = VideoMetadata(
        video_id=video_id,
        title=title,
        original_filename=saved_path.name,
        source_url=payload.url.strip(),
        created_at=datetime.now(timezone.utc).isoformat(),
        status=JobStatus.QUEUED,
        progress_percent=0,
        progress_message="Imported from URL • Queued for processing",
        duration_seconds=duration_sec,
        preserve_background=payload.preserve_background,
        preferred_voices=preferred_voices,
        video_rel_path=rel_path,
    )
    storage.save_metadata(meta)

    background_tasks.add_task(run_video_pipeline, video_id)
    return UploadResponse(video_id=video_id, status=meta.status)


@app.get("/videos/{video_id}/status", response_model=StatusResponse)
async def get_video_status(video_id: str):
    meta = storage.load_metadata(video_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Video not found.")
    return StatusResponse(
        video_id=meta.video_id,
        status=meta.status,
        progress_percent=meta.progress_percent,
        progress_message=meta.progress_message,
        error_message=meta.error_message,
        retry_count=meta.retry_count,
        source_language=meta.source_language,
    )


@app.post("/videos/{video_id}/retranslate", response_model=StatusResponse)
async def retranslate_video(video_id: str, background_tasks: BackgroundTasks):
    meta = storage.load_metadata(video_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Video not found.")

    if not meta.source_language or meta.source_language not in meta.segments_by_lang:
        raise HTTPException(
            status_code=400,
            detail="Transcription has not completed for this video yet.",
        )

    meta.status = JobStatus.TRANSLATING
    meta.progress_percent = 42
    meta.progress_message = "Re-translating captions..."
    meta.error_message = None
    storage.save_metadata(meta)

    background_tasks.add_task(run_retranslate_pipeline, video_id)
    return StatusResponse(
        video_id=meta.video_id,
        status=meta.status,
        progress_percent=meta.progress_percent,
        progress_message=meta.progress_message,
        error_message=None,
        retry_count=meta.retry_count,
        source_language=meta.source_language,
    )


@app.post("/videos/{video_id}/redub", response_model=StatusResponse)
async def redub_video(
    video_id: str,
    payload: RedubRequest,
    background_tasks: BackgroundTasks,
):
    meta = storage.load_metadata(video_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Video not found.")

    if not meta.segments_by_lang:
        raise HTTPException(
            status_code=400,
            detail="Transcript segments are not ready yet.",
        )

    meta.preserve_background = payload.preserve_background
    meta.preferred_voices = payload.preferred_voices
    meta.status = JobStatus.DUBBING
    meta.progress_percent = 68
    meta.progress_message = (
        "Re-generating dubbed tracks with updated voice & background settings..."
    )
    meta.error_message = None
    storage.save_metadata(meta)

    background_tasks.add_task(run_redub_pipeline, video_id)
    return StatusResponse(
        video_id=meta.video_id,
        status=meta.status,
        progress_percent=meta.progress_percent,
        progress_message=meta.progress_message,
        error_message=None,
        retry_count=meta.retry_count,
        source_language=meta.source_language,
    )


@app.get("/videos/{video_id}/retry", response_model=StatusResponse)
@app.post("/videos/{video_id}/retry", response_model=StatusResponse)
async def retry_video_job(video_id: str, background_tasks: BackgroundTasks):
    meta = storage.load_metadata(video_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Video not found.")
    meta.status = JobStatus.QUEUED
    meta.progress_percent = 0
    meta.progress_message = "Manual retry queued"
    meta.error_message = None
    storage.save_metadata(meta)
    background_tasks.add_task(run_video_pipeline, video_id)
    return StatusResponse(
        video_id=meta.video_id,
        status=meta.status,
        progress_percent=meta.progress_percent,
        progress_message=meta.progress_message,
        error_message=None,
        retry_count=meta.retry_count,
        source_language=meta.source_language,
    )


@app.get("/videos/{video_id}", response_model=VideoDetailResponse)
async def get_video_detail(video_id: str):
    meta = storage.load_metadata(video_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Video not found.")
    return _to_detail_response(meta)


@app.get("/videos", response_model=List[VideoDetailResponse])
async def list_videos():
    all_meta = storage.list_all_metadata()
    return [_to_detail_response(m) for m in all_meta]
