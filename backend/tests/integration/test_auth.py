import io
import json
import logging
from datetime import timedelta

from fastapi.testclient import TestClient

from app.config import get_settings
from app.security import create_access_token


def test_register_success(client: TestClient) -> None:
    response = client.post(
        "/auth/register",
        json={"email": "Rashmi@Example.com", "password": "strong-password-123"},
    )
    assert response.status_code == 201
    assert response.headers.get("cache-control") == "no-store"
    body = response.json()
    assert body["email"] == "rashmi@example.com"
    assert isinstance(body["id"], int)
    assert "created_at" in body
    assert "password_hash" not in body


def test_register_duplicate_email_case_insensitive_returns_409(client: TestClient) -> None:
    payload = {"email": "Rashmi@Example.com", "password": "strong-password-123"}
    assert client.post("/auth/register", json=payload).status_code == 201

    dup = client.post(
        "/auth/register",
        json={"email": "rashmi@example.com", "password": "another-strong-password"},
    )
    assert dup.status_code == 409
    err = dup.json()["error"]
    assert err["code"] == "email_taken"
    assert err["request_id"]
    assert dup.headers.get("x-request-id") == err["request_id"]


def test_register_weak_and_too_long_passwords_return_422(client: TestClient) -> None:
    short_resp = client.post(
        "/auth/register",
        json={"email": "short@example.com", "password": "short"},
    )
    assert short_resp.status_code == 422
    assert short_resp.json()["error"]["code"] == "validation_error"
    assert short_resp.json()["error"]["request_id"]

    long_resp = client.post(
        "/auth/register",
        json={"email": "long@example.com", "password": "x" * 73},
    )
    assert long_resp.status_code == 422
    assert long_resp.json()["error"]["code"] == "validation_error"

    multibyte_resp = client.post(
        "/auth/register",
        json={"email": "mb@example.com", "password": "é" * 37},
    )
    assert multibyte_resp.status_code == 422
    assert multibyte_resp.json()["error"]["code"] == "validation_error"


def test_login_success_and_same_401_for_wrong_email_or_password(client: TestClient) -> None:
    client.post(
        "/auth/register",
        json={"email": "user@example.com", "password": "strong-password-123"},
    )

    ok = client.post(
        "/auth/login",
        json={"email": "USER@example.com", "password": "strong-password-123"},
    )
    assert ok.status_code == 200
    assert ok.headers.get("cache-control") == "no-store"
    token_body = ok.json()
    assert token_body["token_type"] == "bearer"
    assert token_body["expires_in"] == 3600
    assert token_body["access_token"]

    wrong_email = client.post(
        "/auth/login",
        json={"email": "missing@example.com", "password": "strong-password-123"},
    )
    wrong_pw = client.post(
        "/auth/login",
        json={"email": "user@example.com", "password": "wrong-password-123"},
    )

    assert wrong_email.status_code == 401
    assert wrong_pw.status_code == 401
    assert wrong_email.json()["error"]["code"] == "invalid_credentials"
    assert wrong_pw.json()["error"]["code"] == "invalid_credentials"
    assert wrong_email.json()["error"]["message"] == wrong_pw.json()["error"]["message"]


def test_auth_me_with_valid_missing_expired_and_tampered_tokens(client: TestClient) -> None:
    reg = client.post(
        "/auth/register",
        json={"email": "me@example.com", "password": "strong-password-123"},
    )
    user_id = reg.json()["id"]

    login = client.post(
        "/auth/login",
        json={"email": "me@example.com", "password": "strong-password-123"},
    )
    token = login.json()["access_token"]

    valid_resp = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert valid_resp.status_code == 200
    assert valid_resp.json()["email"] == "me@example.com"

    missing_resp = client.get("/auth/me")
    assert missing_resp.status_code == 401
    assert missing_resp.json()["error"]["code"] == "token_invalid"

    expired_token = create_access_token(user_id, expires_delta=timedelta(seconds=-5))
    expired_resp = client.get("/auth/me", headers={"Authorization": f"Bearer {expired_token}"})
    assert expired_resp.status_code == 401
    assert expired_resp.json()["error"]["code"] == "token_expired"

    tampered_resp = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token[:-4]}abcd"},
    )
    assert tampered_resp.status_code == 401
    assert tampered_resp.json()["error"]["code"] == "token_invalid"


def test_login_rate_limiting_returns_429_with_retry_after(client: TestClient) -> None:
    limit = get_settings().LOGIN_RATE_LIMIT
    for _ in range(limit):
        resp = client.post(
            "/auth/login",
            json={"email": "nobody@example.com", "password": "wrong-password-123"},
        )
        assert resp.status_code == 401

    limited = client.post(
        "/auth/login",
        json={"email": "nobody@example.com", "password": "wrong-password-123"},
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    assert limited.json()["error"]["request_id"]
    assert int(limited.headers["Retry-After"]) >= 1


def test_logs_contain_json_metadata_and_no_passwords_or_tokens(client: TestClient) -> None:
    stream = io.StringIO()
    app_logger = logging.getLogger("flagship")
    orig_stream = app_logger.handlers[0].stream
    app_logger.handlers[0].stream = stream
    try:
        secret_pw = "super-secret-password-999"
        client.post(
            "/auth/register",
            json={"email": "logcheck@example.com", "password": secret_pw},
        )
        login_resp = client.post(
            "/auth/login",
            json={"email": "logcheck@example.com", "password": secret_pw},
        )
        token = login_resp.json()["access_token"]
        client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    finally:
        app_logger.handlers[0].stream = orig_stream

    raw_logs = stream.getvalue()
    assert secret_pw not in raw_logs
    assert token not in raw_logs

    lines = [json.loads(line) for line in raw_logs.strip().splitlines() if line.strip()]
    assert len(lines) >= 3
    for entry in lines:
        assert "timestamp" in entry
        assert "request_id" in entry
        assert "method" in entry
        assert "path" in entry
        assert "status" in entry
        assert "duration_ms" in entry


def test_email_normalized_on_register_and_login(client: TestClient) -> None:
    reg = client.post(
        "/auth/register",
        json={"email": "  Mixed.Case@Example.COM  ", "password": "strong-password-123"},
    )
    assert reg.status_code == 201
    assert reg.json()["email"] == "mixed.case@example.com"

    dup = client.post(
        "/auth/register",
        json={"email": "mixed.case@example.com ", "password": "strong-password-123"},
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "email_taken"

    login = client.post(
        "/auth/login",
        json={"email": "  MIXED.case@example.com ", "password": "strong-password-123"},
    )
    assert login.status_code == 200
    assert login.json()["access_token"]
