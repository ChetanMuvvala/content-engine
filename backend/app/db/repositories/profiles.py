from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

PROFILE_COLUMNS = "id, email, full_name, avatar_url, created_at, updated_at"


async def upsert_profile(
    conn: AsyncConnection[Any],
    user_id: UUID,
    email: str | None,
) -> dict[str, Any]:
    """Create the profile row on first access and keep the email in sync."""
    async with conn.cursor() as cur:
        await cur.execute(
            "insert into public.profiles (id, email) values (%s, %s) "
            "on conflict (id) do update set email = coalesce(excluded.email, public.profiles.email) "
            f"returning {PROFILE_COLUMNS}",
            (user_id, email),
        )
        row = await cur.fetchone()
    assert row is not None
    return row
