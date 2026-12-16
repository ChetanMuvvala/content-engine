from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from psycopg_pool import AsyncConnectionPool

from app.api.deps import get_current_user, require_database_pool
from app.core.auth import AuthUser
from app.core.config import Settings
from app.core.errors import APIError
from app.db.repositories import jobs as jobs_repo
from app.db.repositories import projects as project_repo
from app.db.repositories import references as references_repo
from app.db.repositories import research as research_repo
from app.schemas.job import Job
from app.schemas.references import ReferenceVideo
from app.schemas.research import (
    Creator,
    CreatorAddRequest,
    CreatorListResponse,
    CreatorSyncResponse,
    ImportVideoResponse,
    ImportVideoRequest,
    ResearchStats,
    ResearchVideo,
    VideoListResponse,
    VideoReferenceRequest,
    VideoReferenceResponse,
)
from app.services import research as research_service
from app.services.youtube import ChannelInfo, YouTubeClient, YouTubeError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["research"])


def _not_found(message: str = "Research resource not found.") -> APIError:
    return APIError(status_code=404, code="not_found", message=message)


def _youtube_client(request: Request) -> YouTubeClient:
    factory = getattr(request.app.state, "youtube_client_factory", None)
    if factory is not None:
        return factory()
    settings: Settings = request.app.state.settings
    if not settings.youtube_configured:
        raise APIError(
            status_code=503,
            code="youtube_not_configured",
            message=(
                "YouTube research is not configured on the backend. "
                "Set YOUTUBE_API_KEY and restart the backend."
            ),
        )
    return YouTubeClient(settings)


def _youtube_api_error(exc: YouTubeError) -> APIError:
    if exc.code in ("channel_not_found", "not_found"):
        return APIError(
            status_code=404,
            code="not_found",
            message=str(exc) or "YouTube could not find that channel or video.",
        )
    if exc.code == "video_not_found":
        return APIError(status_code=404, code="video_not_found", message=str(exc))
    if exc.code in ("invalid_video_url", "invalid_request"):
        return APIError(status_code=422, code="validation_error", message=str(exc))
    if exc.code == "invalid_key":
        return APIError(status_code=503, code="youtube_invalid_key", message=str(exc))
    if exc.code == "quota_exceeded":
        return APIError(status_code=429, code="youtube_quota_exceeded", message=str(exc))
    if exc.code == "not_configured":
        return APIError(status_code=503, code="youtube_not_configured", message=str(exc))
    return APIError(
        status_code=503 if exc.retryable else 502,
        code="youtube_unavailable" if exc.retryable else "youtube_error",
        message=str(exc) or "The YouTube API request failed.",
    )


def _job_brief(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": job["id"],
        "kind": job["kind"],
        "status": job["status"],
        "progress": job["progress"],
        "error": job["error"],
    }


async def _creator_with_job(
    conn: Any,
    user_id: UUID,
    creator: dict[str, Any],
    job: dict[str, Any] | None = None,
) -> Creator:
    if job is None:
        jobs_map = await jobs_repo.latest_jobs_for_entities(
            conn, user_id, entity_type="creator", entity_ids=[creator["id"]]
        )
        job = jobs_map.get(creator["id"])
    payload = dict(creator)
    if job is not None:
        payload["job"] = _job_brief(job)
    return Creator.model_validate(payload)


def _video_model(row: dict[str, Any]) -> ResearchVideo:
    payload = dict(row)
    payload["outlier_label"] = research_service.outlier_label(row.get("outlier_score"))
    payload["saved"] = bool(row.get("saved"))
    return ResearchVideo.model_validate(payload)


async def _upsert_creator(
    conn: Any,
    user_id: UUID,
    project_id: UUID,
    channel: ChannelInfo,
) -> tuple[dict[str, Any], bool]:
    existing = await research_repo.get_creator_by_account(
        conn, user_id, "youtube", channel.channel_id
    )
    profile = {
        "handle": channel.handle,
        "display_name": channel.title,
        "profile_url": channel.profile_url,
        "avatar_url": channel.avatar_url,
        "follower_count": channel.subscriber_count,
    }
    channel_meta = {
        "uploads_playlist_id": channel.uploads_playlist_id,
        "description": channel.description[:1000],
        "channel_video_count": channel.video_count,
        "channel_view_count": channel.view_count,
    }
    if existing is not None:
        updated = await research_repo.update_creator(
            conn,
            user_id,
            existing["id"],
            {
                **profile,
                "project_id": project_id,
                "status": "active",
                "sync_error": None,
                "metadata": {**(existing.get("metadata") or {}), **channel_meta},
            },
        )
        if updated is None:
            raise _not_found("Creator not found.")
        return updated, False
    created = await research_repo.create_creator(
        conn,
        user_id,
        platform="youtube",
        platform_account_id=channel.channel_id,
        project_id=project_id,
        handle=channel.handle,
        display_name=channel.title,
        profile_url=channel.profile_url,
        avatar_url=channel.avatar_url,
        follower_count=channel.subscriber_count,
        metadata=channel_meta,
    )
    full = await research_repo.get_creator(conn, user_id, created["id"])
    assert full is not None
    return full, True


