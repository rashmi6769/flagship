import logging
import threading
import time

import redis
from fastapi import Request

from app.config import get_settings
from app.errors import RATE_LIMITED, AppError

logger = logging.getLogger("flagship.ratelimit")

WINDOW_SECONDS = 60

_in_memory_lock = threading.Lock()
_in_memory_counters: dict[str, tuple[int, int]] = {}


def reset_in_memory_rate_limits() -> None:
    """Clear in-memory fallback rate limit counters (for tests)."""
    with _in_memory_lock:
        _in_memory_counters.clear()


def _increment_in_memory(key: str) -> tuple[int, int]:
    now = int(time.time())
    window_id = now // WINDOW_SECONDS
    retry_after = WINDOW_SECONDS - (now % WINDOW_SECONDS)
    with _in_memory_lock:
        current_window, count = _in_memory_counters.get(key, (window_id, 0))
        if current_window != window_id:
            count = 0
        count += 1
        _in_memory_counters[key] = (window_id, count)
    return count, retry_after


def _increment_counter(key: str) -> tuple[int, int]:
    settings = get_settings()
    if not settings.REDIS_URL:
        return _increment_in_memory(key)

    client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1)
    try:
        pipe = client.pipeline()
        pipe.incr(key)
        pipe.ttl(key)
        count, ttl = pipe.execute()
        if int(ttl) < 0:
            client.expire(key, WINDOW_SECONDS)
            ttl = WINDOW_SECONDS
        return int(count), max(int(ttl), 1)
    except redis.RedisError:
        logger.warning("Redis unavailable for rate limiting; falling back to in-memory counter")
        return _increment_in_memory(key)
    finally:
        client.close()


def check_login_rate_limit(request: Request) -> None:
    """Enforce per-IP login rate limit using fixed 60-second windows."""
    limit = get_settings().LOGIN_RATE_LIMIT
    client_ip = request.client.host if request.client else "unknown"
    key = f"rl:login:{client_ip}"
    count, retry_after = _increment_counter(key)
    if count > limit:
        logger.warning("Login rate limit exceeded")
        raise AppError(
            status_code=429,
            code=RATE_LIMITED,
            message="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )
