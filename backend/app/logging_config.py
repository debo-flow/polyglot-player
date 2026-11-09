import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any, Dict
import sentry_sdk
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.fastapi import FastApiIntegration

from app.config import settings


class StructuredJsonFormatter(logging.Formatter):
    """Formats every log record as a single-line JSON object for production log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        for extra_field in ("video_id", "user_id", "request_id", "stage", "cost_usd"):
            val = getattr(record, extra_field, None)
            if val is not None:
                payload[extra_field] = val

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False)


def init_observability() -> None:
    """Initializes structured JSON logging and Sentry error reporting."""
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, settings.log_level.upper(), logging.INFO))

    handler = logging.StreamHandler(sys.stdout)
    if settings.json_logs:
        handler.setFormatter(StructuredJsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )

    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    if settings.sentry_dsn:
        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            environment=settings.environment,
            traces_sample_rate=settings.sentry_traces_sample_rate,
            integrations=[
                FastApiIntegration(),
                CeleryIntegration(),
            ],
            send_default_pii=False,
        )
        logging.getLogger(__name__).info(
            "Sentry initialized for environment=%s", settings.environment
        )
