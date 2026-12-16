from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.schemas.footage import FootageUpdate

FOOTAGE_COLUMNS = (
    "id, user_id, project_id, folder_id, parent_footage_id, source_type, filename, mime_type, "
    "size_bytes, content_sha256, source_file_id, storage_location, original_storage_key, "
    "proxy_storage_key, thumbnail_storage_key, duration_seconds, width, height, fps, orientation, "
    "status, processing_error, title, description, category, tags, language, transcript_text, "
    "metadata, created_at, updated_at"
)

_UPDATABLE = {
    "folder_id",
    "filename",
    "mime_type",
    "size_bytes",
    "content_sha256",
    "source_file_id",
    "storage_location",
    "original_storage_key",
    "proxy_storage_key",
    "thumbnail_storage_key",
    "duration_seconds",
    "width",
    "height",
    "fps",
    "orientation",
    "status",
    "processing_error",
    "title",
    "description",
    "category",
    "tags",
    "language",
    "transcript_text",
    "metadata",
}

SCENE_COLUMNS = (
    "id, footage_id, scene_index, start_seconds, end_seconds, description, shot_type, "
    "camera_motion, thumbnail_storage_key, metadata, created_at"
)

SEGMENT_COLUMNS = (
    "id, footage_id, segment_index, start_seconds, end_seconds, text, words, language, created_at"
)


def vector_literal(values: list[float]) -> str:
    return "[" + ",".join(f"{float(value):.7f}" for value in values) + "]"


