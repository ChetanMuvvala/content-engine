from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

REFERENCE_COLUMNS = (
    "id, user_id, project_id, title, platform, source_url, source_video_id, storage_location, "
    "original_storage_key, proxy_storage_key, thumbnail_storage_key, mime_type, size_bytes, "
    "content_sha256, duration_seconds, width, height, fps, orientation, analysis_status, "
    "analysis_error, metadata, created_at, updated_at"
)

BLUEPRINT_COLUMNS = (
    "id, user_id, reference_video_id, project_id, name, schema_version, version, status, "
    "blueprint, is_template, created_at, updated_at"
)

BLUEPRINT_BRIEF_COLUMNS = (
    "id, user_id, reference_video_id, project_id, name, schema_version, version, status, "
    "is_template, created_at, updated_at"
)

_REFERENCE_UPDATABLE = {
    "title",
    "source_url",
    "storage_location",
    "original_storage_key",
    "proxy_storage_key",
    "thumbnail_storage_key",
    "mime_type",
    "size_bytes",
    "content_sha256",
    "duration_seconds",
    "width",
    "height",
    "fps",
    "orientation",
    "analysis_status",
    "analysis_error",
    "metadata",
}

_BLUEPRINT_UPDATABLE = {"name", "is_template"}

_PREFIXED_REFERENCE_COLUMNS = ", ".join(
    f"r.{column.strip()}" for column in REFERENCE_COLUMNS.split(",")
)

_REFERENCE_SELECT = f"""
select {_PREFIXED_REFERENCE_COLUMNS},
  (
    select row_to_json(b) from (
      select {BLUEPRINT_BRIEF_COLUMNS}
      from public.edit_blueprints eb
      where eb.reference_video_id = r.id and eb.user_id = r.user_id
      order by eb.version desc
      limit 1
    ) b
  ) as latest_blueprint
from public.reference_videos r
"""


async def create_upload_reference(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID,
    *,
    filename: str,
    title: str | None,
    mime_type: str | None,
    size_bytes: int,
) -> dict[str, Any]:
    resolved_title = (title or filename.rsplit(".", 1)[0] or filename)[:300]
    metadata = {"filename": filename}
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.reference_videos
              (user_id, project_id, title, platform, storage_location, mime_type, size_bytes,
               analysis_status, metadata)
            values (%s, %s, %s, 'upload', 'supabase', %s, %s, 'pending', %s)
            returning {REFERENCE_COLUMNS}
            """,
            (user_id, project_id, resolved_title, mime_type, size_bytes, Jsonb(metadata)),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_reference(
    conn: AsyncConnection[Any], user_id: UUID, reference_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"{_REFERENCE_SELECT} where r.id = %s and r.user_id = %s",
            (reference_id, user_id),
        )
        return await cur.fetchone()


async def get_reference_row(
    conn: AsyncConnection[Any], user_id: UUID, reference_id: UUID
) -> dict[str, Any] | None:
    """Reference row without joined blueprint data."""
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {REFERENCE_COLUMNS} from public.reference_videos "
            "where id = %s and user_id = %s",
            (reference_id, user_id),
        )
        return await cur.fetchone()


async def list_references(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["r.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("r.project_id = %s")
        params.append(project_id)
    where = " and ".join(clauses)
    query = (
        f"{_REFERENCE_SELECT} where {where} "
        "order by r.created_at desc limit %s offset %s"
    )
    async with conn.cursor() as cur:
        await cur.execute(
            f"select count(*) as total from public.reference_videos r where {where}",
            params,
        )
        count_row = await cur.fetchone()
        total = int(count_row["total"]) if count_row else 0
        await cur.execute(query, [*params, limit, offset])
        rows = await cur.fetchall()
    return list(rows), total


async def update_reference_fields(
    conn: AsyncConnection[Any], reference_id: UUID, fields: dict[str, Any]
) -> dict[str, Any] | None:
    """Worker helper: scope by reference id only; the job already carries the owner id."""
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _REFERENCE_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_reference_fields.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return None
    values.append(reference_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.reference_videos set {', '.join(assignments)} "
            f"where id = %s returning {REFERENCE_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def update_reference(
    conn: AsyncConnection[Any],
    user_id: UUID,
    reference_id: UUID,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _REFERENCE_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_reference.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return await get_reference_row(conn, user_id, reference_id)
    values.extend([reference_id, user_id])
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.reference_videos set {', '.join(assignments)} "
            f"where id = %s and user_id = %s returning {REFERENCE_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def delete_reference(
    conn: AsyncConnection[Any], user_id: UUID, reference_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"delete from public.reference_videos where id = %s and user_id = %s "
            f"returning {REFERENCE_COLUMNS}",
            (reference_id, user_id),
        )
        return await cur.fetchone()


async def create_blueprint(
    conn: AsyncConnection[Any],
    user_id: UUID,
    reference_video_id: UUID,
    project_id: UUID | None,
    *,
    name: str,
    blueprint: dict[str, Any],
    schema_version: str = "1.0",
    status: str = "ready",
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            select coalesce(max(version), 0) + 1 as next_version
            from public.edit_blueprints
            where reference_video_id = %s and user_id = %s
            """,
            (reference_video_id, user_id),
        )
        version_row = await cur.fetchone()
        next_version = int(version_row["next_version"]) if version_row else 1
        await cur.execute(
            f"""
            insert into public.edit_blueprints
              (user_id, reference_video_id, project_id, name, schema_version, version, status,
               blueprint)
            values (%s, %s, %s, %s, %s, %s, %s, %s)
            returning {BLUEPRINT_COLUMNS}
            """,
            (
                user_id,
                reference_video_id,
                project_id,
                name[:120] or "Untitled blueprint",
                schema_version,
                next_version,
                status,
                Jsonb(blueprint),
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_blueprint(
    conn: AsyncConnection[Any], user_id: UUID, blueprint_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {BLUEPRINT_COLUMNS} from public.edit_blueprints "
            "where id = %s and user_id = %s",
            (blueprint_id, user_id),
        )
        return await cur.fetchone()


async def get_latest_blueprint(
    conn: AsyncConnection[Any],
    user_id: UUID,
    reference_video_id: UUID,
    *,
    version: int | None = None,
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        if version is None:
            await cur.execute(
                f"select {BLUEPRINT_COLUMNS} from public.edit_blueprints "
                "where user_id = %s and reference_video_id = %s "
                "order by version desc limit 1",
                (user_id, reference_video_id),
            )
        else:
            await cur.execute(
                f"select {BLUEPRINT_COLUMNS} from public.edit_blueprints "
                "where user_id = %s and reference_video_id = %s and version = %s",
                (user_id, reference_video_id, version),
            )
        return await cur.fetchone()


async def update_blueprint(
    conn: AsyncConnection[Any],
    user_id: UUID,
    blueprint_id: UUID,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _BLUEPRINT_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_blueprint.")
        assignments.append(f"{column} = %s")
        values.append(value)
    if not assignments:
        return await get_blueprint(conn, user_id, blueprint_id)
    values.extend([blueprint_id, user_id])
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.edit_blueprints set {', '.join(assignments)} "
            f"where id = %s and user_id = %s returning {BLUEPRINT_COLUMNS}",
            values,
        )
        return await cur.fetchone()
