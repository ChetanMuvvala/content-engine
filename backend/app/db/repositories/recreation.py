from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.db.repositories.footage import FOOTAGE_COLUMNS, SCENE_COLUMNS, vector_literal

CONTENT_COLUMNS = (
    "id, user_id, project_id, title, reference_video_id, blueprint_id, brand_kit_id, timeline, "
    "status, thumbnail_storage_key, error, metadata, created_at, updated_at"
)

RENDER_COLUMNS = (
    "id, user_id, content_item_id, job_id, status, progress, output_storage_key, "
    "thumbnail_storage_key, duration_seconds, size_bytes, error, timeline_snapshot, "
    "render_options, created_at, started_at, completed_at"
)

_CONTENT_UPDATABLE = {
    "title",
    "timeline",
    "status",
    "brand_kit_id",
    "thumbnail_storage_key",
    "error",
    "metadata",
}

_RENDER_UPDATABLE = {
    "job_id",
    "status",
    "progress",
    "output_storage_key",
    "thumbnail_storage_key",
    "duration_seconds",
    "size_bytes",
    "error",
    "started_at",
    "completed_at",
}

_PREFIXED_CONTENT = ", ".join(
    f"c.{column.strip()}" for column in CONTENT_COLUMNS.split(",")
)
_PREFIXED_RENDER = ", ".join(
    f"r.{column.strip()}" for column in RENDER_COLUMNS.split(",")
)

_CONTENT_SELECT = f"""
select {_PREFIXED_CONTENT},
  (
    select row_to_json(rd) from (
      select {_PREFIXED_RENDER}
      from public.renders r
      where r.content_item_id = c.id and r.user_id = c.user_id
      order by r.created_at desc
      limit 1
    ) rd
  ) as latest_render
from public.content_items c
"""


async def create_content(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID | None,
    *,
    title: str,
    reference_video_id: UUID | None,
    blueprint_id: UUID | None,
    brand_kit_id: UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.content_items
              (user_id, project_id, title, reference_video_id, blueprint_id, brand_kit_id,
               timeline, status, metadata)
            values (%s, %s, %s, %s, %s, %s, '{{}}'::jsonb, 'draft', %s)
            returning {CONTENT_COLUMNS}
            """,
            (
                user_id,
                project_id,
                title[:200] or "Untitled video",
                reference_video_id,
                blueprint_id,
                brand_kit_id,
                Jsonb(metadata or {}),
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_content_row(
    conn: AsyncConnection[Any], user_id: UUID, content_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {CONTENT_COLUMNS} from public.content_items "
            "where id = %s and user_id = %s",
            (content_id, user_id),
        )
        return await cur.fetchone()


async def get_content_row_any_user(
    conn: AsyncConnection[Any], content_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {CONTENT_COLUMNS} from public.content_items where id = %s",
            (content_id,),
        )
        return await cur.fetchone()


async def get_content(
    conn: AsyncConnection[Any], user_id: UUID, content_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"{_CONTENT_SELECT} where c.id = %s and c.user_id = %s",
            (content_id, user_id),
        )
        return await cur.fetchone()


async def list_content(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["c.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("c.project_id = %s")
        params.append(project_id)
    if status is not None:
        clauses.append("c.status = %s")
        params.append(status)
    where = " and ".join(clauses)
    async with conn.cursor() as cur:
        await cur.execute(
            f"select count(*) as total from public.content_items c where {where}",
            params,
        )
        count_row = await cur.fetchone()
        total = int(count_row["total"]) if count_row else 0
        await cur.execute(
            f"{_CONTENT_SELECT} where {where} order by c.created_at desc limit %s offset %s",
            [*params, limit, offset],
        )
        rows = await cur.fetchall()
    return list(rows), total


async def update_content_fields(
    conn: AsyncConnection[Any], content_id: UUID, fields: dict[str, Any]
) -> dict[str, Any] | None:
    """Worker helper: scope by content id only; the job already carries the owner id."""
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _CONTENT_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_content_fields.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column in ("timeline", "metadata") else value)
    if not assignments:
        return None
    values.append(content_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.content_items set {', '.join(assignments)} "
            f"where id = %s returning {CONTENT_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def update_content(
    conn: AsyncConnection[Any],
    user_id: UUID,
    content_id: UUID,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _CONTENT_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_content.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column in ("timeline", "metadata") else value)
    if not assignments:
        return await get_content_row(conn, user_id, content_id)
    values.extend([content_id, user_id])
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.content_items set {', '.join(assignments)} "
            f"where id = %s and user_id = %s returning {CONTENT_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def delete_content(
    conn: AsyncConnection[Any], user_id: UUID, content_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"delete from public.content_items where id = %s and user_id = %s "
            f"returning {CONTENT_COLUMNS}",
            (content_id, user_id),
        )
        return await cur.fetchone()


# --------------------------------------------------------------------------- #
# Renders
# --------------------------------------------------------------------------- #


async def create_render(
    conn: AsyncConnection[Any],
    user_id: UUID,
    content_id: UUID,
    *,
    timeline_snapshot: dict[str, Any],
    render_options: dict[str, Any],
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.renders
              (user_id, content_item_id, status, timeline_snapshot, render_options)
            values (%s, %s, 'queued', %s, %s)
            returning {RENDER_COLUMNS}
            """,
            (user_id, content_id, Jsonb(timeline_snapshot), Jsonb(render_options)),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_render(
    conn: AsyncConnection[Any], user_id: UUID, render_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {RENDER_COLUMNS} from public.renders where id = %s and user_id = %s",
            (render_id, user_id),
        )
        return await cur.fetchone()


async def list_renders(
    conn: AsyncConnection[Any], user_id: UUID, content_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {RENDER_COLUMNS} from public.renders "
            "where user_id = %s and content_item_id = %s order by created_at desc",
            (user_id, content_id),
        )
        return list(await cur.fetchall())


async def has_active_render(
    conn: AsyncConnection[Any], user_id: UUID, content_id: UUID
) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            "select 1 from public.renders "
            "where user_id = %s and content_item_id = %s and status in ('queued', 'processing') "
            "limit 1",
            (user_id, content_id),
        )
        return await cur.fetchone() is not None


