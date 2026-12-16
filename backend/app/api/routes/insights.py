from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from psycopg_pool import AsyncConnectionPool

from app.api.deps import get_current_user, require_database_pool
from app.core.auth import AuthUser
from app.core.config import Settings
from app.core.errors import APIError
from app.db.repositories import insights as insights_repo
from app.db.repositories import integrations as integrations_repo
from app.db.repositories import jobs as jobs_repo
from app.db.repositories import recreation as recreation_repo
from app.schemas.insights import (
    Comment,
    CommentListResponse,
    CommentReplyRequest,
    CommentSyncRequest,
    CommentSyncResponse,
    ConnectResponse,
    InsightsResponse,
    PerformanceSnapshot,
    PerformanceSnapshotCreate,
    PerformanceSyncRequest,
    PerformanceSyncResponse,
    Publication,
    PublicationListResponse,
    PublicationScheduleRequest,
    PublicationScheduleResponse,
)
from app.schemas.job import Job
from app.services import google_drive
from app.services import insights as insights_service
from app.services.google_drive import DriveError
from app.services.youtube_account import (
    YouTubeAccountError,
    load_youtube_account_client,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["insights"])


def _job_brief(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": job["id"],
        "kind": job["kind"],
        "status": job["status"],
        "progress": job["progress"],
        "error": job["error"],
    }


def _publication_model(row: dict[str, Any], job: dict[str, Any] | None = None) -> Publication:
    payload = dict(row)
    if job is not None:
        payload["job"] = _job_brief(job)
    return Publication.model_validate(payload)


def _not_configured_publish() -> APIError:
    return APIError(
        status_code=503,
        code="youtube_not_configured",
        message=(
            "YouTube publishing is not configured on the backend. Set GOOGLE_OAUTH_CLIENT_ID, "
            "GOOGLE_OAUTH_CLIENT_SECRET and INTEGRATION_ENCRYPTION_KEY."
        ),
    )


def _youtube_account_error(exc: YouTubeAccountError) -> APIError:
    if exc.code == "youtube_auth_error":
        return APIError(
            status_code=409,
            code="youtube_not_connected",
            message="YouTube authorization expired. Connect YouTube again on the Insights page.",
        )
    if exc.code == "quota_exceeded":
        return APIError(status_code=429, code="youtube_quota_exceeded", message=str(exc))
    if exc.code == "invalid_request":
        return APIError(status_code=422, code="validation_error", message=str(exc))
    if exc.code == "youtube_forbidden":
        return APIError(status_code=403, code="youtube_forbidden", message=str(exc))
    return APIError(
        status_code=503 if exc.retryable else 502,
        code="youtube_unavailable" if exc.retryable else "youtube_error",
        message=str(exc) or "The YouTube API request failed.",
    )


def _check_timezone(value: datetime | None) -> datetime:
    now = datetime.now(timezone.utc)
    if value is None:
        return now
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _api_key_or_connected(settings: Settings, integration: dict[str, Any] | None) -> bool:
    connected = integration is not None and integration["status"] == "connected"
    return connected or settings.youtube_configured


