from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

PUBLICATION_COLUMNS = (
    "p.id, p.user_id, p.content_item_id, p.render_id, p.platform, p.status, p.scheduled_for, "
    "p.published_at, p.title, p.description, p.privacy, p.made_for_kids, p.external_post_id, "
    "p.url, p.error, p.job_id, p.metadata, p.created_at, p.updated_at"
)

COMMENT_COLUMNS = (
    "cm.id, cm.user_id, cm.content_item_id, cm.publication_id, cm.platform, "
    "cm.platform_comment_id, cm.platform_parent_id, cm.author_name, cm.author_channel_id, "
    "cm.text, cm.like_count, cm.published_at, cm.status, cm.reply_text, cm.replied_at, "
    "cm.metadata, cm.created_at, cm.updated_at"
)

PERFORMANCE_COLUMNS = (
    "id, user_id, content_item_id, platform, platform_post_id, url, published_at, captured_at, "
    "views, likes, comments, shares, saves, engagement_rate, source, raw_metrics, created_at"
)

_PUBLICATION_UPDATABLE = {
    "status",
    "published_at",
    "external_post_id",
    "url",
    "error",
    "job_id",
    "metadata",
    "render_id",
}

_COMMENT_UPDATABLE = {
    "status",
    "reply_text",
    "replied_at",
    "metadata",
    "text",
    "like_count",
    "author_name",
    "published_at",
}


async def create_publication(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    content_item_id: UUID,
    render_id: UUID | None,
    platform: str,
    title: str,
    description: str,
    privacy: str,
    made_for_kids: bool,
    scheduled_for: datetime,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.content_publications
              (user_id, content_item_id, render_id, platform, status, scheduled_for, title,
               description, privacy, made_for_kids, metadata)
            values (%s, %s, %s, %s, 'scheduled', %s, %s, %s, %s, %s, %s)
            returning {PUBLICATION_COLUMNS.replace('p.', '')}
            """,
            (
                user_id,
                content_item_id,
                render_id,
                platform,
                scheduled_for,
                title,
                description,
                privacy,
                made_for_kids,
                Jsonb(metadata or {}),
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_publication(
    conn: AsyncConnection[Any], user_id: UUID, publication_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            select {PUBLICATION_COLUMNS}, c.title as content_title
            from public.content_publications p
            join public.content_items c on c.id = p.content_item_id
            where p.id = %s and p.user_id = %s
            """,
            (publication_id, user_id),
        )
        return await cur.fetchone()


