from __future__ import annotations

import anyio
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg_pool import AsyncConnectionPool

from app.core.auth import AuthError, AuthUser, TokenVerifier
from app.core.errors import APIError
from app.services.embeddings import EmbeddingService
from app.services.storage import SupabaseStorage

# auto_error=False lets us return our typed JSON error envelope instead of FastAPI's default.
bearer_scheme = HTTPBearer(auto_error=False, description="Supabase access token (JWT)")


def get_token_verifier(request: Request) -> TokenVerifier:
    verifier: TokenVerifier = request.app.state.token_verifier
    return verifier


def get_pool(request: Request) -> AsyncConnectionPool | None:
    pool: AsyncConnectionPool | None = request.app.state.db_pool
    return pool


def require_database_pool(request: Request) -> AsyncConnectionPool:
    pool = get_pool(request)
    if pool is None:
        raise APIError(
            status_code=503,
            code="database_not_configured",
            message="DATABASE_URL is not configured on the backend.",
        )
    return pool


def get_storage(request: Request) -> SupabaseStorage | None:
    storage: SupabaseStorage | None = request.app.state.storage
    return storage


def require_storage(request: Request) -> SupabaseStorage:
    storage = get_storage(request)
    if storage is None:
        raise APIError(
            status_code=503,
            code="storage_not_configured",
            message=(
                "Object storage is not configured on the backend. "
                "Set SUPABASE_SECRET_KEY and SUPABASE_STORAGE_BUCKET."
            ),
        )
    return storage


def get_embeddings(request: Request) -> EmbeddingService:
    embeddings: EmbeddingService = request.app.state.embeddings
    return embeddings


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    verifier: TokenVerifier = Depends(get_token_verifier),
) -> AuthUser:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthError("Missing bearer token.", code="missing_token", status_code=401)
    # JWT verification can touch the network (JWKS), so keep it off the event loop.
    return await anyio.to_thread.run_sync(verifier.verify, credentials.credentials)
