from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import (
    brand,
    clips,
    footage,
    insights,
    integrations,
    jobs,
    me,
    projects,
    recreation,
    references,
    research,
    saved,
    styles,
)


def build_api_router() -> APIRouter:
    """All /api/v1 routers. Future modules (research, ...) attach here."""
    router = APIRouter()
    router.include_router(me.router)
    router.include_router(projects.router)
    router.include_router(jobs.router)
    router.include_router(footage.router)
    router.include_router(clips.router)
    router.include_router(references.router)
    router.include_router(recreation.router)
    router.include_router(research.router)
    router.include_router(saved.router)
    router.include_router(brand.router)
    router.include_router(integrations.router)
    router.include_router(insights.router)
    router.include_router(styles.router)
    return router
