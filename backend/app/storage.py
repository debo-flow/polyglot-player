import abc
import hashlib
import hmac
import json
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional
import boto3
from botocore.config import Config as BotoConfig
from fastapi import UploadFile

from app.config import settings
from app.db import SessionLocal
from app.db_models import Video
from app.models import JobStatus, TranscriptSegment, VideoMetadata


def _video_row_to_metadata(row: Video) -> VideoMetadata:
    raw_segments = json.loads(row.segments_by_lang_json or "{}")
    segments_by_lang = {
        lang: [TranscriptSegment(**seg) for seg in seg_list]
        for lang, seg_list in raw_segments.items()
    }
    created_iso = (
        row.created_at.isoformat()
        if isinstance(row.created_at, datetime)
        else str(row.created_at)
    )
    expires_iso = (
        row.expires_at.isoformat()
        if isinstance(row.expires_at, datetime)
        else None
    )
    return VideoMetadata(
        video_id=row.id,
        user_id=row.user_id,
        title=row.title,
        original_filename=row.original_filename,
        source_url=row.source_url,
        created_at=created_iso,
        expires_at=expires_iso,
        status=JobStatus(row.status),
        progress_percent=row.progress_percent,
        progress_message=row.progress_message,
        error_message=row.error_message,
        retry_count=row.retry_count,
        duration_seconds=row.duration_seconds,
        source_language=row.source_language,
        preserve_background=row.preserve_background,
        preferred_voices=json.loads(row.preferred_voices_json or "{}"),
        speaker_voice_map=json.loads(row.speaker_voice_map_json or "{}"),
        detected_speakers_count=row.detected_speakers_count,
        translation_chars=row.translation_chars or 0,
        tts_chars_billed=row.tts_chars_billed or 0,
        tts_chars_cached=row.tts_chars_cached or 0,
        estimated_cost_usd=row.estimated_cost_usd or 0.0,
        video_rel_path=row.video_rel_path,
        background_stem_rel_path=row.background_stem_rel_path,
        vocals_stem_rel_path=row.vocals_stem_rel_path,
        caption_rel_paths=json.loads(row.caption_rel_paths_json or "{}"),
        dub_audio_rel_paths=json.loads(row.dub_audio_rel_paths_json or "{}"),
        segments_by_lang=segments_by_lang,
    )


class StorageBackend(abc.ABC):
    @abc.abstractmethod
    def get_video_dir(self, video_id: str) -> Path:
        pass

    @abc.abstractmethod
    async def save_upload(
        self, video_id: str, filename: str, upload_file: UploadFile
    ) -> str:
        pass

    @abc.abstractmethod
    def persist_local_file(
        self,
        video_id: str,
        filename: str,
        content_type: str = "application/octet-stream",
    ) -> str:
        pass

    @abc.abstractmethod
    def save_text(self, video_id: str, filename: str, content: str) -> str:
        pass

    @abc.abstractmethod
    def get_local_path(self, rel_path: str) -> Path:
        pass

    @abc.abstractmethod
    def ensure_local_file(self, rel_path: str) -> Path:
        pass

    @abc.abstractmethod
    def get_public_url(self, rel_path: str, expires_in: Optional[int] = None) -> str:
        pass

    @abc.abstractmethod
    def delete_video_artifacts(self, video_id: str) -> None:
        pass

    @abc.abstractmethod
    def save_metadata(self, metadata: VideoMetadata) -> None:
        pass

    @abc.abstractmethod
    def load_metadata(self, video_id: str) -> Optional[VideoMetadata]:
        pass

    @abc.abstractmethod
    def list_user_metadata(self, user_id: str) -> List[VideoMetadata]:
        pass


