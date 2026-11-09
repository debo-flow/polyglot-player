"""Part C: users, videos, jobs, per-language status, and dead-letter logs

Revision ID: 0001_part_c
Revises: None
Create Date: 2026-11-09 10:30:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

# Revision identifiers, used by Alembic.
revision: str = "0001_part_c"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. Users table (Auth, Google OAuth, and per-user quotas)
    op.create_table(
        "users",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=True),
        sa.Column("google_sub", sa.String(length=255), nullable=True),
        sa.Column(
            "full_name", sa.String(length=255), nullable=False, server_default=""
        ),
        sa.Column(
            "daily_video_limit", sa.Integer(), nullable=False, server_default="10"
        ),
        sa.Column(
            "max_video_duration_minutes",
            sa.Integer(),
            nullable=False,
            server_default="30",
        ),
        sa.Column(
            "is_admin",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("google_sub", name="uq_users_google_sub"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    # 2. Videos table (Per-user video metadata, stems, captions, and dub paths)
    op.create_table(
        "videos",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="queued"
        ),
        sa.Column(
            "progress_percent", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "progress_message",
            sa.String(length=512),
            nullable=False,
            server_default="Queued for processing",
        ),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "duration_seconds", sa.Float(), nullable=False, server_default="0.0"
        ),
        sa.Column("source_language", sa.String(length=16), nullable=True),
        sa.Column(
            "preserve_background",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "detected_speakers_count",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column(
            "video_rel_path", sa.String(length=512), nullable=False, server_default=""
        ),
        sa.Column(
            "background_stem_rel_path", sa.String(length=512), nullable=True
        ),
        sa.Column("vocals_stem_rel_path", sa.String(length=512), nullable=True),
        sa.Column(
            "preferred_voices_json", sa.Text(), nullable=False, server_default="{}"
        ),
        sa.Column(
            "speaker_voice_map_json", sa.Text(), nullable=False, server_default="{}"
        ),
        sa.Column(
            "caption_rel_paths_json", sa.Text(), nullable=False, server_default="{}"
        ),
        sa.Column(
            "dub_audio_rel_paths_json", sa.Text(), nullable=False, server_default="{}"
        ),
        sa.Column(
            "segments_by_lang_json", sa.Text(), nullable=False, server_default="{}"
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_videos_user_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_videos_user_id", "videos", ["user_id"], unique=False)
    op.create_index("ix_videos_status", "videos", ["status"], unique=False)
    op.create_index("ix_videos_created_at", "videos", ["created_at"], unique=False)

    # 3. Jobs table (Tracks Celery stage execution across transcribe, translate, dub queues)
    op.create_table(
        "jobs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("video_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("celery_task_id", sa.String(length=128), nullable=True),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("queue_name", sa.String(length=32), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="queued"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_jobs_user_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["video_id"], ["videos.id"], name="fk_jobs_video_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_jobs_video_id", "jobs", ["video_id"], unique=False)
    op.create_index("ix_jobs_user_id", "jobs", ["user_id"], unique=False)

    # 4. Per-Language Status table (hi, bn, en translation & dubbing state per video)
    op.create_table(
        "video_language_statuses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("video_id", sa.String(length=32), nullable=False),
        sa.Column("language_code", sa.String(length=8), nullable=False),
        sa.Column(
            "translation_status",
            sa.String(length=32),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "dubbing_status",
            sa.String(length=32),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("caption_rel_path", sa.String(length=512), nullable=True),
        sa.Column("dub_audio_rel_path", sa.String(length=512), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["video_id"],
            ["videos.id"],
            name="fk_video_language_statuses_video_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "video_id", "language_code", name="uq_video_language_code"
        ),
    )
    op.create_index(
        "ix_video_language_statuses_video_id",
        "video_language_statuses",
        ["video_id"],
        unique=False,
    )

    # 5. Dead-Letter Logs table (Stores tasks that exhausted all Celery retries)
    op.create_table(
        "dead_letter_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("video_id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("task_name", sa.String(length=128), nullable=False),
        sa.Column("queue_name", sa.String(length=64), nullable=False),
        sa.Column("celery_task_id", sa.String(length=128), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column(
            "payload_json", sa.Text(), nullable=False, server_default="{}"
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_dead_letter_logs_video_id",
        "dead_letter_logs",
        ["video_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_dead_letter_logs_video_id", table_name="dead_letter_logs")
    op.drop_table("dead_letter_logs")

    op.drop_index(
        "ix_video_language_statuses_video_id",
        table_name="video_language_statuses",
    )
    op.drop_table("video_language_statuses")

    op.drop_index("ix_jobs_user_id", table_name="jobs")
    op.drop_index("ix_jobs_video_id", table_name="jobs")
    op.drop_table("jobs")

    op.drop_index("ix_videos_created_at", table_name="videos")
    op.drop_index("ix_videos_status", table_name="videos")
    op.drop_index("ix_videos_user_id", table_name="videos")
    op.drop_table("videos")

    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
