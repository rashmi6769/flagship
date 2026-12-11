import io
import logging

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import get_session_factory
from app.models import Environment, Flag, FlagSetting, Project
from app.security import hash_api_key


def _auth_headers(client: TestClient, email: str) -> dict[str, str]:
    client.post("/auth/register", json={"email": email, "password": "strong-password-123"})
    login = client.post("/auth/login", json={"email": email, "password": "strong-password-123"})
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_projects_require_authentication(client: TestClient) -> None:
    assert client.get("/projects").status_code == 401
    assert client.post("/projects", json={"name": "Shop"}).status_code == 401
    assert client.get("/projects/1").status_code == 401
    assert client.delete("/projects/1").status_code == 401
    assert client.post("/projects/1/environments/1/rotate-key").status_code == 401


def test_create_project_returns_keys_once_and_stores_only_hashes(client: TestClient) -> None:
    headers = _auth_headers(client, "owner@example.com")
    stream = io.StringIO()
    app_logger = logging.getLogger("flagship")
    orig_stream = app_logger.handlers[0].stream
    app_logger.handlers[0].stream = stream
    try:
        resp = client.post("/projects", json={"name": "Online Shop"}, headers=headers)
    finally:
        app_logger.handlers[0].stream = orig_stream

    assert resp.status_code == 201
    body = resp.json()
    assert body["name"] == "Online Shop"
    assert [e["name"] for e in body["environments"]] == ["dev", "prod"]

    dev_key = body["environments"][0]["api_key"]
    prod_key = body["environments"][1]["api_key"]
    assert dev_key != prod_key
    assert body["environments"][0]["api_key_prefix"] == dev_key[:8]
    assert body["environments"][1]["api_key_prefix"] == prod_key[:8]
    assert dev_key not in stream.getvalue()
    assert prod_key not in stream.getvalue()

    # Subsequent GETs return only api_key_prefix, never plaintext api_key or hash
    listed = client.get("/projects", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    for env in listed.json()[0]["environments"]:
        assert "api_key" not in env
        assert "api_key_hash" not in env
        assert len(env["api_key_prefix"]) == 8

    detail = client.get(f"/projects/{body['id']}", headers=headers)
    assert detail.status_code == 200
    for env in detail.json()["environments"]:
        assert "api_key" not in env
        assert "api_key_hash" not in env

    # Verify DB stores only SHA-256 hex hash and 8-char prefix
    with get_session_factory()() as db:
        envs = list(
            db.scalars(
                select(Environment)
                .where(Environment.project_id == body["id"])
                .order_by(Environment.id)
            ).all()
        )
        assert len(envs) == 2
        assert envs[0].api_key_hash == hash_api_key(dev_key)
        assert envs[1].api_key_hash == hash_api_key(prod_key)
        assert envs[0].api_key_hash != dev_key
        assert envs[1].api_key_hash != prod_key


def test_rotate_key_invalidates_old_key_and_activates_new_key(client: TestClient) -> None:
    headers = _auth_headers(client, "rotate@example.com")
    created = client.post("/projects", json={"name": "Rotate App"}, headers=headers).json()
    project_id = created["id"]
    dev_env = created["environments"][0]
    old_key = dev_env["api_key"]

    rotated = client.post(
        f"/projects/{project_id}/environments/{dev_env['id']}/rotate-key",
        headers=headers,
    )
    assert rotated.status_code == 200
    rot_body = rotated.json()
    new_key = rot_body["api_key"]
    assert new_key != old_key
    assert rot_body["api_key_prefix"] == new_key[:8]

    with get_session_factory()() as db:
        old_lookup = db.scalar(
            select(Environment).where(Environment.api_key_hash == hash_api_key(old_key))
        )
        new_lookup = db.scalar(
            select(Environment).where(Environment.api_key_hash == hash_api_key(new_key))
        )
        assert old_lookup is None
        assert new_lookup is not None
        assert new_lookup.id == dev_env["id"]


def test_user_cannot_access_or_modify_other_users_project_or_environment(
    client: TestClient,
) -> None:
    headers_a = _auth_headers(client, "usera@example.com")
    headers_b = _auth_headers(client, "userb@example.com")

    proj_b = client.post("/projects", json={"name": "User B Project"}, headers=headers_b).json()
    proj_b_id = proj_b["id"]
    env_b_id = proj_b["environments"][0]["id"]

    assert client.get("/projects", headers=headers_a).json() == []

    for resp in (
        client.get(f"/projects/{proj_b_id}", headers=headers_a),
        client.delete(f"/projects/{proj_b_id}", headers=headers_a),
        client.post(
            f"/projects/{proj_b_id}/environments/{env_b_id}/rotate-key",
            headers=headers_a,
        ),
    ):
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "not_found"
        assert resp.json()["error"]["request_id"]


def test_delete_project_cascades_to_environments_flags_and_settings(
    client: TestClient,
) -> None:
    headers = _auth_headers(client, "cascade@example.com")
    proj = client.post("/projects", json={"name": "Cascade App"}, headers=headers).json()
    project_id = proj["id"]

    flag = client.post(
        f"/projects/{project_id}/flags",
        json={"key": "new-checkout", "description": "Checkout flow"},
        headers=headers,
    )
    assert flag.status_code == 201
    flag_id = flag.json()["id"]

    deleted = client.delete(f"/projects/{project_id}", headers=headers)
    assert deleted.status_code == 204

    with get_session_factory()() as db:
        assert db.scalar(select(Project).where(Project.id == project_id)) is None
        assert (
            db.scalars(select(Environment).where(Environment.project_id == project_id)).all() == []
        )
        assert db.scalars(select(Flag).where(Flag.project_id == project_id)).all() == []
        assert db.scalars(select(FlagSetting).where(FlagSetting.flag_id == flag_id)).all() == []
