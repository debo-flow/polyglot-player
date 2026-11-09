from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.db_models import User, Video
from app.models import TranscriptSegment
from app.services.cost_service import (
    build_admin_cost_report,
    calculate_translation_characters,
    estimate_cost_usd,
)
from app.services.rate_limiter import SlidingWindowRateLimiter
from app.services.retention_service import cleanup_expired_videos
from app.services.tts_dub_service import (
    compute_tts_cache_key,
    synthesize_segment_speech,
)
from app.storage import LocalDiskStorage


class FakeTTSResponse:
    def __init__(self, audio_bytes: bytes):
        self.audio_content = audio_bytes


class CountingTTSClient:
    """Mock Google Cloud TTS client that counts actual synthesis API calls."""

    def __init__(self):
        self.call_count = 0

    def synthesize_speech(self, input, voice, audio_config):
        self.call_count += 1
        # Return valid fake MP3 payload bytes
        return FakeTTSResponse(b"ID3-FAKE-MP3-BYTES-" + input.text.encode("utf-8"))


@pytest.fixture()
def db_session(tmp_path: Path):
    db_file = tmp_path / "test_part_d.db"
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


def test_tts_cache_hits_across_videos_avoid_resynthesis(tmp_path: Path, db_session, monkeypatch):
    """
    Verifies that synthesizing the same (text, voice, language) phrase in Video 1
    and Video 2 calls Google Cloud TTS only ONCE, serves Video 2 from the SHA-256
    TTS cache, and reports `was_cache_hit=True`.
    """
    monkeypatch.setattr("app.services.tts_dub_service.SessionLocal", lambda: db_session)
    cache_dir = tmp_path / "_tts_cache"
    mock_tts = CountingTTSClient()

    phrase = "नमस्ते और हमारे चैनल में आपका स्वागत है"
    voice_id = "hi-IN-Neural2-A"
    lang = "hi"

    key1 = compute_tts_cache_key(phrase, voice_id, lang)
    key2 = compute_tts_cache_key(f"  {phrase}  ", voice_id, lang)
    assert key1 == key2

    # Video 1 synthesis -> CACHE MISS (calls Google TTS API)
    video1_out = tmp_path / "video1_seg1.mp3"
    _, hit1, chars1 = synthesize_segment_speech(
        client=mock_tts,
        text=phrase,
        lang=lang,
        output_mp3_path=video1_out,
        voice_id=voice_id,
        cache_dir=cache_dir,
    )
    assert hit1 is False
    assert chars1 == len(phrase)
    assert mock_tts.call_count == 1
    assert video1_out.exists()

    # Video 2 synthesis with identical (text, voice, language) -> CACHE HIT (0 new API calls)
    video2_out = tmp_path / "video2_seg1.mp3"
    _, hit2, chars2 = synthesize_segment_speech(
        client=mock_tts,
        text=phrase,
        lang=lang,
        output_mp3_path=video2_out,
        voice_id=voice_id,
        cache_dir=cache_dir,
    )
    assert hit2 is True
    assert chars2 == len(phrase)
    assert mock_tts.call_count == 1  # Still 1! Not re-synthesized
    assert video2_out.read_bytes() == video1_out.read_bytes()

    # Different voice_id -> CACHE MISS (calls API)
    video3_out = tmp_path / "video3_seg1.mp3"
    _, hit3, _ = synthesize_segment_speech(
        client=mock_tts,
        text=phrase,
        lang=lang,
        output_mp3_path=video3_out,
        voice_id="hi-IN-Neural2-B",
        cache_dir=cache_dir,
    )
    assert hit3 is False
    assert mock_tts.call_count == 2


def test_cost_tracking_and_admin_report(db_session):
    user = User(id="u_cost", email="cost@example.com", full_name="Cost Tester")
    db_session.add(user)

    segs = [
        TranscriptSegment(id=1, start=0.0, end=2.0, text="Hello world"),  # 11 chars
        TranscriptSegment(id=2, start=2.0, end=4.0, text="Testing cost"),  # 12 chars
    ]
    trans_chars = calculate_translation_characters(segs, num_target_languages=2)
    assert trans_chars == (11 + 12) * 2  # 46 chars

    # 500,000 translation chars ($10.00 at $20/1M) + 250,000 TTS chars ($4.00 at $16/1M) = $14.00
    cost = estimate_cost_usd(
        translation_chars=500_000,
        tts_chars_billed=250_000,
        translation_rate_per_million=20.0,
        tts_rate_per_million=16.0,
    )
    assert cost == 14.0

    db_session.add(
        Video(
            id="vid_cost_1",
            user_id=user.id,
            title="Cost Tracked Video",
            original_filename="test.mp4",
            status="done",
            translation_chars=500_000,
            tts_chars_billed=250_000,
            tts_chars_cached=250_000,
            estimated_cost_usd=14.0,
        )
    )
    db_session.commit()

    report = build_admin_cost_report(db_session)
    assert report.total_videos == 1
    assert report.total_translation_chars == 500_000
    assert report.total_tts_chars_billed == 250_000
    assert report.total_tts_chars_cached == 250_000
    assert report.tts_cache_hit_rate_percent == 50.0
    assert report.total_estimated_cost_usd == 14.0
    assert report.total_estimated_cache_savings_usd == 4.0


def test_upload_and_import_rate_limiter():
    limiter = SlidingWindowRateLimiter(redis_url="")
    key = "upload:user_123:127.0.0.1"

    # Allow first 3 requests within a 60s window
    for _ in range(3):
        limiter.check_and_record(key, max_requests=3, window_seconds=60)

    # 4th request must raise HTTP 429 with Retry-After header
    with pytest.raises(HTTPException) as exc_info:
        limiter.check_and_record(key, max_requests=3, window_seconds=60)
    assert exc_info.value.status_code == 429
    assert "Retry-After" in exc_info.value.headers


def test_expired_video_retention_cleanup(tmp_path: Path, db_session):
    local_store = LocalDiskStorage(
        base_dir=tmp_path,
        public_base_url="http://localhost:8000",
    )

    user = User(id="u_ret", email="ret@example.com", full_name="Retention User")
    db_session.add(user)

    now = datetime.now(timezone.utc)
    old_date = now - timedelta(days=35)
    fresh_date = now - timedelta(days=5)

    # Create artifacts on disk for both videos
    old_dir = local_store.get_video_dir("vid_expired_35d")
    (old_dir / "original.mp4").write_bytes(b"old-video-data")

    fresh_dir = local_store.get_video_dir("vid_fresh_5d")
    (fresh_dir / "original.mp4").write_bytes(b"fresh-video-data")

    db_session.add_all(
        [
            Video(
                id="vid_expired_35d",
                user_id=user.id,
                title="Old Video",
                original_filename="old.mp4",
                status="done",
                created_at=old_date,
                expires_at=old_date + timedelta(days=30),
            ),
            Video(
                id="vid_fresh_5d",
                user_id=user.id,
                title="Fresh Video",
                original_filename="fresh.mp4",
                status="done",
                created_at=fresh_date,
                expires_at=fresh_date + timedelta(days=30),
            ),
        ]
    )
    db_session.commit()

    deleted_ids = cleanup_expired_videos(
        db=db_session,
        storage_backend=local_store,
        now=now,
        retention_days=30,
    )

    assert deleted_ids == ["vid_expired_35d"]
    assert not old_dir.exists()
    assert fresh_dir.exists()
    assert db_session.query(Video).filter(Video.id == "vid_expired_35d").first() is None
    assert db_session.query(Video).filter(Video.id == "vid_fresh_5d").first() is not None
