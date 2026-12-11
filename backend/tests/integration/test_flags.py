from fastapi.testclient import TestClient


def _setup_user_and_project(client: TestClient, email: str) -> tuple[dict[str, str], dict]:
    client.post("/auth/register", json={"email": email, "password": "strong-password-123"})
    token = client.post(
        "/auth/login", json={"email": email, "password": "strong-password-123"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    project = client.post("/projects", json={"name": f"Proj-{email}"}, headers=headers).json()
    return headers, project


def test_flag_routes_require_authentication(client: TestClient) -> None:
    assert client.post("/projects/1/flags", json={"key": "my-flag"}).status_code == 401
    assert client.get("/projects/1/flags").status_code == 401
    assert client.get("/flags/1").status_code == 401
    assert client.patch("/flags/1", json={"description": "x"}).status_code == 401
    assert client.delete("/flags/1").status_code == 401
    assert (
        client.patch(
            "/flags/1/settings/1",
            json={"enabled": True, "rollout_percent": 100, "rules": [], "expected_version": 1},
        ).status_code
        == 401
    )


def test_create_flag_creates_default_settings_for_each_environment(client: TestClient) -> None:
    headers, project = _setup_user_and_project(client, "flags1@example.com")

    resp = client.post(
        f"/projects/{project['id']}/flags",
        json={"key": "new-checkout", "description": "New checkout flow", "default_value": False},
        headers=headers,
    )
    assert resp.status_code == 201
    flag = resp.json()
    assert flag["key"] == "new-checkout"
    assert flag["description"] == "New checkout flow"
    assert flag["default_value"] is False
    assert len(flag["settings"]) == 2
    for setting in flag["settings"]:
        assert setting["enabled"] is False
        assert setting["rollout_percent"] == 100.0
        assert setting["rules"] == []
        assert setting["version"] == 1


def test_duplicate_flag_key_returns_409_and_invalid_key_returns_422(client: TestClient) -> None:
    headers, project = _setup_user_and_project(client, "flags2@example.com")
    assert (
        client.post(
            f"/projects/{project['id']}/flags",
            json={"key": "dark_mode-1"},
            headers=headers,
        ).status_code
        == 201
    )

    dup = client.post(
        f"/projects/{project['id']}/flags",
        json={"key": "dark_mode-1"},
        headers=headers,
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "flag_key_taken"
    assert dup.json()["error"]["request_id"]

    invalid = client.post(
        f"/projects/{project['id']}/flags",
        json={"key": "Invalid Key!"},
        headers=headers,
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"


def test_setting_update_version_conflict_and_rule_validation(client: TestClient) -> None:
    headers, project = _setup_user_and_project(client, "settings@example.com")
    dev_env_id = project["environments"][0]["id"]
    flag = client.post(
        f"/projects/{project['id']}/flags",
        json={"key": "gradual-rollout"},
        headers=headers,
    ).json()
    flag_id = flag["id"]

    # Matching expected_version=1 succeeds and bumps version to 2
    ok = client.patch(
        f"/flags/{flag_id}/settings/{dev_env_id}",
        json={
            "enabled": True,
            "rollout_percent": 35.5,
            "rules": [
                {"attribute": "country", "operator": "equals", "value": "IN", "serve": True},
                {"attribute": "plan", "operator": "in", "value": ["pro", "team"], "serve": True},
            ],
            "expected_version": 1,
        },
        headers=headers,
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["enabled"] is True
    assert body["rollout_percent"] == 35.5
    assert body["version"] == 2
    assert len(body["rules"]) == 2

    # Stale expected_version=1 returns 409 version_conflict
    stale = client.patch(
        f"/flags/{flag_id}/settings/{dev_env_id}",
        json={
            "enabled": False,
            "rollout_percent": 100,
            "rules": [],
            "expected_version": 1,
        },
        headers=headers,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "version_conflict"
    assert stale.json()["error"]["request_id"]

    # Invalid rules return 422
    too_many = [
        {"attribute": "country", "operator": "equals", "value": "IN", "serve": True}
        for _ in range(21)
    ]
    for bad_rules in (
        [{"attribute": "country", "operator": "regex", "value": "IN", "serve": True}],
        [{"attribute": "plan", "operator": "in", "value": "pro", "serve": True}],
        too_many,
    ):
        resp = client.patch(
            f"/flags/{flag_id}/settings/{dev_env_id}",
            json={
                "rules": bad_rules,
                "expected_version": 2,
            },
            headers=headers,
        )
        assert resp.status_code == 422
        assert resp.json()["error"]["code"] == "validation_error"


def test_partial_setting_updates_preserve_other_fields_and_check_version(
    client: TestClient,
) -> None:
    headers, project = _setup_user_and_project(client, "partial@example.com")
    dev_env_id = project["environments"][0]["id"]
    flag = client.post(
        f"/projects/{project['id']}/flags",
        json={"key": "partial-flag"},
        headers=headers,
    ).json()
    flag_id = flag["id"]

    # Seed initial rules and rollout via full update (version 1 -> 2)
    initial_rules = [{"attribute": "country", "operator": "equals", "value": "IN", "serve": True}]
    seeded = client.patch(
        f"/flags/{flag_id}/settings/{dev_env_id}",
        json={
            "enabled": False,
            "rollout_percent": 25.5,
            "rules": initial_rules,
            "expected_version": 1,
        },
        headers=headers,
    )
    assert seeded.status_code == 200
    assert seeded.json()["version"] == 2

    # 1. Toggle only enabled (rollout_percent and rules remain unchanged, version 2 -> 3)
    toggled = client.patch(
        f"/flags/{flag_id}/settings/{dev_env_id}",
        json={"enabled": True, "expected_version": 2},
        headers=headers,
    )
    assert toggled.status_code == 200
    toggled_body = toggled.json()
    assert toggled_body["enabled"] is True
    assert toggled_body["rollout_percent"] == 25.5
    assert toggled_body["rules"] == initial_rules
    assert toggled_body["version"] == 3

    # 2. Change only rollout_percent (enabled and rules remain unchanged, version 3 -> 4)
    rolled = client.patch(
        f"/flags/{flag_id}/settings/{dev_env_id}",
        json={"rollout_percent": 75, "expected_version": 3},
        headers=headers,
    )
    assert rolled.status_code == 200
    rolled_body = rolled.json()
    assert rolled_body["enabled"] is True
    assert rolled_body["rollout_percent"] == 75.0
    assert rolled_body["rules"] == initial_rules
    assert rolled_body["version"] == 4

    # 3. Sending no changeable field returns 422 validation_error
    empty_patch = client.patch(
        f"/flags/{flag_id}/settings/{dev_env_id}",
        json={"expected_version": 4},
        headers=headers,
    )
    assert empty_patch.status_code == 422
    assert empty_patch.json()["error"]["code"] == "validation_error"
    assert empty_patch.json()["error"]["request_id"]

    # 4. Stale expected_version with a partial body returns 409 version_conflict
    stale_partial = client.patch(
        f"/flags/{flag_id}/settings/{dev_env_id}",
        json={"enabled": False, "expected_version": 3},
        headers=headers,
    )
    assert stale_partial.status_code == 409
    assert stale_partial.json()["error"]["code"] == "version_conflict"
    assert stale_partial.json()["error"]["request_id"]


def test_list_flags_search_and_pagination_limits(client: TestClient) -> None:
    headers, project = _setup_user_and_project(client, "search@example.com")
    pid = project["id"]
    for idx, desc in enumerate(
        ("Checkout v2 flow", "Beta banner", "Checkout 100% discount", "Footer cleanup"),
        start=1,
    ):
        client.post(
            f"/projects/{pid}/flags",
            json={"key": f"flag-{idx}", "description": desc},
            headers=headers,
        )

    page1 = client.get(f"/projects/{pid}/flags?page=1&page_size=2", headers=headers)
    assert page1.status_code == 200
    p1 = page1.json()
    assert p1["total"] == 4
    assert p1["page"] == 1
    assert p1["page_size"] == 2
    assert len(p1["items"]) == 2

    searched = client.get(f"/projects/{pid}/flags?q=checkout", headers=headers)
    assert searched.status_code == 200
    assert searched.json()["total"] == 2

    # Literal '%' in search query should not act as a wildcard matching all rows
    percent_search = client.get(f"/projects/{pid}/flags?q=100%25", headers=headers)
    assert percent_search.status_code == 200
    assert percent_search.json()["total"] == 1

    too_big = client.get(f"/projects/{pid}/flags?page_size=101", headers=headers)
    assert too_big.status_code == 422
    assert too_big.json()["error"]["code"] == "validation_error"


def test_update_and_delete_flag_and_ownership_isolation(client: TestClient) -> None:
    headers_a, _proj_a = _setup_user_and_project(client, "fa@example.com")
    headers_b, proj_b = _setup_user_and_project(client, "fb@example.com")
    env_b_id = proj_b["environments"][0]["id"]

    flag_b = client.post(
        f"/projects/{proj_b['id']}/flags",
        json={"key": "secret-flag", "description": "Original", "default_value": False},
        headers=headers_b,
    ).json()
    flag_b_id = flag_b["id"]

    # User A cannot list, create, read, update, update setting, or delete User B's flag (all 404)
    for resp in (
        client.get(f"/projects/{proj_b['id']}/flags", headers=headers_a),
        client.post(
            f"/projects/{proj_b['id']}/flags",
            json={"key": "hijack-flag"},
            headers=headers_a,
        ),
        client.get(f"/flags/{flag_b_id}", headers=headers_a),
        client.patch(
            f"/flags/{flag_b_id}",
            json={"description": "Hacked"},
            headers=headers_a,
        ),
        client.patch(
            f"/flags/{flag_b_id}/settings/{env_b_id}",
            json={"enabled": True, "rollout_percent": 100, "rules": [], "expected_version": 1},
            headers=headers_a,
        ),
        client.delete(f"/flags/{flag_b_id}", headers=headers_a),
    ):
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "not_found"
        assert resp.json()["error"]["request_id"]

    # User B can update and delete their own flag
    updated = client.patch(
        f"/flags/{flag_b_id}",
        json={"description": "Updated description", "default_value": True},
        headers=headers_b,
    )
    assert updated.status_code == 200
    assert updated.json()["description"] == "Updated description"
    assert updated.json()["default_value"] is True

    assert client.delete(f"/flags/{flag_b_id}", headers=headers_b).status_code == 204
    assert client.get(f"/flags/{flag_b_id}", headers=headers_b).status_code == 404


def test_oversized_request_body_is_rejected(client: TestClient) -> None:
    headers, project = _setup_user_and_project(client, "bigbody@example.com")
    huge_payload = '{"key": "big-flag", "description": "' + ("x" * 70_000) + '"}'
    resp = client.post(
        f"/projects/{project['id']}/flags",
        content=huge_payload,
        headers={**headers, "Content-Type": "application/json"},
    )
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "payload_too_large"
    assert resp.json()["error"]["request_id"]
