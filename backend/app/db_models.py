from datetime import datetime, timezone
from typing import List, Optional
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(
        String(255), unique=True, index=True, nullable=False
    )
    password_hash: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    google_sub: Mapped[Optional[str]] = mapped_column(
        String(255), unique=True, nullable=True
    )
    full_name: Mapped[str] = mapped_column(String(255), default="")
    daily_video_limit: Mapped[int] = mapped_column(Integer, default=10)
    max_video_duration_minutes: Mapped[int] = mapped_column(Integer, default=30)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    videos: Mapped[List["Video"]] = relationship(
        "Video", back_populates="owner", cascade="all, delete-orphan"
    )


class Video(Base):
    __tablename__ = "videos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    source_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    progress_percent: Mapped[int] = mapped_column(Integer, default=0)
    progress_message: Mapped[str] = mapped_column(
        String(512), default="Queued for processing"
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    source_language: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    preserve_background: Mapped[bool] = mapped_column(Boolean, default=False)
    detected_speakers_count: Mapped[int] = mapped_column(Integer, default=1)

    # Cost Tracking & Retention Columns
    translation_chars: Mapped[int] = mapped_column(Integer, default=0)
    tts_chars_billed: Mapped[int] = mapped_column(Integer, default=0)
    tts_chars_cached: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    expires_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    video_rel_path: Mapped[str] = mapped_column(String(512), default="")
    background_stem_rel_path: Mapped[Optional[str]] = mapped_column(
        String(512), nullable=True
    )
    vocals_stem_rel_path: Mapped[Optional[str]] = mapped_column(
        String(512), nullable=True
    )

    preferred_voices_json: Mapped[str] = mapped_column(Text, default="{}")
    speaker_voice_map_json: Mapped[str] = mapped_column(Text, default="{}")
    caption_rel_paths_json: Mapped[str] = mapped_column(Text, default="{}")
    dub_audio_rel_paths_json: Mapped[str] = mapped_column(Text, default="{}")
    segments_by_lang_json: Mapped[str] = mapped_column(Text, default="{}")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    owner: Mapped["User"] = relationship("User", back_populates="videos")
    jobs: Mapped[List["Job"]] = relationship(
        "Job", back_populates="video", cascade="all, delete-orphan"
    )
    language_statuses: Mapped[List["VideoLanguageStatus"]] = relationship(
        "VideoLanguageStatus", back_populates="video", cascade="all, delete-orphan"
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    video_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("videos.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    celery_task_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    queue_name: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    video: Mapped["Video"] = relationship("Video", back_populates="jobs")


class VideoLanguageStatus(Base):
    __tablename__ = "video_language_statuses"
    __table_args__ = (
        UniqueConstraint("video_id", "language_code", name="uq_video_language_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    video_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("videos.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    language_code: Mapped[str] = mapped_column(String(8), nullable=False)
    translation_status: Mapped[str] = mapped_column(String(32), default="pending")
    dubbing_status: Mapped[str] = mapped_column(String(32), default="pending")
    caption_rel_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    dub_audio_rel_path: Mapped[Optional[str]] = mapped_column(
        String(512), nullable=True
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    video: Mapped["Video"] = relationship("Video", back_populates="language_statuses")


class DeadLetterLog(Base):
    __tablename__ = "dead_letter_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    video_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    task_name: Mapped[str] = mapped_column(String(128), nullable=False)
    queue_name: Mapped[str] = mapped_column(String(64), nullable=False)
    celery_task_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=3)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )


class TtsCacheEntry(Base):
    __tablename__ = "tts_cache_entries"

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    language_code: Mapped[str] = mapped_column(String(16), nullable=False)
    voice_id: Mapped[str] = mapped_column(String(64), nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    rel_path: Mapped[str] = mapped_column(String(512), nullable=False)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    last_used_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
