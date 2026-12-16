from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from psycopg_pool import AsyncConnectionPool

from app.api.deps import get_current_user, require_database_pool
from app.core.auth import AuthUser
from app.core.errors import APIError
from app.db.repositories import projects as project_repo
from app.schemas.project import (
    Project,
    ProjectCreate,
    ProjectListResponse,
    ProjectStatus,
    ProjectUpdate,
)

router = APIRouter(prefix="/projects", tags=["projects"])


def _not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Project not found.")


@router.get("", response_model=ProjectListResponse, summary="List projects")
async def list_projects(
    status_filter: ProjectStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ProjectListResponse:
    async with pool.connection() as conn:
        rows, total = await project_repo.list_projects(
            conn,
            user.id,
            status=status_filter.value if status_filter else None,
            limit=limit,
            offset=offset,
        )
    return ProjectListResponse(items=[Project.model_validate(row) for row in rows], total=total)


@router.post("", response_model=Project, status_code=status.HTTP_201_CREATED, summary="Create project")
async def create_project(
    payload: ProjectCreate,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Project:
    async with pool.connection() as conn:
        row = await project_repo.create_project(conn, user.id, payload)
    return Project.model_validate(row)


@router.get("/{project_id}", response_model=Project, summary="Get one project")
async def get_project(
    project_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Project:
    async with pool.connection() as conn:
        row = await project_repo.get_project(conn, user.id, project_id)
    if row is None:
        raise _not_found()
    return Project.model_validate(row)


@router.patch("/{project_id}", response_model=Project, summary="Update project")
async def update_project(
    project_id: UUID,
    payload: ProjectUpdate,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Project:
    async with pool.connection() as conn:
        row = await project_repo.update_project(conn, user.id, project_id, payload)
    if row is None:
        raise _not_found()
    return Project.model_validate(row)


@router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete project",
)
async def delete_project(
    project_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Response:
    async with pool.connection() as conn:
        deleted = await project_repo.delete_project(conn, user.id, project_id)
    if not deleted:
        raise _not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
