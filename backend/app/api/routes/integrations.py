from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from psycopg_pool import AsyncConnectionPool

from app.api.deps import get_current_user, get_pool, require_database_pool
from app.core.auth import AuthUser
from app.core.config import Settings
from app.core.errors import APIError
from app.db.repositories import integrations as integrations_repo
from app.db.repositories import jobs as jobs_repo
from app.db.repositories import projects as project_repo
from app.schemas.integration import (
    DriveAuthorizeResponse,
    DriveFolder,
    DriveFolderAddResponse,
    DriveFolderBrowseResponse,
    DriveFolderCreate,
    DriveFolderEntry,
    DriveFolderListResponse,
    IntegrationListResponse,
    IntegrationOut,
)
from app.schemas.job import Job
from app.services import google_drive
from app.services.google_drive import DriveError

logger = logging.getLogger(__name__)

router = APIRouter(tags=["integrations"])


def _drive_not_configured() -> APIError:
    return APIError(
        status_code=503,
        code="drive_not_configured",
        message=(
            "Google Drive is not configured on the backend. Set GOOGLE_OAUTH_CLIENT_ID, "
            "GOOGLE_OAUTH_CLIENT_SECRET and INTEGRATION_ENCRYPTION_KEY."
        ),
    )


async def _build_drive_client(
    pool: AsyncConnectionPool, settings: Settings, user_id: UUID
) -> google_drive.GoogleDriveClient:
    async with pool.connection() as conn:
        row = await integrations_repo.get_integration_with_secret(
            conn, user_id, google_drive.GOOGLE_DRIVE_PROVIDER
        )
    if row is None or row["status"] != "connected":
        raise APIError(
            status_code=409,
            code="drive_not_connected",
            message="Connect Google Drive first.",
        )
    try:
        tokens = google_drive.decrypt_tokens(settings, row["encrypted_payload"])
    except DriveError as exc:
        raise APIError(status_code=409, code="drive_not_connected", message=str(exc)) from exc

    async def persist(new_tokens: dict[str, Any]) -> None:
        payload = google_drive.encrypt_tokens(settings, new_tokens)
        async with pool.connection() as conn:
            await integrations_repo.update_integration_tokens(
                conn,
                user_id,
                google_drive.GOOGLE_DRIVE_PROVIDER,
                expires_at=google_drive.parse_iso_datetime(new_tokens.get("expires_at")),
                encrypted_payload=payload,
            )

    return google_drive.GoogleDriveClient(settings, user_id, tokens, persist)


