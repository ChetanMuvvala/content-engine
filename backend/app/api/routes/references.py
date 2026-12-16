from __future__ import annotations

import logging
import re
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from psycopg_pool import AsyncConnectionPool

from app.api.deps import (
    get_current_user,
    get_storage,
    require_database_pool,
    require_storage,
)
from app.core.auth import AuthUser
from app.core.config import Settings
from app.core.errors import APIError
from app.db.repositories import jobs as jobs_repo
from app.db.repositories import projects as project_repo
from app.db.repositories import references as references_repo
from app.schemas.job import Job
from app.schemas.references import (
    AnalyzeReferenceResponse,
    BlueprintUpdate,
    CompleteReferenceUploadResponse,
    EditBlueprint,
    ReferenceListResponse,
    ReferenceUploadRequest,
    ReferenceUploadResponse,
    ReferenceVideo,
)
from app.services.storage import StorageError, SupabaseStorage

logger = logging.getLogger(__name__)

router = APIRouter(tags=["references"])


def _not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Reference video not found.")


def _project_not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Project not found.")


def _blueprint_not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Blueprint not found.")


def _safe_filename(filename: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "reference"
    if len(cleaned) > 120:
        stem, dot, extension = cleaned.rpartition(".")
        if dot:
            cleaned = f"{stem[:100]}.{extension[:10]}"
        else:
            cleaned = cleaned[:120]
    return cleaned


def _job_brief(job: dict) -> dict:
    return {
        "id": job["id"],
        "kind": job["kind"],
        "status": job["status"],
        "progress": job["progress"],
        "error": job["error"],
    }


async def _attach_reference_jobs(
    conn: object, user_id: UUID, rows: list[dict]
) -> list[ReferenceVideo]:
    jobs_map = await jobs_repo.latest_jobs_for_entities(
        conn,
        user_id,
        entity_type="reference_video",
        entity_ids=[row["id"] for row in rows],  # type: ignore[arg-type]
    )
    items: list[ReferenceVideo] = []
    for row in rows:
        job = jobs_map.get(row["id"])
        payload = dict(row)
        if job is not None:
            payload["job"] = _job_brief(job)
        items.append(ReferenceVideo.model_validate(payload))
    return items


def _reference_with_job(row: dict, job: dict | None) -> ReferenceVideo:
    payload = dict(row)
    if job is not None:
        payload["job"] = _job_brief(job)
    return ReferenceVideo.model_validate(payload)


@router.post(
    "/references/uploads",
    response_model=ReferenceUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a reference video upload (signed storage URL)",
)
async def create_reference_upload(
    payload: ReferenceUploadRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> ReferenceUploadResponse:
    settings: Settings = request.app.state.settings
    if payload.size_bytes > settings.max_upload_bytes:
        limit_gb = settings.max_upload_bytes / (1024 * 1024 * 1024)
        raise APIError(
            status_code=413,
            code="file_too_large",
            message=f"Files must be {limit_gb:g} GB or smaller.",
        )
    async with pool.connection() as conn:
        project = await project_repo.get_project(conn, user.id, payload.project_id)
        if project is None:
            raise _project_not_found()
        reference = await references_repo.create_upload_reference(
            conn,
            user.id,
            payload.project_id,
            filename=payload.filename,
            title=payload.title,
            mime_type=payload.mime_type,
            size_bytes=payload.size_bytes,
        )
        storage_key = (
            f"projects/{payload.project_id}/references/{reference['id']}/original/"
            f"{_safe_filename(payload.filename)}"
        )
        try:
            target = await storage.create_upload_url(storage_key)
        except StorageError as exc:
            await references_repo.delete_reference(conn, user.id, reference["id"])
            raise APIError(
                status_code=503,
                code="storage_unavailable",
                message=str(exc),
            ) from exc
        updated = await references_repo.update_reference(
            conn, user.id, reference["id"], {"original_storage_key": storage_key}
        )
        assert updated is not None
        reference = await references_repo.get_reference(conn, user.id, updated["id"])
        assert reference is not None
    return ReferenceUploadResponse(
        reference=ReferenceVideo.model_validate(reference),
        upload={
            "url": target["url"],
            "method": target["method"],
            "headers": target.get("headers") or {},
            "expires_in_seconds": settings.upload_url_expiry_seconds,
            "storage_key": storage_key,
        },
    )


@router.post(
    "/references/{reference_id}/complete",
    response_model=CompleteReferenceUploadResponse,
    summary="Confirm a reference upload",
)
async def complete_reference_upload(
    reference_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> CompleteReferenceUploadResponse:
    settings: Settings = request.app.state.settings
    async with pool.connection() as conn:
        reference = await references_repo.get_reference_row(conn, user.id, reference_id)
        if reference is None:
            raise _not_found()
        key = reference.get("original_storage_key")
        if reference["storage_location"] != "supabase" or not key:
            raise APIError(
                status_code=409,
                code="not_an_upload",
                message="This reference video is not a finished upload.",
            )
        if reference["analysis_status"] in ("processing", "ready"):
            full = await references_repo.get_reference(conn, user.id, reference_id)
            assert full is not None
            jobs_map = await jobs_repo.latest_jobs_for_entities(
                conn, user.id, entity_type="reference_video", entity_ids=[reference_id]
            )
            return CompleteReferenceUploadResponse(
                reference=_reference_with_job(full, jobs_map.get(reference_id))
            )
        try:
            info = await storage.stat(key)
        except StorageError as exc:
            raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
        if info is None:
            raise APIError(
                status_code=409,
                code="upload_missing",
                message="The uploaded file was not found in storage. Upload it again.",
            )
        size = info.get("size")
        if size is not None and size <= 0:
            raise APIError(
                status_code=400, code="empty_file", message="The uploaded file is empty."
            )
        if size is not None and size > settings.max_upload_bytes:
            raise APIError(
                status_code=413,
                code="file_too_large",
                message="The uploaded file is larger than the upload size limit.",
            )
        if size is not None and size != reference.get("size_bytes"):
            await references_repo.update_reference(
                conn, user.id, reference_id, {"size_bytes": size}
            )
        full = await references_repo.get_reference(conn, user.id, reference_id)
        assert full is not None
        jobs_map = await jobs_repo.latest_jobs_for_entities(
            conn, user.id, entity_type="reference_video", entity_ids=[reference_id]
        )
    return CompleteReferenceUploadResponse(
        reference=_reference_with_job(full, jobs_map.get(reference_id))
    )


@router.post(
    "/references/{reference_id}/analyze",
    response_model=AnalyzeReferenceResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue cut, frame, caption and audio analysis for a reference video",
)
async def analyze_reference(
    reference_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> AnalyzeReferenceResponse:
    settings: Settings = request.app.state.settings
    async with pool.connection() as conn:
        reference = await references_repo.get_reference_row(conn, user.id, reference_id)
        if reference is None:
            raise _not_found()
        if not reference.get("original_storage_key"):
            raise APIError(
                status_code=409,
                code="upload_missing",
                message="This reference video has no uploaded file. Upload it again.",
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
        if not settings.ai_configured:
            raise APIError(
                status_code=503,
                code="ai_not_configured",
                message="Reference analysis needs Gemini. Set GEMINI_API_KEY on the backend.",
            )
        job, created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=reference["project_id"],
            kind="analyze_reference",
            payload={"reference_video_id": str(reference_id)},
            entity_type="reference_video",
            entity_id=reference_id,
            dedupe_key=f"reference:{reference_id}:analyze",
        )
        if created:
            await references_repo.update_reference(
                conn,
                user.id,
                reference_id,
                {"analysis_status": "pending", "analysis_error": None},
            )
    return AnalyzeReferenceResponse(reference_video_id=reference_id, job=Job.model_validate(job))


@router.get("/references", response_model=ReferenceListResponse, summary="List reference videos")
async def list_references(
    project_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ReferenceListResponse:
    async with pool.connection() as conn:
        rows, total = await references_repo.list_references(
            conn, user.id, project_id=project_id, limit=limit, offset=offset
        )
        items = await _attach_reference_jobs(conn, user.id, rows)
    return ReferenceListResponse(items=items, total=total)


@router.get(
    "/references/{reference_id}",
    response_model=ReferenceVideo,
    summary="Get one reference video",
)
async def get_reference(
    reference_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ReferenceVideo:
    async with pool.connection() as conn:
        reference = await references_repo.get_reference(conn, user.id, reference_id)
        if reference is None:
            raise _not_found()
        jobs_map = await jobs_repo.latest_jobs_for_entities(
            conn, user.id, entity_type="reference_video", entity_ids=[reference_id]
        )
    return _reference_with_job(reference, jobs_map.get(reference_id))


@router.delete(
    "/references/{reference_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a reference video, its blueprints and stored files",
)
async def delete_reference(
    reference_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage | None = Depends(get_storage),
) -> Response:
    async with pool.connection() as conn:
        reference = await references_repo.get_reference_row(conn, user.id, reference_id)
        if reference is None:
            raise _not_found()
        keys = [
            reference.get("original_storage_key"),
            reference.get("proxy_storage_key"),
            reference.get("thumbnail_storage_key"),
        ]
        await jobs_repo.cancel_queued_jobs_for_entity(
            conn, user.id, entity_type="reference_video", entity_id=reference_id
        )
        deleted = await references_repo.delete_reference(conn, user.id, reference_id)
    if deleted is None:
        raise _not_found()
    if storage is not None:
        for key in keys:
            if not key:
                continue
            try:
                await storage.delete(key)
            except StorageError as exc:
                logger.warning("could not delete stored object %s: %s", key, exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/references/{reference_id}/blueprint",
    response_model=EditBlueprint,
    summary="Get the latest (or a versioned) editing blueprint for a reference video",
)
async def get_reference_blueprint(
    reference_id: UUID,
    version: int | None = Query(default=None, ge=1),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> EditBlueprint:
    async with pool.connection() as conn:
        reference = await references_repo.get_reference_row(conn, user.id, reference_id)
        if reference is None:
            raise _not_found()
        blueprint = await references_repo.get_latest_blueprint(
            conn, user.id, reference_id, version=version
        )
    if blueprint is None:
        raise APIError(
            status_code=404,
            code="blueprint_not_ready",
            message="This reference video has no blueprint yet. Run analysis first.",
        )
    return EditBlueprint.model_validate(blueprint)


@router.patch(
    "/blueprints/{blueprint_id}",
    response_model=EditBlueprint,
    summary="Rename a blueprint or mark it as a template",
)
async def update_blueprint(
    blueprint_id: UUID,
    payload: BlueprintUpdate,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> EditBlueprint:
    if not payload.has_changes():
        raise APIError(
            status_code=422,
            code="validation_error",
            message="Provide at least one field to update.",
        )
    fields: dict[str, object] = {}
    if "name" in payload.model_fields_set:
        fields["name"] = payload.name
    if "is_template" in payload.model_fields_set:
        fields["is_template"] = payload.is_template
    async with pool.connection() as conn:
        updated = await references_repo.update_blueprint(conn, user.id, blueprint_id, fields)
    if updated is None:
        raise _blueprint_not_found()
    return EditBlueprint.model_validate(updated)


@router.get(
    "/references/{reference_id}/thumbnail",
    summary="Redirect to a short-lived reference thumbnail URL",
)
async def reference_thumbnail(
    reference_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> RedirectResponse:
    async with pool.connection() as conn:
        reference = await references_repo.get_reference_row(conn, user.id, reference_id)
    if reference is None:
        raise _not_found()
    key = reference.get("thumbnail_storage_key")
    if not key:
        raise APIError(
            status_code=404, code="not_found", message="This reference video has no thumbnail yet."
        )
    try:
        url = await storage.create_download_url(key, expires_in=300)
    except StorageError as exc:
        raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)


@router.get(
    "/references/{reference_id}/proxy",
    summary="Redirect to a short-lived reference preview URL",
)
async def reference_proxy(
    reference_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> RedirectResponse:
    async with pool.connection() as conn:
        reference = await references_repo.get_reference_row(conn, user.id, reference_id)
    if reference is None:
        raise _not_found()
    key = reference.get("proxy_storage_key")
    if not key:
        raise APIError(
            status_code=404,
            code="not_found",
            message="This reference video has no preview video yet.",
        )
    try:
        url = await storage.create_download_url(key, expires_in=300)
    except StorageError as exc:
        raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
