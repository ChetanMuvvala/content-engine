from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

SONG_COLUMNS = (
    "id, user_id, filename, mime_type, size_bytes, storage_key, status, "
    "duration_seconds, bpm, beats, downbeats, error, created_at, updated_at"
)

_UPDATABLE = {
    "status",
    "duration_seconds",
    "bpm",
    "beats",
    "downbeats",
    "error",
}


async def create_song(
    conn: AsyncConnection[Any],
    *,
    song_id: UUID,
    user_id: UUID,
    filename: str,
    mime_type: str | None,
    size_bytes: int,
    storage_key: str,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.style_songs
              (id, user_id, filename, mime_type, size_bytes, storage_key, status)
            values (%s, %s, %s, %s, %s, %s, 'uploading')
            returning {SONG_COLUMNS}
            """,
            (song_id, user_id, filename, mime_type, size_bytes, storage_key),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def get_song(
    conn: AsyncConnection[Any], user_id: UUID, song_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {SONG_COLUMNS} from public.style_songs "
            "where id = %s and user_id = %s",
            (song_id, user_id),
        )
        return await cur.fetchone()


async def delete_song(
    conn: AsyncConnection[Any], user_id: UUID, song_id: UUID
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            "delete from public.style_songs where id = %s and user_id = %s",
            (song_id, user_id),
        )


async def update_song_fields(
    conn: AsyncConnection[Any], song_id: UUID, fields: dict[str, Any]
) -> dict[str, Any] | None:
    assignments: list[str] = []
    values: list[Any] = []
    for column, value in fields.items():
        if column not in _UPDATABLE:
            raise ValueError(f"Column {column!r} cannot be updated through update_song_fields.")
        assignments.append(f"{column} = %s")
        values.append(Jsonb(value) if column in ("beats", "downbeats") else value)
    if not assignments:
        return None
    values.append(song_id)
    async with conn.cursor() as cur:
        await cur.execute(
            f"update public.style_songs set {', '.join(assignments)} "
            f"where id = %s returning {SONG_COLUMNS}",
            values,
        )
        return await cur.fetchone()
