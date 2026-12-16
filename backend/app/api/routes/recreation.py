from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from psycopg_pool import AsyncConnectionPool
from pydantic import ValidationError

from app.api.deps import (
    get_current_user,
    get_storage,
    require_database_pool,
    require_storage,
)
from app.core.auth import AuthUser
from app.core.config import Settings
from app.core.errors import APIError
from app.db.repositories import brand as brand_repo
from app.db.repositories import jobs as jobs_repo
from app.db.repositories import projects as project_repo
from app.db.repositories import recreation as recreation_repo
from app.db.repositories import references as references_repo
from app.schemas.job import Job
from app.schemas.recreation import (
    ContentCreateRequest,
    ContentItem,
    ContentListResponse,
    ContentMatches,
    ContentStatus,
    ContentUpdate,
    MatchContentResponse,
    Render,
    RenderContentRequest,
    RenderContentResponse,
    RenderListResponse,
    RenderRetryResponse,
)
from app.schemas.references import BlueprintDocument
from app.services import brand as brand_service
from app.services import recreation as recreation_service
from app.services import studio as studio_service
from app.services.storage import StorageError, SupabaseStorage

logger = logging.getLogger(__name__)

router = APIRouter(tags=["recreation"])


def _not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Content item not found.")


def _render_not_found() -> APIError:
    return APIError(
        status_code=404, code="not_found", message="Render not found."
    )


def _storage_not_configured() -> APIError:
    return APIError(
        status_code=503,
        code="storage_not_configured",
        message=(
            "Object storage is not configured on the backend. "
            "Set SUPABASE_SECRET_KEY and SUPABASE_STORAGE_BUCKET."
        ),
    )


def _job_brief(job: dict) -> dict:
    return {
        "id": job["id"],
        "kind": job["kind"],
        "status": job["status"],
        "progress": job["progress"],
        "error": job["error"],
    }


def _content_model(row: dict[str, Any]) -> ContentItem:
    payload = dict(row)
    latest_render = payload.get("latest_render")
    if isinstance(latest_render, dict):
        payload["latest_render"] = Render.model_validate(latest_render)
    else:
        payload["latest_render"] = None
    metadata = payload.get("metadata") or {}
    raw_matches = metadata.get("matches")
    matches = None
    if isinstance(raw_matches, dict):
        try:
            matches = ContentMatches.model_validate(raw_matches)
        except ValidationError:
            matches = None
    payload["matches"] = matches
    return ContentItem.model_validate(payload)


def _render_model(row: dict[str, Any], job: dict | None = None) -> Render:
    payload = dict(row)
    if job is not None:
        payload["job"] = _job_brief(job)
    return Render.model_validate(payload)


async def _attach_content_jobs(
    conn: object, user_id: UUID, rows: list[dict[str, Any]]
) -> list[ContentItem]:
    jobs_map = await jobs_repo.latest_jobs_for_entities(
        conn,
        user_id,
        entity_type="content_item",
        entity_ids=[row["id"] for row in rows],  # type: ignore[arg-type]
    )
    items: list[ContentItem] = []
    for row in rows:
        payload = dict(row)
        job = jobs_map.get(row["id"])
        if job is not None:
            payload["job"] = _job_brief(job)
        items.append(_content_model(payload))
    return items


