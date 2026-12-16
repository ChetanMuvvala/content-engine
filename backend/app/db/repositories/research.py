from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.db.repositories.references import REFERENCE_COLUMNS

CREATOR_COLUMNS = (
    "id, user_id, project_id, platform, platform_account_id, handle, display_name, "
    "profile_url, avatar_url, follower_count, median_views, median_engagement_rate, "
    "status, last_synced_at, sync_error, metadata, created_at, updated_at"
)

VIDEO_COLUMNS = (
    "id, user_id, creator_id, platform, platform_video_id, url, title, description, "
    "thumbnail_url, published_at, duration_seconds, views, likes, comments, shares, "
    "saves, engagement_rate, outlier_score, metrics_collected_at, raw_metrics, "
    "created_at, updated_at"
)

_CREATOR_UPDATABLE = {
    "project_id",
    "handle",
    "display_name",
    "profile_url",
    "avatar_url",
    "follower_count",
    "median_views",
    "median_engagement_rate",
    "status",
    "last_synced_at",
    "sync_error",
    "metadata",
}

_VIDEO_UPDATABLE = {
    "url",
    "title",
    "description",
    "thumbnail_url",
    "published_at",
    "duration_seconds",
    "views",
    "likes",
    "comments",
    "shares",
    "saves",
    "engagement_rate",
    "outlier_score",
    "metrics_collected_at",
    "raw_metrics",
}

_PREFIXED_CREATOR_COLUMNS = ", ".join(
    f"c.{column.strip()}" for column in CREATOR_COLUMNS.split(",")
)

_CREATOR_SELECT = f"""
select {_PREFIXED_CREATOR_COLUMNS},
  (select count(*) from public.creator_videos cv where cv.creator_id = c.id) as video_count
from public.creators c
"""

_VIDEO_SELECT = """
select v.id, v.user_id, v.creator_id, v.platform, v.platform_video_id, v.url, v.title,
  v.description, v.thumbnail_url, v.published_at, v.duration_seconds, v.views, v.likes,
  v.comments, v.shares, v.saves, v.engagement_rate, v.outlier_score, v.metrics_collected_at,
  v.created_at, v.updated_at,
  json_build_object(
    'id', c.id,
    'platform', c.platform,
    'handle', c.handle,
    'display_name', c.display_name,
    'profile_url', c.profile_url,
    'avatar_url', c.avatar_url,
    'follower_count', c.follower_count,
    'median_views', c.median_views
  ) as creator,
  exists(
    select 1 from public.saved_items s
    where s.user_id = v.user_id
      and s.item_type = 'outlier_video'
      and s.creator_video_id = v.id
  ) as saved
from public.creator_videos v
join public.creators c on c.id = v.creator_id
"""

_SORT_CLAUSES = {
    "outlier": "v.outlier_score desc nulls last, v.views desc nulls last, v.published_at desc nulls last",
    "views": "v.views desc nulls last, v.published_at desc nulls last",
    "date": "v.published_at desc nulls last, v.created_at desc",
}