class LocalDiskStorage(StorageBackend):
    def __init__(
        self,
        base_dir: Path,
        public_base_url: str,
        signed_url_expiry_seconds: int = settings.s3_signed_url_expiry_seconds,
    ):
        self.base_dir = base_dir.resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.public_base_url = public_base_url.rstrip("/")
        self.signed_url_expiry_seconds = signed_url_expiry_seconds

    def get_video_dir(self, video_id: str) -> Path:
        vdir = self.base_dir / video_id
        vdir.mkdir(parents=True, exist_ok=True)
        return vdir

    async def save_upload(
        self, video_id: str, filename: str, upload_file: UploadFile
    ) -> str:
        vdir = self.get_video_dir(video_id)
        dest = vdir / filename
        with dest.open("wb") as buffer:
            while chunk := await upload_file.read(1024 * 1024):
                buffer.write(chunk)
        return self.persist_local_file(
            video_id, filename, content_type=upload_file.content_type or "video/mp4"
        )

    def persist_local_file(
        self,
        video_id: str,
        filename: str,
        content_type: str = "application/octet-stream",
    ) -> str:
        return f"{video_id}/{filename}"

    def save_text(self, video_id: str, filename: str, content: str) -> str:
        vdir = self.get_video_dir(video_id)
        dest = vdir / filename
        dest.write_text(content, encoding="utf-8")
        return self.persist_local_file(
            video_id, filename, content_type="text/vtt; charset=utf-8"
        )

    def get_local_path(self, rel_path: str) -> Path:
        return self.base_dir / rel_path

    def ensure_local_file(self, rel_path: str) -> Path:
        return self.get_local_path(rel_path)

    def compute_signature(self, rel_path: str, expires_ts: int) -> str:
        msg = f"{rel_path}:{expires_ts}".encode("utf-8")
        return hmac.new(
            settings.jwt_secret_key.encode("utf-8"), msg, hashlib.sha256
        ).hexdigest()

    def verify_signed_path(
        self, rel_path: str, expires_ts: int, signature: str
    ) -> bool:
        if int(time.time()) > expires_ts:
            return False
        expected = self.compute_signature(rel_path, expires_ts)
        return hmac.compare_digest(expected, signature)

    def get_public_url(self, rel_path: str, expires_in: Optional[int] = None) -> str:
        ttl = expires_in if expires_in is not None else self.signed_url_expiry_seconds
        expires_ts = int(time.time()) + ttl
        sig = self.compute_signature(rel_path, expires_ts)
        return f"{self.public_base_url}/media/{rel_path}?expires={expires_ts}&sig={sig}"

    def delete_video_artifacts(self, video_id: str) -> None:
        vdir = self.base_dir / video_id
        if vdir.exists():
            shutil.rmtree(vdir, ignore_errors=True)

    def save_metadata(self, metadata: VideoMetadata) -> None:
        vdir = self.get_video_dir(metadata.video_id)
        meta_path = vdir / "metadata.json"
        meta_path.write_text(metadata.model_dump_json(indent=2), encoding="utf-8")

        db = SessionLocal()
        try:
            row = db.query(Video).filter(Video.id == metadata.video_id).first()
            segments_serializable = {
                lang: [s.model_dump() for s in segs]
                for lang, segs in metadata.segments_by_lang.items()
            }
            now_utc = datetime.now(timezone.utc)
            if not row:
                row = Video(
                    id=metadata.video_id,
                    user_id=metadata.user_id,
                    title=metadata.title,
                    original_filename=metadata.original_filename,
                    source_url=metadata.source_url,
                    created_at=now_utc,
                    expires_at=now_utc + timedelta(days=settings.video_retention_days),
                )
                db.add(row)

            row.title = metadata.title
            row.status = metadata.status.value
            row.progress_percent = metadata.progress_percent
            row.progress_message = metadata.progress_message
            row.error_message = metadata.error_message
            row.retry_count = metadata.retry_count
            row.duration_seconds = metadata.duration_seconds
            row.source_language = metadata.source_language
            row.preserve_background = metadata.preserve_background
            row.detected_speakers_count = metadata.detected_speakers_count
            row.translation_chars = metadata.translation_chars
            row.tts_chars_billed = metadata.tts_chars_billed
            row.tts_chars_cached = metadata.tts_chars_cached
            row.estimated_cost_usd = metadata.estimated_cost_usd
            row.video_rel_path = metadata.video_rel_path
            row.background_stem_rel_path = metadata.background_stem_rel_path
            row.vocals_stem_rel_path = metadata.vocals_stem_rel_path
            row.preferred_voices_json = json.dumps(metadata.preferred_voices)
            row.speaker_voice_map_json = json.dumps(metadata.speaker_voice_map)
            row.caption_rel_paths_json = json.dumps(metadata.caption_rel_paths)
            row.dub_audio_rel_paths_json = json.dumps(metadata.dub_audio_rel_paths)
            row.segments_by_lang_json = json.dumps(
                segments_serializable, ensure_ascii=False
            )
            db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()

    def load_metadata(self, video_id: str) -> Optional[VideoMetadata]:
        db = SessionLocal()
        try:
            row = db.query(Video).filter(Video.id == video_id).first()
            if row:
                return _video_row_to_metadata(row)
        except Exception:
            pass
        finally:
            db.close()

        meta_path = self.base_dir / video_id / "metadata.json"
        if not meta_path.exists():
            return None
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return VideoMetadata(**data)

    def list_user_metadata(self, user_id: str) -> List[VideoMetadata]:
        db = SessionLocal()
        try:
            rows = (
                db.query(Video)
                .filter(Video.user_id == user_id)
                .order_by(Video.created_at.desc())
                .all()
            )
            return [_video_row_to_metadata(r) for r in rows]
        finally:
            db.close()


