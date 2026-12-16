from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_settings


def test_service_info() -> None:
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "AI Content Engine API"
    assert body["version"] == "0.7.0"
    assert body["health_url"] == "/health"
    assert response.headers.get("x-request-id")


def test_health_without_database_is_degraded() -> None:
    with TestClient(create_app(make_settings())) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"]["status"] == "not_configured"
    assert body["checks"]["database"]["message"]
    assert body["checks"]["auth"] == {"status": "configured", "methods": ["hs256"]}


def test_health_without_auth_configuration() -> None:
    settings = make_settings(supabase_jwt_secret=None, supabase_url=None)
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["checks"]["auth"] == {"status": "not_configured", "methods": []}


def test_health_with_database_is_ok(test_database_url: str) -> None:
    app = create_app(make_settings(database_url=test_database_url))
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["database"]["schema_ready"] is True
    assert isinstance(body["checks"]["database"]["latency_ms"], (int, float))


def test_health_reports_unhealthy_when_database_is_unreachable() -> None:
    app = create_app(
        make_settings(
            database_url="postgresql://postgres:wrong@127.0.0.1:1/postgres",
            db_max_pool_size=1,
            db_min_pool_size=1,
        )
    )
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unhealthy"
    assert body["checks"]["database"]["status"] == "error"
    assert "wrong" not in response.text
