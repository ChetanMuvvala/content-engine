from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.core.auth import AuthError, TokenVerifier
from app.main import create_app
from tests.conftest import auth_headers, make_settings, make_token


def test_valid_hs256_token_returns_user() -> None:
    user_id = uuid.uuid4()
    token = make_token(user_id, email="alice@example.com")

    user = TokenVerifier(make_settings()).verify(token)

    assert user.id == user_id
    assert user.email == "alice@example.com"
    assert user.role == "authenticated"


def test_wrong_signature_is_rejected() -> None:
    token = make_token(uuid.uuid4(), secret="another-secret-another-secret-another-secret")

    with pytest.raises(AuthError) as exc_info:
        TokenVerifier(make_settings()).verify(token)

    assert exc_info.value.status_code == 401
    assert exc_info.value.code == "invalid_token"


def test_expired_token_is_rejected() -> None:
    token = make_token(uuid.uuid4(), expires_in=timedelta(seconds=-10))

    with pytest.raises(AuthError) as exc_info:
        TokenVerifier(make_settings()).verify(token)

    assert exc_info.value.status_code == 401


def test_wrong_audience_is_rejected() -> None:
    token = make_token(uuid.uuid4(), aud="anon")

    with pytest.raises(AuthError) as exc_info:
        TokenVerifier(make_settings()).verify(token)

    assert exc_info.value.status_code == 401


def test_missing_subject_is_rejected() -> None:
    token = make_token(uuid.uuid4(), sub=None)

    with pytest.raises(AuthError) as exc_info:
        TokenVerifier(make_settings()).verify(token)

    assert exc_info.value.status_code == 401


def test_garbage_token_is_rejected() -> None:
    with pytest.raises(AuthError) as exc_info:
        TokenVerifier(make_settings()).verify("not-a-jwt")

    assert exc_info.value.status_code == 401


def test_unconfigured_verifier_reports_503() -> None:
    verifier = TokenVerifier(make_settings(supabase_jwt_secret=None, supabase_url=None))

    assert verifier.configured is False
    with pytest.raises(AuthError) as exc_info:
        verifier.verify(make_token(uuid.uuid4()))

    assert exc_info.value.status_code == 503
    assert exc_info.value.code == "auth_not_configured"


def test_jwks_url_is_derived_from_supabase_url() -> None:
    settings = make_settings(
        supabase_jwt_secret=None,
        supabase_url="https://example.supabase.co/",
    )
    verifier = TokenVerifier(settings)

    assert verifier.configured is True
    assert verifier.methods == ["jwks"]
    assert settings.resolved_jwks_url == "https://example.supabase.co/auth/v1/.well-known/jwks.json"


def test_api_requires_bearer_token() -> None:
    app = create_app(make_settings())
    with TestClient(app) as client:
        response = client.get("/api/v1/projects")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "missing_token"
    assert response.headers.get("www-authenticate") == "Bearer"


def test_api_returns_503_when_database_is_not_configured() -> None:
    app = create_app(make_settings())
    token = make_token(uuid.uuid4())
    with TestClient(app) as client:
        response = client.get("/api/v1/projects", headers=auth_headers(token))

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_not_configured"