class S3Storage(LocalDiskStorage):
    """
    S3-compatible storage backend supporting AWS S3 and Cloudflare R2 (`endpoint_url`).
    Uploads all media, VTT captions, and dubbed MP3 tracks to the bucket and serves
    expiring S3 v4 pre-signed URLs.
    """

    def __init__(
        self,
        base_dir: Path,
        bucket: str,
        region: str,
        endpoint_url: str = "",
        signed_url_expiry_seconds: int = settings.s3_signed_url_expiry_seconds,
        s3_client=None,
    ):
        super().__init__(
            base_dir, "", signed_url_expiry_seconds=signed_url_expiry_seconds
        )
        self.bucket = bucket
        self.region = region
        self.endpoint_url = endpoint_url or None
        self.s3 = s3_client or boto3.client(
            "s3",
            region_name=region or "auto",
            endpoint_url=self.endpoint_url,
            aws_access_key_id=settings.aws_access_key_id or None,
            aws_secret_access_key=settings.aws_secret_access_key or None,
            config=BotoConfig(signature_version="s3v4"),
        )

    def persist_local_file(
        self,
        video_id: str,
        filename: str,
        content_type: str = "application/octet-stream",
    ) -> str:
        rel_path = f"{video_id}/{filename}"
        local_path = self.get_local_path(rel_path)
        self.s3.upload_file(
            str(local_path),
            self.bucket,
            rel_path,
            ExtraArgs={"ContentType": content_type},
        )
        return rel_path

    def ensure_local_file(self, rel_path: str) -> Path:
        local_path = self.get_local_path(rel_path)
        if not local_path.exists():
            local_path.parent.mkdir(parents=True, exist_ok=True)
            self.s3.download_file(self.bucket, rel_path, str(local_path))
        return local_path

    def get_public_url(self, rel_path: str, expires_in: Optional[int] = None) -> str:
        ttl = expires_in if expires_in is not None else self.signed_url_expiry_seconds
        return self.s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": rel_path},
            ExpiresIn=ttl,
        )

    def delete_video_artifacts(self, video_id: str) -> None:
        super().delete_video_artifacts(video_id)
        prefix = f"{video_id}/"
        try:
            paginator = self.s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
                objects = [
                    {"Key": obj["Key"]} for obj in page.get("Contents", [])
                ]
                if objects:
                    self.s3.delete_objects(
                        Bucket=self.bucket, Delete={"Objects": objects}
                    )
        except Exception:
            pass


def get_storage() -> StorageBackend:
    if settings.storage_backend.lower() == "s3":
        return S3Storage(
            base_dir=settings.data_dir,
            bucket=settings.s3_bucket_name,
            region=settings.s3_region,
            endpoint_url=settings.s3_endpoint_url,
            signed_url_expiry_seconds=settings.s3_signed_url_expiry_seconds,
        )
    return LocalDiskStorage(
        base_dir=settings.data_dir,
        public_base_url=settings.public_base_url,
        signed_url_expiry_seconds=settings.s3_signed_url_expiry_seconds,
    )


storage = get_storage()
