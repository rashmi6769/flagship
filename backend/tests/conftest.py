import os
from collections.abc import Generator

import pytest
import redis
from fastapi.testclient import TestClient
from sqlalchemy import text

# Ensure local/test defaults exist before importing app modules if env vars weren't exported.
os.environ.setdefault("ENVIRONMENT", "test")
os.environ.setdefault(
    "DATABASE_URL", "postgresql+psycopg://flagship:flagship@localhost:5432/flagship"
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-with-at-least-32-characters")

from app.config import get_settings
from app.db import get_session_factory
from app.main import app
from app.ratelimit import reset_in_memory_rate_limits


@pytest.fixture(autouse=True)
def clean_state() -> Generator[None, None, None]:
    """Reset settings cache, PostgreSQL tables, and Redis rate-limit keys between tests."""
    get_settings.cache_clear()
    reset_in_memory_rate_limits()

    session_local = get_session_factory()
    with session_local() as db:
        db.execute(
            text(
                "TRUNCATE TABLE audit_log, events, experiments, flag_settings, "
                "flags, environments, projects, users RESTART IDENTITY CASCADE"
            )
        )
        db.commit()

    redis_url = get_settings().REDIS_URL
    if redis_url:
        try:
            r = redis.Redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=1)
            for key in r.scan_iter("rl:*"):
                r.delete(key)
            r.close()
        except redis.RedisError:
            pass

    yield

    reset_in_memory_rate_limits()
    get_settings.cache_clear()


@pytest.fixture()
def client() -> TestClient:
    """FastAPI TestClient backed by the real PostgreSQL and Redis test environment."""
    return TestClient(app)
