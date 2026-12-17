from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.db.repositories.footage import FOOTAGE_COLUMNS

SUGGESTED_CLIP_COLUMNS = (
    "id, user_id, project_id, source_footage_id, footage_id, start_seconds, end_seconds, title, "
    "description, content_type, transcript_excerpt, score, rationale, status, metadata, "
    "created_at, updated_at"
)


async def replace_suggestions(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID,
    source_footage_id: UUID,
    items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Replace open suggestions for a source; approved and rejected ones stay."""
    rows: list[dict[str, Any]] = []
    async with conn.cursor() as cur:
        await cur.execute(
            """
            delete from public.suggested_clips
            where user_id = %s and source_footage_id = %s and status = 'suggested'
            """,
            (user_id, source_footage_id),
        )
        for item in items:
            await cur.execute(
                f"""
                insert into public.suggested_clips
                  (user_id, project_id, source_footage_id, start_seconds, end_seconds, title,
                   description, content_type, transcript_excerpt, score, rationale, status,
                   metadata)
                values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'suggested', %s)
                returning {SUGGESTED_CLIP_COLUMNS}
                """,
                (
                    user_id,
                    project_id,
                    source_footage_id,
                    item["start_seconds"],
                    item["end_seconds"],
                    item["title"],
                    item.get("description"),
                    item["content_type"],
                    item.get("transcript_excerpt"),
                    item.get("score"),
                    item.get("rationale"),
                    Jsonb(item.get("metadata") or {}),
                ),
            )
            row = await cur.fetchone()
            assert row is not None
            rows.append(row)
    return rows


async def list_suggestions(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    source_footage_id: UUID | None = None,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("project_id = %s")
        params.append(project_id)
    if source_footage_id is not None:
        clauses.append("source_footage_id = %s")
        params.append(source_footage_id)
    if status is not None:
        clauses.append("status = %s")
        params.append(status)
    query = (
        f"select {SUGGESTED_CLIP_COLUMNS}, count(*) over() as total_count "
        f"from public.suggested_clips where {' and '.join(clauses)} "
        "order by start_seconds asc, created_at desc limit %s offset %s"
    )
    async with conn.cursor() as cur:
        await cur.execute(query, [*params, limit, offset])
        rows = await cur.fetchall()
    if not rows:
        return [], 0
    total = int(rows[0]["total_count"])
    items = [{key: value for key, value in row.items() if key != "total_count"} for row in rows]
    return items, total


async def get_suggestion(
    conn: AsyncConnection[Any], user_id: UUID, clip_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {SUGGESTED_CLIP_COLUMNS} from public.suggested_clips "
            "where id = %s and user_id = %s",
            (clip_id, user_id),
        )
        return await cur.fetchone()


async def set_suggestion_status(
    conn: AsyncConnection[Any], user_id: UUID, clip_id: UUID, status: str
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            update public.suggested_clips
            set status = %s
            where id = %s and user_id = %s
            returning {SUGGESTED_CLIP_COLUMNS}
            """,
            (status, clip_id, user_id),
        )
        return await cur.fetchone()


async def set_suggestion_footage(
    conn: AsyncConnection[Any], user_id: UUID, clip_id: UUID, footage_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            update public.suggested_clips
            set footage_id = %s, status = 'approved'
            where id = %s and user_id = %s
            returning {SUGGESTED_CLIP_COLUMNS}
            """,
            (footage_id, clip_id, user_id),
        )
        return await cur.fetchone()


async def find_clip_asset_for_suggestion(
    conn: AsyncConnection[Any], user_id: UUID, suggestion_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {FOOTAGE_COLUMNS} from public.footage_assets "
            "where user_id = %s and metadata ->> 'suggested_clip_id' = %s limit 1",
            (user_id, str(suggestion_id)),
        )
        return await cur.fetchone()


async def create_clip_asset(
    conn: AsyncConnection[Any],
    *,
    user_id: UUID,
    project_id: UUID,
    parent_footage_id: UUID,
    filename: str,
    title: str,
    description: str | None,
    size_bytes: int,
    original_storage_key: str,
    transcript_text: str | None,
    tags: list[str],
    metadata: dict[str, Any],
    asset_id: UUID | None = None,
    status: str = "pending",
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.footage_assets
              (id, user_id, project_id, parent_footage_id, source_type, filename, title, description,
               mime_type, size_bytes, storage_location, original_storage_key, status, tags,
               transcript_text, metadata)
            values (coalesce(%s::uuid, gen_random_uuid()), %s, %s, %s, 'clip', %s, %s, %s,
                    'video/mp4', %s, 'supabase', %s, %s, %s, %s, %s)
            returning {FOOTAGE_COLUMNS}
            """,
            (
                asset_id,
                user_id,
                project_id,
                parent_footage_id,
                filename,
                title,
                description,
                size_bytes,
                original_storage_key,
                status,
                tags,
                transcript_text,
                Jsonb(metadata),
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row
