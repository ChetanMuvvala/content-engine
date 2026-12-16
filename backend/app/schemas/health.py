from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class DatabaseHealth(BaseModel):
    status: Literal["ok", "degraded", "error", "not_configured"]
    latency_ms: float | None = None
    schema_ready: bool | None = None
    message: str | None = None


class AuthHealth(BaseModel):
    status: Literal["configured", "not_configured"]
    methods: list[str] = Field(default_factory=list)


class FeatureHealth(BaseModel):
    status: Literal["configured", "not_configured", "disabled"]
    detail: str | None = None


class FeaturesHealth(BaseModel):
    storage: FeatureHealth
    transcription: FeatureHealth
    embeddings: FeatureHealth
    ai: FeatureHealth
    google_drive: FeatureHealth
    youtube: FeatureHealth
    youtube_publishing: FeatureHealth | None = None


class HealthChecks(BaseModel):
    database: DatabaseHealth
    auth: AuthHealth
    features: FeaturesHealth | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded", "unhealthy"]
    service: str
    version: str
    environment: str
    timestamp: datetime
    checks: HealthChecks


class ServiceInfo(BaseModel):
    name: str
    version: str
    environment: str
    api_prefix: str
    docs_url: str
    health_url: str
