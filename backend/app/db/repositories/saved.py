from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

SAVED_COLUMNS = (
    "id, user_id, project_id, item_type, title, notes, reference_video_id, "
    "creator_video_id, edit_blueprint_id, content_item_id, data, created_at"
)


async def list_saved(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    item_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["s.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("(s.project_id = %s or s.project_id is null)")
        params.append(project_id)
    if item_type is not None:
        clauses.append("s.item_type = %s")
        params.append(item_type)
    where = " and ".join(clauses)
    async with conn.cursor() as cur:
        await cur.execute(
            f"select count(*) as total from public.saved_items s where {where}", params
        )
        count_row = await cur.fetchone()
        total = int(count_row["total"]) if count_row else 0
        await cur.execute(
            f"select {SAVED_COLUMNS} from public.saved_items s where {where} "
            "order by s.created_at desc limit %s offset %s",
            [*params, limit, offset],
        )
        rows = await cur.fetchall()
    return list(rows), total


async def find_duplicate(
    conn: AsyncConnection[Any],
    user_id: UUID,
    item_type: str,
    *,
    creator_video_id: UUID | None = None,
    edit_blueprint_id: UUID | None = None,
    reference_video_id: UUID | None = None,
) -> dict[str, Any] | None:
    pointer_column: str | None = None
    pointer_value: UUID | None = None
    if creator_video_id is not None:
        pointer_column, pointer_value = "creator_video_id", creator_video_id
    elif edit_blueprint_id is not None:
        pointer_column, pointer_value = "edit_blueprint_id", edit_blueprint_id
    elif reference_video_id is not None:
        pointer_column, pointer_value = "reference_video_id", reference_video_id
    if pointer_column is None or pointer_value is None:
        return None
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {SAVED_COLUMNS} from public.saved_items "
            f"where user_id = %s and item_type = %s and {pointer_column} = %s "
            "limit 1",
            (user_id, item_type, pointer_value),
        )
        return await cur.fetchone()


async def create_saved(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None,
    item_type: str,
    title: str,
    notes: str | None,
    reference_video_id: UUID | None,
    creator_video_id: UUID | None,
    edit_blueprint_id: UUID | None,
    content_item_id: UUID | None,
    data: dict[str, Any],
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.saved_items
              (user_id, project_id, item_type, title, notes, reference_video_id,
               creator_video_id, edit_blueprint_id, content_item_id, data)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            returning {SAVED_COLUMNS}
            """,
            (
                user_id,
                project_id,
                item_type,
                title,
                notes,
                reference_video_id,
                creator_video_id,
                edit_blueprint_id,
                content_item_id,
                Jsonb(data),
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_saved(
    conn: AsyncConnection[Any], user_id: UUID, saved_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {SAVED_COLUMNS} from public.saved_items "
            "where id = %s and user_id = %s",
            (saved_id, user_id),
        )
        return await cur.fetchone()


async def delete_saved(
    conn: AsyncConnection[Any], user_id: UUID, saved_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"delete from public.saved_items where id = %s and user_id = %s "
            f"returning {SAVED_COLUMNS}",
            (saved_id, user_id),
        )
        return await cur.fetchone()
