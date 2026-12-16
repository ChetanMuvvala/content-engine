from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from psycopg_pool import AsyncConnectionPool

from app.api.deps import get_current_user, require_database_pool
from app.core.auth import AuthUser
from app.core.errors import APIError
from app.db.repositories import jobs as jobs_repo
from app.schemas.job import Job, JobListResponse, JobStatus

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Job not found.")


@router.get("", response_model=JobListResponse, summary="List processing jobs")
async def list_jobs(
    kind: str | None = Query(default=None, max_length=80),
    status_filter: JobStatus | None = Query(default=None, alias="status"),
    project_id: UUID | None = Query(default=None),
    entity_type: str | None = Query(default=None, max_length=60),
    entity_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> JobListResponse:
    async with pool.connection() as conn:
        rows, total = await jobs_repo.list_jobs(
            conn,
            user.id,
            kind=kind,
            status=status_filter.value if status_filter else None,
            project_id=project_id,
            entity_type=entity_type,
            entity_id=entity_id,
            limit=limit,
            offset=offset,
        )
    return JobListResponse(items=[Job.model_validate(row) for row in rows], total=total)


@router.get("/{job_id}", response_model=Job, summary="Get one job")
async def get_job(
    job_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Job:
    async with pool.connection() as conn:
        row = await jobs_repo.get_job(conn, user.id, job_id)
    if row is None:
        raise _not_found()
    return Job.model_validate(row)


@router.post("/{job_id}/retry", response_model=Job, summary="Retry a failed or canceled job")
async def retry_job(
    job_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Job:
    async with pool.connection() as conn:
        row = await jobs_repo.retry_job(conn, user.id, job_id)
        if row is None:
            existing = await jobs_repo.get_job(conn, user.id, job_id)
            if existing is None:
                raise _not_found()
            raise APIError(
                status_code=409,
                code="invalid_state",
                message="Only failed or canceled jobs can be retried.",
            )
    return Job.model_validate(row)


@router.post("/{job_id}/cancel", response_model=Job, summary="Cancel a queued job")
async def cancel_job(
    job_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Job:
    async with pool.connection() as conn:
        row = await jobs_repo.cancel_job(conn, user.id, job_id)
        if row is None:
            existing = await jobs_repo.get_job(conn, user.id, job_id)
            if existing is None:
                raise _not_found()
            raise APIError(
                status_code=409,
                code="invalid_state",
                message="Only queued jobs can be canceled.",
            )
    return Job.model_validate(row)
