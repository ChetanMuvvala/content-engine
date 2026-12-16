"""Worker entry point: ``python -m app.worker [--once]``.

The queue is the processing_jobs table (PostgreSQL). Redis is not needed for
Phase 2; polling every second plus FOR UPDATE SKIP LOCKED is enough for one
worker and stays correct with several replicas.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import socket

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.pool import create_pool
from app.services.embeddings import EmbeddingService
from app.services.storage import create_storage
from app.worker.runner import WorkerContext, process_next_job

logger = logging.getLogger("app.worker")


async def run_worker(settings: Settings, *, once: bool = False) -> None:
    configure_logging(settings.log_level)
    storage = create_storage(settings)
    embeddings = EmbeddingService(settings)
    pool = create_pool(settings)
    if pool is None:
        raise RuntimeError("DATABASE_URL is not configured.")
    await pool.open()
    ctx = WorkerContext(settings=settings, pool=pool, storage=storage, embeddings=embeddings)
    worker_id = f"{socket.gethostname()}-{os.getpid()}"

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # pragma: no cover - non-POSIX
            pass

    logger.info(
        "worker started",
        extra={
            "worker_id": worker_id,
            "storage": "configured" if storage is not None else "not_configured",
            "transcription": settings.transcription_enabled,
            "embeddings": settings.embeddings_enabled,
            "ai": settings.ai_configured,
            "drive": settings.drive_configured,
        },
    )
    try:
        while not stop.is_set():
            try:
                worked = await process_next_job(ctx, worker_id)
            except Exception:  # noqa: BLE001 - database hiccups must not kill the worker
                logger.exception("worker loop error")
                worked = False
            if not worked:
                if once:
                    break
                try:
                    await asyncio.wait_for(stop.wait(), timeout=settings.worker_poll_interval)
                except asyncio.TimeoutError:
                    pass
    finally:
        await pool.close()
        if storage is not None:
            await storage.close()
        logger.info("worker stopped", extra={"worker_id": worker_id})


def main() -> None:
    parser = argparse.ArgumentParser(description="AI Content Engine worker")
    parser.add_argument("--once", action="store_true", help="Drain the queue and exit.")
    args = parser.parse_args()
    asyncio.run(run_worker(get_settings(), once=args.once))


if __name__ == "__main__":
    main()
