import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

SUPPORTED_LANGUAGES = {
    "hi": "Hindi",
    "bn": "Bengali",
    "en": "English",
}

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


class Settings(BaseSettings):
    # Server & Environment
    environment: str = "development"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    public_base_url: str = "http://localhost:8000"

    # Logging, Sentry & Admin
    log_level: str = "INFO"
    json_logs: bool = True
    sentry_dsn: str = ""
    sentry_traces_sample_rate: float = 0.2
    admin_api_key: str = "dev-admin-api-key"

    # Database & Celery/Redis
    database_url: str = "sqlite:///./data/polyglot.db"
    redis_url: str = "redis://localhost:6379/0"
    celery_eager_mode: bool = True

    # Auth & Per-User Quotas
    jwt_secret_key: str = "dev-polyglot-secret-key-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7
    google_oauth_client_id: str = ""
    daily_video_limit: int = 10

    # Rate Limiting, Retention & Cost Estimation Rates (USD per 1M chars)
    rate_limit_uploads_per_minute: int = 5
    video_retention_days: int = 30
    translation_cost_per_million_chars: float = 20.0
    tts_cost_per_million_chars: float = 16.0

    # Storage (S3 / Cloudflare R2 / Local Disk)
    storage_backend: str = "local"
    data_dir: Path = Path("./data")
    s3_bucket_name: str = ""
    s3_region: str = "auto"
    s3_endpoint_url: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    s3_signed_url_expiry_seconds: int = 3600

    # Faster-Whisper, Demucs & Speaker Diarization
    whisper_model_size: str = "base"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    demucs_model: str = "htdemucs"
    demucs_device: str = "cpu"
    background_duck_db: float = -6.0
    hf_auth_token: str = ""

    # Google Cloud Translation & TTS
    google_application_credentials: str = ""
    enable_translation: bool = True
    enable_dubbing: bool = True

    # Upload & URL Import Limits
    max_upload_size_mb: int = 500
    max_url_import_size_mb: int = 500
    max_video_duration_minutes: int = 30
    block_private_url_ips: bool = True
    pipeline_max_retries: int = 3

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)

if settings.google_application_credentials:
    os.environ.setdefault(
        "GOOGLE_APPLICATION_CREDENTIALS",
        settings.google_application_credentials,
    )
