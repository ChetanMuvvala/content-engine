from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import FileResponse, RedirectResponse
from psycopg_pool import AsyncConnectionPool
from pydantic import ValidationError

from app.api.deps import (
    get_current_user,
    require_database_pool,
    require_storage,
)
from app.core.auth import AuthUser
from app.core.errors import APIError
from app.db.repositories import footage as footage_repo
from app.db.repositories import references as references_repo
from app.db.repositories import jobs as jobs_repo
from app.db.repositories import style_edits as style_edits_repo
from app.db.repositories import style_previews as style_previews_repo
from app.db.repositories import style_songs as style_songs_repo
from app.schemas.job import Job
from app.schemas.references import BlueprintDocument
from app.schemas.styles import (
    StyleEdit,
    StyleEditJobResponse,
    StyleEditListResponse,
    StyleEditRequest,
    StyleFamily,
    StyleRecipe,
    StyleListResponse,
    StylePreview,
    StylePreviewJobResponse,
    StylePreviewRequest,
    StyleSong,
    StyleSongCreateRequest,
    StyleSongUploadResponse,
    StyleSongUploadTarget,
)
from app.services import audio_beats, style_recipes
from app.services import styles as styles_service
from app.services.storage import StorageError, SupabaseStorage

router = APIRouter(tags=["styles"])

ALLOWED_SONG_EXTENSIONS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")


def _style_not_found() -> APIError:
    return APIError(
        status_code=404,
        code="style_not_found",
        message="Style not found.",
    )


def _preview_unavailable() -> APIError:
    return APIError(
        status_code=404,
        code="preview_unavailable",
        message="This style has no local reference clip yet.",
    )


