import json
import logging
import shutil
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional
import redis
from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.auth import (
    authenticate_email_user,
    authenticate_or_create_google_user,
    create_access_token,
    get_current_user,
    register_email_user,
)
from app.config import ALLOWED_VIDEO_EXTENSIONS, SUPPORTED_LANGUAGES, settings
from app.db import get_db, init_db
from app.db_models import User
from app.logging_config import init_observability
from app.models import (
    AdminCostReport,
    AuthTokenResponse,
    GoogleAuthRequest,
    HealthResponse,
    JobStatus,
    LoginRequest,
    RedubRequest,
    RegisterRequest,
    StatusResponse,
    UploadResponse,
    UrlImportRequest,
    UserProfileResponse,
    UserUsageResponse,
    VideoDetailResponse,
    VideoMetadata,
    VoiceOption,
    VoicePreviewResponse,
)
from app.services.cost_service import build_admin_cost_report
from app.services.ffmpeg_service import (
    FFmpegError,
    inspect_video_for_drm_and_duration,
)
from app.services.rate_limiter import enforce_upload_rate_limit
from app.services.retention_service import (
    cleanup_expired_videos,
    compute_video_expiry,
)
from app.services.tts_dub_service import (
    list_voices_by_language,
    synthesize_or_get_voice_preview,
)
from app.services.url_import_service import (
    UrlImportError,
    download_and_validate_url_video,
)
from app.services.usage_service import (
    enforce_user_daily_video_limit,
    enforce_user_video_duration_limit,
    get_user_usage_summary,
)
from app.storage import LocalDiskStorage, storage
from app.tasks import (
    enqueue_full_video_pipeline,
    enqueue_redub_pipeline,
    enqueue_retranslate_pipeline,
)

init_observability()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Polyglot Video Dubbing & Captioning API",
    version="4.0.0-partD",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _to_user_profile(u: User) -> UserProfileResponse:
    return UserProfileResponse(
        id=u.id,
        email=u.email,
        full_name=u.full_name,
        daily_video_limit=u.daily_video_limit,
        max_video_duration_minutes=u.max_video_duration_minutes,
    )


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
        user_id=meta.user_id,
        title=meta.title,
        status=meta.status,
        created_at=meta.created_at,
        expires_at=meta.expires_at,
        duration_seconds=meta.duration_seconds,
        video_url=video_url,
        source_url=meta.source_url,
        source_language=meta.source_language,
        preserve_background=meta.preserve_background,
        preferred_voices=meta.preferred_voices,
        speaker_voice_map=meta.speaker_voice_map,
        detected_speakers_count=meta.detected_speakers_count,
        translation_chars=meta.translation_chars,
        tts_chars_billed=meta.tts_chars_billed,
        tts_chars_cached=meta.tts_chars_cached,
        estimated_cost_usd=meta.estimated_cost_usd,
        captions=captions,
        dubbed_audio=dubbed_audio,
        error_message=meta.error_message,
    )


def _require_owned_video(video_id: str, current_user: User) -> VideoMetadata:
    meta = storage.load_metadata(video_id)
    if not meta or meta.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Video not found.")
    return meta


def _require_admin_access(
    x_admin_api_key: Optional[str] = Header(default=None),
    current_user: Optional[User] = Depends(
        lambda: None
    ),
) -> None:
    if x_admin_api_key and x_admin_api_key == settings.admin_api_key:
        return
    if current_user and current_user.is_admin:
        return
    raise HTTPException(
        status_code=403,
        detail="Admin privileges or valid X-Admin-Api-Key header required.",
    )


# --- Health Check & Admin Cost / Retention Endpoints ---


@app.get("/health", response_model=HealthResponse)
async def health_check(db: Session = Depends(get_db)):
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        db_status = f"error: {exc}"

    redis_status = "ok"
    if settings.celery_eager_mode:
        redis_status = "eager_mode"
    else:
        try:
            r = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=1.5)
            r.ping()
        except Exception as exc:
            redis_status = f"error: {exc}"

    ffmpeg_status = "ok" if shutil.which("ffmpeg") else "missing"
    overall = (
        "ok"
        if db_status == "ok" and ffmpeg_status == "ok" and not redis_status.startswith("error")
        else "degraded"
    )
    return HealthResponse(
        status=overall,
        database=db_status,
        redis=redis_status,
        ffmpeg=ffmpeg_status,
        storage_backend=settings.storage_backend,
    )