async def list_assets(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    status: str | None = None,
    category: str | None = None,
    orientation: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("project_id = %s")
        params.append(project_id)
    if status is not None:
        clauses.append("status = %s")
        params.append(status)
    if category is not None:
        clauses.append("category = %s")
        params.append(category)
    if orientation is not None:
        clauses.append("orientation = %s")
        params.append(orientation)
    if q:
        clauses.append("(title ilike %s or filename ilike %s or description ilike %s)")
        like = f"%{q}%"
        params.extend([like, like, like])
    query = (
        f"select {FOOTAGE_COLUMNS}, count(*) over() as total_count from public.footage_assets "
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


async def get_asset(
    conn: AsyncConnection[Any], user_id: UUID, asset_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {FOOTAGE_COLUMNS} from public.footage_assets where id = %s and user_id = %s",
            (asset_id, user_id),
        )
        return await cur.fetchone()


async def create_upload_asset(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID,
    *,
    filename: str,
    mime_type: str | None,
    size_bytes: int,
) -> dict[str, Any]:
    title = filename.rsplit(".", 1)[0][:300] or filename[:300]
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.footage_assets
              (user_id, project_id, source_type, filename, title, mime_type, size_bytes,
               storage_location, status)
            values (%s, %s, 'upload', %s, %s, %s, %s, 'supabase', 'pending')
            returning {FOOTAGE_COLUMNS}
            """,
            (user_id, project_id, filename, title, mime_type, size_bytes),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def update_asset(
    conn: AsyncConnection[Any],
    user_id: UUID,
    asset_id: UUID,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_asset.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return await get_asset(conn, user_id, asset_id)
    values.extend([asset_id, user_id])
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.footage_assets set {', '.join(assignments)} "
            f"where id = %s and user_id = %s returning {FOOTAGE_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def update_asset_fields_any_user(
    conn: AsyncConnection[Any], asset_id: UUID, fields: dict[str, Any]
) -> dict[str, Any] | None:
    """Worker helper: the job already carries the owner id, so scope by asset id only."""
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return None
    values.append(asset_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.footage_assets set {', '.join(assignments)} "
            f"where id = %s returning {FOOTAGE_COLUMNS}",
            values,
        )
        return await cur.fetchone()


def _user_update_fields(data: FootageUpdate) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for column in ("title", "description", "category", "tags"):
        if column in data.model_fields_set:
            fields[column] = getattr(data, column)
    return fields


async def update_asset_metadata(
    conn: AsyncConnection[Any], user_id: UUID, asset_id: UUID, data: FootageUpdate
) -> dict[str, Any] | None:
    return await update_asset(conn, user_id, asset_id, _user_update_fields(data))


async def delete_asset(
    conn: AsyncConnection[Any], user_id: UUID, asset_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"delete from public.footage_assets where id = %s and user_id = %s "
            f"returning {FOOTAGE_COLUMNS}",
            (asset_id, user_id),
        )
        return await cur.fetchone()


async def list_scenes(
    conn: AsyncConnection[Any], user_id: UUID, footage_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {SCENE_COLUMNS} from public.footage_scenes "
            "where user_id = %s and footage_id = %s order by scene_index",
            (user_id, footage_id),
        )
        return list(await cur.fetchall())


async def replace_scenes(
    conn: AsyncConnection[Any],
    user_id: UUID,
    footage_id: UUID,
    scenes: list[dict[str, Any]],
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            "delete from public.footage_scenes where user_id = %s and footage_id = %s",
            (user_id, footage_id),
        )
        for index, scene in enumerate(scenes):
            await cur.execute(
                """
                insert into public.footage_scenes
                  (user_id, footage_id, scene_index, start_seconds, end_seconds,
                   thumbnail_storage_key, metadata)
                values (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    footage_id,
                    index,
                    scene["start_seconds"],
                    scene["end_seconds"],
                    scene.get("thumbnail_storage_key"),
                    Jsonb(scene.get("metadata") or {}),
                ),
            )


async def update_scene_notes(
    conn: AsyncConnection[Any],
    user_id: UUID,
    footage_id: UUID,
    notes: list[dict[str, Any]],
) -> None:
    async with conn.cursor() as cur:
        for note in notes:
            await cur.execute(
                """
                update public.footage_scenes
                set description = coalesce(%s, description),
                    shot_type = coalesce(%s, shot_type)
                where user_id = %s and footage_id = %s and scene_index = %s
                """,
                (
                    note.get("description") or None,
                    note.get("shot_type") or None,
                    user_id,
                    footage_id,
                    note.get("index"),
                ),
            )


async def list_segments(
    conn: AsyncConnection[Any], user_id: UUID, footage_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {SEGMENT_COLUMNS} from public.transcript_segments "
            "where user_id = %s and footage_id = %s order by segment_index",
            (user_id, footage_id),
        )
        return list(await cur.fetchall())


async def replace_segments(
    conn: AsyncConnection[Any],
    user_id: UUID,
    footage_id: UUID,
    segments: list[dict[str, Any]],
    language: str | None,
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            "delete from public.transcript_segments where user_id = %s and footage_id = %s",
            (user_id, footage_id),
        )
        for index, segment in enumerate(segments):
            await cur.execute(
                """
                insert into public.transcript_segments
                  (user_id, footage_id, segment_index, start_seconds, end_seconds, text, words, language)
                values (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    footage_id,
                    index,
                    segment["start_seconds"],
                    segment["end_seconds"],
                    segment["text"],
                    Jsonb(segment.get("words") or []),
                    language,
                ),
            )


async def upsert_footage_embedding(
    conn: AsyncConnection[Any],
    user_id: UUID,
    footage_id: UUID,
    model: str,
    embedding: list[float],
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            insert into public.footage_embeddings (footage_id, user_id, model, embedding)
            values (%s, %s, %s, %s::vector)
            on conflict (footage_id) do update
              set user_id = excluded.user_id,
                  model = excluded.model,
                  embedding = excluded.embedding,
                  updated_at = now()
            """,
            (footage_id, user_id, model, vector_literal(embedding)),
        )


async def replace_scene_embeddings(
    conn: AsyncConnection[Any],
    user_id: UUID,
    footage_id: UUID,
    model: str,
    embeddings: list[tuple[UUID, list[float]]],
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            "delete from public.scene_embeddings where user_id = %s and footage_id = %s",
            (user_id, footage_id),
        )
        for scene_id, embedding in embeddings:
            await cur.execute(
                """
                insert into public.scene_embeddings (scene_id, footage_id, user_id, model, embedding)
                values (%s, %s, %s, %s, %s::vector)
                """,
                (scene_id, footage_id, user_id, model, vector_literal(embedding)),
            )


async def scene_ids_for_footage(
    conn: AsyncConnection[Any], user_id: UUID, footage_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            "select id, scene_index, thumbnail_storage_key from public.footage_scenes "
            "where user_id = %s and footage_id = %s order by scene_index",
            (user_id, footage_id),
        )
        return list(await cur.fetchall())


async def search_assets(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    query_embedding: list[float],
    project_id: UUID | None = None,
    category: str | None = None,
    orientation: str | None = None,
    min_duration: float | None = None,
    max_duration: float | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    vec = vector_literal(query_embedding)
    clauses = ["e.user_id = %s", "a.user_id = %s", "a.status = 'ready'"]
    params: list[Any] = [user_id, user_id]
    if project_id is not None:
        clauses.append("a.project_id = %s")
        params.append(project_id)
    if category is not None:
        clauses.append("a.category = %s")
        params.append(category)
    if orientation is not None:
        clauses.append("a.orientation = %s")
        params.append(orientation)
    if min_duration is not None:
        clauses.append("a.duration_seconds >= %s")
        params.append(min_duration)
    if max_duration is not None:
        clauses.append("a.duration_seconds <= %s")
        params.append(max_duration)
    columns = ", ".join(f"a.{column.strip()}" for column in FOOTAGE_COLUMNS.split(","))
    query = (
        f"select {columns}, 1 - (e.embedding <=> %s::vector) as similarity, "
        "count(*) over() as total_count "
        "from public.footage_embeddings e "
        "join public.footage_assets a on a.id = e.footage_id "
        f"where {' and '.join(clauses)} "
        "order by e.embedding <=> %s::vector asc, a.created_at desc "
        "limit %s offset %s"
    )
    # The first %s is used twice (select similarity and where clause).
    sql_params = [vec, *params, vec, limit, offset]
    async with conn.cursor() as cur:
        await cur.execute(query, sql_params)
        rows = await cur.fetchall()
    if not rows:
        return [], 0
    total = int(rows[0]["total_count"])
    items = [{key: value for key, value in row.items() if key != "total_count"} for row in rows]
    return items, total