async def _load_brand(
    conn: object, user_id: UUID, kit_id: UUID | None
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    if kit_id is None:
        return None, []
    kit = await brand_repo.get_brand_kit(conn, user_id, kit_id)  # type: ignore[arg-type]
    if kit is None:
        return None, []
    assets = await brand_repo.list_brand_assets(conn, user_id, kit_id)  # type: ignore[arg-type]
    return brand_service.kit_payload(kit), assets


async def _attach_render_jobs(
    conn: object, user_id: UUID, rows: list[dict[str, Any]]
) -> list[Render]:
    jobs_map = await jobs_repo.latest_jobs_for_entities(
        conn,
        user_id,
        entity_type="render",
        entity_ids=[row["id"] for row in rows],  # type: ignore[arg-type]
    )
    return [_render_model(row, jobs_map.get(row["id"])) for row in rows]


@router.post(
    "/content",
    response_model=ContentItem,
    status_code=status.HTTP_201_CREATED,
    summary="Create a content draft from an analyzed reference blueprint",
)
async def create_content(
    payload: ContentCreateRequest,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ContentItem:
    async with pool.connection() as conn:
        project = await project_repo.get_project(conn, user.id, payload.project_id)
        if project is None:
            raise APIError(status_code=404, code="not_found", message="Project not found.")
        if payload.blueprint_id is not None:
            blueprint_row = await references_repo.get_blueprint(conn, user.id, payload.blueprint_id)
            if blueprint_row is None:
                raise APIError(
                    status_code=404, code="not_found", message="Blueprint not found."
                )
        else:
            assert payload.reference_video_id is not None
            reference = await references_repo.get_reference_row(
                conn, user.id, payload.reference_video_id
            )
            if reference is None:
                raise APIError(
                    status_code=404,
                    code="not_found",
                    message="Reference video not found.",
                )
            blueprint_row = await references_repo.get_latest_blueprint(
                conn, user.id, payload.reference_video_id
            )
            if blueprint_row is None or blueprint_row["status"] != "ready":
                raise APIError(
                    status_code=409,
                    code="blueprint_not_ready",
                    message="This reference video has no blueprint yet. Run analysis first.",
                )
        blueprint_owner_project = blueprint_row.get("project_id")
        if blueprint_owner_project is not None and blueprint_owner_project != payload.project_id:
            raise APIError(
                status_code=409,
                code="project_mismatch",
                message="This blueprint belongs to another project. Open that project first.",
            )
        try:
            BlueprintDocument.model_validate(blueprint_row["blueprint"])
        except ValidationError as exc:
            raise APIError(
                status_code=409,
                code="blueprint_invalid",
                message="The blueprint is not valid. Analyze the reference video again.",
            ) from exc
        topic = str(
            (blueprint_row["blueprint"].get("summary") or {}).get("topic") or ""
        ).strip()
        title = payload.title or blueprint_row["name"] or topic or "Untitled video"
        metadata = {
            "source": "reference_blueprint",
            "blueprint_version": blueprint_row["version"],
            "reference_video_id": str(blueprint_row["reference_video_id"]),
            "blueprint_topic": topic,
        }
        brand_kit_id = payload.brand_kit_id
        if brand_kit_id is None:
            default_kit = await brand_repo.get_default_brand_kit(conn, user.id)
            brand_kit_id = default_kit["id"] if default_kit else None
        else:
            kit = await brand_repo.get_brand_kit(conn, user.id, brand_kit_id)
            if kit is None:
                raise APIError(
                    status_code=404,
                    code="brand_kit_not_found",
                    message="Brand kit not found.",
                )
        content = await recreation_repo.create_content(
            conn,
            user.id,
            payload.project_id,
            title=title,
            reference_video_id=blueprint_row["reference_video_id"],
            blueprint_id=blueprint_row["id"],
            brand_kit_id=brand_kit_id,
            metadata=metadata,
        )
        row = await recreation_repo.get_content(conn, user.id, content["id"])
        assert row is not None
        items = await _attach_content_jobs(conn, user.id, [row])
    return items[0]


@router.get("/content", response_model=ContentListResponse, summary="List content items")
async def list_content(
    project_id: UUID | None = Query(default=None),
    status_filter: ContentStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ContentListResponse:
    async with pool.connection() as conn:
        rows, total = await recreation_repo.list_content(
            conn,
            user.id,
            project_id=project_id,
            status=status_filter.value if status_filter else None,
            limit=limit,
            offset=offset,
        )
        items = await _attach_content_jobs(conn, user.id, rows)
    return ContentListResponse(items=items, total=total)


@router.get("/content/{content_id}", response_model=ContentItem, summary="Get one content item")
async def get_content(
    content_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ContentItem:
    async with pool.connection() as conn:
        row = await recreation_repo.get_content(conn, user.id, content_id)
        if row is None:
            raise _not_found()
        items = await _attach_content_jobs(conn, user.id, [row])
    return items[0]


@router.patch(
    "/content/{content_id}",
    response_model=ContentItem,
    summary="Rename a content item or pick different footage for blueprint segments",
)
async def update_content(
    content_id: UUID,
    payload: ContentUpdate,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ContentItem:
    if not payload.has_changes():
        raise APIError(
            status_code=422,
            code="validation_error",
            message="Provide at least one field to update.",
        )
    if (
        payload.title is None
        and payload.selections is None
        and payload.timeline_edits is None
        and "brand_kit_id" not in payload.model_fields_set
    ):
        raise APIError(
            status_code=422,
            code="validation_error",
            message="Provide a title, selections, timeline edits or a brand kit to update.",
        )
    if payload.selections is not None and (
        "brand_kit_id" in payload.model_fields_set or payload.timeline_edits is not None
    ):
        raise APIError(
            status_code=422,
            code="validation_error",
            message="Update clip picks separately from Brand Kit and timeline edits.",
        )
    if "brand_kit_id" in payload.model_fields_set and payload.timeline_edits is not None:
        raise APIError(
            status_code=422,
            code="validation_error",
            message="Change the Brand Kit separately from timeline edits.",
        )
    async with pool.connection() as conn:
        row = await recreation_repo.get_content_row(conn, user.id, content_id)
        if row is None:
            raise _not_found()
        fields: dict[str, Any] = {}
        if payload.title is not None:
            fields["title"] = payload.title
        if payload.selections is not None:
            if row["status"] in ("matching", "rendering"):
                raise APIError(
                    status_code=409,
                    code="content_busy",
                    message="Wait for the current job to finish before you change the timeline.",
                )
            metadata = dict(row.get("metadata") or {})
            raw_matches = metadata.get("matches")
            if not isinstance(raw_matches, dict) or not row.get("blueprint_id"):
                raise APIError(
                    status_code=409,
                    code="matches_not_ready",
                    message="Match footage first, then pick a different clip.",
                )
            if await recreation_repo.has_active_render(conn, user.id, content_id):
                raise APIError(
                    status_code=409,
                    code="render_in_progress",
                    message="Wait for the current render to finish before you change the timeline.",
                )
            try:
                matches = ContentMatches.model_validate(raw_matches)
            except ValidationError as exc:
                raise APIError(
                    status_code=409,
                    code="matches_not_ready",
                    message="The stored matches are not valid. Run Match footage again.",
                ) from exc
            known_indexes = {segment.segment_index for segment in matches.segments}
            selections: dict[int, str | None] = {}
            for item in payload.selections:
                if item.segment_index not in known_indexes:
                    raise APIError(
                        status_code=422,
                        code="validation_error",
                        message=f"Segment {item.segment_index} does not exist in this content item.",
                    )
                selections[item.segment_index] = item.candidate_id
            blueprint_row = await references_repo.get_blueprint(
                conn, user.id, row["blueprint_id"]
            )
            if blueprint_row is None:
                raise APIError(
                    status_code=409,
                    code="blueprint_missing",
                    message="The blueprint for this content item no longer exists.",
                )
            brand_payload, brand_assets = await _load_brand(
                conn, user.id, row.get("brand_kit_id")
            )
            try:
                refreshed = recreation_service.refresh_matches(
                    matches.model_dump(mode="json"), selections
                )
                updated_matches = ContentMatches.model_validate(refreshed)
                timeline = recreation_service.build_timeline(
                    blueprint_row["blueprint"],
                    refreshed["segments"],
                    content_item_id=str(content_id),
                    blueprint_id=str(blueprint_row["id"]),
                    blueprint_version=int(blueprint_row["version"]),
                    reference_video_id=str(blueprint_row["reference_video_id"]),
                    brand_kit_id=str(row["brand_kit_id"]) if row.get("brand_kit_id") else None,
                    brand_kit=brand_payload,
                    brand_assets=brand_assets,
                )
            except (recreation_service.TimelineError, ValidationError) as exc:
                raise APIError(
                    status_code=422,
                    code="selection_invalid",
                    message=str(exc),
                ) from exc
            metadata["matches"] = updated_matches.model_dump(mode="json")
            fields["metadata"] = metadata
            fields["timeline"] = timeline
            if timeline and updated_matches.missing_count == 0:
                fields["status"] = "ready_to_render"
            else:
                fields["status"] = "draft"
            fields["error"] = None
        if "brand_kit_id" in payload.model_fields_set:
            if row["status"] in ("matching", "rendering") or await recreation_repo.has_active_render(
                conn, user.id, content_id
            ):
                raise APIError(
                    status_code=409,
                    code="content_busy",
                    message="Wait for the current job to finish before you change the timeline.",
                )
            target_kit = payload.brand_kit_id
            new_kit_payload: dict[str, Any] | None = None
            new_kit_assets: list[dict[str, Any]] = []
            if target_kit is not None:
                kit_row = await brand_repo.get_brand_kit(conn, user.id, target_kit)
                if kit_row is None:
                    raise APIError(
                        status_code=404,
                        code="brand_kit_not_found",
                        message="Brand kit not found.",
                    )
                new_kit_assets = await brand_repo.list_brand_assets(
                    conn, user.id, target_kit
                )
                new_kit_payload = brand_service.kit_payload(kit_row)
                fields["brand_kit_id"] = kit_row["id"]
            else:
                fields["brand_kit_id"] = None
            if isinstance(row.get("timeline"), dict) and row["timeline"].get("clips"):
                try:
                    if new_kit_payload is not None:
                        fields["timeline"] = brand_service.apply_brand_to_timeline(
                            row["timeline"], new_kit_payload, new_kit_assets
                        )
                    else:
                        fields["timeline"] = brand_service.strip_brand_from_timeline(
                            row["timeline"]
                        )
                except brand_service.BrandError as exc:
                    raise APIError(
                        status_code=422,
                        code="brand_apply_failed",
                        message=str(exc),
                    ) from exc
        if payload.timeline_edits is not None:
            if row["status"] in ("matching", "rendering") or await recreation_repo.has_active_render(
                conn, user.id, content_id
            ):
                raise APIError(
                    status_code=409,
                    code="content_busy",
                    message="Wait for the current job to finish before you change the timeline.",
                )
            try:
                current_timeline = recreation_service.validate_timeline(
                    row.get("timeline") or {}
                )
            except recreation_service.TimelineError as exc:
                raise APIError(
                    status_code=409,
                    code="timeline_not_ready",
                    message="Match footage first. There is no timeline to edit yet.",
                ) from exc
            footage_ids = [clip.source.footage_id for clip in current_timeline.clips]
            assets_map = await recreation_repo.get_assets_by_ids(
                conn, user.id, footage_ids
            )
            durations = {
                str(fid): (asset.get("duration_seconds") if asset else None)
                for fid, asset in assets_map.items()
            }
            try:
                fields["timeline"] = studio_service.apply_timeline_edits(
                    current_timeline.model_dump(mode="json"),
                    payload.timeline_edits.model_dump(mode="json", exclude_unset=True),
                    asset_durations=durations,
                )
            except studio_service.StudioError as exc:
                raise APIError(
                    status_code=422,
                    code="timeline_edit_invalid",
                    message=str(exc),
                ) from exc
            metadata = dict(row.get("metadata") or {})
            raw_matches = metadata.get("matches")
            missing_count = (
                int(raw_matches.get("missing_count", 0))
                if isinstance(raw_matches, dict)
                else 0
            )
            fields["status"] = "ready_to_render" if missing_count == 0 else "draft"
            fields["error"] = None
        await recreation_repo.update_content(conn, user.id, content_id, fields)
        updated = await recreation_repo.get_content(conn, user.id, content_id)
        assert updated is not None
        items = await _attach_content_jobs(conn, user.id, [updated])
    return items[0]


@router.delete(
    "/content/{content_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a content item, its renders and stored files",
)
async def delete_content(
    content_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage | None = Depends(get_storage),
) -> Response:
    async with pool.connection() as conn:
        row = await recreation_repo.get_content_row(conn, user.id, content_id)
        if row is None:
            raise _not_found()
        renders = await recreation_repo.list_renders(conn, user.id, content_id)
        keys: list[str] = []
        if row.get("thumbnail_storage_key"):
            keys.append(row["thumbnail_storage_key"])
        await jobs_repo.cancel_queued_jobs_for_entity(
            conn, user.id, entity_type="content_item", entity_id=content_id
        )
        for render in renders:
            for key in (render.get("output_storage_key"), render.get("thumbnail_storage_key")):
                if key:
                    keys.append(key)
            await jobs_repo.cancel_queued_jobs_for_entity(
                conn, user.id, entity_type="render", entity_id=render["id"]
            )
        deleted = await recreation_repo.delete_content(conn, user.id, content_id)
    if deleted is None:
        raise _not_found()
    if storage is not None:
        for key in keys:
            try:
                await storage.delete(key)
            except StorageError as exc:
                logger.warning("could not delete stored object %s: %s", key, exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/content/{content_id}/match",
    response_model=MatchContentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Match blueprint segments to footage in the project library",
)
async def match_content(
    content_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> MatchContentResponse:
    settings: Settings = request.app.state.settings
    async with pool.connection() as conn:
        row = await recreation_repo.get_content_row(conn, user.id, content_id)
        if row is None:
            raise _not_found()
        if not row.get("blueprint_id"):
            raise APIError(
                status_code=409,
                code="blueprint_missing",
                message="The blueprint for this content item no longer exists. Create a new content item.",
            )
        blueprint_row = await references_repo.get_blueprint(conn, user.id, row["blueprint_id"])
        if blueprint_row is None:
            raise APIError(
                status_code=409,
                code="blueprint_missing",
                message="The blueprint for this content item no longer exists. Create a new content item.",
            )
        if not row.get("project_id"):
            raise APIError(
                status_code=409,
                code="project_missing",
                message="This content item has no project. Create content from a blueprint in a project.",
            )
        if request.app.state.storage is None:
            raise _storage_not_configured()
        if not settings.embeddings_configured:
            raise APIError(
                status_code=503,
                code="embeddings_not_configured",
                message="Footage matching needs embeddings on the backend. Set EMBEDDINGS_ENABLED=true.",
            )
        if row["status"] == "rendering" or await recreation_repo.has_active_render(
            conn, user.id, content_id
        ):
            raise APIError(
                status_code=409,
                code="render_in_progress",
                message="Wait for the current render to finish before matching again.",
            )
        job, created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=row["project_id"],
            kind="match_footage",
            payload={"content_item_id": str(content_id)},
            entity_type="content_item",
            entity_id=content_id,
            dedupe_key=f"content:{content_id}:match",
        )
        if created:
            await recreation_repo.update_content(
                conn,
                user.id,
                content_id,
                {"status": "matching", "error": None},
            )
    return MatchContentResponse(content_item_id=content_id, job=Job.model_validate(job))


@router.post(
    "/content/{content_id}/render",
    response_model=RenderContentResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue an FFmpeg render for a content item timeline",
)
async def render_content(
    content_id: UUID,
    request: Request,
    payload: RenderContentRequest | None = Body(default=None),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> RenderContentResponse:
    settings: Settings = request.app.state.settings
    preview = bool(payload.preview) if payload is not None else False
    async with pool.connection() as conn:
        row = await recreation_repo.get_content_row(conn, user.id, content_id)
        if row is None:
            raise _not_found()
        if request.app.state.storage is None:
            raise _storage_not_configured()
        if row["status"] in ("matching", "rendering"):
            raise APIError(
                status_code=409,
                code="content_busy",
                message="Wait for the current job to finish before you render.",
            )
        if await recreation_repo.has_active_render(conn, user.id, content_id):
            raise APIError(
                status_code=409,
                code="render_in_progress",
                message="A render is already running for this content item.",
            )
        try:
            timeline = recreation_service.validate_timeline(row.get("timeline") or {})
        except recreation_service.TimelineError as exc:
            raise APIError(
                status_code=409,
                code="timeline_not_ready",
                message="Match footage first. There are no timeline clips to render yet.",
            ) from exc
        if timeline.duration_seconds > settings.render_max_seconds:
            raise APIError(
                status_code=422,
                code="timeline_too_long",
                message=(
                    f"This timeline is longer than the {int(settings.render_max_seconds)} second render limit."
                ),
            )
        if preview:
            out_width, out_height = recreation_service.preview_dimensions(
                timeline.canvas.model_dump(), settings.render_preview_max_edge
            )
            crf = 28
        else:
            out_width, out_height = timeline.canvas.width, timeline.canvas.height
            crf = 20
        render_options = {
            "preview": preview,
            "width": out_width,
            "height": out_height,
            "fps": timeline.canvas.fps,
            "crf": crf,
        }
        render = await recreation_repo.create_render(
            conn,
            user.id,
            content_id,
            timeline_snapshot=timeline.model_dump(mode="json"),
            render_options=render_options,
        )
        job, _created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=row.get("project_id"),
            kind="render_video",
            payload={
                "content_item_id": str(content_id),
                "render_id": str(render["id"]),
                "preview": preview,
            },
            entity_type="render",
            entity_id=render["id"],
            dedupe_key=f"render:{render['id']}",
        )
        updated_render = await recreation_repo.update_render_fields(
            conn, render["id"], {"job_id": job["id"]}
        )
        assert updated_render is not None
        await recreation_repo.update_content(
            conn, user.id, content_id, {"status": "rendering", "error": None}
        )
    return RenderContentResponse(
        render=_render_model(updated_render, job),
        job=Job.model_validate(job),
    )


@router.get(
    "/content/{content_id}/renders",
    response_model=RenderListResponse,
    summary="List renders for a content item",
)
async def list_renders(
    content_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> RenderListResponse:
    async with pool.connection() as conn:
        row = await recreation_repo.get_content_row(conn, user.id, content_id)
        if row is None:
            raise _not_found()
        renders = await recreation_repo.list_renders(conn, user.id, content_id)
        items = await _attach_render_jobs(conn, user.id, renders)
    return RenderListResponse(items=items, total=len(items))


@router.post(
    "/renders/{render_id}/retry",
    response_model=RenderRetryResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a failed render again",
)
async def retry_render(
    render_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> RenderRetryResponse:
    async with pool.connection() as conn:
        render = await recreation_repo.get_render(conn, user.id, render_id)
        if render is None:
            raise _render_not_found()
        if render["status"] not in ("failed", "canceled"):
            raise APIError(
                status_code=409,
                code="render_not_failed",
                message="Only failed renders can be retried.",
            )
        if request.app.state.storage is None:
            raise _storage_not_configured()
        content = await recreation_repo.get_content_row(
            conn, user.id, render["content_item_id"]
        )
        if content is None:
            raise _not_found()
        if await recreation_repo.has_active_render(conn, user.id, content["id"]):
            raise APIError(
                status_code=409,
                code="render_in_progress",
                message="A render is already running for this content item.",
            )
        options = dict(render.get("render_options") or {})
        job, _created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=content.get("project_id"),
            kind="render_video",
            payload={
                "content_item_id": str(content["id"]),
                "render_id": str(render_id),
                "preview": bool(options.get("preview")),
            },
            entity_type="render",
            entity_id=render_id,
            dedupe_key=f"render:{render_id}",
        )
        updated = await recreation_repo.update_render_fields(
            conn,
            render_id,
            {
                "status": "queued",
                "progress": 0,
                "error": None,
                "job_id": job["id"],
                "started_at": None,
                "completed_at": None,
                "output_storage_key": None,
                "thumbnail_storage_key": None,
            },
        )
        assert updated is not None
        await recreation_repo.update_content(
            conn, user.id, content["id"], {"status": "rendering", "error": None}
        )
    return RenderRetryResponse(
        render=_render_model(updated, job),
        job=Job.model_validate(job),
    )


async def _render_redirect(
    render_id: UUID,
    user: AuthUser,
    pool: AsyncConnectionPool,
    storage: SupabaseStorage,
    *,
    thumbnail: bool,
) -> RedirectResponse:
    async with pool.connection() as conn:
        render = await recreation_repo.get_render(conn, user.id, render_id)
    if render is None:
        raise _render_not_found()
    key = render.get("thumbnail_storage_key") if thumbnail else render.get("output_storage_key")
    if not key:
        raise APIError(
            status_code=404,
            code="not_found",
            message=(
                "This render has no thumbnail yet."
                if thumbnail
                else "This render has no output video yet."
            ),
        )
    try:
        url = await storage.create_download_url(key, expires_in=300)
    except StorageError as exc:
        raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)


@router.get("/renders/{render_id}/video", summary="Redirect to a short-lived render video URL")
async def render_video(
    render_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> RedirectResponse:
    return await _render_redirect(render_id, user, pool, storage, thumbnail=False)


@router.get(
    "/renders/{render_id}/thumbnail",
    summary="Redirect to a short-lived render thumbnail URL",
)
async def render_thumbnail(
    render_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> RedirectResponse:
    return await _render_redirect(render_id, user, pool, storage, thumbnail=True)
