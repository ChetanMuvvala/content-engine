"""Job handlers for the footage pipeline.

Chain: ingest_footage -> transcribe_footage / analyze_footage -> embed_footage.
sync_drive_folder creates footage rows and enqueues ingest_footage.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from app.db.repositories import brand as brand_repo
from app.db.repositories import clips as clips_repo
from app.db.repositories import footage as footage_repo
from app.db.repositories import insights as insights_repo
from app.db.repositories import integrations as integrations_repo
from app.db.repositories import jobs as jobs_repo
from app.db.repositories import recreation as recreation_repo
from app.db.repositories import references as references_repo
from app.db.repositories import research as research_repo
from app.db.repositories import style_edits as style_edits_repo
from app.db.repositories import style_previews as style_previews_repo
from app.db.repositories import style_songs as style_songs_repo
from app.schemas.recreation import ContentMatches, MatchCandidate, MatchSegment
from app.schemas.references import BlueprintDocument
from app.services import audio_analysis, frame_analysis
from app.services import brand as brand_service
from app.services import clips as clips_service
from app.services import gemini, google_drive, graphite, media, style_edit, style_engines, style_kit, transcription
from app.services import styles as styles_service
from app.services import insights as insights_service
from app.services import recreation as recreation_service
from app.services import references as references_service
from app.services import research as research_service
from app.services.embeddings import EmbeddingsUnavailable
from app.services.google_drive import DriveError, GoogleDriveClient
from app.services.youtube import YouTubeClient, YouTubeError
from app.services.youtube_account import (
    YouTubeAccountClient,
    YouTubeAccountError,
    load_youtube_account_client,
)
from app.worker.runner import PermanentJobError, WorkerContext

logger = logging.getLogger("app.worker")


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _progress(ctx: WorkerContext, job_id: UUID, value: int) -> None:
    async with ctx.pool.connection() as conn:
        await jobs_repo.set_progress(conn, job_id, value)


def _footage_id(job: dict[str, Any]) -> UUID:
    raw = (job.get("payload") or {}).get("footage_id")
    if not raw:
        raise PermanentJobError("Job payload is missing footage_id.")
    try:
        return UUID(str(raw))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid footage_id.") from exc


async def _load_asset(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    footage_id = _footage_id(job)
    async with ctx.pool.connection() as conn:
        asset = await footage_repo.get_asset(conn, job["user_id"], footage_id)
    if asset is None:
        raise PermanentJobError("Footage asset not found.")
    return asset


async def _drive_client_for(ctx: WorkerContext, user_id: UUID) -> Any:
    if ctx.drive_client_factory is not None:
        return await ctx.drive_client_factory(user_id)
    if not ctx.settings.drive_configured:
        raise PermanentJobError(
            "Google Drive is not configured on the backend. Set GOOGLE_OAUTH_CLIENT_ID, "
            "GOOGLE_OAUTH_CLIENT_SECRET and INTEGRATION_ENCRYPTION_KEY."
        )
    async with ctx.pool.connection() as conn:
        row = await integrations_repo.get_integration_with_secret(
            conn, user_id, google_drive.GOOGLE_DRIVE_PROVIDER
        )
    if row is None or row["status"] != "connected":
        raise PermanentJobError("Google Drive is not connected for this account.")
    tokens = google_drive.decrypt_tokens(ctx.settings, row["encrypted_payload"])

    async def persist(new_tokens: dict[str, Any]) -> None:
        payload = google_drive.encrypt_tokens(ctx.settings, new_tokens)
        async with ctx.pool.connection() as conn:
            await integrations_repo.update_integration_tokens(
                conn,
                user_id,
                google_drive.GOOGLE_DRIVE_PROVIDER,
                expires_at=google_drive.parse_iso_datetime(new_tokens.get("expires_at")),
                encrypted_payload=payload,
            )

    return GoogleDriveClient(ctx.settings, user_id, tokens, persist)


async def _download_original(ctx: WorkerContext, asset: dict[str, Any], destination: Path) -> None:
    if asset.get("source_type") == "google_drive":
        client = await _drive_client_for(ctx, asset["user_id"])
        try:
            await client.download_file(str(asset["source_file_id"]), destination)
            return
        except DriveError as exc:
            if exc.status_code in (401, 403, 404):
                raise PermanentJobError(str(exc)) from exc
            raise RuntimeError(str(exc)) from exc
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    key = asset.get("original_storage_key")
    if not key:
        raise PermanentJobError("The footage asset has no stored original file.")
    await ctx.storage.download_to_file(key, destination)


async def _download_proxy_or_original(
    ctx: WorkerContext, asset: dict[str, Any], destination: Path
) -> None:
    proxy_key = asset.get("proxy_storage_key")
    if proxy_key:
        if ctx.storage is None:
            raise PermanentJobError("Object storage is not configured on the worker host.")
        await ctx.storage.download_to_file(proxy_key, destination)
        return
    await _download_original(ctx, asset, destination)


async def _enqueue_embed(
    ctx: WorkerContext, conn: Any, job: dict[str, Any], footage_id: UUID, project_id: UUID | None
) -> str | None:
    if not ctx.settings.embeddings_enabled:
        return None
    embed_job, _ = await jobs_repo.create_job(
        conn,
        user_id=job["user_id"],
        project_id=project_id,
        kind="embed_footage",
        payload={"footage_id": str(footage_id)},
        entity_type="footage",
        entity_id=footage_id,
        dedupe_key=f"footage:{footage_id}:embed",
    )
    return str(embed_job["id"])


async def handle_ingest_footage(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    settings = ctx.settings
    asset = await _load_asset(ctx, job)
    user_id: UUID = job["user_id"]
    footage_id: UUID = asset["id"]
    project_id: UUID = asset["project_id"]

    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")

    await _progress(ctx, job["id"], 5)
    async with ctx.pool.connection() as conn:
        await footage_repo.update_asset_fields_any_user(
            conn, footage_id, {"status": "processing", "processing_error": None}
        )

    with tempfile.TemporaryDirectory(prefix="ce_ingest_") as tmp:
        tmpdir = Path(tmp)
        source = tmpdir / "source"
        await _download_original(ctx, asset, source)
        await _progress(ctx, job["id"], 15)

        file_size = source.stat().st_size
        if file_size <= 0:
            raise PermanentJobError("The uploaded file is empty.")
        if file_size > settings.max_upload_bytes:
            raise PermanentJobError("The file is larger than the upload size limit.")

        try:
            probe = await asyncio.to_thread(
                media.probe_video, source, ffprobe_binary=settings.ffprobe_binary
            )
            await asyncio.to_thread(
                media.validate_video, probe, max_seconds=settings.max_video_seconds
            )
        except media.MediaError as exc:
            raise PermanentJobError(str(exc)) from exc

        duration = float(probe["duration_seconds"])

        # Thumbnail
        thumb_path = tmpdir / "thumbnail.jpg"
        await asyncio.to_thread(
            media.generate_thumbnail,
            source,
            thumb_path,
            at_seconds=min(1.0, duration * 0.1),
            width=settings.thumbnail_width,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        thumbnail_key = f"projects/{project_id}/thumbnails/{footage_id}.jpg"
        await ctx.storage.upload_bytes(thumbnail_key, thumb_path.read_bytes(), "image/jpeg")
        await _progress(ctx, job["id"], 35)

        # Preview proxy (H.264/AAC MP4)
        proxy_path = tmpdir / "proxy.mp4"
        await asyncio.to_thread(
            media.generate_proxy,
            source,
            proxy_path,
            max_edge=settings.proxy_max_edge,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        proxy_key = f"projects/{project_id}/proxies/{footage_id}.mp4"
        await ctx.storage.upload_bytes(proxy_key, proxy_path.read_bytes(), "video/mp4")
        await _progress(ctx, job["id"], 55)

        # Scenes + keyframes
        scene_ranges = await asyncio.to_thread(media.detect_scenes, proxy_path, duration)
        scene_rows: list[dict[str, Any]] = []
        keyframes = 0
        for index, scene in enumerate(scene_ranges):
            key = None
            if index < settings.max_scene_keyframes:
                frame_path = tmpdir / f"scene_{index}.jpg"
                midpoint = (scene["start_seconds"] + scene["end_seconds"]) / 2
                try:
                    await asyncio.to_thread(
                        media.generate_thumbnail,
                        proxy_path,
                        frame_path,
                        at_seconds=midpoint,
                        width=480,
                        ffmpeg_binary=settings.ffmpeg_binary,
                    )
                    key = f"projects/{project_id}/scenes/{footage_id}/{index}.jpg"
                    await ctx.storage.upload_bytes(key, frame_path.read_bytes(), "image/jpeg")
                    keyframes += 1
                except media.MediaError as exc:
                    logger.warning(
                        "scene keyframe failed",
                        extra={"footage_id": str(footage_id), "scene": index, "error": str(exc)},
                    )
            scene_rows.append(
                {
                    "start_seconds": scene["start_seconds"],
                    "end_seconds": scene["end_seconds"],
                    "thumbnail_storage_key": key,
                    "metadata": {},
                }
            )
        await _progress(ctx, job["id"], 80)

        metadata = dict(asset.get("metadata") or {})
        metadata.update(
            {
                "probe": probe["raw"],
                "has_audio": probe["has_audio"],
                "video_codec": probe["video_codec"],
                "audio_codec": probe["audio_codec"],
                "scene_count": len(scene_rows),
                "scene_keyframes": keyframes,
                "processed_at": _iso_now(),
            }
        )

        enqueued: dict[str, str] = {}
        async with ctx.pool.connection() as conn:
            await footage_repo.replace_scenes(conn, user_id, footage_id, scene_rows)
            await footage_repo.update_asset_fields_any_user(
                conn,
                footage_id,
                {
                    "status": "ready",
                    "processing_error": None,
                    "duration_seconds": probe["duration_seconds"],
                    "width": probe["width"],
                    "height": probe["height"],
                    "fps": probe["fps"],
                    "orientation": probe["orientation"],
                    "size_bytes": probe["size_bytes"] or file_size,
                    "mime_type": probe["mime_type"] or asset.get("mime_type"),
                    "thumbnail_storage_key": thumbnail_key,
                    "proxy_storage_key": proxy_key,
                    "metadata": metadata,
                },
            )
            if settings.transcription_enabled:
                follow_up, _ = await jobs_repo.create_job(
                    conn,
                    user_id=user_id,
                    project_id=project_id,
                    kind="transcribe_footage",
                    payload={"footage_id": str(footage_id)},
                    entity_type="footage",
                    entity_id=footage_id,
                    dedupe_key=f"footage:{footage_id}:transcribe",
                )
                enqueued["transcribe_footage"] = str(follow_up["id"])
            if settings.ai_configured:
                follow_up, _ = await jobs_repo.create_job(
                    conn,
                    user_id=user_id,
                    project_id=project_id,
                    kind="analyze_footage",
                    payload={"footage_id": str(footage_id)},
                    entity_type="footage",
                    entity_id=footage_id,
                    dedupe_key=f"footage:{footage_id}:analyze",
                )
                enqueued["analyze_footage"] = str(follow_up["id"])
            if not settings.transcription_enabled and not settings.ai_configured:
                embed_job_id = await _enqueue_embed(ctx, conn, job, footage_id, project_id)
                if embed_job_id:
                    enqueued["embed_footage"] = embed_job_id

        await _progress(ctx, job["id"], 95)
        return {
            "footage_id": str(footage_id),
            "duration_seconds": probe["duration_seconds"],
            "width": probe["width"],
            "height": probe["height"],
            "fps": probe["fps"],
            "orientation": probe["orientation"],
            "scene_count": len(scene_rows),
            "keyframes": keyframes,
            "enqueued": enqueued,
        }


async def handle_transcribe_footage(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    settings = ctx.settings
    asset = await _load_asset(ctx, job)
    user_id: UUID = job["user_id"]
    footage_id: UUID = asset["id"]
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")

    await _progress(ctx, job["id"], 5)
    with tempfile.TemporaryDirectory(prefix="ce_transcribe_") as tmp:
        tmpdir = Path(tmp)
        media_path = tmpdir / "media"
        await _download_proxy_or_original(ctx, asset, media_path)
        await _progress(ctx, job["id"], 20)

        wav_path = tmpdir / "audio.wav"
        has_audio = await asyncio.to_thread(
            media.extract_audio_wav, media_path, wav_path, ffmpeg_binary=settings.ffmpeg_binary
        )
        if not has_audio:
            async with ctx.pool.connection() as conn:
                await footage_repo.replace_segments(conn, user_id, footage_id, [], None)
                await footage_repo.update_asset_fields_any_user(
                    conn, footage_id, {"transcript_text": None, "language": None}
                )
                embed_job_id = await _enqueue_embed(ctx, conn, job, footage_id, asset["project_id"])
            return {
                "language": None,
                "segments": 0,
                "words": 0,
                "note": "No audio stream.",
                "enqueued": {"embed_footage": embed_job_id} if embed_job_id else {},
            }

        await _progress(ctx, job["id"], 40)
        try:
            result = await asyncio.to_thread(transcription.transcribe_wav, wav_path, settings)
        except transcription.TranscriptionUnavailable as exc:
            raise RuntimeError(str(exc)) from exc
        await _progress(ctx, job["id"], 85)

        async with ctx.pool.connection() as conn:
            await footage_repo.replace_segments(
                conn, user_id, footage_id, result["segments"], result["language"]
            )
            await footage_repo.update_asset_fields_any_user(
                conn,
                footage_id,
                {
                    "language": result["language"],
                    "transcript_text": result["text"] or None,
                },
            )
            embed_job_id = await _enqueue_embed(ctx, conn, job, footage_id, asset["project_id"])

    words = sum(len(segment["words"]) for segment in result["segments"])
    return {
        "language": result["language"],
        "segments": len(result["segments"]),
        "words": words,
        "text_length": len(result["text"]),
        "enqueued": {"embed_footage": embed_job_id} if embed_job_id else {},
    }


async def handle_analyze_footage(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    settings = ctx.settings
    if not settings.ai_configured:
        raise PermanentJobError("GEMINI_API_KEY is not configured.")
    asset = await _load_asset(ctx, job)
    user_id: UUID = job["user_id"]
    footage_id: UUID = asset["id"]
    await _progress(ctx, job["id"], 10)
    async with ctx.pool.connection() as conn:
        scenes = await footage_repo.list_scenes(conn, user_id, footage_id)
    scene_input = [
        {
            "index": scene["scene_index"],
            "start_seconds": scene["start_seconds"],
            "end_seconds": scene["end_seconds"],
        }
        for scene in scenes
    ]
    try:
        analysis = await gemini.analyze_footage(
            settings,
            filename=asset["filename"],
            transcript=asset.get("transcript_text") or "",
            scenes=scene_input,
        )
    except gemini.GeminiError as exc:
        raise RuntimeError(str(exc)) from exc
    await _progress(ctx, job["id"], 80)
    is_cleaned = bool((asset.get("metadata") or {}).get("cleanup_source_footage_id"))
    tags = list(analysis.tags)
    if is_cleaned and "cleaned" not in {tag.lower() for tag in tags}:
        tags.insert(0, "cleaned")
    fields: dict[str, Any] = {"category": analysis.category, "tags": tags[:30]}
    if analysis.title:
        title = analysis.title[:300]
        if is_cleaned and not title.lower().endswith("(clean)"):
            title = f"{title[:290]} (clean)"
        fields["title"] = title
    if analysis.description:
        fields["description"] = analysis.description[:4000]
    async with ctx.pool.connection() as conn:
        await footage_repo.update_asset_fields_any_user(conn, footage_id, fields)
        if analysis.scenes:
            await footage_repo.update_scene_notes(
                conn,
                user_id,
                footage_id,
                [note.model_dump() for note in analysis.scenes],
            )
        embed_job_id = await _enqueue_embed(ctx, conn, job, footage_id, asset["project_id"])
    return {
        "title": fields.get("title"),
        "category": analysis.category,
        "tags": len(analysis.tags),
        "scenes_described": len(analysis.scenes),
        "enqueued": {"embed_footage": embed_job_id} if embed_job_id else {},
    }


async def handle_embed_footage(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    settings = ctx.settings
    if not settings.embeddings_enabled:
        return {"skipped": "embeddings_disabled"}
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    asset = await _load_asset(ctx, job)
    user_id: UUID = job["user_id"]
    footage_id: UUID = asset["id"]

    async with ctx.pool.connection() as conn:
        scenes = await footage_repo.list_scenes(conn, user_id, footage_id)

    text_parts = [
        asset.get("title") or asset.get("filename") or "",
        asset.get("description") or "",
        asset.get("category") or "",
        " ".join(asset.get("tags") or []),
        (asset.get("transcript_text") or "")[:4000],
    ]
    text = " ".join(part for part in text_parts if part).strip() or asset["filename"]
    await _progress(ctx, job["id"], 10)
    try:
        text_vectors = await asyncio.to_thread(ctx.embeddings.embed_texts, [text])
    except EmbeddingsUnavailable as exc:
        raise RuntimeError(str(exc)) from exc
    await _progress(ctx, job["id"], 40)

    scene_ids: list[UUID] = []
    scene_paths: list[Path] = []
    image_vectors: list[list[float]] = []
    embed_error: str | None = None
    with tempfile.TemporaryDirectory(prefix="ce_embed_") as tmp:
        tmpdir = Path(tmp)
        for scene in scenes:
            key = scene.get("thumbnail_storage_key")
            if not key:
                continue
            try:
                data = await ctx.storage.download_bytes(key)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "could not download scene keyframe",
                    extra={"footage_id": str(footage_id), "scene": scene["scene_index"], "error": str(exc)},
                )
                continue
            path = tmpdir / f"scene_{scene['scene_index']}.jpg"
            path.write_bytes(data)
            scene_ids.append(scene["id"])
            scene_paths.append(path)
        if scene_paths:
            try:
                image_vectors = await asyncio.to_thread(ctx.embeddings.embed_images, scene_paths)
            except EmbeddingsUnavailable as exc:
                embed_error = str(exc)
                image_vectors = []
                logger.warning("scene embedding unavailable: %s", exc)
        await _progress(ctx, job["id"], 80)

    async with ctx.pool.connection() as conn:
        await footage_repo.upsert_footage_embedding(
            conn, user_id, footage_id, settings.embedding_text_model, text_vectors[0]
        )
        await footage_repo.replace_scene_embeddings(
            conn,
            user_id,
            footage_id,
            settings.embedding_image_model,
            list(zip(scene_ids, image_vectors)),
        )

    result: dict[str, Any] = {
        "text_model": settings.embedding_text_model,
        "text_dimensions": len(text_vectors[0]),
        "scenes_with_keyframes": len(scene_ids),
        "scenes_embedded": len(image_vectors),
    }
    if embed_error:
        result["scene_embedding_error"] = embed_error
    return result


async def handle_sync_drive_folder(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    settings = ctx.settings
    raw_folder_id = (job.get("payload") or {}).get("folder_id")
    if not raw_folder_id:
        raise PermanentJobError("Job payload is missing folder_id.")
    try:
        folder_id = UUID(str(raw_folder_id))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid folder_id.") from exc
    user_id: UUID = job["user_id"]
    async with ctx.pool.connection() as conn:
        folder = await integrations_repo.get_folder(conn, user_id, folder_id)
    if folder is None:
        raise PermanentJobError("Drive folder is not found.")

    client = await _drive_client_for(ctx, user_id)
    await _progress(ctx, job["id"], 10)
    try:
        files = await client.list_videos(folder["provider_folder_id"])
    except DriveError as exc:
        if exc.status_code in (401, 403, 404):
            async with ctx.pool.connection() as conn:
                await integrations_repo.set_integration_error(
                    conn, user_id, google_drive.GOOGLE_DRIVE_PROVIDER, str(exc)
                )
            raise PermanentJobError(str(exc)) from exc
        raise RuntimeError(str(exc)) from exc
    await _progress(ctx, job["id"], 40)

    added = 0
    enqueued: list[str] = []
    project_id: UUID = folder["project_id"]
    async with ctx.pool.connection() as conn:
        for item in files:
            title = item["name"].rsplit(".", 1)[0][:300] or item["name"][:300]
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    insert into public.footage_assets
                      (user_id, project_id, folder_id, source_type, filename, title, mime_type,
                       size_bytes, source_file_id, storage_location, status)
                    values (%s, %s, %s, 'google_drive', %s, %s, %s, %s, %s, 'google_drive', 'pending')
                    on conflict (project_id, source_file_id)
                      where source_type = 'google_drive' and source_file_id is not null
                      do nothing
                    returning id
                    """,
                    (
                        user_id,
                        project_id,
                        folder_id,
                        item["name"],
                        title,
                        item.get("mimeType"),
                        item.get("size"),
                        item["id"],
                    ),
                )
                inserted = await cur.fetchone()
            if inserted is None:
                continue
            asset_id = inserted["id"]
            added += 1
            ingest_job, _ = await jobs_repo.create_job(
                conn,
                user_id=user_id,
                project_id=project_id,
                kind="ingest_footage",
                payload={"footage_id": str(asset_id)},
                entity_type="footage",
                entity_id=asset_id,
                dedupe_key=f"footage:{asset_id}:ingest",
            )
            enqueued.append(str(ingest_job["id"]))
        await integrations_repo.mark_folder_synced(
            conn, user_id, folder_id, files_seen=len(files), files_added=added
        )

    await _progress(ctx, job["id"], 90)
    return {
        "folder_id": str(folder_id),
        "files_seen": len(files),
        "files_added": added,
        "jobs_enqueued": enqueued,
    }