async def update_render_fields(
    conn: AsyncConnection[Any], render_id: UUID, fields: dict[str, Any]
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _RENDER_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_render_fields.")
        assignments.append(f"{column} = %s")
        values.append(value)
    if not assignments:
        return None
    values.append(render_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.renders set {', '.join(assignments)} "
            f"where id = %s returning {RENDER_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def delete_render(
    conn: AsyncConnection[Any], user_id: UUID, render_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"delete from public.renders where id = %s and user_id = %s "
            f"returning {RENDER_COLUMNS}",
            (render_id, user_id),
        )
        return await cur.fetchone()


# --------------------------------------------------------------------------- #
# Footage matching queries
# --------------------------------------------------------------------------- #


async def search_text_lane(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID,
    query_embedding: list[float],
    *,
    orientation: str | None = None,
    min_duration: float = 0.0,
    limit: int = 8,
) -> list[dict[str, Any]]:
    vec = vector_literal(query_embedding)
    clauses = [
        "e.user_id = %s",
        "a.user_id = %s",
        "a.project_id = %s",
        "a.status = 'ready'",
        "a.duration_seconds >= %s",
    ]
    params: list[Any] = [user_id, user_id, project_id, max(0.0, min_duration - 0.06)]
    if orientation:
        clauses.append("a.orientation = %s")
        params.append(orientation)
    query = (
        "select e.footage_id, 1 - (e.embedding <=> %s::vector) as similarity "
        "from public.footage_embeddings e "
        "join public.footage_assets a on a.id = e.footage_id "
        f"where {' and '.join(clauses)} "
        "order by e.embedding <=> %s::vector asc, a.created_at desc limit %s"
    )
    async with conn.cursor() as cur:
        await cur.execute(query, [vec, *params, vec, limit])
        return list(await cur.fetchall())


async def search_visual_lane(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID,
    query_embedding: list[float],
    *,
    orientation: str | None = None,
    min_duration: float = 0.0,
    limit: int = 8,
) -> list[dict[str, Any]]:
    vec = vector_literal(query_embedding)
    clauses = [
        "se.user_id = %s",
        "a.user_id = %s",
        "a.project_id = %s",
        "a.status = 'ready'",
        "a.duration_seconds >= %s",
        "(s.end_seconds - s.start_seconds) >= %s",
    ]
    minimum = max(0.0, min_duration - 0.06)
    params: list[Any] = [user_id, user_id, project_id, minimum, minimum]
    if orientation:
        clauses.append("a.orientation = %s")
        params.append(orientation)
    query = (
        "select s.id as scene_id, s.footage_id, 1 - (se.embedding <=> %s::vector) as similarity "
        "from public.scene_embeddings se "
        "join public.footage_scenes s on s.id = se.scene_id "
        "join public.footage_assets a on a.id = s.footage_id "
        f"where {' and '.join(clauses)} "
        "order by se.embedding <=> %s::vector asc limit %s"
    )
    async with conn.cursor() as cur:
        await cur.execute(query, [vec, *params, vec, limit])
        return list(await cur.fetchall())


async def get_assets_by_ids(
    conn: AsyncConnection[Any], user_id: UUID, footage_ids: list[UUID]
) -> dict[UUID, dict[str, Any]]:
    if not footage_ids:
        return {}
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {FOOTAGE_COLUMNS} from public.footage_assets "
            "where user_id = %s and id = any(%s)",
            (user_id, footage_ids),
        )
        rows = await cur.fetchall()
    return {row["id"]: row for row in rows}


async def get_scenes_for_assets(
    conn: AsyncConnection[Any], user_id: UUID, footage_ids: list[UUID]
) -> dict[UUID, list[dict[str, Any]]]:
    if not footage_ids:
        return {}
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {SCENE_COLUMNS} from public.footage_scenes "
            "where user_id = %s and footage_id = any(%s) order by footage_id, scene_index",
            (user_id, footage_ids),
        )
        rows = await cur.fetchall()
    grouped: dict[UUID, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["footage_id"], []).append(row)
    return grouped


def _parse_vector(value: Any) -> list[float]:
    if isinstance(value, list):
        return [float(item) for item in value]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return []
        if isinstance(parsed, list):
            return [float(item) for item in parsed]
    return []


async def get_text_embeddings(
    conn: AsyncConnection[Any], user_id: UUID, footage_ids: list[UUID]
) -> dict[UUID, list[float]]:
    if not footage_ids:
        return {}
    async with conn.cursor() as cur:
        await cur.execute(
            "select footage_id, embedding::text as embedding from public.footage_embeddings "
            "where user_id = %s and footage_id = any(%s)",
            (user_id, footage_ids),
        )
        rows = await cur.fetchall()
    return {row["footage_id"]: _parse_vector(row["embedding"]) for row in rows}


async def get_scene_embeddings(
    conn: AsyncConnection[Any], user_id: UUID, scene_ids: list[UUID]
) -> dict[UUID, list[float]]:
    if not scene_ids:
        return {}
    async with conn.cursor() as cur:
        await cur.execute(
            "select scene_id, embedding::text as embedding from public.scene_embeddings "
            "where user_id = %s and scene_id = any(%s)",
            (user_id, scene_ids),
        )
        rows = await cur.fetchall()
    return {row["scene_id"]: _parse_vector(row["embedding"]) for row in rows}