@router.get("/insights", response_model=InsightsResponse, summary="Performance insights")
async def get_insights(
    project_id: UUID | None = Query(default=None),
    platform: str | None = Query(default=None),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> InsightsResponse:
    async with pool.connection() as conn:
        content_items = await insights_repo.list_content_for_insights(
            conn, user.id, project_id=project_id
        )
        snapshots = await insights_repo.list_latest_performance(
            conn, user.id, project_id=project_id, platform=platform
        )
        blueprints = await insights_repo.list_blueprint_names(conn, user.id)
        reference_titles = await insights_repo.list_reference_titles(conn, user.id)
        research_videos = await insights_repo.list_research_videos(
            conn, user.id, project_id=project_id
        )
        research_counts = await insights_repo.research_counts(
            conn, user.id, project_id=project_id
        )
        snapshot_count = await insights_repo.count_performance_snapshots(
            conn, user.id, project_id=project_id
        )
    return insights_service.build_insights(
        content_items=content_items,
        snapshots=snapshots,
        blueprints=blueprints,
        reference_titles=reference_titles,
        research_videos=research_videos,
        research_counts=research_counts,
        snapshot_count=snapshot_count,
    )


@router.post(
    "/integrations/{provider}/connect",
    response_model=ConnectResponse,
    summary="Start the OAuth flow for a publishing provider",
)
async def connect_provider(
    provider: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> ConnectResponse:
    settings: Settings = request.app.state.settings
    if provider != "youtube":
        raise APIError(
            status_code=501,
            code="provider_not_supported",
            message=(
                "Only YouTube publishing is supported. Instagram and TikTok need approved "
                "platform access; use manual performance snapshots for those platforms."
            ),
        )
    if not settings.youtube_publish_configured:
        raise _not_configured_publish()
    try:
        url = google_drive.build_youtube_authorize_url(settings, user.id)
    except DriveError as exc:
        raise _not_configured_publish() from exc
    return ConnectResponse(provider="youtube", authorize_url=url)


@router.post(
    "/performance/snapshots",
    response_model=PerformanceSnapshot,
    status_code=status.HTTP_201_CREATED,
    summary="Record a manual performance snapshot",
)
async def create_manual_snapshot(
    payload: PerformanceSnapshotCreate,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> PerformanceSnapshot:
    metrics = (payload.views, payload.likes, payload.comments, payload.shares, payload.saves)
    if all(value is None for value in metrics):
        raise APIError(
            status_code=422,
            code="validation_error",
            message="Enter at least one metric (views, likes, comments, shares or saves).",
        )
    async with pool.connection() as conn:
        content = await recreation_repo.get_content_row(conn, user.id, payload.content_item_id)
        if content is None:
            raise APIError(status_code=404, code="not_found", message="Content item not found.")
        captured_at = payload.captured_at or datetime.now(timezone.utc)
        rate = insights_service.engagement_rate(
            payload.views, payload.likes, payload.comments, payload.shares, payload.saves
        )
        row = await insights_repo.insert_performance(
            conn,
            user.id,
            content_item_id=content["id"],
            platform=payload.platform,
            platform_post_id=None,
            url=payload.url,
            published_at=captured_at,
            captured_at=captured_at,
            views=payload.views,
            likes=payload.likes,
            comments=payload.comments,
            shares=payload.shares,
            saves=payload.saves,
            engagement_rate=rate,
            source="manual",
            raw_metrics={},
        )
    return PerformanceSnapshot.model_validate(row)


@router.post(
    "/performance/sync",
    response_model=PerformanceSyncResponse,
    summary="Queue a job that fetches performance snapshots for published posts",
)
async def sync_performance(
    payload: PerformanceSyncRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> PerformanceSyncResponse:
    settings: Settings = request.app.state.settings
    if payload.platform != "youtube":
        raise APIError(
            status_code=501,
            code="provider_not_supported",
            message=(
                "Automatic performance sync supports YouTube. Use manual snapshots for "
                "Instagram and TikTok."
            ),
        )
    async with pool.connection() as conn:
        if payload.content_item_id is not None:
            content = await recreation_repo.get_content_row(
                conn, user.id, payload.content_item_id
            )
            if content is None:
                raise APIError(status_code=404, code="not_found", message="Content item not found.")
        publications = await insights_repo.list_published_publications(
            conn, user.id, content_item_id=payload.content_item_id, platform="youtube"
        )
        if not publications:
            raise APIError(
                status_code=409,
                code="no_published_posts",
                message="Publish a YouTube video first, then sync its performance.",
            )
        integration = await integrations_repo.get_integration(conn, user.id, "youtube")
        if not _api_key_or_connected(settings, integration):
            raise APIError(
                status_code=503,
                code="youtube_not_configured",
                message=(
                    "Connect YouTube or set YOUTUBE_API_KEY on the backend to sync YouTube "
                    "performance."
                ),
            )
        job, _ = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=publications[0].get("project_id"),
            kind="collect_performance",
            payload={
                "content_item_id": str(payload.content_item_id)
                if payload.content_item_id
                else None,
                "platform": "youtube",
            },
            entity_type="performance_sync",
            entity_id=payload.content_item_id or user.id,
            dedupe_key=f"performance:{payload.content_item_id or 'all'}",
        )
    return PerformanceSyncResponse(
        job=Job.model_validate(job), publications=len(publications)
    )


@router.post(
    "/comments/sync",
    response_model=CommentSyncResponse,
    summary="Queue a job that fetches comments for published posts",
)
async def sync_comments(
    payload: CommentSyncRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> CommentSyncResponse:
    settings: Settings = request.app.state.settings
    async with pool.connection() as conn:
        if payload.content_item_id is not None:
            content = await recreation_repo.get_content_row(
                conn, user.id, payload.content_item_id
            )
            if content is None:
                raise APIError(status_code=404, code="not_found", message="Content item not found.")
        publications = await insights_repo.list_published_publications(
            conn, user.id, content_item_id=payload.content_item_id, platform="youtube"
        )
        if not publications:
            raise APIError(
                status_code=409,
                code="no_published_posts",
                message="Publish a YouTube video first, then sync its comments.",
            )
        integration = await integrations_repo.get_integration(conn, user.id, "youtube")
        if not _api_key_or_connected(settings, integration):
            raise APIError(
                status_code=503,
                code="youtube_not_configured",
                message=(
                    "Connect YouTube or set YOUTUBE_API_KEY on the backend to sync YouTube "
                    "comments."
                ),
            )
        job, _ = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=publications[0].get("project_id"),
            kind="sync_comments",
            payload={
                "content_item_id": str(payload.content_item_id)
                if payload.content_item_id
                else None,
            },
            entity_type="comment_sync",
            entity_id=payload.content_item_id or user.id,
            dedupe_key=f"comments:{payload.content_item_id or 'all'}",
        )
    return CommentSyncResponse(job=Job.model_validate(job), publications=len(publications))


@router.get("/comments", response_model=CommentListResponse, summary="List synced comments")
async def list_comments(
    project_id: UUID | None = Query(default=None),
    content_item_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> CommentListResponse:
    if status_filter is not None and status_filter not in ("new", "replied", "ignored"):
        raise APIError(status_code=422, code="validation_error", message="Unknown comment status.")
    async with pool.connection() as conn:
        rows, total = await insights_repo.list_comments(
            conn,
            user.id,
            project_id=project_id,
            content_item_id=content_item_id,
            status=status_filter,
            limit=limit,
            offset=offset,
        )
    return CommentListResponse(
        items=[Comment.model_validate(row) for row in rows], total=total
    )


@router.post(
    "/comments/{comment_id}/reply",
    response_model=Comment,
    summary="Reply to a synced YouTube comment",
)
async def reply_to_comment(
    comment_id: UUID,
    payload: CommentReplyRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Comment:
    settings: Settings = request.app.state.settings
    async with pool.connection() as conn:
        comment = await insights_repo.get_comment(conn, user.id, comment_id)
    if comment is None:
        raise APIError(status_code=404, code="not_found", message="Comment not found.")
    if comment["platform"] != "youtube":
        raise APIError(
            status_code=501,
            code="provider_not_supported",
            message="Replies are supported for YouTube comments only.",
        )
    if not settings.youtube_publish_configured:
        raise _not_configured_publish()
    factory = getattr(request.app.state, "youtube_account_client_factory", None)
    if factory is not None:
        client = await factory(user.id)
    else:
        client = await load_youtube_account_client(pool, settings, user.id)
    if client is None:
        raise APIError(
            status_code=409,
            code="youtube_not_connected",
            message="Connect YouTube on the Insights page first.",
        )
    try:
        try:
            result = await client.reply_to_comment(
                comment["platform_comment_id"], payload.text
            )
        except YouTubeAccountError as exc:
            raise _youtube_account_error(exc) from exc
    finally:
        closer = getattr(client, "close", None)
        if closer is not None:
            await closer()
    async with pool.connection() as conn:
        updated = await insights_repo.update_comment_fields(
            conn,
            user.id,
            comment_id,
            {
                "status": "replied",
                "reply_text": payload.text,
                "replied_at": datetime.now(timezone.utc),
                "metadata": {
                    **(comment.get("metadata") or {}),
                    "reply_id": result.get("comment_id"),
                },
            },
        )
    if updated is None:
        raise APIError(status_code=404, code="not_found", message="Comment not found.")
    return Comment.model_validate(updated)


@router.post(
    "/comments/{comment_id}/ignore",
    response_model=Comment,
    summary="Mark a synced comment as ignored",
)
async def ignore_comment(
    comment_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Comment:
    async with pool.connection() as conn:
        comment = await insights_repo.get_comment(conn, user.id, comment_id)
        if comment is None:
            raise APIError(status_code=404, code="not_found", message="Comment not found.")
        if comment["status"] == "replied":
            raise APIError(
                status_code=409,
                code="conflict",
                message="This comment already has a reply.",
            )
        updated = await insights_repo.update_comment_fields(
            conn, user.id, comment_id, {"status": "ignored"}
        )
    assert updated is not None
    return Comment.model_validate(updated)


def _pick_render(
    payload: PublicationScheduleRequest, content: dict[str, Any], renders: list[dict[str, Any]]
) -> dict[str, Any] | None:
    if payload.render_id is not None:
        for render in renders:
            if render["id"] == payload.render_id:
                return render
        return None
    ready = [
        render
        for render in renders
        if render["status"] == "ready" and render.get("output_storage_key")
    ]
    if not ready:
        return None
    finals = [
        render
        for render in ready
        if not bool((render.get("render_options") or {}).get("preview"))
    ]
    return (finals or ready)[0]


@router.post(
    "/publishing/{provider}/schedule",
    response_model=PublicationScheduleResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Schedule a rendered content item for publishing",
)
async def schedule_publication(
    provider: str,
    payload: PublicationScheduleRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> PublicationScheduleResponse:
    settings: Settings = request.app.state.settings
    if provider != "youtube":
        raise APIError(
            status_code=501,
            code="provider_not_supported",
            message=(
                "Only YouTube publishing is supported. Instagram and TikTok need approved "
                "platform access; use manual performance snapshots for those platforms."
            ),
        )
    if payload.platform != provider:
        raise APIError(
            status_code=422,
            code="validation_error",
            message="The platform in the body must match the provider in the path.",
        )
    if not settings.youtube_publish_configured:
        raise _not_configured_publish()
    async with pool.connection() as conn:
        content = await recreation_repo.get_content_row(
            conn, user.id, payload.content_item_id
        )
        if content is None:
            raise APIError(status_code=404, code="not_found", message="Content item not found.")
        integration = await integrations_repo.get_integration(conn, user.id, "youtube")
        if integration is None or integration["status"] != "connected":
            raise APIError(
                status_code=409,
                code="youtube_not_connected",
                message="Connect YouTube on the Insights page first.",
            )
        renders = await recreation_repo.list_renders(conn, user.id, content["id"])
        render = _pick_render(payload, content, renders)
        if render is None or render["status"] != "ready" or not render.get("output_storage_key"):
            raise APIError(
                status_code=409,
                code="render_not_ready",
                message="Render a final video before publishing.",
            )
        scheduled_for = _check_timezone(payload.scheduled_for)
        now = datetime.now(timezone.utc)
        if scheduled_for < now:
            scheduled_for = now
        publication = await insights_repo.create_publication(
            conn,
            user.id,
            content_item_id=content["id"],
            render_id=render["id"],
            platform=provider,
            title=payload.title,
            description=payload.description,
            privacy=payload.privacy,
            made_for_kids=payload.made_for_kids,
            scheduled_for=scheduled_for,
            metadata={
                "render_output_key": render["output_storage_key"],
                "preview": bool((render.get("render_options") or {}).get("preview")),
            },
        )
        job, _ = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=content.get("project_id"),
            kind="publish_content",
            payload={
                "publication_id": str(publication["id"]),
                "content_item_id": str(content["id"]),
                "render_id": str(render["id"]),
            },
            entity_type="publication",
            entity_id=publication["id"],
            dedupe_key=f"publish:{publication['id']}",
            run_after=scheduled_for,
        )
        await insights_repo.update_publication_fields(
            conn, publication["id"], {"job_id": job["id"]}
        )
    publication["job_id"] = job["id"]
    return PublicationScheduleResponse(
        publication=_publication_model(
            {**publication, "content_title": content["title"]}, job
        ),
        job=Job.model_validate(job),
    )


@router.get(
    "/publishing",
    response_model=PublicationListResponse,
    summary="List scheduled and published posts",
)
async def list_publications(
    project_id: UUID | None = Query(default=None),
    content_item_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> PublicationListResponse:
    if status_filter is not None and status_filter not in (
        "scheduled",
        "publishing",
        "published",
        "failed",
        "canceled",
    ):
        raise APIError(status_code=422, code="validation_error", message="Unknown publication status.")
    async with pool.connection() as conn:
        rows, total = await insights_repo.list_publications(
            conn,
            user.id,
            project_id=project_id,
            content_item_id=content_item_id,
            status=status_filter,
            limit=limit,
            offset=offset,
        )
        jobs_map = await jobs_repo.latest_jobs_for_entities(
            conn, user.id, entity_type="publication", entity_ids=[row["id"] for row in rows]
        )
    return PublicationListResponse(
        items=[_publication_model(row, jobs_map.get(row["id"])) for row in rows],
        total=total,
    )


@router.post(
    "/publishing/{publication_id}/cancel",
    response_model=Publication,
    summary="Cancel a scheduled post",
)
async def cancel_publication(
    publication_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Publication:
    async with pool.connection() as conn:
        publication = await insights_repo.get_publication(conn, user.id, publication_id)
        if publication is None:
            raise APIError(status_code=404, code="not_found", message="Publication not found.")
        if publication["status"] != "scheduled":
            raise APIError(
                status_code=409,
                code="conflict",
                message=(
                    "This post is already publishing or finished and cannot be canceled."
                    if publication["status"] in ("publishing", "published")
                    else "This post is not scheduled."
                ),
            )
        if publication.get("job_id"):
            await jobs_repo.cancel_job(conn, user.id, publication["job_id"])
        updated = await insights_repo.update_publication(
            conn, user.id, publication_id, {"status": "canceled", "error": None}
        )
        jobs_map = await jobs_repo.latest_jobs_for_entities(
            conn, user.id, entity_type="publication", entity_ids=[publication_id]
        )
    if updated is None:
        raise APIError(status_code=404, code="not_found", message="Publication not found.")
    updated["content_title"] = publication.get("content_title")
    return _publication_model(updated, jobs_map.get(publication_id))