def _clip_filename(title: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("._") or "clip"
    if len(cleaned) > 100:
        cleaned = cleaned[:100]
    return f"{cleaned}.mp4"


async def handle_suggest_clips(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    settings = ctx.settings
    if not settings.ai_configured:
        raise PermanentJobError("GEMINI_API_KEY is not configured.")
    asset = await _load_asset(ctx, job)
    user_id: UUID = job["user_id"]
    footage_id: UUID = asset["id"]
    if asset["status"] != "ready":
        raise PermanentJobError("The source video is not ready yet.")
    async with ctx.pool.connection() as conn:
        segments = await footage_repo.list_segments(conn, user_id, footage_id)
        scenes = await footage_repo.list_scenes(conn, user_id, footage_id)
    if not segments:
        raise PermanentJobError("This video has no transcript segments to suggest clips from.")

    duration = float(asset.get("duration_seconds") or 0.0)
    if duration <= 0:
        duration = float(segments[-1]["end_seconds"])
    scene_input = [
        {
            "index": scene["scene_index"],
            "start_seconds": float(scene["start_seconds"]),
            "end_seconds": float(scene["end_seconds"]),
        }
        for scene in scenes
    ]
    await _progress(ctx, job["id"], 10)
    try:
        result = await gemini.suggest_clips(
            settings,
            segments=segments,
            scenes=scene_input,
            duration_seconds=duration,
            min_seconds=settings.clip_min_seconds,
            max_seconds=settings.clip_max_seconds,
            max_clips=settings.max_suggested_clips,
        )
    except gemini.GeminiError as exc:
        raise RuntimeError(str(exc)) from exc
    await _progress(ctx, job["id"], 70)

    min_seconds = settings.clip_min_seconds
    max_seconds = max(settings.clip_max_seconds, min_seconds + 1)
    normalized = clips_service.normalize_suggestions(
        [candidate.model_dump() for candidate in result.clips],
        segments,
        duration,
        min_seconds=min_seconds,
        max_seconds=max_seconds,
        max_clips=settings.max_suggested_clips,
    )
    if not normalized:
        raise RuntimeError(
            "Gemini did not return any valid clip suggestions within the length limits."
        )
    metadata = {"model": settings.gemini_model, "generated_at": _iso_now()}
    for item in normalized:
        item["metadata"] = metadata
    async with ctx.pool.connection() as conn:
        rows = await clips_repo.replace_suggestions(
            conn, user_id, asset["project_id"], footage_id, normalized
        )
    await _progress(ctx, job["id"], 95)
    return {
        "source_footage_id": str(footage_id),
        "suggestions": len(rows),
        "model": settings.gemini_model,
    }


async def handle_extract_clip(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    settings = ctx.settings
    raw_clip_id = (job.get("payload") or {}).get("suggested_clip_id")
    if not raw_clip_id:
        raise PermanentJobError("Job payload is missing suggested_clip_id.")
    try:
        clip_id = UUID(str(raw_clip_id))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid suggested_clip_id.") from exc
    user_id: UUID = job["user_id"]
    async with ctx.pool.connection() as conn:
        suggestion = await clips_repo.get_suggestion(conn, user_id, clip_id)
    if suggestion is None:
        raise PermanentJobError("Suggested clip not found.")
    if suggestion["footage_id"]:
        return {
            "suggested_clip_id": str(clip_id),
            "footage_id": str(suggestion["footage_id"]),
            "skipped": "already_extracted",
        }
    if suggestion["status"] != "approved":
        raise PermanentJobError("This clip suggestion is not approved.")
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    async with ctx.pool.connection() as conn:
        source = await footage_repo.get_asset(conn, user_id, suggestion["source_footage_id"])
    if source is None:
        raise PermanentJobError("The source video was not found.")
    if source["status"] != "ready":
        raise PermanentJobError("The source video is not ready.")

    await _progress(ctx, job["id"], 5)
    project_id: UUID = suggestion["project_id"]
    title: str = suggestion["title"] or "Clip"
    filename = _clip_filename(title)
    with tempfile.TemporaryDirectory(prefix="ce_clip_") as tmp:
        tmpdir = Path(tmp)
        source_media = tmpdir / "source"
        await _download_original(ctx, source, source_media)
        await _progress(ctx, job["id"], 30)
        output = tmpdir / "clip.mp4"
        try:
            await asyncio.to_thread(
                media.extract_clip,
                source_media,
                output,
                start_seconds=float(suggestion["start_seconds"]),
                end_seconds=float(suggestion["end_seconds"]),
                ffmpeg_binary=settings.ffmpeg_binary,
            )
            probe = await asyncio.to_thread(
                media.probe_video, output, ffprobe_binary=settings.ffprobe_binary
            )
        except media.MediaError as exc:
            raise PermanentJobError(str(exc)) from exc
        await _progress(ctx, job["id"], 65)
        storage_key = f"projects/{project_id}/clips/{clip_id}.mp4"
        size_bytes = output.stat().st_size
        await ctx.storage.upload_bytes(storage_key, output.read_bytes(), "video/mp4")
    await _progress(ctx, job["id"], 80)

    content_type = suggestion.get("content_type") or "other"
    metadata = {
        "suggested_clip_id": str(clip_id),
        "source_footage_id": str(source["id"]),
        "source_start_seconds": float(suggestion["start_seconds"]),
        "source_end_seconds": float(suggestion["end_seconds"]),
        "content_type": content_type,
        "extracted_at": _iso_now(),
        "source_used": "original",
    }
    async with ctx.pool.connection() as conn:
        existing = await clips_repo.find_clip_asset_for_suggestion(conn, user_id, clip_id)
        if existing is not None:
            await clips_repo.set_suggestion_footage(conn, user_id, clip_id, existing["id"])
            return {
                "suggested_clip_id": str(clip_id),
                "footage_id": str(existing["id"]),
                "skipped": "asset_exists",
            }
        asset = await clips_repo.create_clip_asset(
            conn,
            user_id=user_id,
            project_id=project_id,
            parent_footage_id=source["id"],
            filename=filename,
            title=title[:300],
            description=(suggestion.get("description") or "")[:4000] or None,
            size_bytes=size_bytes,
            original_storage_key=storage_key,
            transcript_text=suggestion.get("transcript_excerpt"),
            tags=["clip", str(content_type)],
            metadata=metadata,
        )
        await clips_repo.set_suggestion_footage(conn, user_id, clip_id, asset["id"])
        ingest_job, _ = await jobs_repo.create_job(
            conn,
            user_id=user_id,
            project_id=project_id,
            kind="ingest_footage",
            payload={"footage_id": str(asset["id"])},
            entity_type="footage",
            entity_id=asset["id"],
            dedupe_key=f"footage:{asset['id']}:ingest",
        )
    await _progress(ctx, job["id"], 95)
    return {
        "suggested_clip_id": str(clip_id),
        "footage_id": str(asset["id"]),
        "duration_seconds": probe["duration_seconds"],
        "size_bytes": size_bytes,
        "enqueued": {"ingest_footage": str(ingest_job["id"])},
    }


async def handle_cleanup_footage(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    """Apply approved cuts and audio fixes, then save a new cleaned clip asset."""
    settings = ctx.settings
    payload = job.get("payload") or {}
    output_id = _footage_id(job)
    raw_source_id = payload.get("source_footage_id")
    if not raw_source_id:
        raise PermanentJobError("Job payload is missing source_footage_id.")
    try:
        source_id = UUID(str(raw_source_id))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid source_footage_id.") from exc
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    user_id: UUID = job["user_id"]
    async with ctx.pool.connection() as conn:
        output = await footage_repo.get_asset(conn, user_id, output_id)
        if output is None:
            raise PermanentJobError("Footage asset not found.")
        source = await footage_repo.get_asset(conn, user_id, source_id)
        if source is None:
            raise PermanentJobError("The source video was not found.")
        if source["duration_seconds"] is None:
            raise PermanentJobError("The source video has no duration.")
        source_meta = dict(source.get("metadata") or {})
        project_id: UUID = output["project_id"]

    cuts = payload.get("cuts") or []
    audio = payload.get("audio") or {}
    if not isinstance(cuts, list):
        raise PermanentJobError("Job payload has invalid cuts.")
    if not isinstance(audio, dict):
        raise PermanentJobError("Job payload has invalid audio settings.")

    await _progress(ctx, job["id"], 5)
    project_id_str = str(project_id)
    storage_key = f"projects/{project_id_str}/cleanup/{output_id}.mp4"
    with tempfile.TemporaryDirectory(prefix="ce_cleanup_") as tmp:
        tmpdir = Path(tmp)
        source_media = tmpdir / "source"
        await _download_original(ctx, source, source_media)
        await _progress(ctx, job["id"], 30)
        cleaned = tmpdir / "cleaned.mp4"
        try:
            await asyncio.to_thread(
                media.clean_and_cut_video,
                source_media,
                cleaned,
                cuts=cuts,
                denoise=bool(audio.get("denoise", True)),
                high_pass=bool(audio.get("high_pass", True)),
                normalize=bool(audio.get("normalize", True)),
                noise_reduction_db=int(audio.get("noise_reduction_db", 12)),
                high_pass_hz=int(audio.get("high_pass_hz", 80)),
                target_lufs=float(audio.get("target_lufs", -14.0)),
                true_peak_db=float(audio.get("true_peak_db", -1.5)),
                duration_seconds=float(source["duration_seconds"]),
                has_audio=bool(source_meta.get("has_audio", True)),
                ffmpeg_binary=settings.ffmpeg_binary,
                ffprobe_binary=settings.ffprobe_binary,
            )
            probe = await asyncio.to_thread(
                media.probe_video, cleaned, ffprobe_binary=settings.ffprobe_binary
            )
        except media.MediaError as exc:
            raise PermanentJobError(str(exc)) from exc
        await _progress(ctx, job["id"], 65)
        size_bytes = cleaned.stat().st_size
        await ctx.storage.upload_bytes(storage_key, cleaned.read_bytes(), "video/mp4")
    await _progress(ctx, job["id"], 80)

    async with ctx.pool.connection() as conn:
        await footage_repo.update_asset_fields_any_user(
            conn,
            output_id,
            {
                "status": "pending",
                "processing_error": None,
                "original_storage_key": storage_key,
                "size_bytes": size_bytes,
                "duration_seconds": probe["duration_seconds"],
                "width": probe["width"],
                "height": probe["height"],
                "fps": probe["fps"],
                "orientation": probe["orientation"],
                "mime_type": probe["mime_type"] or "video/mp4",
            },
        )
        ingest_job, _ = await jobs_repo.create_job(
            conn,
            user_id=user_id,
            project_id=project_id,
            kind="ingest_footage",
            payload={"footage_id": str(output_id)},
            entity_type="footage",
            entity_id=output_id,
            dedupe_key=f"footage:{output_id}:ingest",
        )
    await _progress(ctx, job["id"], 95)
    return {
        "footage_id": str(output_id),
        "source_footage_id": str(source_id),
        "duration_seconds": probe["duration_seconds"],
        "size_bytes": size_bytes,
        "enqueued": {"ingest_footage": str(ingest_job["id"])},
    }


async def handle_render_style_preview(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    """Render a short live preview of a chosen footage asset in a named style."""
    settings = ctx.settings
    payload = job.get("payload") or {}
    raw_preview_id = payload.get("preview_id")
    if not raw_preview_id:
        raise PermanentJobError("Job payload is missing preview_id.")
    try:
        preview_id = UUID(str(raw_preview_id))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid preview_id.") from exc
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    user_id: UUID = job["user_id"]

    async with ctx.pool.connection() as conn:
        preview = await style_previews_repo.get_preview(conn, user_id, preview_id)
        if preview is None:
            raise PermanentJobError("Style preview not found.")
        source = await footage_repo.get_asset(conn, user_id, preview["footage_id"])
        if source is None:
            raise PermanentJobError("The footage for this style preview was not found.")
        if source["status"] != "ready":
            raise PermanentJobError("Wait until the video is ready before previewing a style.")
        segments = await footage_repo.list_segments(conn, user_id, preview["footage_id"])
        song = None
        raw_song_id = payload.get("song_id")
        if raw_song_id:
            try:
                song = await style_songs_repo.get_song(conn, user_id, UUID(str(raw_song_id)))
            except ValueError:
                song = None

    style_id = preview["style_id"]
    if not style_engines.engine_available(style_id):
        raise PermanentJobError("This style preview engine is not implemented yet.")
    style = styles_service.get_style(style_id)
    if style.family.value == "tof":
        if song is None or song.get("status") != "ready" or not song.get("beats"):
            raise PermanentJobError(
                "This style needs a ready song. Upload a song and try again."
            )

    words: list[dict] = []
    for segment in segments:
        segment_words = segment.get("words") or []
        if isinstance(segment_words, list):
            words.extend(word for word in segment_words if isinstance(word, dict))

    duration = min(float(style_kit.PREVIEW_SECONDS), float(source.get("duration_seconds") or 0.0))
    if duration < 1.0:
        raise PermanentJobError(
            "This clip is too short for a style preview. Use a clip over 1 second."
        )
    width, height = style_kit.preview_canvas(source.get("width"), source.get("height"))
    try:
        style_engines.build_plan(style_id, words, duration, clip_start=0.0)
    except style_kit.StylePlanError as exc:
        raise PermanentJobError(str(exc)) from exc

    async def mark(progress: int, **fields: Any) -> None:
        await _progress(ctx, job["id"], progress)
        async with ctx.pool.connection() as conn:
            await style_previews_repo.update_preview_fields(
                conn, preview_id, {"progress": progress, **fields}
            )

    await mark(10, status="processing", error=None)
    source_meta = dict(source.get("metadata") or {})
    storage_key = preview.get("storage_key") or (
        f"projects/{source['project_id']}/style-previews/"
        f"{source['id']}/{preview['style_id']}.mp4"
    )

    with tempfile.TemporaryDirectory(prefix="ce_style_preview_") as tmp:
        tmpdir = Path(tmp)
        source_media = tmpdir / "source"
        await _download_original(ctx, source, source_media)
        await mark(20)
        music_path: Path | None = None
        song_meta: dict[str, Any] | None = None
        if song is not None and song.get("storage_key"):
            suffix = Path(song.get("filename") or "song").suffix.lower() or ".mp3"
            music_path = tmpdir / f"song{suffix}"
            await ctx.storage.download_to_file(song["storage_key"], music_path)
            song_meta = {
                "duration_seconds": song.get("duration_seconds"),
                "bpm": song.get("bpm"),
                "beats": list(song.get("beats") or []),
                "downbeats": list(song.get("downbeats") or []),
            }
        output = tmpdir / "preview.mp4"
        try:
            result = await asyncio.to_thread(
                style_engines.render_clip,
                style_id,
                source_media,
                output,
                words=words,
                duration=duration,
                start_seconds=0.0,
                width=width,
                height=height,
                has_audio=bool(source_meta.get("has_audio", True)),
                settings=settings,
                music_path=music_path,
                song_meta=song_meta,
                options=dict(payload.get("options") or {}),
            )
        except style_kit.StyleRenderError as exc:
            raise PermanentJobError(str(exc)) from exc
        await mark(90)
        await ctx.storage.upload_bytes(
            storage_key, output.read_bytes(), "video/mp4"
        )
    await mark(
        100,
        status="ready",
        storage_key=storage_key,
        duration_seconds=result["duration_seconds"],
        width=result["width"],
        height=result["height"],
        plan=result["plan"],
        error=None,
    )
    return {
        "preview_id": str(preview_id),
        "footage_id": str(source["id"]),
        "style_id": preview["style_id"],
        "duration_seconds": result["duration_seconds"],
        "width": result["width"],
        "height": result["height"],
        "size_bytes": result["size_bytes"],
    }


async def handle_render_style_edit(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    """Render a full-length style edit with dead-space cuts and an optional music bed."""
    settings = ctx.settings
    payload = job.get("payload") or {}
    raw_edit_id = payload.get("edit_id")
    if not raw_edit_id:
        raise PermanentJobError("Job payload is missing edit_id.")
    try:
        edit_id = UUID(str(raw_edit_id))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid edit_id.") from exc
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    user_id: UUID = job["user_id"]

    async with ctx.pool.connection() as conn:
        edit = await style_edits_repo.get_edit(conn, user_id, edit_id)
        if edit is None:
            raise PermanentJobError("Style edit not found.")
        source = await footage_repo.get_asset(conn, user_id, edit["footage_id"])
        if source is None:
            raise PermanentJobError("The footage for this style edit was not found.")
        if source["status"] != "ready":
            raise PermanentJobError("Wait until the video is ready before editing a style.")
        segments = await footage_repo.list_segments(conn, user_id, edit["footage_id"])
        song = None
        raw_song_id = payload.get("song_id") or edit.get("song_id")
        if raw_song_id:
            try:
                song = await style_songs_repo.get_song(conn, user_id, UUID(str(raw_song_id)))
            except ValueError:
                song = None

    style_id = edit["style_id"]
    if not style_engines.engine_available(style_id):
        raise PermanentJobError("This style edit engine is not implemented yet.")
    try:
        style = styles_service.get_style(style_id)
    except styles_service.StyleNotFound as exc:
        raise PermanentJobError("Style not found.") from exc
    is_music_style = style.family.value == "tof"
    if is_music_style and (
        song is None or song.get("status") != "ready" or not song.get("beats")
    ):
        raise PermanentJobError("This style needs a ready song. Upload a song and try again.")
    if not is_music_style and song is not None and song.get("status") != "ready":
        raise PermanentJobError("Wait until the song finishes analyzing before editing a style.")

    words = style_edit.collect_words(segments)
    source_duration = float(source.get("duration_seconds") or 0.0)
    duration = source_duration
    if is_music_style and song is not None:
        song_duration = float(song.get("duration_seconds") or 0.0)
        if song_duration > 0:
            duration = min(source_duration, song_duration)
    if duration < 1.0:
        raise PermanentJobError(
            "This clip is too short for a full style edit. Use a clip over 1 second."
        )
    if duration > float(settings.style_edit_max_seconds) + 0.05:
        raise PermanentJobError(
            f"Full style edits support clips up to {float(settings.style_edit_max_seconds):g} seconds."
        )
    width, height = style_edit.edit_canvas(source.get("width"), source.get("height"))

    async def mark(progress: int, **fields: Any) -> None:
        await _progress(ctx, job["id"], progress)
        async with ctx.pool.connection() as conn:
            await style_edits_repo.update_edit_fields(
                conn, edit_id, {"progress": progress, **fields}
            )

    await mark(5, status="processing", error=None)
    source_meta = dict(source.get("metadata") or {})
    has_audio = bool(source_meta.get("has_audio", True))
    cut_dead_space = bool(payload.get("cut_dead_space", edit.get("cut_dead_space", True)))
    music_start = 0.0

    with tempfile.TemporaryDirectory(prefix="ce_style_edit_") as tmp:
        tmpdir = Path(tmp)
        source_media = tmpdir / "source"
        await _download_original(ctx, source, source_media)
        await mark(12)
        music_path: Path | None = None
        song_meta: dict[str, Any] | None = None
        if song is not None and song.get("storage_key"):
            suffix = Path(song.get("filename") or "song").suffix.lower() or ".mp3"
            music_path = tmpdir / f"song{suffix}"
            await ctx.storage.download_to_file(song["storage_key"], music_path)
            song_meta = {
                "duration_seconds": song.get("duration_seconds"),
                "bpm": song.get("bpm"),
                "beats": list(song.get("beats") or []),
                "downbeats": list(song.get("downbeats") or []),
            }

        render_source = source_media
        render_words = words
        render_duration = duration
        cleanup_info: dict[str, Any] = {
            "applied": False,
            "cuts": [],
            "removed_seconds": 0.0,
            "original_duration_seconds": round(duration, 3),
            "cleaned_duration_seconds": round(duration, 3),
        }
        if not is_music_style and cut_dead_space:
            try:
                cleanup_plan = style_edit.build_cleanup(source["id"], duration, words)
            except style_edit.StyleEditError as exc:
                raise PermanentJobError(str(exc)) from exc
            cuts = cleanup_plan["cuts"]
            if cuts:
                cleaned = tmpdir / "cleaned.mp4"
                try:
                    await asyncio.to_thread(
                        media.clean_and_cut_video,
                        source_media,
                        cleaned,
                        cuts=cuts,
                        duration_seconds=duration,
                        has_audio=has_audio,
                        ffmpeg_binary=settings.ffmpeg_binary,
                        ffprobe_binary=settings.ffprobe_binary,
                    )
                except media.MediaError as exc:
                    raise PermanentJobError(str(exc)) from exc
                kept = style_edit.keep_ranges(cuts, duration)
                render_duration = round(sum(end - start for start, end in kept), 3)
                if render_duration < style_edit.MIN_EDIT_SECONDS:
                    raise PermanentJobError(
                        "This clip has too little speech left after cutting dead space. "
                        "Turn off Cut dead space and try again."
                    )
                render_source = cleaned
                render_words = style_edit.remap_words(words, kept, render_duration)
                cleanup_info = {
                    "applied": True,
                    "cuts": cuts,
                    "removed_seconds": cleanup_plan["removed_seconds"],
                    "original_duration_seconds": round(duration, 3),
                    "cleaned_duration_seconds": render_duration,
                }
        await mark(22)

        output = tmpdir / "edit.mp4"
        try:
            result = await asyncio.to_thread(
                style_engines.render_clip,
                style_id,
                render_source,
                output,
                words=render_words,
                duration=render_duration,
                start_seconds=0.0,
                width=width,
                height=height,
                has_audio=has_audio,
                settings=settings,
                music_path=music_path if is_music_style else None,
                song_meta=song_meta if is_music_style else None,
                options=dict(edit.get("options") or {}),
                full=True,
            )
        except (style_kit.StylePlanError, style_kit.StyleRenderError) as exc:
            raise PermanentJobError(str(exc)) from exc
        await mark(85)

        music_info: dict[str, Any] | None = None
        if not is_music_style and music_path is not None and song_meta is not None:
            music_start = style_edit.music_start(song_meta, render_duration)
            mixed = tmpdir / "mixed.mp4"
            try:
                await asyncio.to_thread(
                    style_edit.mix_music_bed,
                    output,
                    mixed,
                    music_path=music_path,
                    duration=render_duration,
                    song_start=music_start,
                    ffmpeg_binary=settings.ffmpeg_binary,
                    voice_present=has_audio,
                )
            except style_edit.StyleEditError as exc:
                raise PermanentJobError(str(exc)) from exc
            output = mixed
            music_info = {
                "song_id": str(song["id"]) if song is not None else None,
                "bpm": song.get("bpm") if song is not None else None,
                "start_seconds": music_start,
                "ducked": True,
            }
        await mark(92)

        storage_key = edit.get("storage_key") or (
            f"projects/{source['project_id']}/style-edits/{edit_id}/{style_id}.mp4"
        )
        await ctx.storage.upload_bytes(storage_key, output.read_bytes(), "video/mp4")

    plan = dict(result.get("plan") or {})
    plan["edit_meta"] = {
        "style_id": style_id,
        "cut_dead_space": cut_dead_space,
        "cleanup": cleanup_info,
        "music": music_info,
    }
    await mark(
        100,
        status="ready",
        storage_key=storage_key,
        duration_seconds=float(result["duration_seconds"]),
        width=int(result["width"]),
        height=int(result["height"]),
        plan=plan,
        error=None,
    )
    return {
        "edit_id": str(edit_id),
        "footage_id": str(source["id"]),
        "style_id": style_id,
        "duration_seconds": result["duration_seconds"],
        "width": result["width"],
        "height": result["height"],
        "size_bytes": result["size_bytes"],
        "cleanup": cleanup_info,
        "music": music_info,
    }


async def handle_analyze_reference(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    """Analyze an uploaded reference video into a versioned editing blueprint."""
    settings = ctx.settings
    if not settings.ai_configured:
        raise PermanentJobError("GEMINI_API_KEY is not configured.")
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    raw_reference_id = (job.get("payload") or {}).get("reference_video_id")
    if not raw_reference_id:
        raise PermanentJobError("Job payload is missing reference_video_id.")
    try:
        reference_id = UUID(str(raw_reference_id))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid reference_video_id.") from exc
    user_id: UUID = job["user_id"]
    async with ctx.pool.connection() as conn:
        reference = await references_repo.get_reference_row(conn, user_id, reference_id)
        if reference is None:
            raise PermanentJobError("Reference video not found.")
        await references_repo.update_reference_fields(
            conn, reference_id, {"analysis_status": "processing", "analysis_error": None}
        )
    original_key = reference.get("original_storage_key")
    if not original_key:
        raise PermanentJobError("The reference video has no uploaded file.")
    project_id: UUID | None = reference.get("project_id")
    key_base = (
        f"projects/{project_id}/references/{reference_id}"
        if project_id
        else f"references/{reference_id}"
    )
    notes: list[str] = []
    await _progress(ctx, job["id"], 5)

    with tempfile.TemporaryDirectory(prefix="ce_reference_") as tmp:
        tmpdir = Path(tmp)
        source = tmpdir / "source"
        await ctx.storage.download_to_file(original_key, source)
        await _progress(ctx, job["id"], 12)

        file_size = source.stat().st_size
        if file_size <= 0:
            raise PermanentJobError("The uploaded file is empty.")
        if file_size > settings.max_upload_bytes:
            raise PermanentJobError("The file is larger than the upload size limit.")
        try:
            probe = await asyncio.to_thread(
                media.probe_video, source, ffprobe_binary=settings.ffprobe_binary
            )
            await asyncio.to_thread(
                media.validate_video, probe, max_seconds=settings.reference_max_seconds
            )
        except media.MediaError as exc:
            raise PermanentJobError(str(exc)) from exc
        duration = float(probe["duration_seconds"])
        fps = float(probe["fps"] or 30.0)
        orientation = str(probe["orientation"])

        # Thumbnail
        thumb_path = tmpdir / "thumbnail.jpg"
        await asyncio.to_thread(
            media.generate_thumbnail,
            source,
            thumb_path,
            at_seconds=min(1.0, duration * 0.1),
            width=settings.thumbnail_width,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        thumbnail_key = f"{key_base}/thumbnail.jpg"
        await ctx.storage.upload_bytes(thumbnail_key, thumb_path.read_bytes(), "image/jpeg")

        # Preview proxy (H.264/AAC MP4)
        proxy_path = tmpdir / "proxy.mp4"
        await asyncio.to_thread(
            media.generate_proxy,
            source,
            proxy_path,
            max_edge=settings.proxy_max_edge,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        proxy_key = f"{key_base}/proxy.mp4"
        await ctx.storage.upload_bytes(proxy_key, proxy_path.read_bytes(), "video/mp4")
        await _progress(ctx, job["id"], 28)

        # 1. Hard cuts (measured)
        min_scene_len = max(1, int(round(fps * settings.reference_min_cut_seconds)))
        cuts = await asyncio.to_thread(
            media.detect_scenes,
            proxy_path,
            duration,
            max_scenes=settings.reference_max_segments,
            threshold=settings.reference_cut_threshold,
            min_scene_len=min_scene_len,
        )
        if len(cuts) >= settings.reference_max_segments:
            notes.append(
                "The cut count reached the segment limit; later cuts were merged into the last segment."
            )
        await _progress(ctx, job["id"], 38)

        # 2. Frames: framing, motion, zoom, palette (measured)
        frames_dir = tmpdir / "frames"
        try:
            measured = await asyncio.to_thread(
                frame_analysis.analyze_segments,
                proxy_path,
                cuts,
                frame_dir=frames_dir,
            )
        except frame_analysis.FrameAnalysisError as exc:
            raise PermanentJobError(str(exc)) from exc
        await _progress(ctx, job["id"], 50)

        # 3. Audio: speech transcript + measured onset / tempo / loudness facts
        wav_path = tmpdir / "audio.wav"
        has_audio = await asyncio.to_thread(
            media.extract_audio_wav, proxy_path, wav_path, ffmpeg_binary=settings.ffmpeg_binary
        )
        transcript: list[dict[str, Any]] = []
        transcript_language: str | None = None
        samples: Any = None
        if has_audio:
            try:
                samples = await asyncio.to_thread(media.load_wav_mono, wav_path)
            except media.MediaError as exc:
                notes.append(f"Audio samples could not be loaded: {str(exc)[:120]}")
            if settings.transcription_enabled:
                try:
                    result = await asyncio.to_thread(transcription.transcribe_wav, wav_path, settings)
                except transcription.TranscriptionUnavailable as exc:
                    raise RuntimeError(str(exc)) from exc
                transcript_language = result.get("language")
                transcript = list(result.get("segments") or [])
            else:
                notes.append(
                    "Transcription is disabled on the backend; the blueprint has no speech transcript."
                )
        else:
            notes.append("The reference video has no audio stream.")
        speech_spans = [
            (float(item["start_seconds"]), float(item["end_seconds"])) for item in transcript
        ]
        audio_result = await asyncio.to_thread(
            audio_analysis.analyze_audio,
            samples,
            sample_rate=16000,
            duration_seconds=duration,
            speech_spans=speech_spans,
        )
        await _progress(ctx, job["id"], 62)

        # 4. Gemini semantic pass with measured facts + sampled still frames
        frame_indexes = list(range(len(measured)))
        if len(frame_indexes) > settings.reference_max_ai_frames:
            step = len(frame_indexes) / float(settings.reference_max_ai_frames)
            frame_indexes = sorted(
                {min(len(measured) - 1, int(i * step)) for i in range(settings.reference_max_ai_frames)}
            )
            notes.append(
                f"Frames from {len(frame_indexes)} of {len(measured)} segments were sent to Gemini "
                "to stay within the image limit."
            )
        ai_frames: list[dict[str, Any]] = []
        for position in frame_indexes:
            item = measured[position]
            path = item.get("frame_path")
            if not path or not Path(path).exists():
                continue
            ai_frames.append(
                {
                    "index": int(item["index"]),
                    "timestamp": round(
                        (float(item["start_seconds"]) + float(item["end_seconds"])) / 2.0, 2
                    ),
                    "data": Path(path).read_bytes(),
                    "mime": "image/jpeg",
                }
            )
        try:
            analysis = await gemini.analyze_reference(
                settings,
                duration_seconds=duration,
                width=int(probe["width"]),
                height=int(probe["height"]),
                orientation=orientation,
                segments=measured,
                transcript=transcript,
                frames=ai_frames,
            )
        except gemini.GeminiError as exc:
            raise RuntimeError(str(exc)) from exc
        await _progress(ctx, job["id"], 78)

        # 5. Merge with measured timestamps and validate the blueprint schema
        try:
            blueprint = references_service.build_blueprint(
                duration_seconds=duration,
                width=int(probe["width"]),
                height=int(probe["height"]),
                fps=fps,
                orientation=orientation,
                title=reference.get("title"),
                measured_segments=measured,
                gemini_result=analysis,
                transcript=transcript,
                audio=audio_result,
                model=settings.gemini_model,
                generated_at=_iso_now(),
                transcript_language=transcript_language,
                notes=notes,
            )
        except references_service.BlueprintError as exc:
            raise RuntimeError(f"Blueprint validation failed: {exc}") from exc
        await _progress(ctx, job["id"], 88)

    metadata = dict(reference.get("metadata") or {})
    metadata.update(
        {
            "probe": probe["raw"],
            "has_audio": has_audio,
            "analyzed_at": _iso_now(),
            "analysis_model": settings.gemini_model,
            "transcript_language": transcript_language,
            "transcript_segments": len(transcript),
            "cuts": len(cuts),
            "notes": notes,
        }
    )
    async with ctx.pool.connection() as conn:
        # Keep the name of the latest version so a user rename survives re-analysis.
        previous = await references_repo.get_latest_blueprint(conn, user_id, reference_id)
        blueprint_name = (
            previous["name"]
            if previous is not None
            else (blueprint["summary"].get("topic") or reference.get("title") or "Reference")[:120]
        )
        saved = await references_repo.create_blueprint(
            conn,
            user_id,
            reference_id,
            project_id,
            name=blueprint_name,
            blueprint=blueprint,
        )
        await references_repo.update_reference_fields(
            conn,
            reference_id,
            {
                "analysis_status": "ready",
                "analysis_error": None,
                "proxy_storage_key": proxy_key,
                "thumbnail_storage_key": thumbnail_key,
                "duration_seconds": probe["duration_seconds"],
                "width": probe["width"],
                "height": probe["height"],
                "fps": probe["fps"],
                "orientation": probe["orientation"],
                "size_bytes": probe["size_bytes"] or file_size,
                "mime_type": probe["mime_type"] or reference.get("mime_type"),
                "metadata": metadata,
            },
        )
    await _progress(ctx, job["id"], 95)
    return {
        "reference_video_id": str(reference_id),
        "blueprint_id": str(saved["id"]),
        "blueprint_version": saved["version"],
        "segments": len(blueprint["segments"]),
        "cuts_per_minute": blueprint["pacing"]["cuts_per_minute"],
        "transcript_segments": len(transcript),
        "frames_sent": len(ai_frames),
        "has_audio": has_audio,
    }


def _content_id_from_job(job: dict[str, Any]) -> UUID:
    raw = (job.get("payload") or {}).get("content_item_id")
    if not raw:
        raise PermanentJobError("Job payload is missing content_item_id.")
    try:
        return UUID(str(raw))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid content_item_id.") from exc


async def handle_match_footage(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    """Match each blueprint segment to project footage and build the timeline."""
    settings = ctx.settings
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    if not settings.embeddings_configured:
        raise PermanentJobError("Footage matching needs embeddings on the worker host.")
    user_id: UUID = job["user_id"]
    content_id = _content_id_from_job(job)
    async with ctx.pool.connection() as conn:
        content = await recreation_repo.get_content_row(conn, user_id, content_id)
        if content is None:
            raise PermanentJobError("Content item not found.")
        if not content.get("blueprint_id") or not content.get("project_id"):
            raise PermanentJobError(
                "The blueprint or project for this content item no longer exists."
            )
        blueprint_row = await references_repo.get_blueprint(
            conn, user_id, content["blueprint_id"]
        )
        if blueprint_row is None:
            raise PermanentJobError(
                "The blueprint for this content item no longer exists."
            )
        reference = await references_repo.get_reference_row(
            conn, user_id, blueprint_row["reference_video_id"]
        )
        await recreation_repo.update_content_fields(
            conn, content_id, {"status": "matching", "error": None}
        )
    try:
        blueprint = BlueprintDocument.model_validate(blueprint_row["blueprint"]).model_dump(
            mode="json"
        )
    except Exception as exc:  # noqa: BLE001 - invalid stored blueprint cannot be matched
        raise PermanentJobError(f"The stored blueprint is not valid: {exc}") from exc
    project_id: UUID = content["project_id"]
    notes: list[str] = []
    await _progress(ctx, job["id"], 8)

    segments = blueprint["segments"]
    with tempfile.TemporaryDirectory(prefix="ce_match_") as tmp:
        tmpdir = Path(tmp)
        frame_paths: list[Path] = []
        frame_segment_indexes: list[int] = []
        reference_key = None
        if reference is not None:
            reference_key = reference.get("proxy_storage_key") or reference.get(
                "original_storage_key"
            )
        if reference_key:
            reference_media = tmpdir / "reference.mp4"
            try:
                await ctx.storage.download_to_file(reference_key, reference_media)
            except Exception as exc:  # noqa: BLE001 - keep text matching when the reference file is gone
                logger.warning(
                    "could not download the reference video for frame matching",
                    extra={"content_item_id": str(content_id), "error": str(exc)},
                )
                notes.append(
                    "The reference video could not be downloaded; visual matching was skipped."
                )
            else:
                for segment in segments:
                    midpoint = (
                        float(segment["start_seconds"]) + float(segment["end_seconds"])
                    ) / 2.0
                    frame_path = tmpdir / f"ref_{segment['index']}.jpg"
                    try:
                        await asyncio.to_thread(
                            media.generate_thumbnail,
                            reference_media,
                            frame_path,
                            at_seconds=midpoint,
                            width=480,
                            ffmpeg_binary=settings.ffmpeg_binary,
                        )
                        frame_paths.append(frame_path)
                        frame_segment_indexes.append(int(segment["index"]))
                    except media.MediaError:
                        notes.append(
                            f"The reference frame for segment {segment['index']} could not be extracted; "
                            "that segment used text matching only."
                        )
        else:
            notes.append(
                "The reference video is no longer available; visual matching was skipped."
            )
        semantic_queries = [
            str(segment["replacement_requirement"]["semantic_query"]) for segment in segments
        ]
        await _progress(ctx, job["id"], 20)
        try:
            text_vectors = await asyncio.to_thread(ctx.embeddings.embed_texts, semantic_queries)
            image_vectors = (
                await asyncio.to_thread(ctx.embeddings.embed_images, frame_paths)
                if frame_paths
                else []
            )
        except EmbeddingsUnavailable as exc:
            raise RuntimeError(str(exc)) from exc
        await _progress(ctx, job["id"], 35)

    semantic_vectors = text_vectors
    image_by_segment: dict[int, list[float]] = {
        segment_index: vector
        for segment_index, vector in zip(frame_segment_indexes, image_vectors)
    }

    matches_segments: list[MatchSegment] = []
    used_assets: set[UUID] = set()
    async with ctx.pool.connection() as conn:
        for position, segment in enumerate(segments):
            requirement = segment["replacement_requirement"]
            needed = float(segment["duration_seconds"])
            requested_orientation = requirement.get("orientation")
            orientation = (
                requested_orientation
                if requested_orientation in ("portrait", "landscape", "square")
                else None
            )
            semantic_vector = semantic_vectors[position]
            frame_vector = image_by_segment.get(int(segment["index"]))
            text_hits = await recreation_repo.search_text_lane(
                conn,
                user_id,
                project_id,
                semantic_vector,
                orientation=orientation,
                min_duration=needed,
                limit=settings.match_candidates,
            )
            visual_hits: list[dict[str, Any]] = []
            if frame_vector is not None:
                visual_hits = await recreation_repo.search_visual_lane(
                    conn,
                    user_id,
                    project_id,
                    frame_vector,
                    orientation=orientation,
                    min_duration=needed,
                    limit=settings.match_candidates,
                )
            footage_ids = {hit["footage_id"] for hit in text_hits} | {
                hit["footage_id"] for hit in visual_hits
            }
            assets = await recreation_repo.get_assets_by_ids(
                conn, user_id, list(footage_ids)
            )
            scenes = await recreation_repo.get_scenes_for_assets(
                conn, user_id, list(assets.keys())
            )
            text_embeddings = await recreation_repo.get_text_embeddings(
                conn, user_id, list(assets.keys())
            )
            scene_ids = [scene["id"] for rows in scenes.values() for scene in rows]
            scene_embeddings = await recreation_repo.get_scene_embeddings(
                conn, user_id, scene_ids
            )
            raw_candidates: list[dict[str, Any]] = []
            for footage_id, asset in assets.items():
                if asset["status"] != "ready" or asset["project_id"] != project_id:
                    continue
                asset_duration = float(asset.get("duration_seconds") or 0.0)
                if asset_duration < needed - recreation_service.DURATION_EPSILON:
                    continue
                if orientation and asset["orientation"] != orientation:
                    continue
                text_similarity = recreation_service.clamp_similarity(
                    recreation_service.cosine_similarity(
                        semantic_vector, text_embeddings.get(footage_id) or []
                    )
                )
                fit = recreation_service.duration_fit(asset_duration, needed)
                for scene in scenes.get(footage_id, []):
                    in_out = recreation_service.select_in_out(
                        float(scene["start_seconds"]),
                        float(scene["end_seconds"]),
                        asset_duration,
                        needed,
                    )
                    if in_out is None:
                        continue
                    scene_vector = scene_embeddings.get(scene["id"])
                    has_visual = bool(scene_vector and frame_vector)
                    visual_similarity = (
                        recreation_service.clamp_similarity(
                            recreation_service.cosine_similarity(frame_vector, scene_vector)
                        )
                        if has_visual
                        else 0.0
                    )
                    raw_candidates.append(
                        {
                            "asset": asset,
                            "scene": scene,
                            "asset_duration": asset_duration,
                            "footage_id": footage_id,
                            "scene_id": scene["id"],
                            "text_similarity": text_similarity,
                            "visual_similarity": visual_similarity,
                            "has_visual": has_visual,
                            "duration_fit": fit,
                            "in_out": in_out,
                        }
                    )
            ranked: list[MatchCandidate] = []
            for raw in raw_candidates:
                asset = raw["asset"]
                scene = raw["scene"]
                unused = raw["footage_id"] not in used_assets
                score = recreation_service.score_candidate(
                    text_similarity=raw["text_similarity"],
                    visual_similarity=raw["visual_similarity"],
                    has_visual=raw["has_visual"],
                    fit=raw["duration_fit"],
                    unused=unused,
                )
                ranked.append(
                    MatchCandidate(
                        candidate_id=recreation_service.candidate_id(
                            str(raw["footage_id"]), str(raw["scene_id"])
                        ),
                        footage_id=raw["footage_id"],
                        scene_id=raw["scene_id"],
                        footage_title=asset.get("title") or asset["filename"],
                        filename=asset["filename"],
                        footage_duration_seconds=raw["asset_duration"],
                        width=asset.get("width"),
                        height=asset.get("height"),
                        orientation=asset.get("orientation") or "unknown",
                        source_start_seconds=raw["in_out"][0],
                        source_end_seconds=raw["in_out"][1],
                        scene_start_seconds=round(float(scene["start_seconds"]), 3),
                        scene_end_seconds=round(float(scene["end_seconds"]), 3),
                        text_similarity=round(raw["text_similarity"], 4),
                        visual_similarity=round(raw["visual_similarity"], 4),
                        duration_fit=round(raw["duration_fit"], 4),
                        score=score,
                        unused=unused,
                    )
                )
            ranked.sort(key=lambda item: (-item.score, str(item.footage_id), str(item.scene_id or "")))
            top = ranked[: settings.match_candidates]
            best_score = top[0].score if top else None
            selected_id: str | None = None
            reason: str | None = None
            if not top:
                reason = "no_candidates"
                notes.append(
                    f"Segment {segment['index']} has no eligible footage in this project."
                )
            elif best_score is not None and best_score < settings.match_min_score:
                reason = "below_threshold"
            else:
                assert top
                selected_id = top[0].candidate_id
                used_assets.add(top[0].footage_id)
            matches_segments.append(
                MatchSegment(
                    segment_index=int(segment["index"]),
                    role=str((segment.get("content") or {}).get("role") or "other"),
                    duration_seconds=needed,
                    semantic_query=str(requirement["semantic_query"]),
                    visual_query=str(requirement["visual_query"]),
                    selected_candidate_id=selected_id,
                    missing=selected_id is None,
                    reason=reason,
                    best_score=best_score,
                    candidates=top,
                )
            )
            await _progress(
                ctx,
                job["id"],
                40 + int(45 * (position + 1) / max(1, len(segments))),
            )

    matched_count = sum(1 for item in matches_segments if item.selected_candidate_id)
    matches = ContentMatches(
        segments=matches_segments,
        matched_count=matched_count,
        missing_count=len(matches_segments) - matched_count,
        text_model=settings.embedding_text_model,
        image_model=settings.embedding_image_model,
        matched_at=_iso_now(),
        notes=notes,
    )
    matches_payload = matches.model_dump(mode="json")
    brand_payload: dict[str, Any] | None = None
    brand_assets: list[dict[str, Any]] = []
    if content.get("brand_kit_id"):
        async with ctx.pool.connection() as conn:
            kit_row = await brand_repo.get_brand_kit(
                conn, user_id, UUID(str(content["brand_kit_id"]))
            )
            if kit_row is not None:
                brand_assets = await brand_repo.list_brand_assets(
                    conn, user_id, UUID(str(content["brand_kit_id"]))
                )
                brand_payload = brand_service.kit_payload(kit_row)
    try:
        timeline = recreation_service.build_timeline(
            blueprint,
            matches_payload["segments"],
            content_item_id=str(content_id),
            blueprint_id=str(blueprint_row["id"]),
            blueprint_version=int(blueprint_row["version"]),
            reference_video_id=str(blueprint_row["reference_video_id"]),
            brand_kit_id=str(content["brand_kit_id"]) if content.get("brand_kit_id") else None,
            brand_kit=brand_payload,
            brand_assets=brand_assets,
        )
    except recreation_service.TimelineError as exc:
        raise RuntimeError(f"Timeline validation failed: {exc}") from exc
    metadata = dict(content.get("metadata") or {})
    metadata["matches"] = matches_payload
    metadata["last_matched_at"] = matches.matched_at
    status = (
        "ready_to_render"
        if timeline and matches.missing_count == 0
        else "draft"
    )
    async with ctx.pool.connection() as conn:
        await recreation_repo.update_content_fields(
            conn,
            content_id,
            {
                "status": status,
                "timeline": timeline,
                "metadata": metadata,
                "error": None,
            },
        )
    await _progress(ctx, job["id"], 95)
    return {
        "content_item_id": str(content_id),
        "status": status,
        "segments": len(matches_segments),
        "matched_count": matches.matched_count,
        "missing_count": matches.missing_count,
        "timeline_duration_seconds": timeline.get("duration_seconds") if timeline else 0.0,
        "clips": len(timeline.get("clips") or []),
        "frames_used": len(image_by_segment),
    }


async def handle_render_video(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    """Render a content item timeline to MP4 with FFmpeg."""
    settings = ctx.settings
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    payload = job.get("payload") or {}
    raw_render_id = payload.get("render_id")
    if not raw_render_id:
        raise PermanentJobError("Job payload is missing render_id.")
    try:
        render_id = UUID(str(raw_render_id))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid render_id.") from exc
    user_id: UUID = job["user_id"]
    async with ctx.pool.connection() as conn:
        render = await recreation_repo.get_render(conn, user_id, render_id)
        if render is None:
            raise PermanentJobError("Render not found.")
        content = await recreation_repo.get_content_row(
            conn, user_id, render["content_item_id"]
        )
        if content is None:
            raise PermanentJobError("Content item not found.")
        if render["status"] not in ("queued", "processing"):
            return {"render_id": str(render_id), "skipped": f"render_{render['status']}"}
        await recreation_repo.update_render_fields(
            conn,
            render_id,
            {
                "status": "processing",
                "progress": 5,
                "started_at": datetime.now(timezone.utc),
                "error": None,
            },
        )
        await recreation_repo.update_content_fields(
            conn, content["id"], {"status": "rendering", "error": None}
        )

    snapshot = render.get("timeline_snapshot") or content.get("timeline") or {}
    try:
        timeline = recreation_service.validate_timeline(snapshot)
    except recreation_service.TimelineError as exc:
        raise PermanentJobError(f"Timeline is not valid: {exc}") from exc
    if timeline.duration_seconds > settings.render_max_seconds:
        raise PermanentJobError(
            f"Timeline is longer than the {int(settings.render_max_seconds)} second render limit."
        )
    options = dict(render.get("render_options") or {})
    width = int(options.get("width") or timeline.canvas.width)
    height = int(options.get("height") or timeline.canvas.height)
    fps = float(options.get("fps") or timeline.canvas.fps or 30.0)
    crf = int(options.get("crf") or 20)
    if width < 2 or height < 2:
        raise PermanentJobError("Render size is not valid.")
    await _progress(ctx, job["id"], 10)
    caption_style = timeline.captions.style.model_dump(mode="json")
    caption_items: list[dict[str, Any]] = []
    if str(caption_style.get("preset") or "bold_block") != "none":
        caption_items = [
            {
                "start_seconds": float(segment.start_seconds),
                "end_seconds": float(segment.end_seconds),
                "text": segment.text,
                "position": segment.position.model_dump(mode="json"),
            }
            for segment in timeline.captions.segments
        ]
    overlay_items: list[dict[str, Any]] = []
    for overlay in timeline.overlays:
        if overlay.asset_kind not in ("logo", "watermark") or not overlay.storage_key:
            continue
        overlay_items.append(
            {
                "storage_key": overlay.storage_key,
                "start_seconds": float(overlay.start_seconds),
                "end_seconds": float(overlay.end_seconds),
                "position": overlay.position.model_dump(mode="json"),
                "width": float(overlay.size.width),
                "opacity": float(overlay.opacity),
            }
        )
    timeline_meta = timeline.metadata or {}
    intro_spec = timeline_meta.get("brand_intro")
    outro_spec = timeline_meta.get("brand_outro")
    if not isinstance(intro_spec, dict):
        intro_spec = None
    if not isinstance(outro_spec, dict):
        outro_spec = None
    project_id: UUID | None = content.get("project_id")
    key_base = (
        f"projects/{project_id}/renders/{render_id}"
        if project_id
        else f"renders/{render_id}"
    )

    with tempfile.TemporaryDirectory(prefix="ce_render_") as tmp:
        tmpdir = Path(tmp)
        outputs_ready = False
        downloaded: dict[UUID, dict[str, Any]] = {}
        clips_input: list[dict[str, Any]] = []
        for index, clip in enumerate(timeline.clips):
            source = clip.source
            footage = downloaded.get(source.footage_id)
            if footage is None:
                async with ctx.pool.connection() as conn:
                    asset = await footage_repo.get_asset(conn, user_id, source.footage_id)
                if asset is None or asset["status"] != "ready":
                    raise PermanentJobError(
                        "A matched footage clip is missing or no longer ready. Match footage again."
                    )
                key = asset.get("proxy_storage_key") or asset.get("original_storage_key")
                if not key:
                    raise PermanentJobError("A matched footage clip has no stored file.")
                path = tmpdir / f"source_{source.footage_id}.mp4"
                await ctx.storage.download_to_file(key, path)
                try:
                    source_probe = await asyncio.to_thread(
                        media.probe_video, path, ffprobe_binary=settings.ffprobe_binary
                    )
                except media.MediaError as exc:
                    raise PermanentJobError(
                        f"A matched footage file cannot be read: {exc}"
                    ) from exc
                footage = {
                    "path": path,
                    "asset": asset,
                    "has_audio": bool(source_probe.get("has_audio")),
                }
                downloaded[source.footage_id] = footage
            asset_duration = float(footage["asset"].get("duration_seconds") or 0.0)
            start = max(0.0, float(source.source_start_seconds))
            end = float(source.source_end_seconds)
            if asset_duration > 0 and end > asset_duration + 0.05:
                end = min(end, asset_duration)
            if end - start <= 0.02:
                raise PermanentJobError(f"Clip {clip.id} has an empty source range.")
            clips_input.append(
                {
                    "path": footage["path"],
                    "start_seconds": start,
                    "end_seconds": end,
                    "has_audio": bool(footage["has_audio"] and clip.volume > 0),
                    "transition_out": clip.transition_out.model_dump(mode="json"),
                }
            )
            await _progress(
                ctx,
                job["id"],
                10 + int(35 * (index + 1) / max(1, len(timeline.clips))),
            )
        main_clip_count = len(clips_input)

        async def _brand_video_clip(spec: dict[str, Any], label: str) -> tuple[dict[str, Any], float] | None:
            key = str(spec.get("storage_key") or "")
            if not key:
                return None
            path = tmpdir / f"{label}.mp4"
            try:
                await ctx.storage.download_to_file(key, path)
                probe = await asyncio.to_thread(
                    media.probe_video, path, ffprobe_binary=settings.ffprobe_binary
                )
            except Exception as exc:  # noqa: BLE001 - keep the render error readable
                raise PermanentJobError(
                    f"The Brand Kit {label} video is missing or unreadable. "
                    "Upload it again or apply the Brand Kit again."
                ) from exc
            duration = round(
                min(float(probe["duration_seconds"]), settings.brand_intro_max_seconds), 3
            )
            if duration <= 0.05:
                return None
            return (
                {
                    "path": path,
                    "start_seconds": 0.0,
                    "end_seconds": duration,
                    "has_audio": bool(probe.get("has_audio")),
                    "transition_out": {"type": "cut", "duration_seconds": 0.0},
                },
                duration,
            )

        intro_seconds = 0.0
        outro_seconds = 0.0
        if intro_spec is not None:
            intro_clip = await _brand_video_clip(intro_spec, "intro")
            if intro_clip is not None:
                clips_input.insert(0, intro_clip[0])
                intro_seconds = intro_clip[1]
        if outro_spec is not None:
            outro_clip = await _brand_video_clip(outro_spec, "outro")
            if outro_clip is not None:
                clips_input.append(outro_clip[0])
                outro_seconds = outro_clip[1]
        total_planned = intro_seconds + timeline.duration_seconds + outro_seconds
        if total_planned > settings.render_max_seconds + 2 * settings.brand_intro_max_seconds:
            raise PermanentJobError(
                "The timeline plus Brand Kit intro and outro is longer than the render limit."
            )

        caption_render: list[dict[str, Any]] = []
        for item in caption_items:
            start_at = round(item["start_seconds"] + intro_seconds, 3)
            end_at = round(
                min(item["end_seconds"] + intro_seconds, intro_seconds + timeline.duration_seconds),
                3,
            )
            if end_at - start_at >= 0.05:
                caption_render.append(
                    {
                        "start_seconds": start_at,
                        "end_seconds": end_at,
                        "text": item["text"],
                        "position": item["position"],
                    }
                )
        overlay_render: list[dict[str, Any]] = []
        for index, item in enumerate(overlay_items):
            path = tmpdir / f"overlay_{index}.png"
            try:
                await ctx.storage.download_to_file(item["storage_key"], path)
            except Exception as exc:  # noqa: BLE001 - keep the render error readable
                raise PermanentJobError(
                    "A Brand Kit overlay file is missing. Upload it again or apply the Brand Kit again."
                ) from exc
            overlay_end = item["end_seconds"]
            if overlay_end >= timeline.duration_seconds - 0.05:
                overlay_end = timeline.duration_seconds + outro_seconds
            overlay_render.append(
                {
                    "path": path,
                    "position": item["position"],
                    "width": item["width"],
                    "opacity": item["opacity"],
                    "start_seconds": round(item["start_seconds"] + intro_seconds, 3),
                    "end_seconds": round(overlay_end + intro_seconds, 3),
                }
            )
        output = tmpdir / "render.mp4"
        try:
            await asyncio.to_thread(
                media.render_timeline,
                clips_input,
                output,
                width=width,
                height=height,
                fps=fps,
                ffmpeg_binary=settings.ffmpeg_binary,
                crf=crf,
                preset="veryfast",
                captions=caption_render,
                caption_style=caption_style,
                overlays=overlay_render,
                fonts_dir=settings.brand_fonts_path,
            )
            output_probe = await asyncio.to_thread(
                media.probe_video, output, ffprobe_binary=settings.ffprobe_binary
            )
        except media.MediaError as exc:
            raise PermanentJobError(f"FFmpeg could not render the timeline: {exc}") from exc
        await _progress(ctx, job["id"], 70)
        thumbnail_path = tmpdir / "thumbnail.jpg"
        thumbnail_key: str | None = f"{key_base}/thumbnail.jpg"
        try:
            await asyncio.to_thread(
                media.generate_thumbnail,
                output,
                thumbnail_path,
                at_seconds=min(1.0, float(output_probe["duration_seconds"]) * 0.1),
                width=settings.thumbnail_width,
                ffmpeg_binary=settings.ffmpeg_binary,
            )
        except media.MediaError:
            thumbnail_key = None
        output_key = f"{key_base}/render.mp4"
        size_bytes = output.stat().st_size
        await ctx.storage.upload_bytes(output_key, output.read_bytes(), "video/mp4")
        if thumbnail_key is not None and thumbnail_path.exists():
            await ctx.storage.upload_bytes(
                thumbnail_key, thumbnail_path.read_bytes(), "image/jpeg"
            )
        else:
            thumbnail_key = None
        outputs_ready = True
    await _progress(ctx, job["id"], 90)

    completed_at = datetime.now(timezone.utc)
    async with ctx.pool.connection() as conn:
        await recreation_repo.update_render_fields(
            conn,
            render_id,
            {
                "status": "ready",
                "progress": 100,
                "output_storage_key": output_key if outputs_ready else None,
                "thumbnail_storage_key": thumbnail_key,
                "duration_seconds": output_probe["duration_seconds"],
                "size_bytes": size_bytes,
                "error": None,
                "completed_at": completed_at,
            },
        )
        content_fields: dict[str, Any] = {"status": "review", "error": None}
        if thumbnail_key:
            content_fields["thumbnail_storage_key"] = thumbnail_key
        await recreation_repo.update_content_fields(conn, content["id"], content_fields)
    return {
        "render_id": str(render_id),
        "content_item_id": str(content["id"]),
        "status": "ready",
        "preview": bool(options.get("preview")),
        "width": width,
        "height": height,
        "fps": output_probe["fps"],
        "duration_seconds": output_probe["duration_seconds"],
        "size_bytes": size_bytes,
        "clips": main_clip_count,
        "captions": len(caption_render),
        "overlays": len(overlay_render),
        "intro_seconds": intro_seconds,
        "outro_seconds": outro_seconds,
    }


async def handle_sync_creator(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    raw_creator_id = (job.get("payload") or {}).get("creator_id")
    if not raw_creator_id:
        raise PermanentJobError("Job payload is missing creator_id.")
    try:
        creator_id = UUID(str(raw_creator_id))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid creator_id.") from exc
    user_id: UUID = job["user_id"]
    settings = ctx.settings
    async with ctx.pool.connection() as conn:
        creator = await research_repo.get_creator(conn, user_id, creator_id)
    if creator is None:
        raise PermanentJobError("Creator not found.")

    if ctx.youtube_client_factory is not None:
        client = ctx.youtube_client_factory()
    else:
        if not settings.youtube_configured:
            raise PermanentJobError(
                "YouTube research is not configured on the backend. Set YOUTUBE_API_KEY."
            )
        client = YouTubeClient(settings)

    await _progress(ctx, job["id"], 10)
    try:
        channel = await client.resolve_channel(str(creator["platform_account_id"]))
        uploads_playlist_id = channel.uploads_playlist_id
        if not uploads_playlist_id:
            raise PermanentJobError("This YouTube channel has no public uploads playlist.")
        await _progress(ctx, job["id"], 30)
        videos = await client.list_channel_videos(
            uploads_playlist_id, max_results=settings.research_max_videos
        )
    except YouTubeError as exc:
        if exc.retryable:
            raise RuntimeError(f"{exc}") from exc
        raise PermanentJobError(str(exc)) from exc

    await _progress(ctx, job["id"], 60)
    stats = research_service.score_creator_videos(
        [
            {
                "platform_video_id": video.video_id,
                "views": video.views,
                "likes": video.likes,
                "comments": video.comments,
                "shares": None,
                "saves": None,
                "published_at": video.published_at,
            }
            for video in videos
        ],
        window_videos=settings.research_window_videos,
        window_days=settings.research_window_days,
        min_videos=settings.research_min_videos,
    )
    scores = stats["scores"]
    now = datetime.now(timezone.utc)
    outlier_count = 0

    async with ctx.pool.connection() as conn:
        for video in videos:
            video_scores = scores.get(video.video_id, {})
            if video_scores.get("outlier_label") == "outlier":
                outlier_count += 1
            await research_repo.upsert_video(
                conn,
                user_id,
                creator_id,
                platform="youtube",
                platform_video_id=video.video_id,
                fields={
                    "url": video.url,
                    "title": video.title,
                    "description": video.description,
                    "thumbnail_url": video.thumbnail_url,
                    "published_at": video.published_at,
                    "duration_seconds": video.duration_seconds,
                    "views": video.views,
                    "likes": video.likes,
                    "comments": video.comments,
                    "shares": None,
                    "saves": None,
                    "engagement_rate": video_scores.get("engagement_rate"),
                    "outlier_score": video_scores.get("outlier_score"),
                    "metrics_collected_at": now,
                    "raw_metrics": video.raw,
                },
            )
        await research_repo.update_creator_fields(
            conn,
            creator_id,
            {
                "handle": channel.handle,
                "display_name": channel.title,
                "profile_url": channel.profile_url,
                "avatar_url": channel.avatar_url,
                "follower_count": channel.subscriber_count,
                "median_views": stats["median_views"],
                "median_engagement_rate": stats["median_engagement_rate"],
                "status": "active",
                "sync_error": None,
                "last_synced_at": now,
                "metadata": {
                    **(creator.get("metadata") or {}),
                    "uploads_playlist_id": uploads_playlist_id,
                    "description": channel.description[:1000],
                    "channel_video_count": channel.video_count,
                    "channel_view_count": channel.view_count,
                },
            },
        )

    await _progress(ctx, job["id"], 90)
    return {
        "creator_id": str(creator_id),
        "videos_fetched": len(videos),
        "videos_scored": stats["scored_videos"],
        "median_views": stats["median_views"],
        "median_engagement_rate": stats["median_engagement_rate"],
        "outliers": outlier_count,
    }


async def _youtube_account_client_for(
    ctx: WorkerContext, user_id: UUID
) -> YouTubeAccountClient:
    if ctx.youtube_account_client_factory is not None:
        return await ctx.youtube_account_client_factory(user_id)
    if not ctx.settings.youtube_publish_configured:
        raise PermanentJobError(
            "YouTube publishing is not configured on the backend. Set "
            "GOOGLE_OAUTH_CLIENT_ID, GOOGLE_OAUTH_CLIENT_SECRET and INTEGRATION_ENCRYPTION_KEY."
        )
    client = await load_youtube_account_client(ctx.pool, ctx.settings, user_id)
    if client is None:
        raise PermanentJobError(
            "YouTube is not connected for this account. Connect YouTube on the Insights page."
        )
    return client


async def _youtube_read_client(ctx: WorkerContext, user_id: UUID) -> Any:
    """OAuth client for the user's channel, or the API-key client for public data."""
    if ctx.youtube_account_client_factory is not None:
        return await ctx.youtube_account_client_factory(user_id)
    account_client = await load_youtube_account_client(ctx.pool, ctx.settings, user_id)
    if account_client is not None:
        return account_client
    if ctx.youtube_client_factory is not None:
        return ctx.youtube_client_factory()
    if ctx.settings.youtube_configured:
        return YouTubeClient(ctx.settings)
    raise PermanentJobError(
        "YouTube is not connected for this account and YOUTUBE_API_KEY is not set."
    )


def _youtube_read_error(exc: Exception) -> Exception:
    retryable = bool(getattr(exc, "retryable", False))
    if retryable:
        return RuntimeError(str(exc))
    return PermanentJobError(str(exc))


async def handle_publish_content(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    """Upload a ready render to YouTube and record the published post."""
    if ctx.storage is None:
        raise PermanentJobError("Object storage is not configured on the worker host.")
    payload = job.get("payload") or {}
    raw_id = payload.get("publication_id")
    if not raw_id:
        raise PermanentJobError("Job payload is missing publication_id.")
    try:
        publication_id = UUID(str(raw_id))
    except ValueError as exc:
        raise PermanentJobError("Job payload has an invalid publication_id.") from exc
    user_id: UUID = job["user_id"]
    async with ctx.pool.connection() as conn:
        publication = await insights_repo.get_publication(conn, user_id, publication_id)
        if publication is None:
            raise PermanentJobError("Publication not found.")
        if publication["status"] in ("published", "canceled"):
            return {
                "publication_id": str(publication_id),
                "skipped": f"publication_{publication['status']}",
            }
        render_id = publication.get("render_id")
        if render_id is None:
            raise PermanentJobError("The publication has no render to upload.")
        render = await recreation_repo.get_render(conn, user_id, render_id)
        if render is None or render["status"] != "ready" or not render.get("output_storage_key"):
            raise PermanentJobError("The render is not ready to publish.")
        await insights_repo.update_publication_fields(
            conn, publication_id, {"status": "publishing", "error": None}
        )

    await _progress(ctx, job["id"], 10)
    temp_dir = Path(tempfile.mkdtemp(prefix="ce_publish_"))
    video_path = temp_dir / "upload.mp4"
    try:
        await ctx.storage.download_to_file(str(render["output_storage_key"]), video_path)
        await _progress(ctx, job["id"], 35)
        client = await _youtube_account_client_for(ctx, user_id)
        try:
            uploaded = await client.upload_video(
                video_path,
                title=publication["title"],
                description=publication.get("description") or "",
                privacy=publication["privacy"],
                made_for_kids=bool(publication.get("made_for_kids")),
            )
        except YouTubeAccountError as exc:
            raise _youtube_read_error(exc) from exc
        finally:
            closer = getattr(client, "close", None)
            if closer is not None:
                await closer()
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    now = datetime.now(timezone.utc)
    async with ctx.pool.connection() as conn:
        await insights_repo.update_publication_fields(
            conn,
            publication_id,
            {
                "status": "published",
                "published_at": now,
                "external_post_id": uploaded["video_id"],
                "url": uploaded["url"],
                "error": None,
                "metadata": {
                    **(publication.get("metadata") or {}),
                    "upload": uploaded.get("raw") or {},
                },
            },
        )
    await _progress(ctx, job["id"], 100)
    return {
        "publication_id": str(publication_id),
        "external_post_id": uploaded["video_id"],
        "url": uploaded["url"],
    }


async def handle_collect_performance(
    ctx: WorkerContext, job: dict[str, Any]
) -> dict[str, Any]:
    """Fetch view statistics for published YouTube posts and store snapshots."""
    payload = job.get("payload") or {}
    content_raw = payload.get("content_item_id")
    content_item_id: UUID | None = None
    if content_raw:
        try:
            content_item_id = UUID(str(content_raw))
        except ValueError as exc:
            raise PermanentJobError("Job payload has an invalid content_item_id.") from exc
    platform = str(payload.get("platform") or "youtube")
    user_id: UUID = job["user_id"]
    async with ctx.pool.connection() as conn:
        publications = await insights_repo.list_published_publications(
            conn, user_id, content_item_id=content_item_id, platform=platform
        )
    if not publications:
        return {"publications": 0, "snapshots": 0}
    video_ids = [str(pub["external_post_id"]) for pub in publications if pub.get("external_post_id")]
    await _progress(ctx, job["id"], 20)
    stats: dict[str, dict[str, Any]] = {}
    client = await _youtube_read_client(ctx, user_id)
    try:
        for start in range(0, len(video_ids), 50):
            chunk = video_ids[start : start + 50]
            try:
                stats.update(await client.fetch_video_statistics(chunk))
            except (YouTubeAccountError, YouTubeError) as exc:
                raise _youtube_read_error(exc) from exc
    finally:
        closer = getattr(client, "close", None)
        if closer is not None:
            await closer()
    await _progress(ctx, job["id"], 70)
    now = datetime.now(timezone.utc)
    snapshots = 0
    async with ctx.pool.connection() as conn:
        for publication in publications:
            stat = stats.get(str(publication["external_post_id"]))
            if stat is None:
                continue
            views = stat.get("views")
            likes = stat.get("likes")
            comments = stat.get("comments")
            rate = insights_service.engagement_rate(views, likes, comments, None, None)
            await insights_repo.insert_performance(
                conn,
                user_id,
                content_item_id=publication["content_item_id"],
                platform=platform,
                platform_post_id=str(publication["external_post_id"]),
                url=publication.get("url"),
                published_at=publication.get("published_at"),
                captured_at=now,
                views=views,
                likes=likes,
                comments=comments,
                shares=None,
                saves=None,
                engagement_rate=rate,
                source="youtube" if platform == "youtube" else "other",
                raw_metrics=stat.get("raw") or {},
            )
            snapshots += 1
    await _progress(ctx, job["id"], 100)
    return {"publications": len(publications), "snapshots": snapshots}


async def handle_sync_comments(ctx: WorkerContext, job: dict[str, Any]) -> dict[str, Any]:
    """Fetch comment threads for published YouTube posts and upsert them."""
    payload = job.get("payload") or {}
    content_raw = payload.get("content_item_id")
    content_item_id: UUID | None = None
    if content_raw:
        try:
            content_item_id = UUID(str(content_raw))
        except ValueError as exc:
            raise PermanentJobError("Job payload has an invalid content_item_id.") from exc
    user_id: UUID = job["user_id"]
    async with ctx.pool.connection() as conn:
        publications = await insights_repo.list_published_publications(
            conn, user_id, content_item_id=content_item_id, platform="youtube"
        )
    if not publications:
        return {"publications": 0, "comments": 0}
    client = await _youtube_read_client(ctx, user_id)
    total = 0
    try:
        for index, publication in enumerate(publications):
            try:
                comments = await client.list_comments(
                    str(publication["external_post_id"]),
                    max_results=ctx.settings.comments_sync_max_results,
                )
            except (YouTubeAccountError, YouTubeError) as exc:
                raise _youtube_read_error(exc) from exc
            async with ctx.pool.connection() as conn:
                for comment in comments:
                    await insights_repo.upsert_comment(
                        conn,
                        user_id,
                        publication_id=publication["id"],
                        content_item_id=publication["content_item_id"],
                        platform="youtube",
                        platform_comment_id=comment["platform_comment_id"],
                        platform_parent_id=comment.get("platform_parent_id")
                        or str(publication["external_post_id"]),
                        author_name=comment.get("author_name"),
                        author_channel_id=comment.get("author_channel_id"),
                        text=comment["text"],
                        like_count=comment.get("like_count"),
                        published_at=comment.get("published_at"),
                        metadata=comment.get("metadata") or {},
                    )
                    total += 1
            progress = int(15 + (index + 1) / len(publications) * 75)
            await _progress(ctx, job["id"], progress)
    finally:
        closer = getattr(client, "close", None)
        if closer is not None:
            await closer()
    return {"publications": len(publications), "comments": total}


HANDLERS = {
    "ingest_footage": handle_ingest_footage,
    "transcribe_footage": handle_transcribe_footage,
    "analyze_footage": handle_analyze_footage,
    "embed_footage": handle_embed_footage,
    "sync_drive_folder": handle_sync_drive_folder,
    "suggest_clips": handle_suggest_clips,
    "extract_clip": handle_extract_clip,
    "cleanup_footage": handle_cleanup_footage,
    "render_style_preview": handle_render_style_preview,
    "render_style_edit": handle_render_style_edit,
    "analyze_reference": handle_analyze_reference,
    "match_footage": handle_match_footage,
    "render_video": handle_render_video,
    "sync_creator": handle_sync_creator,
    "publish_content": handle_publish_content,
    "collect_performance": handle_collect_performance,
    "sync_comments": handle_sync_comments,
}
