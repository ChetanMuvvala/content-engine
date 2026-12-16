from __future__ import annotations

import logging
import time

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings

logger = logging.getLogger(__name__)


def create_pool(settings: Settings) -> AsyncConnectionPool | None:
    """Create the connection pool object. No connection is opened until lifespan starts."""
    if not settings.database_url:
        return None

    return AsyncConnectionPool(
        conninfo=settings.database_url,
        min_size=settings.db_min_pool_size,
        max_size=settings.db_max_pool_size,
        open=False,
        name="content-engine-api",
        # prepare_threshold=None keeps the connection compatible with
        # Supabase's transaction pooler (pgbouncer) as well as direct sessions.
        kwargs={"row_factory": dict_row, "prepare_threshold": None},
    )


async def check_database_connection(pool: AsyncConnectionPool | None) -> dict[str, object]:
    """Run a lightweight connectivity + schema readiness check."""
    if pool is None:
        return {
            "status": "not_configured",
            "latency_ms": None,
            "schema_ready": None,
            "message": "DATABASE_URL is not configured.",
        }

    started = time.perf_counter()
    try:
        async with pool.connection(timeout=3.0) as conn:
            async with conn.cursor() as cur:
                await cur.execute("select to_regclass('public.projects') is not null as schema_ready")
                row = await cur.fetchone()
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        schema_ready = bool(row and row.get("schema_ready"))
        if not schema_ready:
            return {
                "status": "degraded",
                "latency_ms": latency_ms,
                "schema_ready": False,
                "message": "Database connected, but migrations are not applied.",
            }
        return {
            "status": "ok",
            "latency_ms": latency_ms,
            "schema_ready": True,
            "message": None,
        }
    except Exception as exc:  # noqa: BLE001 - health check must never raise
        logger.warning("Database health check failed: %s", exc)
        return {
            "status": "error",
            "latency_ms": None,
            "schema_ready": False,
            "message": "Could not connect to the database.",
        }
