from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

import jwt
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import ClientCursor

from app.core.config import Settings

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
BOOTSTRAP_SQL = REPO_ROOT / "supabase" / "local" / "bootstrap.sql"
MIGRATIONS_DIR = REPO_ROOT / "supabase" / "migrations"

JWT_SECRET = "test-jwt-secret-for-hs256-signing-0123456789"


def make_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "test",
        "log_level": "CRITICAL",
        "cors_origins": "http://localhost:3000",
        "supabase_jwt_secret": JWT_SECRET,
        "supabase_url": None,
        "supabase_jwt_audience": "authenticated",
        "database_url": None,
        "models_cache_dir": "/tmp/ce_models" if Path("/tmp/ce_models").exists() else None,
        # Keep tests independent of real credentials in the shell environment.
        "supabase_secret_key": None,
        "gemini_api_key": None,
        "google_oauth_client_id": None,
        "google_oauth_client_secret": None,
        "google_oauth_redirect_uri": None,
        "integration_encryption_key": None,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def make_token(
    user_id: uuid.UUID | str,
    *,
    secret: str = JWT_SECRET,
    aud: str | None = "authenticated",
    expires_in: timedelta = timedelta(hours=1),
    **extra_claims: object,
) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, object] = {
        "sub": str(user_id),
        "aud": aud,
        "role": "authenticated",
        "email": f"{user_id}@example.com",
        "iat": now,
        "exp": now + expires_in,
    }
    payload.update(extra_claims)
    return jwt.encode(payload, secret, algorithm="HS256")


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _prepare_database(url: str) -> None:
    with psycopg.connect(url, autocommit=True, cursor_factory=ClientCursor) as conn:
        conn.execute(BOOTSTRAP_SQL.read_text())
        exists = conn.execute("select to_regclass('public.projects')").fetchone()
        if not exists or exists[0] is None:
            for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                conn.execute(path.read_text())


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not configured; skipping database integration tests.")
    _prepare_database(url)
    return url


@pytest.fixture
def create_auth_user(test_database_url: str) -> Iterator[Callable[..., tuple[uuid.UUID, str]]]:
    created: list[uuid.UUID] = []

    def _create(email: str | None = None) -> tuple[uuid.UUID, str]:
        user_id = uuid.uuid4()
        resolved_email = email or f"user-{user_id}@example.com"
        with psycopg.connect(test_database_url, autocommit=True) as conn:
            conn.execute(
                "insert into auth.users (id, email) values (%s, %s)",
                (user_id, resolved_email),
            )
        created.append(user_id)
        return user_id, make_token(user_id, email=resolved_email)

    yield _create

    if created:
        with psycopg.connect(test_database_url, autocommit=True) as conn:
            for user_id in created:
                conn.execute("delete from auth.users where id = %s", (user_id,))


@pytest.fixture
def client(test_database_url: str) -> Iterator[TestClient]:
    from app.main import create_app

    app = create_app(make_settings(database_url=test_database_url))
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def storage_client(test_database_url: str) -> Iterator[tuple[TestClient, object]]:
    """API client with object storage replaced by an in-memory adapter."""
    from app.main import create_app
    from tests.helpers import InMemoryStorage

    app = create_app(
        make_settings(
            database_url=test_database_url,
            api_public_url="http://localhost:8000",
            frontend_url="http://localhost:3000",
        )
    )
    storage = InMemoryStorage()
    with TestClient(app) as test_client:
        # Override the storage adapter without touching auth settings.
        app.state.storage = storage
        yield test_client, storage
