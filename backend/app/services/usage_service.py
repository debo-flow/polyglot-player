from datetime import datetime, timezone
from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db_models import User, Video
from app.models import UserUsageResponse


def get_utc_day_start(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return datetime(
        year=current.year,
        month=current.month,
        day=current.day,
        tzinfo=timezone.utc,
    )


def count_user_videos_today(db: Session, user_id: str, now: datetime | None = None) -> int:
    day_start = get_utc_day_start(now)
    count = (
        db.query(func.count(Video.id))
        .filter(Video.user_id == user_id, Video.created_at >= day_start)
        .scalar()
    )
    return int(count or 0)


def get_user_usage_summary(db: Session, user: User) -> UserUsageResponse:
    used_today = count_user_videos_today(db, user.id)
    limit = user.daily_video_limit
    remaining = max(0, limit - used_today)
    return UserUsageResponse(
        user_id=user.id,
        email=user.email,
        videos_used_today=used_today,
        daily_video_limit=limit,
        videos_remaining_today=remaining,
        max_video_duration_minutes=user.max_video_duration_minutes,
    )


def enforce_user_daily_video_limit(db: Session, user: User) -> None:
    """Raises HTTP 429 with a friendly message if the user has reached their daily video quota."""
    used_today = count_user_videos_today(db, user.id)
    if used_today >= user.daily_video_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Daily limit reached: You have processed {used_today} of "
                f"{user.daily_video_limit} videos allowed per day. "
                "Your quota resets at 00:00 UTC."
            ),
        )


def enforce_user_video_duration_limit(user: User, duration_seconds: float) -> None:
    """Raises HTTP 400 with a friendly message if the video exceeds the user's max duration."""
    max_seconds = float(user.max_video_duration_minutes * 60)
    if duration_seconds > max_seconds:
        dur_min = duration_seconds / 60.0
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Video is {dur_min:.1f} minutes long, which exceeds your "
                f"{user.max_video_duration_minutes}-minute per-video limit."
            ),
        )