async def list_creators(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["c.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("c.project_id = %s")
        params.append(project_id)
    where = " and ".join(clauses)
    async with conn.cursor() as cur:
        await cur.execute(
            f"select count(*) as total from public.creators c where {where}", params
        )
        count_row = await cur.fetchone()
        total = int(count_row["total"]) if count_row else 0
        await cur.execute(
            f"{_CREATOR_SELECT} where {where} order by c.created_at desc limit %s offset %s",
            [*params, limit, offset],
        )
        rows = await cur.fetchall()
    return list(rows), total


async def get_creator(
    conn: AsyncConnection[Any], user_id: UUID, creator_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"{_CREATOR_SELECT} where c.id = %s and c.user_id = %s",
            (creator_id, user_id),
        )
        return await cur.fetchone()


async def get_creator_by_account(
    conn: AsyncConnection[Any], user_id: UUID, platform: str, platform_account_id: str
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"{_CREATOR_SELECT} where c.user_id = %s and c.platform = %s "
            "and c.platform_account_id = %s",
            (user_id, platform, platform_account_id),
        )
        return await cur.fetchone()


async def create_creator(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    platform: str,
    platform_account_id: str,
    project_id: UUID | None,
    handle: str | None,
    display_name: str | None,
    profile_url: str | None,
    avatar_url: str | None,
    follower_count: int | None,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.creators
              (user_id, project_id, platform, platform_account_id, handle, display_name,
               profile_url, avatar_url, follower_count, status, metadata)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'active', %s)
            returning {CREATOR_COLUMNS}
            """,
            (
                user_id,
                project_id,
                platform,
                platform_account_id,
                handle,
                display_name,
                profile_url,
                avatar_url,
                follower_count,
                Jsonb(metadata),
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def update_creator_fields(
    conn: AsyncConnection[Any], creator_id: UUID, fields: dict[str, Any]
) -> dict[str, Any] | None:
    """Worker helper: scope by creator id only; the job already carries the owner id."""
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _CREATOR_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_creator_fields.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return None
    values.append(creator_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.creators set {', '.join(assignments)} "
            f"where id = %s returning {CREATOR_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def update_creator(
    conn: AsyncConnection[Any],
    user_id: UUID,
    creator_id: UUID,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _CREATOR_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_creator.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return await get_creator(conn, user_id, creator_id)
    values.extend([creator_id, user_id])
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.creators set {', '.join(assignments)} "
            f"where id = %s and user_id = %s returning {CREATOR_COLUMNS}",
            values,
        )
        row = await cur.fetchone()
    if row is None:
        return None
    return await get_creator(conn, user_id, creator_id)


async def delete_creator(
    conn: AsyncConnection[Any], user_id: UUID, creator_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"delete from public.creators where id = %s and user_id = %s "
            f"returning {CREATOR_COLUMNS}",
            (creator_id, user_id),
        )
        return await cur.fetchone()


async def upsert_video(
    conn: AsyncConnection[Any],
    user_id: UUID,
    creator_id: UUID,
    *,
    platform: str,
    platform_video_id: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    columns = ["user_id", "creator_id", "platform", "platform_video_id"]
    values: list[Any] = [user_id, creator_id, platform, platform_video_id]
    updates: list[str] = []
    for column, value in fields.items():
        if column not in _VIDEO_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be written through upsert_video.")
        columns.append(column)
        values.append(Jsonb(value) if column == "raw_metrics" else value)
        updates.append(f"{column} = excluded.{column}")
    updates.append("updated_at = now()")
    placeholders = ", ".join(["%s"] * len(columns))
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.creator_videos ({', '.join(columns)})
            values ({placeholders})
            on conflict (creator_id, platform_video_id) do update set
              {', '.join(updates)}
            returning {VIDEO_COLUMNS}
            """,
            values,
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_video(
    conn: AsyncConnection[Any], user_id: UUID, video_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"{_VIDEO_SELECT} where v.id = %s and v.user_id = %s",
            (video_id, user_id),
        )
        return await cur.fetchone()


async def list_videos(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    creator_id: UUID | None = None,
    sort: str = "outlier",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["v.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("c.project_id = %s")
        params.append(project_id)
    if creator_id is not None:
        clauses.append("v.creator_id = %s")
        params.append(creator_id)
    where = " and ".join(clauses)
    order = _SORT_CLAUSES.get(sort, _SORT_CLAUSES["outlier"])
    async with conn.cursor() as cur:
        await cur.execute(
            "select count(*) as total from public.creator_videos v "
            f"join public.creators c on c.id = v.creator_id where {where}",
            params,
        )
        count_row = await cur.fetchone()
        total = int(count_row["total"]) if count_row else 0
        await cur.execute(
            f"{_VIDEO_SELECT} where {where} order by {order} limit %s offset %s",
            [*params, limit, offset],
        )
        rows = await cur.fetchall()
    return list(rows), total


async def research_stats(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    creator_id: UUID | None = None,
) -> dict[str, int]:
    clauses = ["v.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("c.project_id = %s")
        params.append(project_id)
    if creator_id is not None:
        clauses.append("v.creator_id = %s")
        params.append(creator_id)
    where = " and ".join(clauses)
    async with conn.cursor() as cur:
        await cur.execute(
            "select count(*) as total, "
            "count(*) filter (where v.outlier_score >= 3.0) as outliers, "
            "count(*) filter (where v.outlier_score >= 1.5 and v.outlier_score < 3.0) "
            "as above_average "
            "from public.creator_videos v join public.creators c on c.id = v.creator_id "
            f"where {where}",
            params,
        )
        row = await cur.fetchone() or {}
        creator_clauses = ["c.user_id = %s"]
        creator_params: list[Any] = [user_id]
        if project_id is not None:
            creator_clauses.append("c.project_id = %s")
            creator_params.append(project_id)
        await cur.execute(
            "select count(*) as total from public.creators c where "
            + " and ".join(creator_clauses),
            creator_params,
        )
        creators_row = await cur.fetchone() or {}
    return {
        "creators": int(creators_row.get("total") or 0),
        "videos": int(row.get("total") or 0),
        "outliers": int(row.get("outliers") or 0),
        "above_average": int(row.get("above_average") or 0),
    }


async def find_reference_for_video(
    conn: AsyncConnection[Any], user_id: UUID, platform_video_id: str
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {REFERENCE_COLUMNS} from public.reference_videos "
            "where user_id = %s and platform = 'youtube' and source_video_id = %s "
            "order by created_at desc limit 1",
            (user_id, platform_video_id),
        )
        return await cur.fetchone()


async def create_external_reference(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID,
    *,
    title: str,
    source_url: str,
    source_video_id: str,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.reference_videos
              (user_id, project_id, title, platform, source_url, source_video_id,
               storage_location, orientation, analysis_status, metadata)
            values (%s, %s, %s, 'youtube', %s, %s, 'external', 'unknown', 'pending', %s)
            returning {REFERENCE_COLUMNS}
            """,
            (
                user_id,
                project_id,
                title[:300] or "YouTube video",
                source_url,
                source_video_id,
                Jsonb(metadata),
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row
