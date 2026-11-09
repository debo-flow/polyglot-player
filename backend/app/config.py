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
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    public_base_url: str = "http://localhost:8000"

    storage_backend: str = "local"
    data_dir: Path = Path("./data")

    s3_bucket_name: str = ""
    s3_region: str = "ap-south-1"
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""

    whisper_model_size: str = "base"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"

    google_application_credentials: str = ""
    enable_translation: bool = True
    enable_dubbing: bool = True

    # Stage 4 Part A: Demucs & Speaker Diarization
    demucs_model: str = "htdemucs"
    demucs_device: str = "cpu"
    background_duck_db: float = -6.0
    hf_auth_token: str = ""

    # Stage 4 Part B: Upload & Direct URL Import Limits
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
