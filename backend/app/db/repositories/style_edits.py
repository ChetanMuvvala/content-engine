from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

STYLE_EDIT_COLUMNS = (
    "id, user_id, project_id, footage_id, style_id, song_id, job_id, title, "
    "options, cut_dead_space, status, progress, storage_key, duration_seconds, "
    "width, height, plan, error, created_at, updated_at"
)

_UPDATABLE = {
    "job_id",
    "title",
    "status",
    "progress",
    "storage_key",
    "duration_seconds",
    "width",
    "height",
    "plan",
    "error",
}


async def create_edit(
    conn: AsyncConnection[Any],
    *,
    edit_id: UUID,
    user_id: UUID,
    project_id: UUID,
    footage_id: UUID,
    style_id: str,
    song_id: UUID | None,
    title: str,
    options: dict[str, str],
    cut_dead_space: bool,
    storage_key: str,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.style_edits
              (id, user_id, project_id, footage_id, style_id, song_id, title,
               options, cut_dead_space, status, progress, storage_key, plan, error)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'queued', 0, %s, '{{}}'::jsonb, null)
            returning {STYLE_EDIT_COLUMNS}
            """,
            (
                edit_id,
                user_id,
                project_id,
                footage_id,
                style_id,
                song_id,
                title,
                Jsonb(options),
                cut_dead_space,
                storage_key,
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_edit(
    conn: AsyncConnection[Any], user_id: UUID, edit_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {STYLE_EDIT_COLUMNS} from public.style_edits "
            "where id = %s and user_id = %s",
            (edit_id, user_id),
        )
        return await cur.fetchone()


async def list_for_project(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {STYLE_EDIT_COLUMNS} from public.style_edits "
            "where user_id = %s and project_id = %s "
            "order by created_at desc limit %s",
            (user_id, project_id, limit),
        )
        return list(await cur.fetchall())


async def list_for_footage(
    conn: AsyncConnection[Any], user_id: UUID, footage_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {STYLE_EDIT_COLUMNS} from public.style_edits "
            "where user_id = %s and footage_id = %s",
            (user_id, footage_id),
        )
        return list(await cur.fetchall())


async def delete_edit(
    conn: AsyncConnection[Any], user_id: UUID, edit_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"delete from public.style_edits where id = %s and user_id = %s "
            f"returning {STYLE_EDIT_COLUMNS}",
            (edit_id, user_id),
        )
        return await cur.fetchone()


async def update_edit_fields(
    conn: AsyncConnection[Any], edit_id: UUID, fields: dict[str, Any]
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_edit_fields.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "plan" else value)
    if not assignments:
        return None
    values.append(edit_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.style_edits set {', '.join(assignments)} "
            f"where id = %s returning {STYLE_EDIT_COLUMNS}",
            values,
        )
        return await cur.fetchone()
