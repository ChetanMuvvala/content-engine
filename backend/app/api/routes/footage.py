from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from psycopg_pool import AsyncConnectionPool

from app.api.deps import (
    get_current_user,
    get_embeddings,
    get_storage,
    require_database_pool,
    require_storage,
)
from app.core.auth import AuthUser
from app.core.config import Settings
from app.core.errors import APIError
from app.db.repositories import clips as clips_repo
from app.db.repositories import footage as footage_repo
from app.db.repositories import style_edits as style_edits_repo
from app.db.repositories import style_previews as style_previews_repo
from app.db.repositories import jobs as jobs_repo
from app.db.repositories import projects as project_repo
from app.schemas.cleanup import (
    CleanupApplyRequest,
    CleanupApplyResponse,
    CleanupPlan,
)
from app.schemas.footage import (
    CompleteUploadResponse,
    FootageAsset,
    FootageListResponse,
    FootageOrientation,
    FootageScene,
    FootageStatus,
    FootageUpdate,
    ScenesResponse,
    SearchResponse,
    SearchResultItem,
    TranscriptResponse,
    TranscriptSegment,
    UploadRequest,
    UploadResponse,
    UploadTarget,
)
from app.schemas.job import Job
from app.services import cleanup as cleanup_service
from app.services.embeddings import EmbeddingService, EmbeddingsUnavailable
from app.services.storage import StorageError, SupabaseStorage

logger = logging.getLogger(__name__)

router = APIRouter(tags=["footage"])


def _not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Footage asset not found.")


def _project_not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Project not found.")


