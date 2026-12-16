"""Shared test helpers: fake storage, generated media, worker queue runner."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Awaitable, Callable
from uuid import UUID

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.core.config import Settings
from app.services.embeddings import EmbeddingService
from app.services.storage import StorageError
from app.worker.runner import WorkerContext, process_next_job

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
SPEECH_FIXTURE = FIXTURES_DIR / "jfk.flac"


def _resolve_tool(env_name: str, default: str) -> str:
    configured = os.getenv(env_name)
    if configured:
        return configured
    local = Path(f"/tmp/static-ffmpeg/{default}")
    if local.exists():
        return str(local)
    return shutil.which(default) or default


TEST_FFMPEG = _resolve_tool("TEST_FFMPEG_BINARY", "ffmpeg")
TEST_FFPROBE = _resolve_tool("TEST_FFPROBE_BINARY", "ffprobe")


def ffmpeg_available() -> bool:
    return Path(TEST_FFMPEG).exists() or shutil.which(TEST_FFMPEG) is not None


def make_video(
    path: Path,
    *,
    duration: float = 3.0,
    width: int = 640,
    height: int = 360,
    fps: int = 24,
    audio: str | None = "tone",
) -> Path:
    """Create a small real MP4 with testsrc video and optional audio."""
    command = [
        TEST_FFMPEG,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size={width}x{height}:rate={fps}:duration={duration}",
    ]
    if audio == "speech":
        command += ["-i", str(SPEECH_FIXTURE), "-map", "0:v:0", "-map", "1:a:0", "-shortest"]
    elif audio == "tone":
        command += [
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration}",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-shortest",
        ]
    command += [
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        str(path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed in test helper: {result.stderr[-400:]}")
    return path


class InMemoryStorage:
    """Storage adapter double with the same methods as SupabaseStorage."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.deleted: list[str] = []

    async def create_upload_url(self, key: str) -> dict[str, Any]:
        return {"url": f"https://storage.test/upload/{key}", "method": "PUT", "headers": {}}

    async def create_download_url(self, key: str, expires_in: int = 300) -> str:
        return f"https://storage.test/download/{key}"

    async def upload_bytes(self, key: str, data: bytes, content_type: str) -> None:
        self.objects[key] = bytes(data)

    async def download_to_file(self, key: str, destination: Path) -> None:
        if key not in self.objects:
            raise StorageError(f"Object not found: {key}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(self.objects[key])

    async def download_bytes(self, key: str) -> bytes:
        if key not in self.objects:
            raise FileNotFoundError(key)
        return self.objects[key]

    async def stat(self, key: str) -> dict[str, Any] | None:
        if key not in self.objects:
            return None
        return {"size": len(self.objects[key]), "content_type": "application/octet-stream"}

    async def delete(self, key: str) -> None:
        self.objects.pop(key, None)
        self.deleted.append(key)

    async def close(self) -> None:
        return None


DriveFactory = Callable[[UUID], Awaitable[Any]]


async def run_queue(
    settings: Settings,
    storage: Any,
    *,
    limit: int = 20,
    drive_client_factory: DriveFactory | None = None,
    embeddings: Any = None,
    youtube_client_factory: Callable[[], Any] | None = None,
    youtube_account_client_factory: Callable[[UUID], Awaitable[Any]] | None = None,
) -> int:
    """Process queued jobs until the queue is empty (or limit is reached)."""
    assert settings.database_url
    pool = AsyncConnectionPool(
        conninfo=settings.database_url,
        min_size=1,
        max_size=2,
        open=False,
        kwargs={"row_factory": dict_row, "prepare_threshold": None},
    )
    await pool.open()
    ctx = WorkerContext(
        settings=settings,
        pool=pool,
        storage=storage,
        embeddings=embeddings if embeddings is not None else EmbeddingService(settings),
        drive_client_factory=drive_client_factory,
        youtube_client_factory=youtube_client_factory,
        youtube_account_client_factory=youtube_account_client_factory,
    )
    processed = 0
    try:
        while processed < limit:
            worked = await process_next_job(ctx, "test-worker")
            if not worked:
                break
            processed += 1
    finally:
        await pool.close()
    return processed


def run(coro: Awaitable[Any]) -> Any:
    return asyncio.run(coro)  # type: ignore[arg-type]
