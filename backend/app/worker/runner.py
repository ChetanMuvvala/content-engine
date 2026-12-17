"""Worker job runner: claim, run, record success or failure with retry backoff."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from uuid import UUID

from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings
from app.db.repositories import jobs as jobs_repo
from app.services.embeddings import EmbeddingService
from app.services.storage import SupabaseStorage

logger = logging.getLogger("app.worker")

DriveClientFactory = Callable[[UUID], Awaitable[Any]]
YoutubeClientFactory = Callable[[], Any]
YoutubeAccountClientFactory = Callable[[UUID], Awaitable[Any]]


class PermanentJobError(Exception):
    """A job failure that must not be retried (bad input, missing config, etc.)."""


@dataclass
class WorkerContext:
    settings: Settings
    pool: AsyncConnectionPool
    storage: SupabaseStorage | None
    embeddings: EmbeddingService
    drive_client_factory: DriveClientFactory | None = None
    youtube_client_factory: YoutubeClientFactory | None = None
    youtube_account_client_factory: YoutubeAccountClientFactory | None = None
    handlers: dict[str, Callable[[WorkerContext, dict[str, Any]], Awaitable[dict[str, Any]]]] = field(
        default_factory=dict
    )


async def process_next_job(ctx: WorkerContext, worker_id: str) -> bool:
    """Claim and run one queued job. Returns False when the queue is empty."""
    from app.worker import handlers as worker_handlers

    async with ctx.pool.connection() as conn:
        job = await jobs_repo.claim_next_job(conn, worker_id, ctx.settings.job_lease_seconds)
    if job is None:
        return False

    job_id: UUID = job["id"]
    kind: str = job["kind"]
    logger.info(
        "job claimed",
        extra={
            "job_id": str(job_id),
            "kind": kind,
            "attempt": job["attempts"],
            "max_attempts": job["max_attempts"],
        },
    )

    handler_map = ctx.handlers or worker_handlers.HANDLERS
    handler = handler_map.get(kind)
    try:
        if handler is None:
            raise PermanentJobError(f"Unknown job kind: {kind}")
        result = await handler(ctx, job)
    except PermanentJobError as exc:
        await _record_failure(ctx, job, str(exc) or "Job failed.", retryable=False)
    except Exception as exc:  # noqa: BLE001 - keep the worker alive
        logger.exception("job failed with an unhandled error", extra={"job_id": str(job_id), "kind": kind})
        await _record_failure(ctx, job, f"{type(exc).__name__}: {exc}", retryable=True)
    else:
        async with ctx.pool.connection() as conn:
            await jobs_repo.succeed_job(conn, job_id, result)
        logger.info("job succeeded", extra={"job_id": str(job_id), "kind": kind})
    return True


async def _record_failure(
    ctx: WorkerContext,
    job: dict[str, Any],
    message: str,
    *,
    retryable: bool,
) -> None:
    from app.db.repositories import footage as footage_repo

    job_id: UUID = job["id"]
    kind: str = job["kind"]
    async with ctx.pool.connection() as conn:
        updated = await jobs_repo.fail_job(
            conn,
            job_id,
            message,
            retryable=retryable,
            backoff_seconds=ctx.settings.job_backoff_seconds,
        )
    if updated is None:
        return
    logger.warning(
        "job failed",
        extra={
            "job_id": str(job_id),
            "kind": kind,
            "status": updated["status"],
            "attempts": updated["attempts"],
        },
    )
    if updated["status"] != "failed":
        return

    payload = job.get("payload") or {}
    footage_id_raw = payload.get("footage_id")
    if kind == "analyze_reference" and payload.get("reference_video_id"):
        from app.db.repositories import references as references_repo

        try:
            async with ctx.pool.connection() as conn:
                await references_repo.update_reference_fields(
                    conn,
                    UUID(str(payload["reference_video_id"])),
                    {"analysis_status": "failed", "analysis_error": message[:1000]},
                )
        except Exception:  # noqa: BLE001
            logger.exception(
                "could not mark reference analysis failed", extra={"job_id": str(job_id)}
            )
    elif kind == "match_footage" and payload.get("content_item_id"):
        from app.db.repositories import recreation as recreation_repo

        try:
            async with ctx.pool.connection() as conn:
                await recreation_repo.update_content_fields(
                    conn,
                    UUID(str(payload["content_item_id"])),
                    {"status": "failed", "error": message[:1000]},
                )
        except Exception:  # noqa: BLE001
            logger.exception("could not mark content matching failed", extra={"job_id": str(job_id)})
    elif kind == "render_video" and payload.get("render_id"):
        from app.db.repositories import recreation as recreation_repo

        try:
            async with ctx.pool.connection() as conn:
                await recreation_repo.update_render_fields(
                    conn,
                    UUID(str(payload["render_id"])),
                    {
                        "status": "failed",
                        "error": message[:1000],
                        "completed_at": datetime.now(timezone.utc),
                    },
                )
                if payload.get("content_item_id"):
                    await recreation_repo.update_content_fields(
                        conn,
                        UUID(str(payload["content_item_id"])),
                        {"status": "failed", "error": message[:1000]},
                    )
        except Exception:  # noqa: BLE001
            logger.exception("could not mark render failed", extra={"job_id": str(job_id)})
    elif kind == "publish_content" and payload.get("publication_id"):
        from app.db.repositories import insights as insights_repo

        try:
            async with ctx.pool.connection() as conn:
                await insights_repo.update_publication_fields(
                    conn,
                    UUID(str(payload["publication_id"])),
                    {"status": "failed", "error": message[:1000]},
                )
        except Exception:  # noqa: BLE001
            logger.exception(
                "could not mark publication failed", extra={"job_id": str(job_id)}
            )
    elif kind == "render_style_preview" and payload.get("preview_id"):
        from app.db.repositories import style_previews as style_previews_repo

        try:
            async with ctx.pool.connection() as conn:
                await style_previews_repo.update_preview_fields(
                    conn,
                    UUID(str(payload["preview_id"])),
                    {"status": "failed", "error": message[:1000]},
                )
        except Exception:  # noqa: BLE001
            logger.exception(
                "could not mark style preview failed", extra={"job_id": str(job_id)}
            )
    elif kind == "render_style_edit" and payload.get("edit_id"):
        from app.db.repositories import style_edits as style_edits_repo

        try:
            async with ctx.pool.connection() as conn:
                await style_edits_repo.update_edit_fields(
                    conn,
                    UUID(str(payload["edit_id"])),
                    {"status": "failed", "error": message[:1000]},
                )
        except Exception:  # noqa: BLE001
            logger.exception("could not mark style edit failed", extra={"job_id": str(job_id)})
    elif kind == "sync_creator" and payload.get("creator_id"):
        from app.db.repositories import research as research_repo

        try:
            async with ctx.pool.connection() as conn:
                await research_repo.update_creator_fields(
                    conn,
                    UUID(str(payload["creator_id"])),
                    {"status": "error", "sync_error": message[:1000]},
                )
        except Exception:  # noqa: BLE001
            logger.exception("could not mark creator sync failed", extra={"job_id": str(job_id)})
    elif kind in ("ingest_footage", "cleanup_footage") and footage_id_raw:
        async with ctx.pool.connection() as conn:
            await footage_repo.update_asset_fields_any_user(
                conn,
                UUID(str(footage_id_raw)),
                {"status": "failed", "processing_error": message[:1000]},
            )
    elif kind in ("transcribe_footage", "analyze_footage") and footage_id_raw and ctx.settings.embeddings_configured:
        # Enrichment steps are optional for search: still embed what we have.
        try:
            async with ctx.pool.connection() as conn:
                await jobs_repo.create_job(
                    conn,
                    user_id=job["user_id"],
                    project_id=job.get("project_id"),
                    kind="embed_footage",
                    payload={"footage_id": str(footage_id_raw)},
                    entity_type="footage",
                    entity_id=UUID(str(footage_id_raw)),
                    dedupe_key=f"footage:{footage_id_raw}:embed",
                )
        except Exception:  # noqa: BLE001
            logger.exception("could not enqueue embed_footage after failure", extra={"job_id": str(job_id)})