async def list_publications(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    content_item_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["p.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("c.project_id = %s")
        params.append(project_id)
    if content_item_id is not None:
        clauses.append("p.content_item_id = %s")
        params.append(content_item_id)
    if status is not None:
        clauses.append("p.status = %s")
        params.append(status)
    where = " and ".join(clauses)
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            select count(*) as total
            from public.content_publications p
            join public.content_items c on c.id = p.content_item_id
            where {where}
            """,
            params,
        )
        count_row = await cur.fetchone()
        total = int(count_row["total"]) if count_row else 0
        await cur.execute(
            f"""
            select {PUBLICATION_COLUMNS}, c.title as content_title
            from public.content_publications p
            join public.content_items c on c.id = p.content_item_id
            where {where}
            order by p.created_at desc
            limit %s offset %s
            """,
            [*params, limit, offset],
        )
        rows = await cur.fetchall()
    return list(rows), total


async def list_published_publications(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    content_item_id: UUID | None = None,
    platform: str = "youtube",
) -> list[dict[str, Any]]:
    clauses = [
        "p.user_id = %s",
        "p.platform = %s",
        "p.status = 'published'",
        "p.external_post_id is not null",
    ]
    params: list[Any] = [user_id, platform]
    if content_item_id is not None:
        clauses.append("p.content_item_id = %s")
        params.append(content_item_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            select {PUBLICATION_COLUMNS}, c.title as content_title
            from public.content_publications p
            join public.content_items c on c.id = p.content_item_id
            where {' and '.join(clauses)}
            order by p.published_at desc nulls last, p.created_at desc
            """,
            params,
        )
        return list(await cur.fetchall())


async def update_publication_fields(
    conn: AsyncConnection[Any], publication_id: UUID, fields: dict[str, Any]
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _PUBLICATION_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated on a publication.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return None
    values.append(publication_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.content_publications p set {', '.join(assignments)} "
            f"where p.id = %s returning {PUBLICATION_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def update_publication(
    conn: AsyncConnection[Any],
    user_id: UUID,
    publication_id: UUID,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _PUBLICATION_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated on a publication.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return None
    values.extend([publication_id, user_id])
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.content_publications p set {', '.join(assignments)} "
            f"where p.id = %s and p.user_id = %s returning {PUBLICATION_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def insert_performance(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    content_item_id: UUID | None,
    platform: str,
    platform_post_id: str | None,
    url: str | None,
    published_at: datetime | None,
    captured_at: datetime,
    views: int | None,
    likes: int | None,
    comments: int | None,
    shares: int | None,
    saves: int | None,
    engagement_rate: float | None,
    source: str,
    raw_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.content_performance
              (user_id, content_item_id, platform, platform_post_id, url, published_at,
               captured_at, views, likes, comments, shares, saves, engagement_rate, source,
               raw_metrics)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            returning {PERFORMANCE_COLUMNS}
            """,
            (
                user_id,
                content_item_id,
                platform,
                platform_post_id,
                url,
                published_at,
                captured_at,
                views,
                likes,
                comments,
                shares,
                saves,
                engagement_rate,
                source,
                Jsonb(raw_metrics or {}),
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def list_latest_performance(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    platform: str | None = None,
) -> list[dict[str, Any]]:
    """Latest snapshot per content item and platform."""
    clauses = ["p.user_id = %s", "p.content_item_id is not null"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("c.project_id = %s")
        params.append(project_id)
    if platform is not None:
        clauses.append("p.platform = %s")
        params.append(platform)
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            select distinct on (p.content_item_id, p.platform)
              p.id, p.user_id, p.content_item_id, p.platform, p.platform_post_id, p.url,
              p.published_at, p.captured_at, p.views, p.likes, p.comments, p.shares, p.saves,
              p.engagement_rate, p.source, p.raw_metrics, p.created_at
            from public.content_performance p
            join public.content_items c on c.id = p.content_item_id
            where {' and '.join(clauses)}
            order by p.content_item_id, p.platform, p.captured_at desc, p.created_at desc
            """,
            params,
        )
        return list(await cur.fetchall())


async def count_performance_snapshots(
    conn: AsyncConnection[Any], user_id: UUID, *, project_id: UUID | None = None
) -> int:
    clauses = ["p.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("c.project_id = %s")
        params.append(project_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            select count(*) as total
            from public.content_performance p
            left join public.content_items c on c.id = p.content_item_id
            where {' and '.join(clauses)}
            """,
            params,
        )
        row = await cur.fetchone()
    return int(row["total"]) if row else 0


async def upsert_comment(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    publication_id: UUID,
    content_item_id: UUID | None,
    platform: str,
    platform_comment_id: str,
    platform_parent_id: str | None,
    author_name: str | None,
    author_channel_id: str | None,
    text: str,
    like_count: int | None,
    published_at: datetime | None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.content_comments
              (user_id, content_item_id, publication_id, platform, platform_comment_id,
               platform_parent_id, author_name, author_channel_id, text, like_count,
               published_at, metadata)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            on conflict (publication_id, platform_comment_id) do update
              set text = excluded.text,
                  author_name = excluded.author_name,
                  author_channel_id = excluded.author_channel_id,
                  like_count = excluded.like_count,
                  published_at = excluded.published_at,
                  metadata = excluded.metadata,
                  updated_at = now()
            returning {COMMENT_COLUMNS.replace('cm.', '')}
            """,
            (
                user_id,
                content_item_id,
                publication_id,
                platform,
                platform_comment_id,
                platform_parent_id,
                author_name,
                author_channel_id,
                text,
                like_count,
                published_at,
                Jsonb(metadata or {}),
            ),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_comment(
    conn: AsyncConnection[Any], user_id: UUID, comment_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            select {COMMENT_COLUMNS}, c.title as content_title
            from public.content_comments cm
            left join public.content_items c on c.id = cm.content_item_id
            where cm.id = %s and cm.user_id = %s
            """,
            (comment_id, user_id),
        )
        return await cur.fetchone()


async def list_comments(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    content_item_id: UUID | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["cm.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("c.project_id = %s")
        params.append(project_id)
    if content_item_id is not None:
        clauses.append("cm.content_item_id = %s")
        params.append(content_item_id)
    if status is not None:
        clauses.append("cm.status = %s")
        params.append(status)
    where = " and ".join(clauses)
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            select count(*) as total
            from public.content_comments cm
            left join public.content_items c on c.id = cm.content_item_id
            where {where}
            """,
            params,
        )
        count_row = await cur.fetchone()
        total = int(count_row["total"]) if count_row else 0
        await cur.execute(
            f"""
            select {COMMENT_COLUMNS}, c.title as content_title
            from public.content_comments cm
            left join public.content_items c on c.id = cm.content_item_id
            where {where}
            order by cm.published_at desc nulls last, cm.created_at desc
            limit %s offset %s
            """,
            [*params, limit, offset],
        )
        rows = await cur.fetchall()
    return list(rows), total


async def update_comment_fields(
    conn: AsyncConnection[Any],
    user_id: UUID,
    comment_id: UUID,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _COMMENT_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated on a comment.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return None
    values.extend([comment_id, user_id])
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.content_comments cm set {', '.join(assignments)} "
            f"where cm.id = %s and cm.user_id = %s returning {COMMENT_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def list_content_for_insights(
    conn: AsyncConnection[Any], user_id: UUID, *, project_id: UUID | None = None
) -> list[dict[str, Any]]:
    clauses = ["user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("project_id = %s")
        params.append(project_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            select id, title, project_id, blueprint_id, reference_video_id, timeline, status,
                   created_at
            from public.content_items
            where {' and '.join(clauses)}
            order by created_at desc
            """,
            params,
        )
        return list(await cur.fetchall())


async def list_blueprint_names(
    conn: AsyncConnection[Any], user_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            select b.id, b.name, rv.title as reference_title
            from public.edit_blueprints b
            left join public.reference_videos rv on rv.id = b.reference_video_id
            where b.user_id = %s
            """,
            (user_id,),
        )
        return list(await cur.fetchall())


async def list_reference_titles(
    conn: AsyncConnection[Any], user_id: UUID
) -> dict[str, str]:
    async with conn.cursor() as cur:
        await cur.execute(
            "select id, title from public.reference_videos where user_id = %s",
            (user_id,),
        )
        rows = await cur.fetchall()
    return {str(row["id"]): str(row["title"] or "") for row in rows}


async def list_research_videos(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    project_id: UUID | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    clauses = ["cv.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        clauses.append("cr.project_id = %s")
        params.append(project_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            select cv.id, cv.title, cv.views, cv.outlier_score, cv.url,
                   coalesce(cr.handle, cr.display_name, cr.platform_account_id) as creator
            from public.creator_videos cv
            join public.creators cr on cr.id = cv.creator_id
            where {' and '.join(clauses)}
            order by cv.outlier_score desc nulls last, cv.views desc nulls last
            limit %s
            """,
            [*params, limit],
        )
        return list(await cur.fetchall())


async def research_counts(
    conn: AsyncConnection[Any], user_id: UUID, *, project_id: UUID | None = None
) -> dict[str, int]:
    creator_clauses = ["user_id = %s"]
    video_clauses = ["cv.user_id = %s"]
    params: list[Any] = [user_id]
    if project_id is not None:
        creator_clauses.append("project_id = %s")
        video_clauses.append("cr.project_id = %s")
        params.append(project_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"select count(*) as total from public.creators where {' and '.join(creator_clauses)}",
            params,
        )
        creators_row = await cur.fetchone()
        await cur.execute(
            f"""
            select count(*) as videos,
                   count(*) filter (where cv.outlier_score >= 3.0) as outliers
            from public.creator_videos cv
            join public.creators cr on cr.id = cv.creator_id
            where {' and '.join(video_clauses)}
            """,
            params,
        )
        video_row = await cur.fetchone()
    return {
        "creators": int(creators_row["total"]) if creators_row else 0,
        "videos": int(video_row["videos"]) if video_row else 0,
        "outliers": int(video_row["outliers"]) if video_row else 0,
    }
