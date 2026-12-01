from fastapi.testclient import TestClient

from app.main import app


def test_ready_returns_200_when_database_is_reachable() -> None:
    """GET /ready returns 200 when PostgreSQL is reachable."""
    client = TestClient(app)
    response = client.get("/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