@router.get(
    "/styles",
    response_model=StyleListResponse,
    summary="List editing styles and their real preview media",
)
async def list_styles(
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> StyleListResponse:
    del user
    settings = request.app.state.settings
    kit_root = styles_service.resolve_style_kit_dir(settings.style_kit_dir)
    return styles_service.list_styles(kit_root=kit_root)


@router.get(
    "/styles/{style_id}/preview",
    summary="Stream the reference clip for a style",
    response_class=FileResponse,
)
async def style_preview(
    style_id: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
) -> FileResponse:
    del user
    settings = request.app.state.settings
    kit_root = styles_service.resolve_style_kit_dir(settings.style_kit_dir)
    try:
        path = styles_service.reference_video_path(style_id, kit_root=kit_root)
    except styles_service.StyleNotFound as exc:
        raise _style_not_found() from exc
    except styles_service.StylePreviewUnavailable as exc:
        raise _preview_unavailable() from exc
    return FileResponse(
        path,
        media_type="video/mp4",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get(
    "/styles/{style_id}/poster",
    summary="Get the poster frame for a style preview",
    response_class=FileResponse,
)
async def style_poster(
    style_id: str,
    user: AuthUser = Depends(get_current_user),
) -> FileResponse:
    del user
    try:
        path = styles_service.poster_path(style_id)
    except styles_service.StyleNotFound as exc:
        raise _style_not_found() from exc
    except styles_service.StylePreviewUnavailable as exc:
        raise APIError(
            status_code=404,
            code="poster_unavailable",
            message="This style has no poster image yet.",
        ) from exc
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=3600"},
    )


def _preview_model(row: dict[str, Any], job: dict[str, Any] | None = None) -> StylePreview:
    payload = dict(row)
    if job is not None:
        payload["job"] = {
            "id": job["id"],
            "kind": job["kind"],
            "status": job["status"],
            "progress": job["progress"],
            "error": job["error"],
        }
    return StylePreview.model_validate(payload)


def _preview_not_found() -> APIError:
    return APIError(
        status_code=404,
        code="style_preview_not_found",
        message="Style preview not found.",
    )


def _edit_model(row: dict[str, Any], job: dict[str, Any] | None = None) -> StyleEdit:
    payload = dict(row)
    if job is not None:
        payload["job"] = {
            "id": job["id"],
            "kind": job["kind"],
            "status": job["status"],
            "progress": job["progress"],
            "error": job["error"],
        }
    return StyleEdit.model_validate(payload)


def _edit_not_found() -> APIError:
    return APIError(
        status_code=404,
        code="style_edit_not_found",
        message="Style edit not found.",
    )


def _has_valid_words(segments: list[dict[str, Any]]) -> bool:
    for segment in segments:
        words = segment.get("words") or []
        if not isinstance(words, list):
            continue
        for word in words:
            if not isinstance(word, dict):
                continue
            if not str(word.get("word") or "").strip():
                continue
            try:
                start = float(word.get("start"))
                end = float(word.get("end"))
            except (TypeError, ValueError):
                continue
            if end >= start:
                return True
    return False


@router.post(
    "/styles/{style_id}/previews",
    response_model=StylePreviewJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a live style preview on a footage asset",
)
async def create_style_preview(
    style_id: str,
    body: StylePreviewRequest,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> StylePreviewJobResponse:
    try:
        style = styles_service.get_style(style_id)
    except styles_service.StyleNotFound as exc:
        raise _style_not_found() from exc
    if not style.built:
        raise APIError(
            status_code=409,
            code="style_not_built",
            message="Live preview on your video is not built for this style yet.",
        )

    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, body.footage_id)
        if asset is None:
            raise APIError(
                status_code=404,
                code="footage_not_found",
                message="Footage asset not found.",
            )
        if asset["status"] != "ready":
            raise APIError(
                status_code=409,
                code="footage_not_ready",
                message="Wait until the video is ready before you preview a style.",
            )
        if float(asset.get("duration_seconds") or 0.0) < 1.0:
            raise APIError(
                status_code=409,
                code="footage_too_short",
                message="This clip is too short for a style preview. Use a clip over 1 second.",
            )
        is_music_style = style.family == StyleFamily.tof
        if is_music_style:
            if body.song_id is None:
                raise APIError(
                    status_code=409,
                    code="song_required",
                    message=(
                        "Gym Edits and Vlog Edits need a song you own. "
                        "Add a song, then preview this style."
                    ),
                )
            song = await style_songs_repo.get_song(conn, user.id, body.song_id)
            if song is None:
                raise APIError(
                    status_code=404,
                    code="song_not_found",
                    message="Song not found.",
                )
            if song["status"] != "ready" or not song.get("beats"):
                raise APIError(
                    status_code=409,
                    code="song_not_ready",
                    message=(
                        "Wait until the song finishes analyzing before previewing "
                        "this style."
                    ),
                )
        else:
            segments = await footage_repo.list_segments(conn, user.id, body.footage_id)
            if not _has_valid_words(segments):
                raise APIError(
                    status_code=409,
                    code="transcript_required",
                    message=(
                        "This style preview needs word timestamps. Wait for transcription "
                        "to finish, then try again."
                    ),
                )

        existing = await style_previews_repo.get_for_footage(
            conn, user.id, body.footage_id, style_id
        )
        if existing and existing["status"] in ("queued", "processing") and existing["job_id"]:
            existing_job = await jobs_repo.get_job(conn, user.id, existing["job_id"])
            if existing_job and existing_job["status"] in ("queued", "running"):
                return StylePreviewJobResponse(
                    preview=_preview_model(existing, existing_job),
                    job=Job.model_validate(existing_job),
                )

        storage_key = (
            f"projects/{asset['project_id']}/style-previews/"
            f"{body.footage_id}/{style_id}.mp4"
        )
        preview = await style_previews_repo.upsert_queued(
            conn,
            user_id=user.id,
            project_id=asset["project_id"],
            footage_id=body.footage_id,
            style_id=style_id,
            storage_key=storage_key,
        )
        job, _created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=asset["project_id"],
            kind="render_style_preview",
            payload={
                "preview_id": str(preview["id"]),
                "footage_id": str(body.footage_id),
                "style_id": style_id,
                **(
                    {"song_id": str(body.song_id)}
                    if is_music_style and body.song_id is not None
                    else {}
                ),
                "options": body.options,
            },
            entity_type="style_preview",
            entity_id=preview["id"],
            dedupe_key=f"style-preview:{preview['id']}",
            max_attempts=2,
        )
        updated = await style_previews_repo.update_preview_fields(
            conn, preview["id"], {"job_id": job["id"]}
        )
        assert updated is not None
    return StylePreviewJobResponse(
        preview=_preview_model(updated, job),
        job=Job.model_validate(job),
    )


