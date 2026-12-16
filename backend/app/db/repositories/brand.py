from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.schemas.brand import SECTION_FIELDS

BRAND_KIT_COLUMNS = (
    "id, user_id, project_id, name, is_default, colors, fonts, caption_style, "
    "text_position, logo, watermark, intro_outro, default_format, editing_style, "
    "created_at, updated_at"
)

BRAND_ASSET_COLUMNS = (
    "id, user_id, brand_kit_id, kind, name, storage_key, mime_type, size_bytes, "
    "metadata, created_at"
)

BRAND_KIT_SECTIONS = (*SECTION_FIELDS,)

_KIT_UPDATABLE = {"name", "is_default", "project_id", *BRAND_KIT_SECTIONS}


async def list_brand_kits(
    conn: AsyncConnection[Any], user_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {BRAND_KIT_COLUMNS} from public.brand_kits "
            "where user_id = %s order by is_default desc, created_at desc",
            (user_id,),
        )
        return list(await cur.fetchall())


async def get_brand_kit(
    conn: AsyncConnection[Any], user_id: UUID, kit_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {BRAND_KIT_COLUMNS} from public.brand_kits "
            "where id = %s and user_id = %s",
            (kit_id, user_id),
        )
        return await cur.fetchone()


async def get_default_brand_kit(
    conn: AsyncConnection[Any], user_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {BRAND_KIT_COLUMNS} from public.brand_kits "
            "where user_id = %s and is_default limit 1",
            (user_id,),
        )
        return await cur.fetchone()


async def count_brand_kits(conn: AsyncConnection[Any], user_id: UUID) -> int:
    async with conn.cursor() as cur:
        await cur.execute(
            "select count(*) as total from public.brand_kits where user_id = %s",
            (user_id,),
        )
        row = await cur.fetchone()
        return int(row["total"]) if row else 0


async def _clear_other_defaults(
    conn: AsyncConnection[Any], user_id: UUID, keep_id: UUID | None = None
) -> None:
    async with conn.cursor() as cur:
        if keep_id is None:
            await cur.execute(
                "update public.brand_kits set is_default = false "
                "where user_id = %s and is_default = true",
                (user_id,),
            )
        else:
            await cur.execute(
                "update public.brand_kits set is_default = false "
                "where user_id = %s and is_default = true and id <> %s",
                (user_id, keep_id),
            )


async def create_brand_kit(
    conn: AsyncConnection[Any],
    user_id: UUID,
    *,
    name: str,
    project_id: UUID | None,
    is_default: bool,
    sections: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    if is_default:
        await _clear_other_defaults(conn, user_id)
    columns = ["user_id", "project_id", "name", "is_default"]
    values: list[Any] = [user_id, project_id, name[:120], is_default]
    for field in BRAND_KIT_SECTIONS:
        columns.append(field)
        values.append(Jsonb(sections.get(field) or {}))
    placeholders = ", ".join(["%s"] * len(columns))
    async with conn.cursor() as cur:
        await cur.execute(
            f"insert into public.brand_kits ({', '.join(columns)}) "
            f"values ({placeholders}) returning {BRAND_KIT_COLUMNS}",
            values,
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def update_brand_kit(
    conn: AsyncConnection[Any],
    user_id: UUID,
    kit_id: UUID,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    if fields.get("is_default") is True:
        await _clear_other_defaults(conn, user_id, kit_id)
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _KIT_UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated on a brand kit.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column in BRAND_KIT_SECTIONS else value)
    if not assignments:
        return await get_brand_kit(conn, user_id, kit_id)
    values.extend([kit_id, user_id])
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.brand_kits set {', '.join(assignments)} "
            f"where id = %s and user_id = %s returning {BRAND_KIT_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def delete_brand_kit(
    conn: AsyncConnection[Any], user_id: UUID, kit_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"delete from public.brand_kits where id = %s and user_id = %s "
            f"returning {BRAND_KIT_COLUMNS}",
            (kit_id, user_id),
        )
        return await cur.fetchone()


# --------------------------------------------------------------------------- #
# Assets
# --------------------------------------------------------------------------- #


async def list_brand_assets(
    conn: AsyncConnection[Any], user_id: UUID, kit_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {BRAND_ASSET_COLUMNS} from public.brand_assets "
            "where user_id = %s and brand_kit_id = %s order by created_at desc",
            (user_id, kit_id),
        )
        return list(await cur.fetchall())


async def list_assets_for_kits(
    conn: AsyncConnection[Any], user_id: UUID, kit_ids: list[UUID]
) -> dict[UUID, list[dict[str, Any]]]:
    if not kit_ids:
        return {}
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {BRAND_ASSET_COLUMNS} from public.brand_assets "
            "where user_id = %s and brand_kit_id = any(%s) "
            "order by created_at desc",
            (user_id, kit_ids),
        )
        rows = await cur.fetchall()
    grouped: dict[UUID, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["brand_kit_id"], []).append(row)
    return grouped


async def get_brand_asset(
    conn: AsyncConnection[Any], user_id: UUID, asset_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {BRAND_ASSET_COLUMNS} from public.brand_assets "
            "where id = %s and user_id = %s",
            (asset_id, user_id),
        )
        return await cur.fetchone()


async def create_brand_asset(
    conn: AsyncConnection[Any],
    user_id: UUID,
    kit_id: UUID,
    *,
    kind: str,
    name: str,
    storage_key: str,
    mime_type: str | None,
    size_bytes: int,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.brand_assets
              (user_id, brand_kit_id, kind, name, storage_key, mime_type, size_bytes)
            values (%s, %s, %s, %s, %s, %s, %s)
            returning {BRAND_ASSET_COLUMNS}
            """,
            (user_id, kit_id, kind, name[:200], storage_key, mime_type, size_bytes),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def update_brand_asset(
    conn: AsyncConnection[Any],
    user_id: UUID,
    asset_id: UUID,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    allowed = {"name", "size_bytes", "mime_type", "metadata"}
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in allowed:
            raise ValueError(f"Column {column!r} cannot be updated on a brand asset.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column == "metadata" else value)
    if not assignments:
        return await get_brand_asset(conn, user_id, asset_id)
    values.extend([asset_id, user_id])
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.brand_assets set {', '.join(assignments)} "
            f"where id = %s and user_id = %s returning {BRAND_ASSET_COLUMNS}",
            values,
        )
        return await cur.fetchone()


async def delete_brand_asset(
    conn: AsyncConnection[Any], user_id: UUID, kit_id: UUID, asset_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"delete from public.brand_assets "
            f"where id = %s and user_id = %s and brand_kit_id = %s "
            f"returning {BRAND_ASSET_COLUMNS}",
            (asset_id, user_id, kit_id),
        )
        return await cur.fetchone()


async def get_brand_kit_with_assets(
    conn: AsyncConnection[Any], user_id: UUID, kit_id: UUID
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    row = await get_brand_kit(conn, user_id, kit_id)
    if row is None:
        return None, []
    assets = await list_brand_assets(conn, user_id, kit_id)
    return row, assets
