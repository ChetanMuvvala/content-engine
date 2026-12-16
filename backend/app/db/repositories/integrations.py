from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

INTEGRATION_COLUMNS = (
    "id, user_id, provider, status, account_label, scopes, expires_at, metadata, "
    "connected_at, created_at, updated_at"
)

FOLDER_COLUMNS = (
    "id, user_id, project_id, provider, provider_folder_id, name, path, sync_enabled, "
    "last_scanned_at, last_synced_at, metadata, created_at, updated_at"
)


async def list_integrations(conn: AsyncConnection[Any], user_id: UUID) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {INTEGRATION_COLUMNS} from public.user_integrations "
            "where user_id = %s order by provider",
            (user_id,),
        )
        return list(await cur.fetchall())


async def get_integration(
    conn: AsyncConnection[Any], user_id: UUID, provider: str
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {INTEGRATION_COLUMNS} from public.user_integrations "
            "where user_id = %s and provider = %s",
            (user_id, provider),
        )
        return await cur.fetchone()


async def upsert_integration_with_secret(
    conn: AsyncConnection[Any],
    user_id: UUID,
    provider: str,
    *,
    account_label: str | None,
    scopes: list[str],
    expires_at: datetime | None,
    encrypted_payload: str,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.user_integrations
              (user_id, provider, status, account_label, scopes, expires_at, metadata, connected_at)
            values (%s, %s, 'connected', %s, %s, %s, %s, now())
            on conflict (user_id, provider) do update
              set status = 'connected',
                  account_label = excluded.account_label,
                  scopes = excluded.scopes,
                  expires_at = excluded.expires_at,
                  metadata = excluded.metadata,
                  connected_at = now(),
                  updated_at = now()
            returning {INTEGRATION_COLUMNS}
            """,
            (user_id, provider, account_label, scopes, expires_at, Jsonb(metadata or {})),
        )
        integration = await cur.fetchone()
        assert integration is not None
        await cur.execute(
            """
            insert into public.integration_secrets (integration_id, user_id, encrypted_payload)
            values (%s, %s, %s)
            on conflict (integration_id) do update
              set encrypted_payload = excluded.encrypted_payload,
                  updated_at = now()
            """,
            (integration["id"], user_id, encrypted_payload),
        )
    return integration


async def get_integration_with_secret(
    conn: AsyncConnection[Any], user_id: UUID, provider: str
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            select i.id, i.provider, i.status, i.account_label, i.scopes, i.expires_at,
                   s.encrypted_payload
            from public.user_integrations i
            join public.integration_secrets s on s.integration_id = i.id
            where i.user_id = %s and i.provider = %s
            """,
            (user_id, provider),
        )
        return await cur.fetchone()


async def update_integration_tokens(
    conn: AsyncConnection[Any],
    user_id: UUID,
    provider: str,
    *,
    expires_at: datetime | None,
    encrypted_payload: str,
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update public.user_integrations set expires_at = %s, updated_at = now()
            where user_id = %s and provider = %s
            returning id
            """,
            (expires_at, user_id, provider),
        )
        row = await cur.fetchone()
        if row is None:
            return
        await cur.execute(
            """
            update public.integration_secrets set encrypted_payload = %s, updated_at = now()
            where integration_id = %s and user_id = %s
            """,
            (encrypted_payload, row["id"], user_id),
        )


async def set_integration_error(
    conn: AsyncConnection[Any], user_id: UUID, provider: str, message: str
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update public.user_integrations
            set status = 'error', metadata = metadata || %s, updated_at = now()
            where user_id = %s and provider = %s
            """,
            (Jsonb({"last_error": message[:500]}), user_id, provider),
        )


async def disconnect_integration(
    conn: AsyncConnection[Any], user_id: UUID, provider: str
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update public.user_integrations
            set status = 'disconnected', expires_at = null, updated_at = now()
            where user_id = %s and provider = %s
            returning id
            """,
            (user_id, provider),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        await cur.execute(
            "delete from public.integration_secrets where integration_id = %s and user_id = %s",
            (row["id"], user_id),
        )
        await cur.execute(
            f"select {INTEGRATION_COLUMNS} from public.user_integrations where id = %s",
            (row["id"],),
        )
        return await cur.fetchone()


async def list_folders(
    conn: AsyncConnection[Any], user_id: UUID, project_id: UUID
) -> list[dict[str, Any]]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {FOLDER_COLUMNS} from public.footage_folders "
            "where user_id = %s and project_id = %s order by created_at desc",
            (user_id, project_id),
        )
        return list(await cur.fetchall())


async def get_folder(
    conn: AsyncConnection[Any], user_id: UUID, folder_id: UUID
) -> dict[str, Any] | None:
    async with conn.cursor() as cur:
        await cur.execute(
            f"select {FOLDER_COLUMNS} from public.footage_folders where id = %s and user_id = %s",
            (folder_id, user_id),
        )
        return await cur.fetchone()


async def upsert_folder(
    conn: AsyncConnection[Any],
    user_id: UUID,
    project_id: UUID,
    *,
    provider_folder_id: str,
    name: str | None,
    path: str | None,
) -> dict[str, Any]:
    async with conn.cursor() as cur:
        await cur.execute(
            f"""
            insert into public.footage_folders
              (user_id, project_id, provider, provider_folder_id, name, path, sync_enabled)
            values (%s, %s, 'google_drive', %s, %s, %s, true)
            on conflict (project_id, provider, provider_folder_id) do update
              set name = excluded.name,
                  path = excluded.path,
                  sync_enabled = true,
                  updated_at = now()
            returning {FOLDER_COLUMNS}
            """,
            (user_id, project_id, provider_folder_id, name, path),
        )
        row = await cur.fetchone()
    assert row is not None
    return row


async def mark_folder_synced(
    conn: AsyncConnection[Any],
    user_id: UUID,
    folder_id: UUID,
    *,
    files_seen: int,
    files_added: int,
) -> None:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            update public.footage_folders
            set last_scanned_at = now(),
                last_synced_at = now(),
                metadata = metadata || %s,
                updated_at = now()
            where id = %s and user_id = %s
            """,
            (Jsonb({"files_seen": files_seen, "files_added": files_added}), folder_id, user_id),
        )


async def delete_folder(conn: AsyncConnection[Any], user_id: UUID, folder_id: UUID) -> bool:
    async with conn.cursor() as cur:
        await cur.execute(
            "delete from public.footage_folders where id = %s and user_id = %s returning id",
            (folder_id, user_id),
        )
        return await cur.fetchone() is not None
