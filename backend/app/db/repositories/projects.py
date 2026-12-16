from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

from app.schemas.project import ProjectCreate, ProjectUpdate

PROJECT_COLUMNS = "id, user_id, name, description, status, created_at, updated_at"


async def list_projects(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clauses = ["user_id = %s"]
    params: list[Any] = [user_id]
    if status is not None:
        clauses.append("status = %s")
        params.append(status)

    query = (
        f"select {PROJECT_COLUMNS}, count(*) over() as total_count "
        f"from public.projects where {' and '.join(clauses)} "
        "order by created_at desc limit %s offset %s"
    )
    async with conn.cursor() as cur:
        await cur.execute(query, [*params, limit, offset])
        rows = await cur.fetchall()

    if not rows:
        return [], 0

    total = int(rows[0]["total_count"])
    items = [{key: value for key, value in row.items() if key != "total_count"} for row in rows]
    return items, total


async def get_project(conn: AsyncConnection[Any], user_id: UUID, project_id: UUID) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {PROJECT_COLUMNS} from public.projects where id = %s and user_id = %s",
            (project_id, user_id),
        )
        return await cur.fetchone()


async def create_project(conn: AsyncConnection[Any], user_id: UUID, data: ProjectCreate) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"insert into public.projects (user_id, name, description) "
            f"values (%s, %s, %s) returning {PROJECT_COLUMNS}",
            (user_id, data.name, data.description),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def update_project(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID,
    data: ProjectUpdate,
) -> dict[str, Any] | None:
    fields = data.model_dump(exclude_unset=True, mode="json")
    if not fields:
        return await get_project(conn, user_id, project_id)

    assignments: list[str] = []
    values: list[Any] = []
    for column in ("name", "description", "status"):
        if column in fields:
            assignments.append(f"{column} = %s")
            values.append(fields[column])

    values.extend([project_id, user_id])
    query = (
        f"update public.projects set {', '.join(assignments)} "
        f"where id = %s and user_id = %s returning {PROJECT_COLUMNS}"
    )
    async with conn.cursor() as cur:
        await cur.execute(query, values)
        return await cur.fetchone()


async def delete_project(conn: AsyncConnection[Any], user_id: UUID, project_id: UUID) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            "delete from public.projects where id = %s and user_id = %s returning id",
            (project_id, user_id),
        )
        row = await cur.fetchone()
    return row is not None
