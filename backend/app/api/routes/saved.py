from __future__ import annotations

from typing import Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Query, Response, status
from psycopg_pool import AsyncConnectionPool

from app.api.deps import get_current_user, require_database_pool
from app.core.auth import AuthUser
from app.core.errors import APIError
from app.db.repositories import projects as project_repo
from app.db.repositories import recreation as recreation_repo
from app.db.repositories import references as references_repo
from app.db.repositories import research as research_repo
from app.db.repositories import saved as saved_repo
from app.schemas.saved import SavedCreateRequest, SavedItem, SavedItemType, SavedListResponse
from app.services import research as research_service

router = APIRouter(tags=["saved"])


def _saved_not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Saved item not found.")


def _validation(message: str) -> APIError:
    return APIError(status_code=422, code="validation_error", message=message)


@router.get("/saved", response_model=SavedListResponse, summary="List saved items")
async def list_saved(
    project_id: UUID | None = Query(default=None),
    item_type: SavedItemType | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> SavedListResponse:
    async with pool.connection() as conn:
        rows, total = await saved_repo.list_saved(
            conn,
            user.id,
            project_id=project_id,
            item_type=item_type,
            limit=limit,
            offset=offset,
        )
    return SavedListResponse(items=[SavedItem.model_validate(row) for row in rows], total=total)


@router.post(
    "/saved",
    response_model=SavedItem,
    status_code=status.HTTP_201_CREATED,
    summary="Save an outlier video, blueprint, reference, idea or template",
)
async def create_saved(
    payload: SavedCreateRequest,
    response: Response,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> SavedItem:
    item_type = payload.item_type
    title = (payload.title or "").strip()
    notes = (payload.notes or "").strip() or None
    data = dict(payload.data)
    async with pool.connection() as conn:
        project_id = payload.project_id
        if project_id is not None:
            project = await project_repo.get_project(conn, user.id, project_id)
            if project is None:
                raise APIError(status_code=404, code="not_found", message="Project not found.")
        duplicate = await saved_repo.find_duplicate(
            conn,
            user.id,
            item_type,
            creator_video_id=payload.creator_video_id,
            edit_blueprint_id=payload.edit_blueprint_id,
            reference_video_id=payload.reference_video_id,
        )
        if duplicate is not None:
            response.status_code = status.HTTP_200_OK
            return SavedItem.model_validate(duplicate)

        if item_type == "outlier_video":
            if payload.creator_video_id is None:
                raise _validation("Choose a research video to save.")
            video = await research_repo.get_video(conn, user.id, payload.creator_video_id)
            if video is None:
                raise APIError(
                    status_code=404, code="not_found", message="Research video not found."
                )
            creator = video.get("creator") or {}
            published_at = video.get("published_at")
            title = title or (video.get("title") or "Untitled video")[:300]
            data = {
                "url": video.get("url"),
                "thumbnail_url": video.get("thumbnail_url"),
                "platform": video.get("platform"),
                "creator_handle": creator.get("handle"),
                "creator_name": creator.get("display_name"),
                "views": video.get("views"),
                "likes": video.get("likes"),
                "comments": video.get("comments"),
                "duration_seconds": video.get("duration_seconds"),
                "outlier_score": video.get("outlier_score"),
                "outlier_label": research_service.outlier_label(video.get("outlier_score")),
                "published_at": published_at.isoformat() if published_at else None,
                **data,
            }
        elif item_type in ("edit_blueprint", "editing_template"):
            if payload.edit_blueprint_id is None:
                raise _validation("Choose an editing blueprint to save.")
            blueprint = await references_repo.get_blueprint(
                conn, user.id, payload.edit_blueprint_id
            )
            if blueprint is None:
                raise APIError(
                    status_code=404, code="not_found", message="Blueprint not found."
                )
            title = title or (blueprint.get("name") or "Editing blueprint")[:300]
            raw_blueprint = blueprint.get("blueprint")
            segments = (
                raw_blueprint.get("segments") if isinstance(raw_blueprint, dict) else None
            )
            data = {
                "blueprint_id": str(blueprint["id"]),
                "reference_video_id": str(blueprint["reference_video_id"]),
                "version": blueprint.get("version"),
                "schema_version": blueprint.get("schema_version"),
                "shots": len(segments) if isinstance(segments, list) else 0,
                "is_template": bool(blueprint.get("is_template")),
                **data,
            }
            if project_id is None:
                project_id = blueprint.get("project_id")
        elif item_type == "reference_video":
            if payload.reference_video_id is None:
                raise _validation("Choose a reference video to save.")
            reference = await references_repo.get_reference_row(
                conn, user.id, payload.reference_video_id
            )
            if reference is None:
                raise APIError(
                    status_code=404, code="not_found", message="Reference video not found."
                )
            title = title or (reference.get("title") or "Reference video")[:300]
            data = {
                "platform": reference.get("platform"),
                "source_url": reference.get("source_url"),
                "analysis_status": reference.get("analysis_status"),
                "storage_location": reference.get("storage_location"),
                **data,
            }
            if project_id is None:
                project_id = reference.get("project_id")
        elif item_type == "content_idea":
            if payload.content_item_id is not None:
                content = await recreation_repo.get_content(
                    conn, user.id, payload.content_item_id
                )
                if content is None:
                    raise APIError(
                        status_code=404, code="not_found", message="Content item not found."
                    )
                title = title or (content.get("title") or "")[:300]
                if project_id is None:
                    project_id = content.get("project_id")
            idea = data.get("idea")
            if not title and isinstance(idea, str) and idea.strip():
                title = idea.strip()[:300]
            if not title:
                raise _validation("Add a title or idea text for the content idea.")
        else:  # pragma: no cover - schema restricts the literal values
            raise _validation("Unsupported saved item type.")

        if not title:
            title = "Untitled"
        try:
            row = await saved_repo.create_saved(
                conn,
                user.id,
                project_id=project_id,
                item_type=item_type,
                title=title[:300],
                notes=notes,
                reference_video_id=payload.reference_video_id,
                creator_video_id=payload.creator_video_id,
                edit_blueprint_id=payload.edit_blueprint_id,
                content_item_id=payload.content_item_id,
                data=data,
            )
        except psycopg.IntegrityError:
            duplicate = await saved_repo.find_duplicate(
                conn,
                user.id,
                item_type,
                creator_video_id=payload.creator_video_id,
                edit_blueprint_id=payload.edit_blueprint_id,
                reference_video_id=payload.reference_video_id,
            )
            if duplicate is not None:
                response.status_code = status.HTTP_200_OK
                return SavedItem.model_validate(duplicate)
            raise
    return SavedItem.model_validate(row)


@router.delete(
    "/saved/{saved_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Remove a saved item",
)
async def delete_saved(
    saved_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Response:
    async with pool.connection() as conn:
        deleted = await saved_repo.delete_saved(conn, user.id, saved_id)
    if deleted is None:
        raise _saved_not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
