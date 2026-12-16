from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Request, Response

from app.core.config import Settings
from app.db.pool import check_database_connection
from app.schemas.health import (
    AuthHealth,
    DatabaseHealth,
    FeatureHealth,
    FeaturesHealth,
    HealthChecks,
    HealthResponse,
)

router = APIRouter(tags=["health"])


def _feature(configured: bool, detail: str | None = None) -> FeatureHealth:
    return FeatureHealth(status="configured" if configured else "not_configured", detail=detail)


@router.get("/health", response_model=HealthResponse, summary="Service health and dependency status")
async def health(response: Response, request: Request) -> HealthResponse:
    settings: Settings = request.app.state.settings

    database_result = await check_database_connection(request.app.state.db_pool)
    database = DatabaseHealth(**database_result)

    verifier = request.app.state.token_verifier
    auth = AuthHealth(
        status="configured" if verifier.configured else "not_configured",
        methods=verifier.methods,
    )

    features = FeaturesHealth(
        storage=_feature(
            settings.storage_configured,
            None if settings.storage_configured else "Set SUPABASE_SECRET_KEY on the backend.",
        ),
        transcription=FeatureHealth(
            status="configured" if settings.transcription_enabled else "disabled"
        ),
        embeddings=FeatureHealth(
            status="configured" if settings.embeddings_enabled else "disabled"
        ),
        ai=_feature(
            settings.ai_configured,
            None if settings.ai_configured else "Set GEMINI_API_KEY to enable AI descriptions and tags.",
        ),
        google_drive=_feature(
            settings.drive_configured,
            None
            if settings.drive_configured
            else "Set GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET and INTEGRATION_ENCRYPTION_KEY.",
        ),
        youtube=_feature(
            settings.youtube_configured,
            None
            if settings.youtube_configured
            else "Set YOUTUBE_API_KEY to enable YouTube creator research.",
        ),
        youtube_publishing=_feature(
            settings.youtube_publish_configured,
            None
            if settings.youtube_publish_configured
            else (
                "Set GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET and "
                "INTEGRATION_ENCRYPTION_KEY to enable YouTube publishing."
            ),
        ),
    )

    overall: Literal["ok", "degraded", "unhealthy"]
    if database.status == "error":
        overall = "unhealthy"
        response.status_code = 503
    elif database.status != "ok" or auth.status != "configured":
        overall = "degraded"
    else:
        overall = "ok"

    return HealthResponse(
        status=overall,
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        timestamp=datetime.now(timezone.utc),
        checks=HealthChecks(database=database, auth=auth, features=features),
    )
