from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.errors import TOKEN_EXPIRED, TOKEN_INVALID, AppError
from app.security import (
    JWT_ALGORITHM,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)


def test_password_hash_and_verify() -> None:
    hashed = hash_password("correct-horse-battery")
    assert hashed != "correct-horse-battery"
    assert hashed.startswith("$2")
    assert verify_password("correct-horse-battery", hashed) is True
    assert verify_password("wrong-password-here", hashed) is False
    assert verify_password("a" * 73, hashed) is False
    assert verify_password("correct-horse-battery", "not-a-valid-bcrypt-hash") is False


def test_password_bounds_rejected() -> None:
    with pytest.raises(ValueError):
        hash_password("too-short")
    with pytest.raises(ValueError):
        hash_password("a" * 73)
    # 37 two-byte characters = 74 UTF-8 bytes (> 72 bytes even though len < 72 chars)
    with pytest.raises(ValueError):
        hash_password("é" * 37)


def test_jwt_roundtrip_and_invalid_cases() -> None:
    token = create_access_token(42)
    assert decode_access_token(token) == 42

    expired = create_access_token(42, expires_delta=timedelta(seconds=-10))
    with pytest.raises(AppError) as exc_expired:
        decode_access_token(expired)
    assert exc_expired.value.status_code == 401
    assert exc_expired.value.code == TOKEN_EXPIRED

    with pytest.raises(AppError) as exc_tampered:
        decode_access_token(token[:-4] + "xxxx")
    assert exc_tampered.value.status_code == 401
    assert exc_tampered.value.code == TOKEN_INVALID

    secret = get_settings().JWT_SECRET
    no_exp = jwt.encode({"sub": "42"}, secret, algorithm=JWT_ALGORITHM)
    with pytest.raises(AppError) as exc_no_exp:
        decode_access_token(no_exp)
    assert exc_no_exp.value.code == TOKEN_INVALID

    bad_sub = jwt.encode(
        {"sub": "not-an-int", "exp": datetime.now(UTC) + timedelta(minutes=5)},
        secret,
        algorithm=JWT_ALGORITHM,
    )
    with pytest.raises(AppError) as exc_bad_sub:
        decode_access_token(bad_sub)
    assert exc_bad_sub.value.code == TOKEN_INVALID


def test_production_refuses_weak_or_example_jwt_secret() -> None:
    with pytest.raises(ValidationError):
        Settings(ENVIRONMENT="production", JWT_SECRET="")

    with pytest.raises(ValidationError):
        Settings(ENVIRONMENT="production", JWT_SECRET="short-secret")

    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT="production",
            JWT_SECRET="replace-with-local-dev-secret-at-least-32-characters-long",
        )

    with pytest.raises(ValidationError):
        Settings(
            ENVIRONMENT="production",
            JWT_SECRET="ci-only-secret-ci-only-secret-ci-only-secret",
        )

    valid = Settings(
        ENVIRONMENT="production",
        JWT_SECRET="real-random-production-secret-at-least-32-bytes-long",
    )
    assert valid.ENVIRONMENT == "production"
