import time
from pathlib import Path
from unittest.mock import MagicMock
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.auth import create_access_token, decode_access_token, register_email_user
from app.celery_app import record_dead_letter_entry
from app.db import Base
from app.db_models import DeadLetterLog, Video
from app.services.usage_service import (
    enforce_user_daily_video_limit,
    enforce_user_video_duration_limit,
    get_user_usage_summary,
)
from app.storage import LocalDiskStorage, S3Storage


@pytest.fixture()
def db_session(tmp_path: Path):
    db_file = tmp_path / "test_part_c.db"
    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()


def test_s3_and_local_signed_url_expiry(tmp_path: Path):
    """
    Verifies:
    1. S3Storage generates pre-signed URLs passing the exact `ExpiresIn` TTL and bucket/key.
    2. LocalDiskStorage generates HMAC-signed URLs with `?expires=...&sig=...` and rejects expired URLs.
    """
    # 1. S3 / Cloudflare R2 presigned URL check
    mock_boto_client = MagicMock()
    mock_boto_client.generate_presigned_url.return_value = (
        "https://r2.example.com/polyglot/vid123/original.mp4?X-Amz-Expires=900&X-Amz-Signature=abc"
    )

    s3_store = S3Storage(
        base_dir=tmp_path,
        bucket="polyglot-bucket",
        region="auto",
        endpoint_url="https://account.r2.cloudflarestorage.com",
        signed_url_expiry_seconds=900,
        s3_client=mock_boto_client,
    )
    signed_s3_url = s3_store.get_public_url("vid123/original.mp4")
    assert "X-Amz-Expires=900" in signed_s3_url
    mock_boto_client.generate_presigned_url.assert_called_once_with(
        "get_object",
        Params={"Bucket": "polyglot-bucket", "Key": "vid123/original.mp4"},
        ExpiresIn=900,
    )

    # 2. Local signed URL verification & expiry check
    local_store = LocalDiskStorage(
        base_dir=tmp_path,
        public_base_url="http://localhost:8000",
        signed_url_expiry_seconds=60,
    )
    valid_url = local_store.get_public_url("vid123/captions_hi.vtt", expires_in=60)
    assert "expires=" in valid_url and "sig=" in valid_url

    # Extract query params and verify valid signature
    query = valid_url.split("?", 1)[1]
    params = dict(item.split("=") for item in query.split("&"))
    assert (
        local_store.verify_signed_path(
            "vid123/captions_hi.vtt", int(params["expires"]), params["sig"]
        )
        is True
    )

    # Expired URL (expires=-10 seconds in the past) must be rejected
    expired_ts = int(time.time()) - 10
    expired_sig = local_store.compute_signature("vid123/captions_hi.vtt", expired_ts)
    assert (
        local_store.verify_signed_path(
            "vid123/captions_hi.vtt", expired_ts, expired_sig
        )
        is False
    )


def test_per_user_daily_video_and_duration_limits(db_session):
    """
    Verifies:
    1. A user can create up to `daily_video_limit` (10) videos per day.
    2. Attempting an 11th video raises HTTP 429 with a clear quota message.
    3. A video longer than `max_video_duration_minutes` (30 min) raises HTTP 400.
    4. Another user's quota is completely unaffected (per-user isolation).
    """
    user_a = register_email_user(db_session, "alice@example.com", "secret123", "Alice")
    user_b = register_email_user(db_session, "bob@example.com", "secret123", "Bob")

    # Duration limit check (35 minutes > 30 minutes limit)
    with pytest.raises(HTTPException) as dur_exc:
        enforce_user_video_duration_limit(user_a, duration_seconds=35 * 60)
    assert dur_exc.value.status_code == 400
    assert "30-minute" in dur_exc.value.detail

    # Insert 10 videos for Alice today
    for idx in range(10):
        db_session.add(
            Video(
                id=f"vid_a_{idx:02d}",
                user_id=user_a.id,
                title=f"Clip {idx}",
                original_filename="clip.mp4",
                status="done",
            )
        )
    db_session.commit()

    usage_a = get_user_usage_summary(db_session, user_a)
    assert usage_a.videos_used_today == 10
    assert usage_a.videos_remaining_today == 0

    # Alice's 11th video today must be rejected with HTTP 429
    with pytest.raises(HTTPException) as quota_exc:
        enforce_user_daily_video_limit(db_session, user_a)
    assert quota_exc.value.status_code == 429
    assert "daily limit reached" in quota_exc.value.detail.lower()

    # Bob still has all 10 videos remaining today
    usage_b = get_user_usage_summary(db_session, user_b)
    assert usage_b.videos_used_today == 0
    assert usage_b.videos_remaining_today == 10
    enforce_user_daily_video_limit(db_session, user_b)


def test_jwt_auth_and_dead_letter_logging(db_session, tmp_path: Path, monkeypatch):
    user = register_email_user(db_session, "dev@example.com", "password123", "Dev")
    token = create_access_token(user.id, user.email)
    decoded = decode_access_token(token)
    assert decoded["sub"] == user.id
    assert decoded["email"] == "dev@example.com"

    # Test dead-letter file + DB logging
    monkeypatch.setattr("app.celery_app.SessionLocal", lambda: db_session)
    monkeypatch.setattr("app.config.settings.data_dir", tmp_path)

    record_dead_letter_entry(
        video_id="dead_vid_01",
        user_id=user.id,
        task_name="app.tasks.dub_video_task",
        queue_name="dub",
        celery_task_id="celery-task-999",
        attempts=3,
        error_message="TTS quota exceeded after 3 retries",
        payload={"video_id": "dead_vid_01"},
    )

    dlq_file = tmp_path / "dead_letter.jsonl"
    assert dlq_file.exists()
    assert "dead_vid_01" in dlq_file.read_text(encoding="utf-8")

    row = (
        db_session.query(DeadLetterLog)
        .filter(DeadLetterLog.video_id == "dead_vid_01")
        .first()
    )
    assert row is not None
    assert row.queue_name == "dub"
    assert row.attempts == 3
