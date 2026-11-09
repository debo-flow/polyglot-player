import logging
from datetime import datetime, timedelta, timezone
from typing import List
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import settings
from app.db_models import Video
from app.storage import StorageBackend, storage

logger = logging.getLogger(__name__)


def compute_video_expiry(
    created_at: datetime | None = None,
    retention_days: int | None = None,
) -> datetime:
    base = created_at or datetime.now(timezone.utc)
    days = (
        retention_days
        if retention_days is not None
        else settings.video_retention_days
    )
    return base + timedelta(days=days)


def cleanup_expired_videos(
    db: Session,
    storage_backend: StorageBackend = storage,
    now: datetime | None = None,
    retention_days: int | None = None,
) -> List[str]:
    """
    Finds all videos whose `expires_at <= now` OR `created_at <= now - retention_days`,
    deletes their local/S3 storage artifacts, and deletes the rows from PostgreSQL.
    Returns the list of deleted `video_id`s.
    """
    current_time = now or datetime.now(timezone.utc)
    days = (
        retention_days
        if retention_days is not None
        else settings.video_retention_days
    )
    cutoff_created_at = current_time - timedelta(days=days)

    expired_rows: List[Video] = (
        db.query(Video)
        .filter(
            or_(
                (Video.expires_at.is_not(None)) & (Video.expires_at <= current_time),
                Video.created_at <= cutoff_created_at,
            )
        )
        .all()
    )

    deleted_ids: List[str] = []
    for video in expired_rows:
        vid_id = video.id
        try:
            storage_backend.delete_video_artifacts(vid_id)
        except Exception as exc:
            logger.warning(
                "Error deleting storage artifacts for expired video %s: %s",
                vid_id,
                exc,
            )

        db.delete(video)
        deleted_ids.append(vid_id)

    if deleted_ids:
        db.commit()
        logger.info(
            "Retention cleanup deleted %d expired videos: %s",
            len(deleted_ids),
            deleted_ids,
        )

    return deleted_ids
