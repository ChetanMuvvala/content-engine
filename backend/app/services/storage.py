"""Object storage adapter.

Phase 2 uses a private Supabase Storage bucket through the Storage REST API.
All media stays out of PostgreSQL; the database only stores object keys.
A different backend (for example Cloudflare R2) can be added by implementing
the same methods.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import Settings

logger = logging.getLogger(__name__)


class StorageError(Exception):
    """Raised when an object storage operation fails."""


class StorageNotConfigured(StorageError):
    """Raised when storage credentials are missing."""


class SupabaseStorage:
    def __init__(
        self,
        *,
        base_url: str,
        secret_key: str,
        bucket: str,
        timeout: float = 120.0,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._key = secret_key
        self._bucket = bucket
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    @property
    def bucket(self) -> str:
        return self._bucket

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "apikey": self._key,
            "Authorization": f"Bearer {self._key}",
        }
        if extra:
            headers.update(extra)
        return headers

    def _path(self, key: str) -> str:
        return f"{self._bucket}/{quote(key, safe='/')}"

    def _object_url(self, key: str) -> str:
        return f"{self._base}/storage/v1/object/{self._path(key)}"

    async def create_upload_url(self, key: str) -> dict[str, Any]:
        """Create a short-lived signed PUT URL the browser can use directly."""
        url = f"{self._base}/storage/v1/object/upload/sign/{self._path(key)}"
        try:
            response = await self._http().post(url, headers=self._headers(), json={})
        except httpx.HTTPError as exc:
            raise StorageError("Could not reach object storage.") from exc
        if response.status_code >= 400:
            raise StorageError(f"Could not create an upload URL (HTTP {response.status_code}).")
        payload = response.json()
        signed = payload.get("url")
        if not isinstance(signed, str) or not signed:
            raise StorageError("Object storage returned an invalid upload URL.")
        if signed.startswith("http"):
            full_url = signed
        elif signed.startswith("/storage/v1"):
            full_url = f"{self._base}{signed}"
        else:
            full_url = f"{self._base}/storage/v1{signed}"
        return {"url": full_url, "method": "PUT", "headers": {}}

    async def create_download_url(self, key: str, expires_in: int = 300) -> str:
        url = f"{self._base}/storage/v1/object/sign/{self._path(key)}"
        try:
            response = await self._http().post(
                url, headers=self._headers(), json={"expiresIn": expires_in}
            )
        except httpx.HTTPError as exc:
            raise StorageError("Could not reach object storage.") from exc
        if response.status_code >= 400:
            raise StorageError(f"Could not create a download URL (HTTP {response.status_code}).")
        signed = response.json().get("signedURL") or response.json().get("signedUrl")
        if not isinstance(signed, str) or not signed:
            raise StorageError("Object storage returned an invalid download URL.")
        if signed.startswith("http"):
            return signed
        if signed.startswith("/storage/v1"):
            return f"{self._base}{signed}"
        return f"{self._base}/storage/v1{signed}"

    async def upload_bytes(self, key: str, data: bytes, content_type: str) -> None:
        url = self._object_url(key)
        headers = self._headers({"Content-Type": content_type, "x-upsert": "true"})
        try:
            response = await self._http().post(url, headers=headers, content=data)
        except httpx.HTTPError as exc:
            raise StorageError("Could not reach object storage.") from exc
        if response.status_code >= 400:
            raise StorageError(
                f"Could not upload object (HTTP {response.status_code}): {response.text[:200]}"
            )

    async def download_to_file(self, key: str, destination: Path) -> None:
        url = self._object_url(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            async with self._http().stream("GET", url, headers=self._headers()) as response:
                if response.status_code >= 400:
                    raise StorageError(
                        f"Could not download object (HTTP {response.status_code})."
                    )
                with destination.open("wb") as handle:
                    async for chunk in response.aiter_bytes(1024 * 256):
                        handle.write(chunk)
        except httpx.HTTPError as exc:
            raise StorageError("Could not reach object storage.") from exc

    async def download_bytes(self, key: str) -> bytes:
        url = self._object_url(key)
        try:
            response = await self._http().get(url, headers=self._headers())
        except httpx.HTTPError as exc:
            raise StorageError("Could not reach object storage.") from exc
        if response.status_code == 404:
            raise FileNotFoundError(key)
        if response.status_code >= 400:
            raise StorageError(f"Could not download object (HTTP {response.status_code}).")
        return response.content

    async def stat(self, key: str) -> dict[str, Any] | None:
        """Return object size and content type, or None when the object is missing."""
        url = self._object_url(key)
        try:
            response = await self._http().get(
                url, headers=self._headers({"Range": "bytes=0-0"})
            )
        except httpx.HTTPError as exc:
            raise StorageError("Could not reach object storage.") from exc
        if response.status_code in (400, 404):
            return None
        if response.status_code >= 400:
            raise StorageError(f"Could not read object info (HTTP {response.status_code}).")
        size: int | None = None
        content_range = response.headers.get("content-range", "")
        if "/" in content_range:
            try:
                size = int(content_range.rsplit("/", 1)[1])
            except ValueError:
                size = None
        if size is None:
            length = response.headers.get("content-length")
            if length and length.isdigit():
                size = int(length)
        return {"size": size, "content_type": response.headers.get("content-type")}

    async def delete(self, key: str) -> None:
        url = self._object_url(key)
        try:
            response = await self._http().delete(url, headers=self._headers())
        except httpx.HTTPError as exc:
            raise StorageError("Could not reach object storage.") from exc
        if response.status_code >= 400 and response.status_code != 404:
            logger.warning("Object delete failed for %s: HTTP %s", key, response.status_code)


def create_storage(settings: Settings) -> SupabaseStorage | None:
    if not settings.storage_configured:
        return None
    assert settings.supabase_url and settings.supabase_secret_key
    return SupabaseStorage(
        base_url=settings.supabase_url,
        secret_key=settings.supabase_secret_key,
        bucket=settings.supabase_storage_bucket,
    )
