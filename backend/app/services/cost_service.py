import logging
from typing import Dict, List
from sqlalchemy.orm import Session

from app.config import settings
from app.db_models import Video
from app.models import AdminCostReport, TranscriptSegment, VideoCostSummary

logger = logging.getLogger(__name__)


def calculate_translation_characters(
    source_segments: List[TranscriptSegment],
    num_target_languages: int = 2,
) -> int:
    """
    Computes total characters billed by Google Cloud Translation API.
    Each source segment is translated into `num_target_languages` (default 2:
    e.g., Hindi -> Bengali + English).
    """
    source_chars = sum(len(seg.text.strip()) for seg in source_segments)
    return source_chars * max(0, num_target_languages)


def estimate_cost_usd(
    translation_chars: int,
    tts_chars_billed: int,
    translation_rate_per_million: float = settings.translation_cost_per_million_chars,
    tts_rate_per_million: float = settings.tts_cost_per_million_chars,
) -> float:
    """
    Computes estimated USD cost based on Google Cloud Translation ($20 / 1M chars)
    and Google Cloud Neural2/Chirp TTS ($16 / 1M chars).
    """
    trans_cost = (max(0, translation_chars) / 1_000_000.0) * translation_rate_per_million
    tts_cost = (max(0, tts_chars_billed) / 1_000_000.0) * tts_rate_per_million
    return round(trans_cost + tts_cost, 6)


def build_admin_cost_report(db: Session, limit: int = 100) -> AdminCostReport:
    """Builds the admin cost & cache efficiency report across processed videos."""
    videos: List[Video] = (
        db.query(Video).order_by(Video.created_at.desc()).limit(limit).all()
    )

    items: List[VideoCostSummary] = []
    total_trans_chars = 0
    total_tts_billed = 0
    total_tts_cached = 0
    total_cost_usd = 0.0
    total_saved_usd = 0.0

    for v in videos:
        trans_c = int(v.translation_chars or 0)
        tts_b = int(v.tts_chars_billed or 0)
        tts_c = int(v.tts_chars_cached or 0)
        cost = float(
            v.estimated_cost_usd
            if v.estimated_cost_usd is not None
            else estimate_cost_usd(trans_c, tts_b)
        )
        saved = round(
            (tts_c / 1_000_000.0) * settings.tts_cost_per_million_chars, 6
        )

        total_trans_chars += trans_c
        total_tts_billed += tts_b
        total_tts_cached += tts_c
        total_cost_usd += cost
        total_saved_usd += saved

        items.append(
            VideoCostSummary(
                video_id=v.id,
                user_id=v.user_id,
                title=v.title,
                status=v.status,
                translation_chars=trans_c,
                tts_chars_billed=tts_b,
                tts_chars_cached=tts_c,
                estimated_cost_usd=round(cost, 6),
                estimated_cache_savings_usd=saved,
                created_at=v.created_at.isoformat() if v.created_at else "",
            )
        )

    total_tts_all = total_tts_billed + total_tts_cached
    cache_hit_ratio = (
        round((total_tts_cached / total_tts_all) * 100.0, 2)
        if total_tts_all > 0
        else 0.0
    )

    return AdminCostReport(
        total_videos=len(items),
        total_translation_chars=total_trans_chars,
        total_tts_chars_billed=total_tts_billed,
        total_tts_chars_cached=total_tts_cached,
        tts_cache_hit_rate_percent=cache_hit_ratio,
        total_estimated_cost_usd=round(total_cost_usd, 6),
        total_estimated_cache_savings_usd=round(total_saved_usd, 6),
        videos=items,
    )