@router.get(
    "/style-previews/{preview_id}",
    response_model=StylePreview,
    summary="Get a style preview and its render status",
)
async def get_style_preview(
    preview_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> StylePreview:
    async with pool.connection() as conn:
        row = await style_previews_repo.get_preview(conn, user.id, preview_id)
        if row is None:
            raise _preview_not_found()
        job = (
            await jobs_repo.get_job(conn, user.id, row["job_id"])
            if row.get("job_id")
            else None
        )
    return _preview_model(row, job)


@router.get(
    "/style-previews/{preview_id}/video",
    summary="Redirect to a short-lived style preview video URL",
)
async def style_preview_video(
    preview_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> RedirectResponse:
    async with pool.connection() as conn:
        row = await style_previews_repo.get_preview(conn, user.id, preview_id)
    if row is None:
        raise _preview_not_found()
    key = row.get("storage_key")
    if row["status"] != "ready" or not key:
        raise APIError(
            status_code=404,
            code="preview_not_ready",
            message="This style preview is not ready yet.",
        )
    try:
        url = await storage.create_download_url(key, expires_in=300)
    except StorageError as exc:
        raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)


# ---------------------------------------------------------------------------
# Full-length style edits
# ---------------------------------------------------------------------------


@router.post(
    "/styles/{style_id}/edits",
    response_model=StyleEditJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a full-length style edit on a footage asset",
)
async def create_style_edit(
    style_id: str,
    body: StyleEditRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> StyleEditJobResponse:
    settings = request.app.state.settings
    try:
        style = styles_service.get_style(style_id)
    except styles_service.StyleNotFound as exc:
        raise _style_not_found() from exc
    if not style.built:
        raise APIError(
            status_code=409,
            code="style_not_built",
            message="Full style edits are not built for this style yet.",
        )

    async with pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, user.id, body.footage_id)
        if asset is None:
            raise APIError(
                status_code=404,
                code="footage_not_found",
                message="Footage asset not found.",
            )
        if asset["status"] != "ready":
            raise APIError(
                status_code=409,
                code="footage_not_ready",
                message="Wait until the video is ready before you edit a style.",
            )
        duration = float(asset.get("duration_seconds") or 0.0)
        if duration < 1.0:
            raise APIError(
                status_code=409,
                code="footage_too_short",
                message="This clip is too short for a full style edit. Use a clip over 1 second.",
            )
        is_music_style = style.family == StyleFamily.tof
        song = None
        if is_music_style and body.song_id is None:
            raise APIError(
                status_code=409,
                code="song_required",
                message=(
                    "Gym Edits and Vlog Edits need a song you own. "
                    "Add a song, then render this style."
                ),
            )
        if body.song_id is not None:
            song = await style_songs_repo.get_song(conn, user.id, body.song_id)
            if song is None:
                raise APIError(
                    status_code=404,
                    code="song_not_found",
                    message="Song not found.",
                )
            if song["status"] != "ready" or (is_music_style and not song.get("beats")):
                raise APIError(
                    status_code=409,
                    code="song_not_ready",
                    message="Wait until the song finishes analyzing before rendering this style.",
                )
        edit_duration = duration
        if is_music_style:
            assert song is not None
            song_duration = float(song.get("duration_seconds") or 0.0)
            if song_duration > 0:
                edit_duration = min(duration, song_duration)
            if edit_duration < 1.0:
                raise APIError(
                    status_code=409,
                    code="song_too_short",
                    message="The song is too short for a full style edit. Use a clip over 1 second.",
                )
        else:
            segments = await footage_repo.list_segments(conn, user.id, body.footage_id)
            if not _has_valid_words(segments):
                raise APIError(
                    status_code=409,
                    code="transcript_required",
                    message=(
                        "This style edit needs word timestamps. Wait for transcription "
                        "to finish, then try again."
                    ),
                )
        limit = float(settings.style_edit_max_seconds)
        if edit_duration > limit + 0.05:
            raise APIError(
                status_code=409,
                code="edit_too_long",
                message=(
                    f"Full style edits support clips up to {limit:g} seconds. "
                    "Trim the clip first."
                ),
            )

        edit_id = uuid4()
        storage_key = (
            f"projects/{asset['project_id']}/style-edits/{edit_id}/{style_id}.mp4"
        )
        title = body.title or f"{style.name} edit"
        edit = await style_edits_repo.create_edit(
            conn,
            edit_id=edit_id,
            user_id=user.id,
            project_id=asset["project_id"],
            footage_id=body.footage_id,
            style_id=style_id,
            song_id=body.song_id,
            title=title,
            options=body.options,
            cut_dead_space=body.cut_dead_space,
            storage_key=storage_key,
        )
        job, _created = await jobs_repo.create_job(
            conn,
            user_id=user.id,
            project_id=asset["project_id"],
            kind="render_style_edit",
            payload={
                "edit_id": str(edit_id),
                "footage_id": str(body.footage_id),
                "style_id": style_id,
                **(
                    {"song_id": str(body.song_id)}
                    if body.song_id is not None
                    else {}
                ),
                "options": body.options,
                "cut_dead_space": body.cut_dead_space,
            },
            entity_type="style_edit",
            entity_id=edit_id,
            dedupe_key=f"style-edit:{edit_id}",
            max_attempts=1,
        )
        updated = await style_edits_repo.update_edit_fields(
            conn, edit_id, {"job_id": job["id"]}
        )
        assert updated is not None
    return StyleEditJobResponse(
        edit=_edit_model(updated, job),
        job=Job.model_validate(job),
    )


@router.get(
    "/style-edits",
    response_model=StyleEditListResponse,
    summary="List full-length style edits for a project",
)
async def list_style_edits(
    project_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> StyleEditListResponse:
    async with pool.connection() as conn:
        rows = await style_edits_repo.list_for_project(
            conn, user.id, project_id, limit=limit
        )
    items = [_edit_model(row) for row in rows]
    return StyleEditListResponse(items=items, total=len(items))


@router.get(
    "/style-edits/{edit_id}",
    response_model=StyleEdit,
    summary="Get a full-length style edit and its render status",
)
async def get_style_edit(
    edit_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> StyleEdit:
    async with pool.connection() as conn:
        row = await style_edits_repo.get_edit(conn, user.id, edit_id)
        if row is None:
            raise _edit_not_found()
        job = (
            await jobs_repo.get_job(conn, user.id, row["job_id"])
            if row.get("job_id")
            else None
        )
    return _edit_model(row, job)


@router.get(
    "/style-edits/{edit_id}/video",
    summary="Redirect to a short-lived full style edit video URL",
)
async def style_edit_video(
    edit_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> RedirectResponse:
    async with pool.connection() as conn:
        row = await style_edits_repo.get_edit(conn, user.id, edit_id)
    if row is None:
        raise _edit_not_found()
    key = row.get("storage_key")
    if row["status"] != "ready" or not key:
        raise APIError(
            status_code=404,
            code="style_edit_not_ready",
            message="This style edit is not ready yet.",
        )
    try:
        url = await storage.create_download_url(key, expires_in=300)
    except StorageError as exc:
        raise APIError(status_code=503, code="storage_unavailable", message=str(exc)) from exc
    return RedirectResponse(url, status_code=status.HTTP_307_TEMPORARY_REDIRECT)


# ---------------------------------------------------------------------------
# User songs for music-only styles (Gym Edits, Vlog Edits)
# ---------------------------------------------------------------------------


def _safe_song_filename(filename: str) -> str:
    name = Path(filename).name.strip() or "song"
    cleaned = "".join(
        ch if (ch.isalnum() or ch in "._-") else "_" for ch in name
    ).strip("._") or "song"
    if len(cleaned) > 120:
        suffix = Path(cleaned).suffix[:10]
        cleaned = cleaned[: 120 - len(suffix)] + suffix
    return cleaned


def _song_model(row: dict[str, Any]) -> StyleSong:
    return StyleSong.model_validate(row)


def _song_not_found() -> APIError:
    return APIError(
        status_code=404,
        code="song_not_found",
        message="Song not found.",
    )


@router.post(
    "/style-songs",
    response_model=StyleSongUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a song upload for music-only styles",
)
async def create_style_song(
    payload: StyleSongCreateRequest,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> StyleSongUploadResponse:
    settings = request.app.state.settings
    filename = payload.filename.strip()
    if not filename.lower().endswith(ALLOWED_SONG_EXTENSIONS):
        raise APIError(
            status_code=422,
            code="unsupported_song_type",
            message="Use an MP3, WAV, M4A, AAC, OGG or FLAC song file.",
        )
    if payload.size_bytes <= 0:
        raise APIError(
            status_code=400, code="empty_file", message="The song file is empty."
        )
    if payload.size_bytes > settings.style_song_max_bytes:
        limit_mb = settings.style_song_max_bytes / (1024 * 1024)
        raise APIError(
            status_code=413,
            code="song_too_large",
            message=f"Songs must be {limit_mb:g} MB or smaller.",
        )
    song_id = uuid4()
    storage_key = (
        f"users/{user.id}/style-songs/{song_id}/{_safe_song_filename(filename)}"
    )
    async with pool.connection() as conn:
        song = await style_songs_repo.create_song(
            conn,
            song_id=song_id,
            user_id=user.id,
            filename=filename,
            mime_type=payload.mime_type,
            size_bytes=payload.size_bytes,
            storage_key=storage_key,
        )
        try:
            target = await storage.create_upload_url(storage_key)
        except StorageError as exc:
            await style_songs_repo.delete_song(conn, user.id, song_id)
            raise APIError(
                status_code=503,
                code="storage_unavailable",
                message=str(exc),
            ) from exc
    return StyleSongUploadResponse(
        song=_song_model(song),
        upload=StyleSongUploadTarget(
            url=target["url"],
            method=target["method"],
            headers=target.get("headers") or {},
            expires_in_seconds=settings.upload_url_expiry_seconds,
            storage_key=storage_key,
        ),
    )


@router.post(
    "/style-songs/{song_id}/complete",
    response_model=StyleSong,
    summary="Complete a song upload and analyze its beat grid",
)
async def complete_style_song(
    song_id: UUID,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
    storage: SupabaseStorage = Depends(require_storage),
) -> StyleSong:
    settings = request.app.state.settings
    async with pool.connection() as conn:
        song = await style_songs_repo.get_song(conn, user.id, song_id)
    if song is None:
        raise _song_not_found()
    if song["status"] == "ready" and song.get("beats"):
        return _song_model(song)

    try:
        info = await storage.stat(song["storage_key"])
    except StorageError as exc:
        raise APIError(
            status_code=503, code="storage_unavailable", message=str(exc)
        ) from exc
    if info is None:
        raise APIError(
            status_code=409,
            code="upload_missing",
            message="The uploaded song was not found in storage. Upload it again.",
        )
    size = info.get("size")
    if size is not None and size <= 0:
        raise APIError(
            status_code=400, code="empty_file", message="The uploaded song is empty."
        )
    if size is not None and size > settings.style_song_max_bytes:
        raise APIError(
            status_code=413,
            code="song_too_large",
            message="The uploaded song is too large.",
        )

    suffix = Path(song["filename"]).suffix.lower() or ".audio"
    try:
        with tempfile.TemporaryDirectory(prefix="ce_song_") as tmp:
            path = Path(tmp) / f"song{suffix}"
            await storage.download_to_file(song["storage_key"], path)
            try:
                result = await asyncio.to_thread(
                    audio_beats.analyze_song,
                    path,
                    ffmpeg_binary=settings.ffmpeg_binary,
                )
            except audio_beats.BeatAnalysisError as exc:
                async with pool.connection() as conn:
                    await style_songs_repo.update_song_fields(
                        conn, song_id, {"status": "failed", "error": str(exc)[:500]}
                    )
                raise APIError(
                    status_code=422,
                    code="song_analysis_failed",
                    message=str(exc),
                ) from exc
    except StorageError as exc:
        raise APIError(
            status_code=503, code="storage_unavailable", message=str(exc)
        ) from exc

    async with pool.connection() as conn:
        updated = await style_songs_repo.update_song_fields(
            conn,
            song_id,
            {
                "status": "ready",
                "duration_seconds": result["duration_seconds"],
                "bpm": result["bpm"],
                "beats": result["beats"],
                "downbeats": result["downbeats"],
                "error": None,
            },
        )
    if updated is None:
        raise _song_not_found()
    return _song_model(updated)


@router.get(
    "/style-songs/{song_id}",
    response_model=StyleSong,
    summary="Get a user song and its detected beat grid",
)
async def get_style_song(
    song_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> StyleSong:
    async with pool.connection() as conn:
        song = await style_songs_repo.get_song(conn, user.id, song_id)
    if song is None:
        raise _song_not_found()
    return _song_model(song)


# ---------------------------------------------------------------------------
# Reference recipe: closest named style for an analyzed blueprint
# ---------------------------------------------------------------------------


@router.get(
    "/edit-blueprints/{blueprint_id}/style-recipe",
    response_model=StyleRecipe,
    summary="Pick the closest named style recipe for an analyzed reference",
)
async def blueprint_style_recipe(
    blueprint_id: UUID,
    user: AuthUser = Depends(get_current_user),
    pool: AsyncConnectionPool = Depends(require_database_pool),
) -> StyleRecipe:
    async with pool.connection() as conn:
        row = await references_repo.get_blueprint(conn, user.id, blueprint_id)
    if row is None:
        raise APIError(
            status_code=404,
            code="not_found",
            message="Blueprint not found.",
        )
    try:
        document = BlueprintDocument.model_validate(row.get("blueprint") or {})
    except ValidationError as exc:
        raise APIError(
            status_code=409,
            code="blueprint_invalid",
            message="The blueprint is not valid. Analyze the reference video again.",
        ) from exc
    recipe = style_recipes.build_style_recipe(document.model_dump(mode="json"))
    return StyleRecipe.model_validate({**recipe, "blueprint_id": blueprint_id})
