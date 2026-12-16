from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from psycopg_pool import AsyncConnectionPool

from app.api.deps import get_current_user, require_database_pool
from app.core.auth import AuthUser
from app.core.config import Settings
from app.core.errors import APIError
from app.db.repositories import clips as clips_repo
from app.db.repositories import footage as footage_repo
from app.db.repositories import jobs as jobs_repo
from app.schemas.clips import (
    ApproveSuggestedClipResponse,
    SuggestClipsResponse,
    SuggestedClip,
    SuggestedClipListResponse,
    SuggestedClipStatus,
)
from app.schemas.job import Job

router = APIRouter(tags=["clips"])


def _not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Suggested clip not found.")


def _job_brief(job: dict) -> dict:
    return {
        "id": job["id"],
        "kind": job["kind"],
        "status": job["status"],
        "progress": job["progress"],
        "error": job["error"],
    }


async def _attach_clip_jobs(
    conn: object, user_id: UUID, rows: list[dict]
) -> list[SuggestedClip]:
    jobs_map = await jobs_repo.latest_jobs_for_entities(
        conn, user_id, entity_type="suggested_clip", entity_ids=[row["id"] for row in rows]  # type: ignore[arg-type]
    )
    clips: list[SuggestedClip] = []
    for row in rows:
        job = jobs_map.get(row["id"])
        payload = dict(row)
        if job is not None:
            payload["job"] = _job_brief(job)
        clips.append(SuggestedClip.model_validate(payload))
    return clips


@router.post(
    "/footage/{footage_id}/suggest-clips",
    response_model=SuggestClipsResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Find short clip suggestions in a transcribed long-form video",
)
async def suggest_clips(
    footage_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> SuggestClipsResponse:
    settings: Settings = request.app.state.settings
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
        if asset is None:
            raise APIError(status_code=404, code="not_found", message="Footage asset not found.")
        if asset["status"] != "ready":
            raise APIError(
                status_code=409,
                code="footage_not_ready",
                message="This video is not ready yet. Wait until processing finishes.",
            )
        segments = await footage_repo.list_segments(conn, user.id, footage_id)
        if not segments:
            raise APIError(
                status_code=409,
                code="transcript_not_ready",
                message=(
                    "This video has no transcript yet. Wait for transcription to finish, "
                    "or use a video with speech."
                ),
            )
        if not settings.ai_configured:
            raise APIError(
                status_code=503,
                code="ai_not_configured",
                message="Clip suggestions need Gemini. Set GEMINI_API_KEY on the backend.",
            )
        job, _created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=asset["project_id"],
            kind="suggest_clips",
            payload={"footage_id": str(footage_id)},
            entity_type="footage",
            entity_id=footage_id,
            dedupe_key=f"footage:{footage_id}:suggest_clips",
        )
    return SuggestClipsResponse(source_footage_id=footage_id, job=Job.model_validate(job))


@router.get(
    "/suggested-clips",
    response_model=SuggestedClipListResponse,
    summary="List suggested clips",
)
async def list_suggested_clips(
    project_id: UUID | None = Query(default=None),
    source_footage_id: UUID | None = Query(default=None),
    status_filter: SuggestedClipStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> SuggestedClipListResponse:
    async with pool.connection() as conn:
        rows, total = await clips_repo.list_suggestions(
            conn,
            user.id,
            project_id=project_id,
            source_footage_id=source_footage_id,
            status=status_filter.value if status_filter else None,
            limit=limit,
            offset=offset,
        )
        items = await _attach_clip_jobs(conn, user.id, rows)
    return SuggestedClipListResponse(items=items, total=total)


@router.post(
    "/suggested-clips/{clip_id}/approve",
    response_model=ApproveSuggestedClipResponse,
    summary="Approve a suggestion and extract it as a new footage clip",
)
async def approve_suggested_clip(
    clip_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ApproveSuggestedClipResponse:
    async with pool.connection() as conn:
        clip = await clips_repo.get_suggestion(conn, user.id, clip_id)
        if clip is None:
            raise _not_found()
        if clip["footage_id"] is not None:
            jobs_map = await jobs_repo.latest_jobs_for_entities(
                conn, user.id, entity_type="suggested_clip", entity_ids=[clip_id]
            )
            job_row = jobs_map.get(clip_id)
            payload = dict(clip)
            full_job = None
            if job_row is not None:
                payload["job"] = _job_brief(job_row)
                full_job = await jobs_repo.get_job(conn, user.id, job_row["id"])
            return ApproveSuggestedClipResponse(
                clip=SuggestedClip.model_validate(payload),
                job=Job.model_validate(full_job) if full_job else None,
            )
        source = await footage_repo.get_asset(conn, user.id, clip["source_footage_id"])
        if source is None:
            raise APIError(
                status_code=409,
                code="source_missing",
                message="The source video for this suggestion no longer exists.",
            )
        if source["status"] != "ready":
            raise APIError(
                status_code=409,
                code="footage_not_ready",
                message="The source video is not ready yet.",
            )
        if request.app.state.storage is None:
            raise APIError(
                status_code=503,
                code="storage_not_configured",
                message=(
                    "Object storage is not configured on the backend. "
                    "Set SUPABASE_SECRET_KEY and SUPABASE_STORAGE_BUCKET."
                ),
            )
        job, _created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=clip["project_id"],
            kind="extract_clip",
            payload={"suggested_clip_id": str(clip_id)},
            entity_type="suggested_clip",
            entity_id=clip_id,
            dedupe_key=f"suggested_clip:{clip_id}:extract",
        )
        updated = await clips_repo.set_suggestion_status(conn, user.id, clip_id, "approved")
        assert updated is not None
    return ApproveSuggestedClipResponse(
        clip=SuggestedClip.model_validate({**updated, "job": _job_brief(job)}),
        job=Job.model_validate(job),
    )


@router.post(
    "/suggested-clips/{clip_id}/reject",
    response_model=SuggestedClip,
    summary="Reject a suggested clip",
)
async def reject_suggested_clip(
    clip_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> SuggestedClip:
    async with pool.connection() as conn:
        clip = await clips_repo.get_suggestion(conn, user.id, clip_id)
        if clip is None:
            raise _not_found()
        if clip["footage_id"] is not None:
            raise APIError(
                status_code=409,
                code="clip_already_saved",
                message="This suggestion is already saved in Footage.",
            )
        await jobs_repo.cancel_queued_jobs_for_entity(
            conn, user.id, entity_type="suggested_clip", entity_id=clip_id
        )
        updated = await clips_repo.set_suggestion_status(conn, user.id, clip_id, "rejected")
        assert updated is not None
        jobs_map = await jobs_repo.latest_jobs_for_entities(
            conn, user.id, entity_type="suggested_clip", entity_ids=[clip_id]
        )
        job_row = jobs_map.get(clip_id)
    payload = dict(updated)
    if job_row is not None:
        payload["job"] = _job_brief(job_row)
    return SuggestedClip.model_validate(payload)
