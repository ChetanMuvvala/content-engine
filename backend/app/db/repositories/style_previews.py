from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

STYLE_PREVIEW_COLUMNS = (
    "id, user_id, project_id, footage_id, style_id, job_id, status, progress, "
    "storage_key, duration_seconds, width, height, plan, error, created_at, updated_at"
)

_UPDATABLE = {
    "job_id",
    "status",
    "progress",
    "storage_key",
    "duration_seconds",
    "width",
    "height",
    "plan",
    "error",
}


async def get_preview(
    conn: AsyncConnection[Any], user_id: UUID, preview_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {STYLE_PREVIEW_COLUMNS} from public.style_previews "
            "where id = %s and user_id = %s",
            (preview_id, user_id),
        )
        return await cur.fetchone()


async def get_for_footage(
    conn: AsyncConnection[Any], user_id: UUID, footage_id: UUID, style_id: str
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {STYLE_PREVIEW_COLUMNS} from public.style_previews "
            "where user_id = %s and footage_id = %s and style_id = %s",
            (user_id, footage_id, style_id),
        )
        return await cur.fetchone()


async def list_for_footage(
    conn: AsyncConnection[Any], user_id: UUID, footage_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {STYLE_PREVIEW_COLUMNS} from public.style_previews "
            "where user_id = %s and footage_id = %s",
            (user_id, footage_id),
        )
        return list(await cur.fetchall())


async def upsert_queued(
    conn: AsyncConnection[Any],
    *,
    user_id: UUID,
    project_id: UUID,
    footage_id: UUID,
    style_id: str,
    storage_key: str,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.style_previews
              (user_id, project_id, footage_id, style_id, status, progress,
               storage_key, plan, error, job_id)
            values (%s, %s, %s, %s, 'queued', 0, %s, '{{}}'::jsonb, null, null)
            on conflict (footage_id, style_id) do update
              set status = 'queued',
                  progress = 0,
                  storage_key = excluded.storage_key,
                  duration_seconds = null,
                  width = null,
                  height = null,
                  plan = '{{}}'::jsonb,
                  error = null,
                  job_id = null
            returning {STYLE_PREVIEW_COLUMNS}
            """,
            (user_id, project_id, footage_id, style_id, storage_key),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def update_preview_fields(
    conn: AsyncConnection[Any], preview_id: UUID, fields: dict[str, Any]
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_preview_fields.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "plan" else value)
    if not assignments:
        return None
    values.append(preview_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.style_previews set {', '.join(assignments)} "
            f"where id = %s returning {STYLE_PREVIEW_COLUMNS}",
            values,
        )
        return await cur.fetchone()
