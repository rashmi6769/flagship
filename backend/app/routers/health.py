import os

import psycopg
import redis
from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(tags=["health"])


def _normalize_postgres_url(database_url: str) -> str:
    """Convert a SQLAlchemy psycopg URL into a plain libpq/psycopg URL."""
    if database_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + database_url.removeprefix("postgresql+psycopg://")
    return database_url


def _check_database(database_url: str | None) -> bool:
    """Return True if PostgreSQL accepts a connection and answers SELECT 1."""
    if not database_url:
        return False
    conn_str = _normalize_postgres_url(database_url)
    try:
        with psycopg.connect(conn_str, connect_timeout=2) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        return True
    except psycopg.Error:
        return False


def _check_redis(redis_url: str | None) -> str:
    """Return 'ok' if Redis responds to PING, otherwise 'unavailable'."""
    if not redis_url:
        return "unavailable"
    try:
        client = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=2)
        try:
            return "ok" if client.ping() else "unavailable"
        finally:
            client.close()
    except redis.RedisError:
        return "unavailable"


@router.get("/health")
def health() -> dict[str, str]:
    """Return process liveness without touching external dependencies."""
    return {"status": "ok"}


@router.get("/ready")
def ready() -> JSONResponse:
    """Check database reachability and report Redis status separately."""
    db_ok = _check_database(os.getenv("DATABASE_URL"))
    redis_status = _check_redis(os.getenv("REDIS_URL"))

    if not db_ok:
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "database": "unavailable", "redis": redis_status},
        )

    return JSONResponse(
        status_code=200,
        content={"status": "ok", "database": "ok", "redis": redis_status},
    )
