from __future__ import annotations

import logging
import re
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response, status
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
from app.db.repositories import brand as brand_repo
from app.db.repositories import projects as project_repo
from app.schemas.brand import (
    SECTION_FIELDS,
    BrandAsset,
    BrandAssetListResponse,
    BrandAssetUploadRequest,
    BrandAssetUploadResponse,
    BrandKit,
    BrandKitCreate,
    BrandKitListResponse,
    BrandKitUpdate,
    BrandOverlaySlot,
    BrandIntroOutro,
)
from app.services.storage import StorageError, SupabaseStorage

logger = logging.getLogger(__name__)

router = APIRouter(tags=["brand"])

IMAGE_EXTENSIONS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
VIDEO_EXTENSIONS = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".m4v": "video/x-m4v"}
SLOT_KINDS = {"logo": "logo", "watermark": "watermark"}


def _not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Brand kit not found.")


def _asset_not_found() -> APIError:
    return APIError(status_code=404, code="not_found", message="Brand asset not found.")


def _storage_not_configured() -> APIError:
    return APIError(
        status_code=503,
        code="storage_not_configured",
        message=(
            "Object storage is not configured on the backend. "
            "Set SUPABASE_SECRET_KEY and SUPABASE_STORAGE_BUCKET."
        ),
    )