@app.get("/admin/costs", response_model=AdminCostReport)
async def get_admin_cost_report(
    limit: int = Query(100, ge=1, le=1000),
    x_admin_api_key: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Returns estimated Translation & TTS character counts, USD costs, and TTS cache savings."""
    if x_admin_api_key != settings.admin_api_key:
        raise HTTPException(
            status_code=403,
            detail="Valid X-Admin-Api-Key header is required to view cost reports.",
        )
    return build_admin_cost_report(db, limit=limit)


@app.post("/admin/cleanup-expired")
async def trigger_expired_videos_cleanup(
    x_admin_api_key: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    """Deletes videos older than VIDEO_RETENTION_DAYS (default 30 days) from storage & DB."""
    if x_admin_api_key != settings.admin_api_key:
        raise HTTPException(
            status_code=403,
            detail="Valid X-Admin-Api-Key header is required.",
        )
    deleted = cleanup_expired_videos(db=db, storage_backend=storage)
    return {"deleted_count": len(deleted), "deleted_video_ids": deleted}


# --- Authentication & Usage Endpoints ---


@app.post("/auth/register", response_model=AuthTokenResponse, status_code=201)
async def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    user = register_email_user(db, payload.email, payload.password, payload.full_name)
    token = create_access_token(user.id, user.email)
    return AuthTokenResponse(access_token=token, user=_to_user_profile(user))


@app.post("/auth/login", response_model=AuthTokenResponse)
async def login(payload: LoginRequest, db: Session = Depends(get_db)):
    user = authenticate_email_user(db, payload.email, payload.password)
    token = create_access_token(user.id, user.email)
    return AuthTokenResponse(access_token=token, user=_to_user_profile(user))


@app.post("/auth/google", response_model=AuthTokenResponse)
async def google_login(payload: GoogleAuthRequest, db: Session = Depends(get_db)):
    user = authenticate_or_create_google_user(db, payload.id_token)
    token = create_access_token(user.id, user.email)
    return AuthTokenResponse(access_token=token, user=_to_user_profile(user))


@app.get("/users/me/usage", response_model=UserUsageResponse)
async def get_my_usage(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return get_user_usage_summary(db, current_user)


# --- Signed Local Media Endpoint ---


@app.get("/media/{rel_path:path}")
async def serve_signed_media(
    rel_path: str,
    expires: int = Query(...),
    sig: str = Query(...),
):
    if isinstance(storage, LocalDiskStorage):
        if not storage.verify_signed_path(rel_path, expires, sig):
            raise HTTPException(
                status_code=403,
                detail="Signed media URL has expired or signature is invalid.",
            )
    local_file = storage.get_local_path(rel_path)
    if not local_file.exists():
        raise HTTPException(status_code=404, detail="Media file not found.")
    return FileResponse(str(local_file))


# --- Voices & Previews ---


@app.get("/voices", response_model=Dict[str, List[VoiceOption]])
async def get_available_voices():
    return list_voices_by_language()


@app.get("/voices/preview", response_model=VoicePreviewResponse)
async def preview_voice(
    lang: str = Query(..., description="Language code: hi, bn, or en"),
    voice_id: str = Query(..., description="Google TTS voice ID"),
):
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

    rel_path = storage.persist_local_file(
        "_voice_previews", preview_path.name, content_type="audio/mpeg"
    )
    return VoicePreviewResponse(
        lang=lang,
        voice_id=voice_id,
        sample_text=sample_text,
        preview_url=storage.get_public_url(rel_path),
    )


# --- Video Upload, URL Import & Pipeline Management (Protected by Rate Limiter) ---


@app.post(
    "/videos",
    response_model=UploadResponse,
    status_code=201,
    dependencies=[Depends(enforce_upload_rate_limit)],
)
async def upload_video(
    file: UploadFile = File(...),
    preserve_background: bool = Form(False),
    preferred_voices_json: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_user_daily_video_limit(db, current_user)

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

    try:
        enforce_user_video_duration_limit(current_user, duration_sec)
    except HTTPException:
        shutil.rmtree(video_dir, ignore_errors=True)
        raise

    now = datetime.now(timezone.utc)
    title = (
        Path(file.filename).stem.replace("_", " ").replace("-", " ").strip()
        or f"Video {video_id}"
    )
    meta = VideoMetadata(
        video_id=video_id,
        user_id=current_user.id,
        title=title,
        original_filename=file.filename,
        created_at=now.isoformat(),
        expires_at=compute_video_expiry(now).isoformat(),
        status=JobStatus.QUEUED,
        progress_percent=0,
        progress_message="Queued in Celery pipeline",
        duration_seconds=duration_sec,
        preserve_background=preserve_background,
        preferred_voices=preferred_voices,
        video_rel_path=rel_path,
    )
    storage.save_metadata(meta)

    enqueue_full_video_pipeline(video_id)
    return UploadResponse(video_id=video_id, status=meta.status)


@app.post(
    "/videos/import-url",
    response_model=UploadResponse,
    status_code=201,
    dependencies=[Depends(enforce_upload_rate_limit)],
)
async def import_video_from_url(
    payload: UrlImportRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_user_daily_video_limit(db, current_user)

    video_id = uuid.uuid4().hex[:12]
    video_dir = storage.get_video_dir(video_id)

    try:
        saved_path, title, duration_sec = await download_and_validate_url_video(
            url=payload.url,
            dest_dir=video_dir,
            video_id=video_id,
            max_size_mb=settings.max_url_import_size_mb,
            max_duration_minutes=current_user.max_video_duration_minutes,
        )
        enforce_user_video_duration_limit(current_user, duration_sec)
    except UrlImportError as exc:
        shutil.rmtree(video_dir, ignore_errors=True)
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    except HTTPException:
        shutil.rmtree(video_dir, ignore_errors=True)
        raise

    rel_path = storage.persist_local_file(
        video_id, saved_path.name, content_type="video/mp4"
    )
    preferred_voices = {
        str(k): str(v)
        for k, v in (payload.preferred_voices or {}).items()
        if k in SUPPORTED_LANGUAGES and v
    }

    now = datetime.now(timezone.utc)
    meta = VideoMetadata(
        video_id=video_id,
        user_id=current_user.id,
        title=title,
        original_filename=saved_path.name,
        source_url=payload.url.strip(),
        created_at=now.isoformat(),
        expires_at=compute_video_expiry(now).isoformat(),
        status=JobStatus.QUEUED,
        progress_percent=0,
        progress_message="Imported from URL • Queued in Celery pipeline",
        duration_seconds=duration_sec,
        preserve_background=payload.preserve_background,
        preferred_voices=preferred_voices,
        video_rel_path=rel_path,
    )
    storage.save_metadata(meta)

    enqueue_full_video_pipeline(video_id)
    return UploadResponse(video_id=video_id, status=meta.status)


@app.get("/videos/{video_id}/status", response_model=StatusResponse)
async def get_video_status(
    video_id: str,
    current_user: User = Depends(get_current_user),
):
    meta = _require_owned_video(video_id, current_user)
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
async def retranslate_video(
    video_id: str,
    current_user: User = Depends(get_current_user),
):
    meta = _require_owned_video(video_id, current_user)
    if not meta.source_language or meta.source_language not in meta.segments_by_lang:
        raise HTTPException(
            status_code=400,
            detail="Transcription has not completed for this video yet.",
        )

    meta.status = JobStatus.TRANSLATING
    meta.progress_percent = 45
    meta.progress_message = "Queued in 'translate' Celery queue..."
    meta.error_message = None
    storage.save_metadata(meta)

    enqueue_retranslate_pipeline(video_id)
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
    current_user: User = Depends(get_current_user),
):
    meta = _require_owned_video(video_id, current_user)
    if not meta.segments_by_lang:
        raise HTTPException(
            status_code=400,
            detail="Transcript segments are not ready yet.",
        )

    meta.preserve_background = payload.preserve_background
    meta.preferred_voices = payload.preferred_voices
    meta.status = JobStatus.DUBBING
    meta.progress_percent = 70
    meta.progress_message = "Queued in 'dub' Celery queue..."
    meta.error_message = None
    storage.save_metadata(meta)

    enqueue_redub_pipeline(video_id)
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
async def retry_video_job(
    video_id: str,
    current_user: User = Depends(get_current_user),
):
    meta = _require_owned_video(video_id, current_user)
    meta.status = JobStatus.QUEUED
    meta.progress_percent = 0
    meta.progress_message = "Manual retry queued in Celery"
    meta.error_message = None
    storage.save_metadata(meta)

    enqueue_full_video_pipeline(video_id)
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
async def get_video_detail(
    video_id: str,
    current_user: User = Depends(get_current_user),
):
    meta = _require_owned_video(video_id, current_user)
    return _to_detail_response(meta)


@app.get("/videos", response_model=List[VideoDetailResponse])
async def list_videos(current_user: User = Depends(get_current_user)):
    user_meta = storage.list_user_metadata(current_user.id)
    return [_to_detail_response(m) for m in user_meta]