@router.get("/integrations", response_model=IntegrationListResponse, summary="List integrations")
async def list_integrations(
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> IntegrationListResponse:
    async with pool.connection() as conn:
        rows = await integrations_repo.list_integrations(conn, user.id)
        result = [
            IntegrationOut.model_validate(
                {
                    "provider": row["provider"],
                    "status": row["status"],
                    "account_label": row["account_label"],
                    "scopes": row["scopes"],
                    "connected_at": row["connected_at"],
                    "updated_at": row["updated_at"],
                }
            )
            for row in rows
        ]
    return IntegrationListResponse(items=result)


@router.get(
    "/integrations/google-drive/authorize",
    response_model=DriveAuthorizeResponse,
    summary="Start the Google Drive OAuth flow",
)
async def authorize_google_drive(
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> DriveAuthorizeResponse:
    settings: Settings = request.app.state.settings
    if not settings.drive_configured:
        raise _drive_not_configured()
    try:
        url = google_drive.build_authorize_url(settings, user.id)
    except DriveError as exc:
        raise _drive_not_configured() from exc
    return DriveAuthorizeResponse(authorize_url=url)


@router.get(
    "/integrations/google-drive/callback",
    summary="Google Drive OAuth callback (browser redirect target)",
    include_in_schema=False,
)
async def google_drive_callback(
    request: Request,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    settings: Settings = request.app.state.settings
    frontend = settings.frontend_url.rstrip("/")
    if error or not code or not state:
        return RedirectResponse(f"{frontend}/footage?drive=error", status_code=302)
    pool = get_pool(request)
    if pool is None:
        return RedirectResponse(f"{frontend}/footage?drive=error", status_code=302)
    provider = google_drive.GOOGLE_DRIVE_PROVIDER
    redirect_path = "/footage?drive"
    try:
        state_payload = google_drive.verify_oauth_state_payload(settings, state)
        user_id = state_payload["user_id"]
        provider = state_payload["provider"]
        if provider == google_drive.YOUTUBE_PROVIDER:
            redirect_path = "/insights?youtube"
            scopes = google_drive.YOUTUBE_SCOPES
        elif provider == google_drive.GOOGLE_DRIVE_PROVIDER:
            scopes = google_drive.DRIVE_SCOPES
        else:
            raise google_drive.DriveError("Unknown OAuth provider.")
        token_response = await google_drive.exchange_code(settings, code)
        bundle = google_drive.token_bundle(token_response, default_scopes=scopes)
        userinfo = await google_drive.fetch_userinfo(bundle["access_token"], settings)
        encrypted = google_drive.encrypt_tokens(settings, bundle)
        async with pool.connection() as conn:
            await integrations_repo.upsert_integration_with_secret(
                conn,
                user_id,
                provider,
                account_label=userinfo.get("email"),
                scopes=bundle["scopes"],
                expires_at=google_drive.parse_iso_datetime(bundle["expires_at"]),
                encrypted_payload=encrypted,
                metadata={"name": userinfo.get("name")},
            )
    except Exception as exc:  # noqa: BLE001 - never leak details in the redirect
        logger.warning("Google OAuth callback failed: %s", type(exc).__name__)
        return RedirectResponse(f"{frontend}{redirect_path}=error", status_code=302)
    return RedirectResponse(f"{frontend}{redirect_path}=connected", status_code=302)


@router.delete(
    "/integrations/google-drive",
    response_model=IntegrationOut,
    summary="Disconnect Google Drive and delete stored tokens",
)
async def disconnect_google_drive(
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> IntegrationOut:
    async with pool.connection() as conn:
        row = await integrations_repo.disconnect_integration(
            conn, user.id, google_drive.GOOGLE_DRIVE_PROVIDER
        )
    if row is None:
        raise APIError(status_code=404, code="not_found", message="Google Drive is not connected.")
    return IntegrationOut.model_validate(row)


@router.delete(
    "/integrations/youtube",
    response_model=IntegrationOut,
    summary="Disconnect YouTube and delete stored tokens",
)
async def disconnect_youtube(
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> IntegrationOut:
    async with pool.connection() as conn:
        row = await integrations_repo.disconnect_integration(
            conn, user.id, google_drive.YOUTUBE_PROVIDER
        )
    if row is None:
        raise APIError(status_code=404, code="not_found", message="YouTube is not connected.")
    return IntegrationOut.model_validate(row)


@router.get(
    "/integrations/google-drive/folders",
    response_model=DriveFolderBrowseResponse,
    summary="Browse Google Drive folders",
)
async def browse_drive_folders(
    request: Request,
    parent_id: str = Query(default="root", min_length=1, max_length=200),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> DriveFolderBrowseResponse:
    settings: Settings = request.app.state.settings
    if not settings.drive_configured:
        raise _drive_not_configured()
    client = await _build_drive_client(pool, settings, user.id)
    try:
        folders = await client.list_folders(parent_id)
    except DriveError as exc:
        raise APIError(status_code=502, code="drive_error", message=str(exc)) from exc
    finally:
        await client.close()
    return DriveFolderBrowseResponse(
        parent_id=parent_id,
        items=[DriveFolderEntry(id=folder["id"], name=folder["name"]) for folder in folders],
    )


@router.get(
    "/projects/{project_id}/drive-folders",
    response_model=DriveFolderListResponse,
    summary="List synced Drive folders for a project",
)
async def list_drive_folders(
    project_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> DriveFolderListResponse:
    async with pool.connection() as conn:
        project = await project_repo.get_project(conn, user.id, project_id)
        if project is None:
            raise APIError(status_code=404, code="not_found", message="Project not found.")
        rows = await integrations_repo.list_folders(conn, user.id, project_id)
    return DriveFolderListResponse(items=[DriveFolder.model_validate(row) for row in rows])


@router.post(
    "/projects/{project_id}/drive-folders",
    response_model=DriveFolderAddResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a Drive folder to a project and start syncing it",
)
async def add_drive_folder(
    project_id: UUID,
    payload: DriveFolderCreate,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> DriveFolderAddResponse:
    settings: Settings = request.app.state.settings
    if not settings.drive_configured:
        raise _drive_not_configured()
    async with pool.connection() as conn:
        project = await project_repo.get_project(conn, user.id, project_id)
        if project is None:
            raise APIError(status_code=404, code="not_found", message="Project not found.")
        integration = await integrations_repo.get_integration(
            conn, user.id, google_drive.GOOGLE_DRIVE_PROVIDER
        )
        if integration is None or integration["status"] != "connected":
            raise APIError(
                status_code=409,
                code="drive_not_connected",
                message="Connect Google Drive first.",
            )
        folder = await integrations_repo.upsert_folder(
            conn,
            user.id,
            project_id,
            provider_folder_id=payload.folder_id,
            name=payload.name,
            path=payload.path,
        )
        job, _created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=project_id,
            kind="sync_drive_folder",
            payload={"folder_id": str(folder["id"])},
            entity_type="drive_folder",
            entity_id=folder["id"],
            dedupe_key=f"folder:{folder['id']}:sync",
        )
    return DriveFolderAddResponse(
        folder=DriveFolder.model_validate(folder), job=Job.model_validate(job)
    )


@router.post(
    "/drive-folders/{folder_id}/sync",
    response_model=Job,
    summary="Sync a Drive folder again (no duplicates)",
)
async def sync_drive_folder(
    folder_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Job:
    async with pool.connection() as conn:
        folder = await integrations_repo.get_folder(conn, user.id, folder_id)
        if folder is None:
            raise APIError(status_code=404, code="not_found", message="Drive folder not found.")
        job, _created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=folder["project_id"],
            kind="sync_drive_folder",
            payload={"folder_id": str(folder_id)},
            entity_type="drive_folder",
            entity_id=folder_id,
            dedupe_key=f"folder:{folder_id}:sync",
        )
    return Job.model_validate(job)


@router.delete(
    "/drive-folders/{folder_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Stop syncing a Drive folder",
)
async def delete_drive_folder(
    folder_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> Response:
    async with pool.connection() as conn:
        deleted = await integrations_repo.delete_folder(conn, user.id, folder_id)
    if not deleted:
        raise APIError(status_code=404, code="not_found", message="Drive folder not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