def _safe_filename(filename: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "asset"
    if len(cleaned) > 120:
        stem, dot, extension = cleaned.rpartition(".")
        if dot:
            cleaned = f"{stem[:100]}.{extension[:10]}"
        else:
            cleaned = cleaned[:120]
    return cleaned


def _asset_model(row: dict) -> BrandAsset:
    return BrandAsset.model_validate(row)


def _kit_model(row: dict, assets: list[dict] | None = None) -> BrandKit:
    payload = dict(row)
    payload["assets"] = [_asset_model(asset) for asset in (assets or [])]
    return BrandKit.model_validate(payload)


def _upload_limits(kind: str, settings: Settings) -> tuple[dict[str, str], int, str]:
    if kind in ("logo", "watermark"):
        return IMAGE_EXTENSIONS, settings.brand_image_max_bytes, "image"
    if kind in ("intro", "outro"):
        return VIDEO_EXTENSIONS, settings.brand_video_max_bytes, "video"
    raise APIError(
        status_code=422,
        code="validation_error",
        message="Choose a logo, watermark, intro or outro file.",
    )


def _validate_asset_request(payload: BrandAssetUploadRequest, settings: Settings) -> tuple[str, str]:
    allowed, max_bytes, category = _upload_limits(payload.kind, settings)
    extension = Path(payload.filename).suffix.lower()
    if extension not in allowed:
        examples = ", ".join(sorted(allowed))
        raise APIError(
            status_code=422,
            code="unsupported_file",
            message=f"Use one of these file types for a {payload.kind}: {examples}.",
        )
    if payload.size_bytes > max_bytes:
        limit_mb = max_bytes / (1024 * 1024)
        raise APIError(
            status_code=413,
            code="file_too_large",
            message=f"This {payload.kind} file must be {limit_mb:g} MB or smaller.",
        )
    resolved_mime = allowed[extension]
    provided = (payload.mime_type or "").strip().lower()
    if provided and not provided.startswith(f"{category}/"):
        raise APIError(
            status_code=422,
            code="unsupported_file",
            message=f"The file type does not match a {payload.kind} file ({category}).",
        )
    return resolved_mime, extension


async def _validate_slot_asset(
    conn: AsyncConnectionPool,
    user_id: UUID,
    kit_id: UUID,
    slot_name: str,
    slot: BrandOverlaySlot | None,
    *,
    expected_kind: str,
) -> None:
    if slot is None or slot.asset_id is None:
        return
    asset = await brand_repo.get_brand_asset(conn, user_id, slot.asset_id)
    if asset is None or asset["brand_kit_id"] != kit_id or asset["kind"] != expected_kind:
        raise APIError(
            status_code=422,
            code="invalid_asset",
            message=f"Choose a {expected_kind} file uploaded to this brand kit for {slot_name}.",
        )


async def _validate_intro_outro(
    conn: AsyncConnectionPool,
    user_id: UUID,
    kit_id: UUID,
    intro_outro: BrandIntroOutro | None,
) -> None:
    if intro_outro is None:
        return
    for field, expected_kind in (
        ("intro_asset_id", "intro"),
        ("outro_asset_id", "outro"),
    ):
        asset_id = getattr(intro_outro, field)
        if asset_id is None:
            continue
        asset = await brand_repo.get_brand_asset(conn, user_id, asset_id)
        if asset is None or asset["brand_kit_id"] != kit_id or asset["kind"] != expected_kind:
            raise APIError(
                status_code=422,
                code="invalid_asset",
                message=f"Choose a {expected_kind} video uploaded to this brand kit.",
            )


@router.get("/brand-kits", response_model=BrandKitListResponse, summary="List brand kits")
async def list_brand_kits(
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> BrandKitListResponse:
    async with pool.connection() as conn:
        rows = await brand_repo.list_brand_kits(conn, user.id)
        assets_by_kit = await brand_repo.list_assets_for_kits(
            conn, user.id, [row["id"] for row in rows]
        )
    items = [_kit_model(row, assets_by_kit.get(row["id"], [])) for row in rows]
    return BrandKitListResponse(items=items, total=len(items))


@router.post(
    "/brand-kits",
    response_model=BrandKit,
    status_code=status.HTTP_201_CREATED,
    summary="Create a brand kit",
)
async def create_brand_kit(
    payload: BrandKitCreate,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> BrandKit:
    async with pool.connection() as conn:
        if payload.project_id is not None:
            project = await project_repo.get_project(conn, user.id, payload.project_id)
            if project is None:
                raise APIError(status_code=404, code="not_found", message="Project not found.")
        sections = {
            field: (
                getattr(payload, field).model_dump(mode="json")
                if getattr(payload, field) is not None
                else {}
            )
            for field in SECTION_FIELDS
        }
        is_default = payload.is_default
        if not is_default and await brand_repo.count_brand_kits(conn, user.id) == 0:
            is_default = True
        row = await brand_repo.create_brand_kit(
            conn,
            user.id,
            name=payload.name,
            project_id=payload.project_id,
            is_default=is_default,
            sections=sections,
        )
        assets = await brand_repo.list_brand_assets(conn, user.id, row["id"])
    return _kit_model(row, assets)


@router.get("/brand-kits/{kit_id}", response_model=BrandKit, summary="Get one brand kit")
async def get_brand_kit(
    kit_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> BrandKit:
    async with pool.connection() as conn:
        row, assets = await brand_repo.get_brand_kit_with_assets(conn, user.id, kit_id)
    if row is None:
        raise _not_found()
    return _kit_model(row, assets)


@router.patch(
    "/brand-kits/{kit_id}",
    response_model=BrandKit,
    summary="Update brand kit settings",
)
async def update_brand_kit(
    kit_id: UUID,
    payload: BrandKitUpdate,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> BrandKit:
    if not payload.has_changes():
        raise APIError(
            status_code=422,
            code="validation_error",
            message="Provide at least one field to update.",
        )
    if payload.name is None and "name" in payload.model_fields_set:
        raise APIError(
            status_code=422,
            code="validation_error",
            message="A brand kit name is required.",
        )
    if payload.is_default is None and "is_default" in payload.model_fields_set:
        raise APIError(
            status_code=422,
            code="validation_error",
            message="is_default must be true or false.",
        )
    async with pool.connection() as conn:
        existing = await brand_repo.get_brand_kit(conn, user.id, kit_id)
        if existing is None:
            raise _not_found()
        await _validate_slot_asset(
            conn, user.id, kit_id, "logo", payload.logo, expected_kind="logo"
        )
        await _validate_slot_asset(
            conn,
            user.id,
            kit_id,
            "watermark",
            payload.watermark,
            expected_kind="watermark",
        )
        await _validate_intro_outro(conn, user.id, kit_id, payload.intro_outro)
        fields: dict = {}
        for field in SECTION_FIELDS:
            if field in payload.model_fields_set and getattr(payload, field) is not None:
                fields[field] = getattr(payload, field).model_dump(mode="json")
        if "name" in payload.model_fields_set and payload.name is not None:
            fields["name"] = payload.name
        if "is_default" in payload.model_fields_set and payload.is_default is not None:
            fields["is_default"] = payload.is_default
        updated = await brand_repo.update_brand_kit(conn, user.id, kit_id, fields)
        assert updated is not None
        assets = await brand_repo.list_brand_assets(conn, user.id, kit_id)
    return _kit_model(updated, assets)


@router.delete(
    "/brand-kits/{kit_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a brand kit, its assets and stored files",
)
async def delete_brand_kit(
    kit_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage | None = Depends(get_storage),
) -> Response:
    async with pool.connection() as conn:
        existing = await brand_repo.get_brand_kit(conn, user.id, kit_id)
        if existing is None:
            raise _not_found()
        assets = await brand_repo.list_brand_assets(conn, user.id, kit_id)
        keys = [asset["storage_key"] for asset in assets if asset.get("storage_key")]
        deleted = await brand_repo.delete_brand_kit(conn, user.id, kit_id)
    if deleted is None:
        raise _not_found()
    if storage is not None:
        for key in keys:
            try:
                await storage.delete(key)
            except StorageError as exc:
                logger.warning("could not delete brand asset %s: %s", key, exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/brand-kits/{kit_id}/assets",
    response_model=BrandAssetListResponse,
    summary="List files uploaded to a brand kit",
)
async def list_brand_assets(
    kit_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> BrandAssetListResponse:
    async with pool.connection() as conn:
        kit = await brand_repo.get_brand_kit(conn, user.id, kit_id)
        if kit is None:
            raise _not_found()
        rows = await brand_repo.list_brand_assets(conn, user.id, kit_id)
    items = [_asset_model(row) for row in rows]
    return BrandAssetListResponse(items=items, total=len(items))


@router.post(
    "/brand-kits/{kit_id}/assets",
    response_model=BrandAssetUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a brand asset upload (signed storage URL)",
)
async def create_brand_asset_upload(
    kit_id: UUID,
    payload: BrandAssetUploadRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> BrandAssetUploadResponse:
    settings: Settings = request.app.state.settings
    resolved_mime, extension = _validate_asset_request(payload, settings)
    safe_name = _safe_filename(payload.filename)
    if not safe_name.lower().endswith(extension):
        safe_name = f"{safe_name}{extension}"
    storage_key = (
        f"brand/{user.id}/{kit_id}/{payload.kind}/{uuid4().hex[:12]}/{safe_name}"
    )
    async with pool.connection() as conn:
        kit = await brand_repo.get_brand_kit(conn, user.id, kit_id)
        if kit is None:
            raise _not_found()
        asset = await brand_repo.create_brand_asset(
            conn,
            user.id,
            kit_id,
            kind=payload.kind,
            name=payload.filename,
            storage_key=storage_key,
            mime_type=resolved_mime,
            size_bytes=payload.size_bytes,
        )
        try:
            target = await storage.create_upload_url(storage_key)
        except StorageError as exc:
            await brand_repo.delete_brand_asset(conn, user.id, kit_id, asset["id"])
            raise APIError(
                status_code=503,
                code="storage_unavailable",
                message=str(exc),
            ) from exc
    return BrandAssetUploadResponse(
        asset=_asset_model(asset),
        upload={
            "url": target["url"],
            "method": target["method"],
            "headers": target.get("headers") or {},
            "expires_in_seconds": settings.upload_url_expiry_seconds,
            "storage_key": storage_key,
        },
    )


@router.post(
    "/brand-kits/{kit_id}/assets/{asset_id}/complete",
    response_model=BrandAsset,
    summary="Confirm a brand asset upload",
)
async def complete_brand_asset_upload(
    kit_id: UUID,
    asset_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> BrandAsset:
    settings: Settings = request.app.state.settings
    async with pool.connection() as conn:
        asset = await brand_repo.get_brand_asset(conn, user.id, asset_id)
        if asset is None or asset["brand_kit_id"] != kit_id:
            raise _asset_not_found()
        if asset["kind"] == "font":
            raise APIError(
                status_code=409,
                code="not_an_upload",
                message="Font uploads are not supported. Use the bundled fonts.",
            )
        try:
            info = await storage.stat(asset["storage_key"])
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
            raise APIError(status_code=400, code="empty_file", message="The uploaded file is empty.")
        _allowed, max_bytes, _category = _upload_limits(asset["kind"], settings)
        if size is not None and size > max_bytes:
            raise APIError(
                status_code=413,
                code="file_too_large",
                message="The uploaded file is larger than the limit for this asset type.",
            )
        fields = {"size_bytes": size if size is not None else asset["size_bytes"]}
        updated = await brand_repo.update_brand_asset(conn, user.id, asset_id, fields)
        assert updated is not None
    return _asset_model(updated)


@router.delete(
    "/brand-kits/{kit_id}/assets/{asset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a brand asset file and clear references to it",
)
async def delete_brand_asset(
    kit_id: UUID,
    asset_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage | None = Depends(get_storage),
) -> Response:
    async with pool.connection() as conn:
        kit = await brand_repo.get_brand_kit(conn, user.id, kit_id)
        if kit is None:
            raise _not_found()
        deleted = await brand_repo.delete_brand_asset(conn, user.id, kit_id, asset_id)
        if deleted is None:
            raise _asset_not_found()
        fields: dict = {}
        for slot_name in ("logo", "watermark"):
            slot = kit.get(slot_name) or {}
            if str(slot.get("asset_id") or "") == str(asset_id):
                fields[slot_name] = {**slot, "asset_id": None, "enabled": False}
        intro_outro = dict(kit.get("intro_outro") or {})
        changed = False
        for field in ("intro_asset_id", "outro_asset_id"):
            if str(intro_outro.get(field) or "") == str(asset_id):
                intro_outro[field] = None
                changed = True
        if changed:
            fields["intro_outro"] = intro_outro
        if fields:
            await brand_repo.update_brand_kit(conn, user.id, kit_id, fields)
        storage_key = deleted.get("storage_key")
    if storage is not None and storage_key:
        try:
            await storage.delete(storage_key)
        except StorageError as exc:
            logger.warning("could not delete brand asset %s: %s", storage_key, exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/brand-assets/{asset_id}/file",
    summary="Redirect to a short-lived brand asset file URL",
)
async def brand_asset_file(
    asset_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> RedirectResponse:
    async with pool.connection() as conn:
        asset = await brand_repo.get_brand_asset(conn, user.id, asset_id)
    if asset is None:
        raise _asset_not_found()
    try:
        url = await storage.create_download_url(asset["storage_key"], expires_in=300)
    except StorageError as exc:
        raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)