def _safe_filename(filename: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "video"
    if len(cleaned) > 120:
        stem, dot, extension = cleaned.rpartition(".")
        if dot:
            cleaned = f"{stem[:100]}.{extension[:10]}"
        else:
            cleaned = cleaned[:120]
    return cleaned


async def _attach_jobs(
    conn: object, user_id: UUID, rows: list[dict]
) -> list[FootageAsset]:
    jobs_map = await jobs_repo.latest_jobs_for_entities(
        conn, user_id, entity_type="footage", entity_ids=[row["id"] for row in rows]  # type: ignore[arg-type]
    )
    assets: list[FootageAsset] = []
    for row in rows:
        job = jobs_map.get(row["id"])
        payload = dict(row)
        if job is not None:
            payload["job"] = {
                "id": job["id"],
                "kind": job["kind"],
                "status": job["status"],
                "progress": job["progress"],
                "error": job["error"],
            }
        assets.append(FootageAsset.model_validate(payload))
    return assets


@router.get("/footage", response_model=FootageListResponse, summary="List footage")
async def list_footage(
    project_id: UUID | None = Query(default=None),
    status_filter: FootageStatus | None = Query(default=None, alias="status"),
    category: str | None = Query(default=None, max_length=60),
    orientation: FootageOrientation | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> FootageListResponse:
    async with pool.connection() as conn:
        rows, total = await footage_repo.list_assets(
            conn,
            user.id,
            project_id=project_id,
            status=status_filter.value if status_filter else None,
            category=category,
            orientation=orientation.value if orientation else None,
            q=q,
            limit=limit,
            offset=offset,
        )
        items = await _attach_jobs(conn, user.id, rows)
    return FootageListResponse(items=items, total=total)


@router.get("/footage/search", response_model=SearchResponse, summary="Semantic footage search")
async def search_footage(
    request: Request,
    q: str = Query(min_length=1, max_length=500),
    project_id: UUID | None = Query(default=None),
    category: str | None = Query(default=None, max_length=60),
    orientation: FootageOrientation | None = Query(default=None),
    min_duration: float | None = Query(default=None, ge=0),
    max_duration: float | None = Query(default=None, ge=0),
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    embeddings: EmbeddingService = Depends(get_embeddings),
) -> SearchResponse:
    settings: Settings = request.app.state.settings
    if not settings.embeddings_enabled:
        raise APIError(
            status_code=503,
            code="search_unavailable",
            message="Semantic search is disabled on the backend (EMBEDDINGS_ENABLED=false).",
        )
    try:
        query_vector = await anyio.to_thread.run_sync(embeddings.embed_query, q)
    except EmbeddingsUnavailable as exc:
        raise APIError(
            status_code=503,
            code="search_unavailable",
            message=str(exc),
        ) from exc

    async with pool.connection() as conn:
        rows, total = await footage_repo.search_assets(
            conn,
            user.id,
            query_embedding=query_vector,
            project_id=project_id,
            category=category,
            orientation=orientation.value if orientation else None,
            min_duration=min_duration,
            max_duration=max_duration,
            limit=limit,
            offset=offset,
        )
    items = [
        SearchResultItem.model_validate({**row, "similarity": round(float(row["similarity"]), 4)})
        for row in rows
    ]
    return SearchResponse(query=q, semantic=True, items=items, total=total)


@router.post(
    "/projects/{project_id}/uploads",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a footage upload (presigned storage URL)",
)
async def create_upload(
    project_id: UUID,
    payload: UploadRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> UploadResponse:
    settings: Settings = request.app.state.settings
    if payload.size_bytes > settings.max_upload_bytes:
        limit_gb = settings.max_upload_bytes / (1024 * 1024 * 1024)
        raise APIError(
            status_code=413,
            code="file_too_large",
            message=f"Files must be {limit_gb:g} GB or smaller.",
        )

    async with pool.connection() as conn:
        project = await project_repo.get_project(conn, user.id, project_id)
        if project is None:
            raise _project_not_found()
        asset = await footage_repo.create_upload_asset(
            conn,
            user.id,
            project_id,
            filename=payload.filename,
            mime_type=payload.mime_type,
            size_bytes=payload.size_bytes,
        )
        storage_key = f"projects/{project_id}/originals/{asset['id']}/{_safe_filename(payload.filename)}"
        try:
            target = await storage.create_upload_url(storage_key)
        except StorageError as exc:
            await footage_repo.delete_asset(conn, user.id, asset["id"])
            raise APIError(
                status_code=503,
                code="storage_unavailable",
                message=str(exc),
            ) from exc
        asset = await footage_repo.update_asset(
            conn, user.id, asset["id"], {"original_storage_key": storage_key}
        )
    assert asset is not None
    return UploadResponse(
        asset=FootageAsset.model_validate(asset),
        upload=UploadTarget(
            url=target["url"],
            method=target["method"],
            headers=target.get("headers") or {},
            expires_in_seconds=settings.upload_url_expiry_seconds,
            storage_key=storage_key,
        ),
    )


@router.post(
    "/footage/{footage_id}/complete",
    response_model=CompleteUploadResponse,
    summary="Complete an upload and queue processing",
)
async def complete_upload(
    footage_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> CompleteUploadResponse:
    settings: Settings = request.app.state.settings
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
        if asset is None:
            raise _not_found()
        if asset["source_type"] != "upload" or not asset.get("original_storage_key"):
            raise APIError(
                status_code=409,
                code="not_an_upload",
                message="This footage asset is not a finished upload.",
            )
        if asset["status"] in ("processing", "ready"):
            jobs_map = await jobs_repo.latest_jobs_for_entities(
                conn, user.id, entity_type="footage", entity_ids=[footage_id]
            )
            job = jobs_map.get(footage_id)
            return CompleteUploadResponse(
                asset=FootageAsset.model_validate({**asset, "job": job} if job else asset),
                job=Job.model_validate(job) if job else None,
            )

        try:
            info = await storage.stat(asset["original_storage_key"])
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
        if size is not None and size != asset.get("size_bytes"):
            asset = await footage_repo.update_asset(conn, user.id, footage_id, {"size_bytes": size})
            assert asset is not None
        job, _created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=asset["project_id"],
            kind="ingest_footage",
            payload={"footage_id": str(footage_id)},
            entity_type="footage",
            entity_id=footage_id,
            dedupe_key=f"footage:{footage_id}:ingest",
        )
        updated = await footage_repo.update_asset(
            conn,
            user.id,
            footage_id,
            {"status": "pending", "processing_error": None},
        )
        assert updated is not None
    return CompleteUploadResponse(
        asset=FootageAsset.model_validate({**updated, "job": job}),
        job=Job.model_validate(job),
    )


@router.get("/footage/{footage_id}", response_model=FootageAsset, summary="Get one footage asset")
async def get_footage(
    footage_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> FootageAsset:
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
        if asset is None:
            raise _not_found()
        jobs_map = await jobs_repo.latest_jobs_for_entities(
            conn, user.id, entity_type="footage", entity_ids=[footage_id]
        )
    job = jobs_map.get(footage_id)
    return FootageAsset.model_validate({**asset, "job": job} if job else asset)


@router.patch("/footage/{footage_id}", response_model=FootageAsset, summary="Update footage details")
async def update_footage(
    footage_id: UUID,
    payload: FootageUpdate,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> FootageAsset:
    if not payload.has_changes():
        raise APIError(
            status_code=422,
            code="validation_error",
            message="Provide at least one field to update.",
        )
    async with pool.connection() as conn:
        updated = await footage_repo.update_asset_metadata(conn, user.id, footage_id, payload)
    if updated is None:
        raise _not_found()
    return FootageAsset.model_validate(updated)


@router.delete(
    "/footage/{footage_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete footage and its stored files",
)
async def delete_footage(
    footage_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage | None = Depends(get_storage),
) -> Response:
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
        if asset is None:
            raise _not_found()
        scenes = await footage_repo.list_scenes(conn, user.id, footage_id)
        previews = await style_previews_repo.list_for_footage(conn, user.id, footage_id)
        edits = await style_edits_repo.list_for_footage(conn, user.id, footage_id)
        keys = [
            asset.get("original_storage_key"),
            asset.get("proxy_storage_key"),
            asset.get("thumbnail_storage_key"),
            *[scene.get("thumbnail_storage_key") for scene in scenes],
            *[preview.get("storage_key") for preview in previews],
            *[edit.get("storage_key") for edit in edits],
        ]
        await jobs_repo.cancel_queued_jobs_for_entity(
            conn, user.id, entity_type="footage", entity_id=footage_id
        )
        deleted = await footage_repo.delete_asset(conn, user.id, footage_id)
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


@router.post(
    "/footage/{footage_id}/reprocess",
    response_model=CompleteUploadResponse,
    summary="Queue processing again for a footage asset",
)
async def reprocess_footage(
    footage_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> CompleteUploadResponse:
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
        if asset is None:
            raise _not_found()
        if asset["source_type"] == "upload":
            key = asset.get("original_storage_key")
            if not key:
                raise APIError(
                    status_code=409,
                    code="upload_missing",
                    message="The original file is missing. Upload the video again.",
                )
            try:
                info = await storage.stat(key)
            except StorageError as exc:
                raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
            if info is None:
                raise APIError(
                    status_code=409,
                    code="upload_missing",
                    message="The original file is missing from storage. Upload the video again.",
                )
        job, created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=asset["project_id"],
            kind="ingest_footage",
            payload={"footage_id": str(footage_id)},
            entity_type="footage",
            entity_id=footage_id,
            dedupe_key=f"footage:{footage_id}:ingest",
        )
        if created:
            await footage_repo.update_asset(
                conn, user.id, footage_id, {"status": "pending", "processing_error": None}
            )
        updated = await footage_repo.get_asset(conn, user.id, footage_id)
    assert updated is not None
    return CompleteUploadResponse(
        asset=FootageAsset.model_validate({**updated, "job": job}),
        job=Job.model_validate(job),
    )


@router.get("/footage/{footage_id}/scenes", response_model=ScenesResponse, summary="List scenes")
async def get_scenes(
    footage_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> ScenesResponse:
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
        if asset is None:
            raise _not_found()
        scenes = await footage_repo.list_scenes(conn, user.id, footage_id)
    return ScenesResponse(
        items=[FootageScene.model_validate(scene) for scene in scenes], total=len(scenes)
    )


@router.get(
    "/footage/{footage_id}/transcript",
    response_model=TranscriptResponse,
    summary="Get the transcript with word timestamps",
)
async def get_transcript(
    footage_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> TranscriptResponse:
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
        if asset is None:
            raise _not_found()
        segments = await footage_repo.list_segments(conn, user.id, footage_id)
    return TranscriptResponse(
        footage_id=footage_id,
        language=asset.get("language"),
        text=asset.get("transcript_text"),
        items=[TranscriptSegment.model_validate(segment) for segment in segments],
        total=len(segments),
    )


@router.post(
    "/footage/{footage_id}/cleanup/plan",
    response_model=CleanupPlan,
    summary="Build a reviewable cleanup plan for a talking-head clip",
)
async def cleanup_plan(
    footage_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> CleanupPlan:
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
        if asset is None:
            raise _not_found()
        if asset["status"] != "ready":
            raise APIError(
                status_code=409,
                code="footage_not_ready",
                message="Wait until the video is ready before you plan cleanup.",
            )
        segments = await footage_repo.list_segments(conn, user.id, footage_id)
    words: list[dict] = []
    for segment in segments:
        segment_words = segment.get("words") or []
        if isinstance(segment_words, list):
            words.extend(word for word in segment_words if isinstance(word, dict))
    return cleanup_service.build_cleanup_plan(
        footage_id,
        float(asset.get("duration_seconds") or 0.0),
        words,
    )


@router.post(
    "/footage/{footage_id}/cleanup",
    response_model=CleanupApplyResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Apply the approved cuts and audio fix to a new cleaned clip",
)
async def apply_cleanup(
    footage_id: UUID,
    body: CleanupApplyRequest,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> CleanupApplyResponse:
    async with pool.connection() as conn:
        source = await footage_repo.get_asset(conn, user.id, footage_id)
        if source is None:
            raise _not_found()
        if source["status"] != "ready":
            raise APIError(
                status_code=409,
                code="footage_not_ready",
                message="Wait until the video is ready before you clean it.",
            )
        duration = float(source.get("duration_seconds") or 0.0)
        if duration <= 0:
            raise APIError(
                status_code=409,
                code="footage_not_ready",
                message="The video has no duration yet.",
            )
        try:
            normalized = cleanup_service.normalize_cut_ranges(body.cuts, duration)
        except ValueError as exc:
            raise APIError(
                status_code=422, code="validation_error", message=str(exc)
            ) from exc
        if not normalized and not body.audio.has_action():
            raise APIError(
                status_code=422,
                code="validation_error",
                message="Choose at least one cut or one audio fix.",
            )

        key = source.get("original_storage_key")
        if source["source_type"] != "google_drive":
            if not key:
                raise APIError(
                    status_code=409,
                    code="upload_missing",
                    message="The original file is missing. Upload the video again.",
                )
            try:
                info = await storage.stat(key)
            except StorageError as exc:
                raise APIError(
                    status_code=503, code="storage_unavailable", message=str(exc)
                ) from exc
            if info is None:
                raise APIError(
                    status_code=409,
                    code="upload_missing",
                    message="The original file is missing from storage. Upload the video again.",
                )

        output_id = uuid4()
        project_id = source["project_id"]
        storage_key = f"projects/{project_id}/cleanup/{output_id}.mp4"
        cuts_payload = [cut.model_dump() for cut in normalized]
        removed_seconds = round(
            sum(cut.end_seconds - cut.start_seconds for cut in normalized), 3
        )
        metadata = {
            "cleanup_source_footage_id": str(source["id"]),
            "cleanup_cuts": cuts_payload,
            "cleanup_audio": body.audio.model_dump(),
            "cleanup_applied_at": datetime.now(timezone.utc).isoformat(),
        }
        source_name = source.get("title") or source.get("filename") or "Video"
        stem = re.sub(r"\.[A-Za-z0-9]+$", "", source.get("filename") or "video")
        filename = f"{(stem[:100] or 'video')}-clean.mp4"
        title = f"{source_name} (clean)"[:300]

        asset = await clips_repo.create_clip_asset(
            conn,
            user_id=user.id,
            project_id=project_id,
            parent_footage_id=source["id"],
            filename=filename,
            title=title,
            description=source.get("description"),
            size_bytes=0,
            original_storage_key=storage_key,
            transcript_text=None,
            tags=["cleaned"],
            metadata=metadata,
            asset_id=output_id,
            status="processing",
        )
        job, _ = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=project_id,
            kind="cleanup_footage",
            payload={
                "footage_id": str(output_id),
                "source_footage_id": str(source["id"]),
                "cuts": cuts_payload,
                "audio": body.audio.model_dump(),
            },
            entity_type="footage",
            entity_id=output_id,
            dedupe_key=f"footage:{output_id}:cleanup",
        )
        brief = {
            "id": job["id"],
            "kind": job["kind"],
            "status": job["status"],
            "progress": job["progress"],
            "error": job["error"],
        }
    return CleanupApplyResponse(
        asset=FootageAsset.model_validate({**asset, "job": brief}),
        job=Job.model_validate(job),
        removed_seconds=removed_seconds,
        cuts_applied=len(normalized),
    )


@router.get("/footage/{footage_id}/thumbnail", summary="Redirect to a short-lived thumbnail URL")
async def footage_thumbnail(
    footage_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> RedirectResponse:
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
    if asset is None:
        raise _not_found()
    key = asset.get("thumbnail_storage_key")
    if not key:
        raise APIError(status_code=404, code="not_found", message="This footage has no thumbnail yet.")
    try:
        url = await storage.create_download_url(key, expires_in=300)
    except StorageError as exc:
        raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)


@router.get("/footage/{footage_id}/proxy", summary="Redirect to a short-lived preview URL")
async def footage_proxy(
    footage_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> RedirectResponse:
    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, footage_id)
    if asset is None:
        raise _not_found()
    key = asset.get("proxy_storage_key")
    if not key:
        raise APIError(
            status_code=404, code="not_found", message="This footage has no preview video yet."
        )
    try:
        url = await storage.create_download_url(key, expires_in=300)
    except StorageError as exc:
        raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
