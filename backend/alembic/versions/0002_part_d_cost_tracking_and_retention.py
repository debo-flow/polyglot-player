"""Part D: cost tracking, video retention expiry, and TTS phrase cache table

Revision ID: 0002_part_d
Revises: 0001_part_c
Create Date: 2026-11-09 11:05:00.000000
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0002_part_d"
down_revision: Union[str, None] = "0001_part_c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "videos",
        sa.Column("translation_chars", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "videos",
        sa.Column("tts_chars_billed", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "videos",
        sa.Column("tts_chars_cached", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "videos",
        sa.Column("estimated_cost_usd", sa.Float(), nullable=False, server_default="0.0"),
    )
    op.add_column(
        "videos",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_videos_expires_at", "videos", ["expires_at"], unique=False)

    op.create_table(
        "tts_cache_entries",
        sa.Column("cache_key", sa.String(length=64), nullable=False),
        sa.Column("language_code", sa.String(length=16), nullable=False),
        sa.Column("voice_id", sa.String(length=64), nullable=False),
        sa.Column("char_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rel_path", sa.String(length=512), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("cache_key"),
    )
    op.create_index(
        "ix_tts_cache_entries_lang_voice",
        "tts_cache_entries",
        ["language_code", "voice_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_tts_cache_entries_lang_voice", table_name="tts_cache_entries")
    op.drop_table("tts_cache_entries")
    op.drop_index("ix_videos_expires_at", table_name="videos")
    op.drop_column("videos", "expires_at")
    op.drop_column("videos", "estimated_cost_usd")
    op.drop_column("videos", "tts_chars_cached")
    op.drop_column("videos", "tts_chars_billed")
    op.drop_column("videos", "translation_chars")
