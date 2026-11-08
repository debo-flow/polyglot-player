import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import ALLOWED_VIDEO_EXTENSIONS, SUPPORTED_LANGUAGES, settings
from app.models import (
    JobStatus,
    StatusResponse,
    UploadResponse,
    VideoDetailResponse,
    VideoMetadata,
)
from app.storage import storage
from app.worker import run_retranslate_pipeline, run_video_pipeline

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

app = FastAPI(
    title="Polyglot Video Dubbing & Captioning API",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Expose /data/{video_id}/ files at /media/{video_id}/...
app.mount("/media", StaticFiles(directory=str(settings.data_dir)), name="media")


def _to_detail_response(meta: VideoMetadata) -> VideoDetailResponse:
    video_url = storage.get_public_url(meta.video_rel_path) if meta.video_rel_path else ""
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
        source_language=meta.source_language,
        captions=captions,
        dubbed_audio=dubbed_audio,
        error_message=meta.error_message,
    )


@app.post("/videos", response_model=UploadResponse, status_code=201)
async def upload_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename in upload.")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext}'. Allowed formats: {', '.join(sorted(ALLOWED_VIDEO_EXTENSIONS))}",
        )

    video_id = uuid.uuid4().hex[:12]
    safe_filename = f"original{ext}"

    rel_path = await storage.save_upload(video_id, safe_filename, file)
    saved_file = storage.get_local_path(rel_path)
    file_size_mb = saved_file.stat().st_size / (1024 * 1024)

    if file_size_mb > settings.max_upload_size_mb:
        saved_file.unlink(missing_ok=True)
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the {settings.max_upload_size_mb}MB maximum limit.",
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
    """Reruns translation and WebVTT generation only, skipping audio extraction & Whisper."""
    meta = storage.load_metadata(video_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Video not found.")

    if not meta.source_language or meta.source_language not in meta.segments_by_lang:
        raise HTTPException(
            status_code=400,
            detail="Transcription has not completed for this video yet. Use /retry instead.",
        )

    meta.status = JobStatus.TRANSLATING
    meta.progress_percent = 50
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
