from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

JOB_COLUMNS = (
    "id, user_id, project_id, kind, status, progress, attempts, max_attempts, dedupe_key, "
    "entity_type, entity_id, payload, result, error, worker_id, locked_at, run_after, "
    "started_at, finished_at, created_at, updated_at"
)

ACTIVE_STATUSES = ("queued", "running")


async def create_job(
    conn: AsyncConnection[Any],
    *,
    user_id: UUID,
    project_id: UUID | None,
    kind: str,
    payload: dict[str, Any] | None = None,
    entity_type: str | None = None,
    entity_id: UUID | None = None,
    dedupe_key: str | None = None,
    max_attempts: int = 3,
    run_after: datetime | None = None,
) -> tuple[dict[str, Any], bool]:
    """Insert a job, or return the existing active job for the same dedupe key.

    ``run_after`` delays the job (for example a scheduled publication).
    """
    async with conn.cursor() as cur:
        if dedupe_key:
            await cur.execute(
                f"""
                insert into public.processing_jobs
                  (user_id, project_id, kind, dedupe_key, entity_type, entity_id, payload, max_attempts, run_after)
                values (%s, %s, %s, %s, %s, %s, %s, %s, coalesce(%s, now()))
                on conflict (kind, dedupe_key)
                  where dedupe_key is not null and status in ('queued', 'running')
                  do nothing
                returning {JOB_COLUMNS}
                """,
                (
                    user_id,
                    project_id,
                    kind,
                    dedupe_key,
                    entity_type,
                    entity_id,
                    Jsonb(payload or {}),
                    max_attempts,
                    run_after,
                ),
            )
            row = await cur.fetchone()
            if row is not None:
                return row, True
            await cur.execute(
                f"""
                select {JOB_COLUMNS} from public.processing_jobs
                where kind = %s and dedupe_key = %s and status in ('queued', 'running')
                limit 1
                """,
                (kind, dedupe_key),
            )
            existing = await cur.fetchone()
            if existing is None:
                raise RuntimeError("Active job conflict without an existing active job row.")
            return existing, False

        await cur.execute(
            f"""
            insert into public.processing_jobs
              (user_id, project_id, kind, entity_type, entity_id, payload, max_attempts, run_after)
            values (%s, %s, %s, %s, %s, %s, %s, coalesce(%s, now()))
            returning {JOB_COLUMNS}
            """,
            (
                user_id,
                project_id,
                kind,
                entity_type,
                entity_id,
                Jsonb(payload or {}),
                max_attempts,
                run_after,
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row, True


async def get_job(conn: AsyncConnection[Any], user_id: UUID, job_id: UUID) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {JOB_COLUMNS} from public.processing_jobs where id = %s and user_id = %s",
            (job_id, user_id),
        )
        return await cur.fetchone()


async def list_jobs(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    kind: str | None = None,
    status: str | None = None,
    project_id: UUID | None = None,
    entity_type: str | None = None,
    entity_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["user_id = %s"]
    params: list[Any] = [user_id]
    for column, value in (
        ("kind", kind),
        ("status", status),
        ("project_id", project_id),
        ("entity_type", entity_type),
        ("entity_id", entity_id),
    ):
        if value is not None:
            clauses.append(f"{column} = %s")
            params.append(value)
    query = (
        f"select {JOB_COLUMNS}, count(*) over() as total_count from public.processing_jobs "
        f"where {' and '.join(clauses)} order by created_at desc limit %s offset %s"
    )
    async with conn.cursor() as cur:
        await cur.execute(query, [*params, limit, offset])
        rows = await cur.fetchall()
    if not rows:
        return [], 0
    total = int(rows[0]["total_count"])
    items = [{key: value for key, value in row.items() if key != "total_count"} for row in rows]
    return items, total


async def requeue_expired_jobs(conn: AsyncConnection[Any], lease_seconds: int) -> int:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update public.processing_jobs
            set status = 'queued',
                worker_id = null,
                locked_at = null,
                run_after = now(),
                error = 'Job lease expired; returned to the queue.'
            where status = 'running'
              and locked_at < now() - (%s * interval '1 second')
            returning id
            """,
            (lease_seconds,),
        )
        return len(await cur.fetchall())


async def claim_next_job(
    conn: AsyncConnection[Any], worker_id: str, lease_seconds: int
) -> dict[str, Any] | None:
    await requeue_expired_jobs(conn, lease_seconds)
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            update public.processing_jobs
            set status = 'running',
                worker_id = %s,
                locked_at = now(),
                started_at = coalesce(started_at, now()),
                attempts = attempts + 1
            where id = (
                select id from public.processing_jobs
                where status = 'queued' and run_after <= now()
                order by run_after, created_at
                limit 1
                for update skip locked
            )
            returning {JOB_COLUMNS}
            """,
            (worker_id,),
        )
        return await cur.fetchone()


async def set_progress(conn: AsyncConnection[Any], job_id: UUID, progress: int) -> None:
    value = max(0, min(int(progress), 100))
    async with conn.cursor() as cur:
        await cur.execute(
            "update public.processing_jobs set progress = %s where id = %s and status = 'running'",
            (value, job_id),
        )


async def succeed_job(
    conn: AsyncConnection[Any], job_id: UUID, result: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            update public.processing_jobs
            set status = 'succeeded',
                progress = 100,
                result = %s,
                error = null,
                locked_at = null,
                finished_at = now()
            where id = %s
            returning {JOB_COLUMNS}
            """,
            (Jsonb(result or {}), job_id),
        )
        return await cur.fetchone()


async def fail_job(
    conn: AsyncConnection[Any],
    job_id: UUID,
    error: str,
    *,
    retryable: bool = True,
    backoff_seconds: float = 5.0,
) -> dict[str, Any] | None:
    """Record a failure. Retryable jobs go back to the queue until attempts run out."""
    message = error[:2000]
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            update public.processing_jobs
            set error = %s,
                worker_id = null,
                locked_at = null,
                status = case
                  when %s and attempts < max_attempts then 'queued'
                  else 'failed'
                end,
                run_after = case
                  when %s and attempts < max_attempts
                  then now() + (greatest(%s, 0) * attempts) * interval '1 second'
                  else run_after
                end,
                finished_at = case
                  when %s and attempts < max_attempts then null
                  else now()
                end
            where id = %s
            returning {JOB_COLUMNS}
            """,
            (message, retryable, retryable, backoff_seconds, retryable, job_id),
        )
        return await cur.fetchone()


async def retry_job(conn: AsyncConnection[Any], user_id: UUID, job_id: UUID) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            update public.processing_jobs
            set status = 'queued',
                progress = 0,
                attempts = 0,
                error = null,
                result = null,
                worker_id = null,
                locked_at = null,
                started_at = null,
                finished_at = null,
                run_after = now()
            where id = %s and user_id = %s and status in ('failed', 'canceled')
            returning {JOB_COLUMNS}
            """,
            (job_id, user_id),
        )
        return await cur.fetchone()


async def cancel_job(conn: AsyncConnection[Any], user_id: UUID, job_id: UUID) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            update public.processing_jobs
            set status = 'canceled', finished_at = now()
            where id = %s and user_id = %s and status = 'queued'
            returning {JOB_COLUMNS}
            """,
            (job_id, user_id),
        )
        return await cur.fetchone()


async def latest_jobs_for_entities(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    entity_type: str,
    entity_ids: list[UUID],
) -> dict[UUID, dict[str, Any]]:
    if not entity_ids:
        return {}
    async with conn.cursor() as cur:
        await cur.execute(
            """
            select distinct on (entity_id) id, entity_id, kind, status, progress, error
            from public.processing_jobs
            where user_id = %s and entity_type = %s and entity_id = any(%s)
            order by entity_id, created_at desc
            """,
            (user_id, entity_type, entity_ids),
        )
        rows = await cur.fetchall()
    return {row["entity_id"]: row for row in rows}


async def cancel_queued_jobs_for_entity(
    conn: AsyncConnection[Any], user_id: UUID, *, entity_type: str, entity_id: UUID
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update public.processing_jobs
            set status = 'canceled', finished_at = now()
            where user_id = %s and entity_type = %s and entity_id = %s and status = 'queued'
            """,
            (user_id, entity_type, entity_id),
        )
