import threading
import time
from collections import deque
from typing import Deque, Dict
import redis
from fastapi import Depends, HTTPException, Request, status

from app.auth import get_current_user
from app.config import settings
from app.db_models import User


class SlidingWindowRateLimiter:
    """
    Enforces a per-key request limit over `window_seconds`.
    Uses Redis sorted sets in production and falls back to a thread-safe in-memory
    deque if Redis is unreachable.
    """

    def __init__(self, redis_url: str = settings.redis_url):
        self._lock = threading.Lock()
        self._memory_windows: Dict[str, Deque[float]] = {}
        self._redis: redis.Redis | None = None
        if redis_url:
            try:
                self._redis = redis.Redis.from_url(
                    redis_url, socket_connect_timeout=1.0, decode_responses=True
                )
            except Exception:
                self._redis = None

    def reset(self) -> None:
        with self._lock:
            self._memory_windows.clear()

    def check_and_record(
        self,
        key: str,
        max_requests: int,
        window_seconds: int = 60,
    ) -> None:
        now = time.time()
        window_start = now - window_seconds

        # 1. Try Redis atomic sliding window first
        if self._redis is not None:
            try:
                redis_key = f"rl:{key}"
                pipe = self._redis.pipeline()
                pipe.zremrangebyscore(redis_key, 0, window_start)
                pipe.zcard(redis_key)
                pipe.zadd(redis_key, {f"{now}": now})
                pipe.expire(redis_key, window_seconds + 5)
                _, current_count, _, _ = pipe.execute()
                if int(current_count) >= max_requests:
                    raise HTTPException(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        detail=(
                            f"Rate limit exceeded ({max_requests} requests per "
                            f"{window_seconds}s). Please wait a moment and try again."
                        ),
                        headers={"Retry-After": str(window_seconds)},
                    )
                return
            except HTTPException:
                raise
            except Exception:
                # Fall through to in-memory limiter if Redis is offline
                pass

        # 2. Thread-safe in-memory sliding window fallback
        with self._lock:
            dq = self._memory_windows.setdefault(key, deque())
            while dq and dq[0] <= window_start:
                dq.popleft()

            if len(dq) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - dq[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        f"Rate limit exceeded ({max_requests} requests per "
                        f"{window_seconds}s). Please wait {retry_after}s before uploading again."
                    ),
                    headers={"Retry-After": str(retry_after)},
                )

            dq.append(now)


upload_rate_limiter = SlidingWindowRateLimiter()


def enforce_upload_rate_limit(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> None:
    """FastAPI dependency protecting POST /videos and POST /videos/import-url."""
    client_ip = request.client.host if request.client else "unknown"
    key = f"upload:{current_user.id}:{client_ip}"
    upload_rate_limiter.check_and_record(
        key=key,
        max_requests=settings.rate_limit_uploads_per_minute,
        window_seconds=60,
    )