async def _queue_sync(
    conn: Any, user_id: UUID, project_id: UUID | None, creator_id: UUID
) -> dict[str, Any]:
    job, _ = await jobs_repo.create_job(
        conn,
        user_id=user_id,
        project_id=project_id,
        kind="sync_creator",
        payload={"creator_id": str(creator_id)},
        entity_type="creator",
        entity_id=creator_id,
        dedupe_key=f"creator:{creator_id}:sync",
    )
    return job


@router.get(
    "/research/creators",
    response_model=CreatorListResponse,
    summary="List tracked creators",
)
async def list_creators(
    project_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> CreatorListResponse:
    async with pool.connection() as conn:
        rows, total = await research_repo.list_creators(
            conn, user.id, project_id=project_id, limit=limit, offset=offset
        )
        items = [await _creator_with_job(conn, user.id, row) for row in rows]
    return CreatorListResponse(items=items, total=total)


@router.post(
    "/research/creators",
    response_model=Creator,
    status_code=status.HTTP_201_CREATED,
    summary="Add a YouTube creator by handle, channel URL or search name",
)
async def add_creator(
    payload: CreatorAddRequest,
    request: Request,
    response: Response,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Creator:
    client = _youtube_client(request)
    async with pool.connection() as conn:
        project = await project_repo.get_project(conn, user.id, payload.project_id)
        if project is None:
            raise _not_found("Project not found.")
    try:
        channel = await client.resolve_channel(payload.account)
    except YouTubeError as exc:
        raise _youtube_api_error(exc) from exc

    async with pool.connection() as conn:
        creator, created = await _upsert_creator(conn, user.id, payload.project_id, channel)
        job = await _queue_sync(conn, user.id, payload.project_id, creator["id"])
        model = await _creator_with_job(conn, user.id, creator, job)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return model


@router.post(
    "/research/creators/{creator_id}/sync",
    response_model=CreatorSyncResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a creator sync to refresh videos and outlier scores",
)
async def sync_creator(
    creator_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> CreatorSyncResponse:
    client = _youtube_client(request)
    del client  # configuration check only; the worker calls YouTube
    async with pool.connection() as conn:
        creator = await research_repo.get_creator(conn, user.id, creator_id)
        if creator is None:
            raise _not_found("Creator not found.")
        job = await _queue_sync(conn, user.id, creator.get("project_id"), creator_id)
    return CreatorSyncResponse(creator_id=creator_id, job=Job.model_validate(job))


@router.delete(
    "/research/creators/{creator_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a creator, its videos and saved outlier items",
)
async def delete_creator(
    creator_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Response:
    async with pool.connection() as conn:
        creator = await research_repo.get_creator(conn, user.id, creator_id)
        if creator is None:
            raise _not_found("Creator not found.")
        await jobs_repo.cancel_queued_jobs_for_entity(
            conn, user.id, entity_type="creator", entity_id=creator_id
        )
        deleted = await research_repo.delete_creator(conn, user.id, creator_id)
    if deleted is None:
        raise _not_found("Creator not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/research/videos",
    response_model=VideoListResponse,
    summary="List research videos with outlier labels",
)
async def list_videos(
    project_id: UUID | None = Query(default=None),
    creator_id: UUID | None = Query(default=None),
    sort: Literal["outlier", "views", "date"] = Query(default="outlier"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> VideoListResponse:
    async with pool.connection() as conn:
        rows, total = await research_repo.list_videos(
            conn,
            user.id,
            project_id=project_id,
            creator_id=creator_id,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        stats = await research_repo.research_stats(
            conn, user.id, project_id=project_id, creator_id=creator_id
        )
    return VideoListResponse(
        items=[_video_model(row) for row in rows],
        total=total,
        stats=ResearchStats(**stats),
    )


@router.post(
    "/research/videos/import",
    response_model=ImportVideoResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Import one public YouTube video by URL",
)
async def import_video(
    payload: ImportVideoRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ImportVideoResponse:
    if research_service.parse_video_url(payload.url) is None:
        raise APIError(
            status_code=422,
            code="validation_error",
            message="Enter a valid YouTube video link, for example https://www.youtube.com/watch?v=...",
        )
    client = _youtube_client(request)
    async with pool.connection() as conn:
        project = await project_repo.get_project(conn, user.id, payload.project_id)
        if project is None:
            raise _not_found("Project not found.")
    try:
        video_info = await client.get_video(payload.url)
        channel = await client.resolve_channel(video_info.channel_id)
    except YouTubeError as exc:
        raise _youtube_api_error(exc) from exc

    now = datetime.now(timezone.utc)
    async with pool.connection() as conn:
        creator, _ = await _upsert_creator(conn, user.id, payload.project_id, channel)
        stored = await research_repo.upsert_video(
            conn,
            user.id,
            creator["id"],
            platform="youtube",
            platform_video_id=video_info.video_id,
            fields={
                "url": video_info.url,
                "title": video_info.title,
                "description": video_info.description,
                "thumbnail_url": video_info.thumbnail_url,
                "published_at": video_info.published_at,
                "duration_seconds": video_info.duration_seconds,
                "views": video_info.views,
                "likes": video_info.likes,
                "comments": video_info.comments,
                "shares": None,
                "saves": None,
                "engagement_rate": research_service.engagement_rate(
                    video_info.views, video_info.likes, video_info.comments
                ),
                "outlier_score": None,
                "metrics_collected_at": now,
                "raw_metrics": video_info.raw,
            },
        )
        job, _ = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=payload.project_id,
            kind="sync_creator",
            payload={"creator_id": str(creator["id"])},
            entity_type="creator",
            entity_id=creator["id"],
            dedupe_key=f"creator:{creator['id']}:sync",
        )
        row = await research_repo.get_video(conn, user.id, stored["id"])
        refreshed_creator = await research_repo.get_creator(conn, user.id, creator["id"])
        assert row is not None and refreshed_creator is not None
        creator_model = await _creator_with_job(conn, user.id, refreshed_creator, job)
    return ImportVideoResponse(
        video=_video_model(row),
        creator=creator_model,
        job=Job.model_validate(job),
    )


@router.post(
    "/research/videos/{video_id}/reference",
    response_model=VideoReferenceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Save a research video as a YouTube reference link",
)
async def video_to_reference(
    video_id: UUID,
    payload: VideoReferenceRequest,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> VideoReferenceResponse:
    async with pool.connection() as conn:
        project = await project_repo.get_project(conn, user.id, payload.project_id)
        if project is None:
            raise _not_found("Project not found.")
        video = await research_repo.get_video(conn, user.id, video_id)
        if video is None:
            raise _not_found("Research video not found.")
        existing = await research_repo.find_reference_for_video(
            conn, user.id, video["platform_video_id"]
        )
        if existing is not None:
            full = await references_repo.get_reference(conn, user.id, existing["id"])
            assert full is not None
            return VideoReferenceResponse(reference=ReferenceVideo.model_validate(full))
        creator = video.get("creator") or {}
        published_at = video.get("published_at")
        metadata = {
            "source": "research",
            "thumbnail_url": video.get("thumbnail_url"),
            "creator_handle": creator.get("handle"),
            "creator_name": creator.get("display_name"),
            "creator_profile_url": creator.get("profile_url"),
            "views": video.get("views"),
            "likes": video.get("likes"),
            "comments": video.get("comments"),
            "outlier_score": video.get("outlier_score"),
            "outlier_label": research_service.outlier_label(video.get("outlier_score")),
            "published_at": published_at.isoformat() if published_at else None,
            "duration_seconds": video.get("duration_seconds"),
            "external_only": True,
        }
        row = await research_repo.create_external_reference(
            conn,
            user.id,
            payload.project_id,
            title=video.get("title") or "YouTube video",
            source_url=video.get("url") or f"https://www.youtube.com/watch?v={video['platform_video_id']}",
            source_video_id=video["platform_video_id"],
            metadata=metadata,
        )
        full = await references_repo.get_reference(conn, user.id, row["id"])
        assert full is not None
    return VideoReferenceResponse(reference=ReferenceVideo.model_validate(full))
