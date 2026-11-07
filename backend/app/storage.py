import abc
import json
import shutil
from pathlib import Path
from typing import List, Optional
import boto3
from fastapi import UploadFile
from app.config import settings
from app.models import VideoMetadata


class StorageBackend(abc.ABC):
    """Abstract storage interface allowing seamless swap between Local Disk and AWS S3."""

    @abc.abstractmethod
    def get_video_dir(self, video_id: str) -> Path:
        pass

    @abc.abstractmethod
    async def save_upload(self, video_id: str, filename: str, upload_file: UploadFile) -> str:
        """Saves uploaded stream and returns relative key/path."""
        pass

    @abc.abstractmethod
    def save_text(self, video_id: str, filename: str, content: str) -> str:
        """Saves string content (e.g., .vtt or .json) and returns relative key/path."""
        pass

    @abc.abstractmethod
    def get_local_path(self, rel_path: str) -> Path:
        """Returns a local filesystem Path for ffmpeg/Whisper processing."""
        pass

    @abc.abstractmethod
    def get_public_url(self, rel_path: str) -> str:
        """Returns an HTTP URL accessible by the React Native client."""
        pass

    @abc.abstractmethod
    def save_metadata(self, metadata: VideoMetadata) -> None:
        pass

    @abc.abstractmethod
    def load_metadata(self, video_id: str) -> Optional[VideoMetadata]:
        pass

    @abc.abstractmethod
    def list_all_metadata(self) -> List[VideoMetadata]:
        pass


class LocalDiskStorage(StorageBackend):
    """Stores all artifacts under /data/{video_id}/ on local disk."""

    def __init__(self, base_dir: Path, public_base_url: str):
        self.base_dir = base_dir.resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.public_base_url = public_base_url.rstrip("/")

    def get_video_dir(self, video_id: str) -> Path:
        vdir = self.base_dir / video_id
        vdir.mkdir(parents=True, exist_ok=True)
        return vdir

    async def save_upload(self, video_id: str, filename: str, upload_file: UploadFile) -> str:
        vdir = self.get_video_dir(video_id)
        dest = vdir / filename
        with dest.open("wb") as buffer:
            while chunk := await upload_file.read(1024 * 1024):  # 1MB chunks
                buffer.write(chunk)
        return f"{video_id}/{filename}"

    def save_text(self, video_id: str, filename: str, content: str) -> str:
        vdir = self.get_video_dir(video_id)
        dest = vdir / filename
        dest.write_text(content, encoding="utf-8")
        return f"{video_id}/{filename}"

    def get_local_path(self, rel_path: str) -> Path:
        return self.base_dir / rel_path

    def get_public_url(self, rel_path: str) -> str:
        return f"{self.public_base_url}/media/{rel_path}"

    def save_metadata(self, metadata: VideoMetadata) -> None:
        vdir = self.get_video_dir(metadata.video_id)
        meta_path = vdir / "metadata.json"
        meta_path.write_text(metadata.model_dump_json(indent=2), encoding="utf-8")

    def load_metadata(self, video_id: str) -> Optional[VideoMetadata]:
        meta_path = self.base_dir / video_id / "metadata.json"
        if not meta_path.exists():
            return None
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return VideoMetadata(**data)

    def list_all_metadata(self) -> List[VideoMetadata]:
        items: List[VideoMetadata] = []
        for meta_file in self.base_dir.glob("*/metadata.json"):
            try:
                data = json.loads(meta_file.read_text(encoding="utf-8"))
                items.append(VideoMetadata(**data))
            except Exception:
                continue
        items.sort(key=lambda x: x.created_at, reverse=True)
        return items


class S3Storage(LocalDiskStorage):
    """
    Hybrid S3 Storage Backend: uses local scratch space for ffmpeg/Whisper operations
    and syncs artifacts to S3, returning pre-signed or public S3 URLs.
    """

    def __init__(self, base_dir: Path, bucket: str, region: str):
        super().__init__(base_dir, "")
        self.bucket = bucket
        self.region = region
        self.s3 = boto3.client(
            "s3",
            region_name=region,
            aws_access_key_id=settings.aws_access_key_id or None,
            aws_secret_access_key=settings.aws_secret_access_key or None,
        )

    def sync_file_to_s3(self, rel_path: str, content_type: str = "application/octet-stream") -> None:
        local_path = self.get_local_path(rel_path)
        self.s3.upload_file(
            str(local_path),
            self.bucket,
            rel_path,
            ExtraArgs={"ContentType": content_type},
        )

    def get_public_url(self, rel_path: str) -> str:
        return self.s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": rel_path},
            ExpiresIn=86400,
        )


def get_storage() -> StorageBackend:
    if settings.storage_backend.lower() == "s3":
        return S3Storage(settings.data_dir, settings.s3_bucket_name, settings.s3_region)
    return LocalDiskStorage(settings.data_dir, settings.public_base_url)


storage = get_storage()
