import json
import logging
from datetime import datetime, timezone
from celery import Celery
from celery.schedules import crontab
from kombu import Queue

from app.config import settings
from app.db import SessionLocal
from app.db_models import DeadLetterLog
from app.logging_config import init_observability

init_observability()
logger = logging.getLogger(__name__)

celery_app = Celery(
    "polyglot_worker",
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=["app.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_always_eager=settings.celery_eager_mode,
    task_eager_propagates=False,
    task_default_queue="transcribe",
    task_queues=(
        Queue("transcribe", routing_key="transcribe"),
        Queue("translate", routing_key="translate"),
        Queue("dub", routing_key="dub"),
    ),
    task_routes={
        "app.tasks.transcribe_video_task": {
            "queue": "transcribe",
            "routing_key": "transcribe",
        },
        "app.tasks.translate_video_task": {
            "queue": "translate",
            "routing_key": "translate",
        },
        "app.tasks.dub_video_task": {
            "queue": "dub",
            "routing_key": "dub",
        },
        "app.tasks.cleanup_expired_videos_task": {
            "queue": "transcribe",
            "routing_key": "transcribe",
        },
    },
    beat_schedule={
        "cleanup-expired-videos-daily": {
            "task": "app.tasks.cleanup_expired_videos_task",
            "schedule": crontab(hour=2, minute=0),  # Runs daily at 02:00 UTC
        }
    },
)


def record_dead_letter_entry(
    video_id: str,
    user_id: str | None,
    task_name: str,
    queue_name: str,
    celery_task_id: str | None,
    attempts: int,
    error_message: str,
    payload: dict | None = None,
) -> None:
    """
    Writes a dead-letter entry to both:
      1. `/data/dead_letter.jsonl` append-only log file
      2. PostgreSQL `dead_letter_logs` table
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    entry_dict = {
        "timestamp": now_iso,
        "video_id": video_id,
        "user_id": user_id,
        "task_name": task_name,
        "queue_name": queue_name,
        "celery_task_id": celery_task_id,
        "attempts": attempts,
        "error_message": error_message,
        "payload": payload or {},
    }

    try:
        dlq_file = settings.data_dir / "dead_letter.jsonl"
        dlq_file.parent.mkdir(parents=True, exist_ok=True)
        with dlq_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry_dict, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.error("Failed writing to dead_letter.jsonl: %s", exc)

    db = SessionLocal()
    try:
        row = DeadLetterLog(
            video_id=video_id,
            user_id=user_id,
            task_name=task_name,
            queue_name=queue_name,
            celery_task_id=celery_task_id,
            attempts=attempts,
            error_message=error_message,
            payload_json=json.dumps(payload or {}, ensure_ascii=False),
        )
        db.add(row)
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.error("Failed saving DeadLetterLog row to DB: %s", exc)
    finally:
        db.close()
