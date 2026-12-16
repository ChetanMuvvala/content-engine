"""Google Drive OAuth and API client (drive.readonly).

Tokens are encrypted with Fernet (INTEGRATION_ENCRYPTION_KEY) and stored in the
backend-only integration_secrets table. Nothing here logs token values.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlencode
from uuid import UUID

import httpx
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings

logger = logging.getLogger(__name__)

GOOGLE_DRIVE_PROVIDER = "google_drive"
YOUTUBE_PROVIDER = "youtube"
DRIVE_SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "openid",
    "email",
]
YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube.readonly",
    "openid",
    "email",
]
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
DRIVE_API_URL = "https://www.googleapis.com/drive/v3/files"
VIDEO_EXTENSIONS = (".mp4", ".mov", ".webm", ".mkv", ".m4v")


class DriveError(Exception):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _fernet(settings: Settings) -> Fernet:
    if not settings.integration_encryption_key:
        raise DriveError(
            "INTEGRATION_ENCRYPTION_KEY is not configured. Generate one with "
            "python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\"."
        )
    try:
        return Fernet(settings.integration_encryption_key.encode())
    except Exception as exc:  # noqa: BLE001
        raise DriveError(
            "INTEGRATION_ENCRYPTION_KEY is not a valid Fernet key."
        ) from exc


def encrypt_tokens(settings: Settings, tokens: dict[str, Any]) -> str:
    return _fernet(settings).encrypt(json.dumps(tokens).encode()).decode()


def decrypt_tokens(settings: Settings, ciphertext: str) -> dict[str, Any]:
    try:
        return json.loads(_fernet(settings).decrypt(ciphertext.encode()).decode())
    except InvalidToken as exc:
        raise DriveError(
            "Stored Google Drive credentials cannot be decrypted. Reconnect Google Drive."
        ) from exc


def _state_key(settings: Settings) -> bytes:
    assert settings.integration_encryption_key
    return hashlib.sha256(settings.integration_encryption_key.encode()).digest()


def make_oauth_state(
    settings: Settings, user_id: UUID, *, provider: str = GOOGLE_DRIVE_PROVIDER
) -> str:
    payload = {
        "uid": str(user_id),
        "provider": provider,
        "exp": int(time.time()) + 600,
        "nonce": secrets.token_hex(8),
    }
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    signature = hmac.new(_state_key(settings), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{signature}"


def verify_oauth_state_payload(settings: Settings, state: str) -> dict[str, Any]:
    try:
        raw, signature = state.split(".", 1)
    except ValueError as exc:
        raise DriveError("Invalid OAuth state.") from exc
    expected = hmac.new(_state_key(settings), raw.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise DriveError("Invalid OAuth state.")
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()))
        if int(payload.get("exp", 0)) < int(time.time()):
            raise DriveError("Connection request expired. Start again.")
        provider = str(payload.get("provider") or GOOGLE_DRIVE_PROVIDER)
        return {"user_id": UUID(str(payload["uid"])), "provider": provider}
    except DriveError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DriveError("Invalid OAuth state.") from exc


def verify_oauth_state(settings: Settings, state: str) -> UUID:
    return verify_oauth_state_payload(settings, state)["user_id"]


def _build_google_authorize_url(
    settings: Settings, user_id: UUID, *, provider: str, scopes: list[str]
) -> str:
    redirect_uri = settings.resolved_google_redirect_uri
    if not settings.drive_configured or not redirect_uri:
        raise DriveError("Google OAuth is not configured on the backend.")
    params = {
        "client_id": settings.google_oauth_client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": make_oauth_state(settings, user_id, provider=provider),
    }
    return f"{settings.google_oauth_auth_url}?{urlencode(params)}"


def build_authorize_url(settings: Settings, user_id: UUID) -> str:
    if not settings.drive_configured:
        raise DriveError("Google Drive OAuth is not configured on the backend.")
    return _build_google_authorize_url(
        settings, user_id, provider=GOOGLE_DRIVE_PROVIDER, scopes=DRIVE_SCOPES
    )


def build_youtube_authorize_url(settings: Settings, user_id: UUID) -> str:
    if not settings.drive_configured:
        raise DriveError("YouTube publishing OAuth is not configured on the backend.")
    return _build_google_authorize_url(
        settings, user_id, provider=YOUTUBE_PROVIDER, scopes=YOUTUBE_SCOPES
    )


def _expires_at_iso(expires_in: int | float | None) -> str:
    seconds = int(expires_in or 3600)
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


async def exchange_code(settings: Settings, code: str) -> dict[str, Any]:
    redirect_uri = settings.resolved_google_redirect_uri
    if not settings.drive_configured or not redirect_uri:
        raise DriveError("Google Drive OAuth is not configured on the backend.")
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            settings.google_oauth_token_url,
            data={
                "code": code,
                "client_id": settings.google_oauth_client_id,
                "client_secret": settings.google_oauth_client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
    if response.status_code != 200:
        raise DriveError(
            f"Google token exchange failed (HTTP {response.status_code}).", response.status_code
        )
    payload = response.json()
    if not payload.get("access_token"):
        raise DriveError("Google did not return an access token.")
    return payload


async def fetch_userinfo(
    access_token: str, settings: Settings | None = None
) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            settings.google_oauth_userinfo_url, headers={"Authorization": f"Bearer {access_token}"}
        )
    if response.status_code != 200:
        return {}
    return response.json()


def token_bundle(
    token_response: dict[str, Any],
    *,
    previous_refresh_token: str | None = None,
    default_scopes: list[str] | None = None,
) -> dict[str, Any]:
    refresh_token = token_response.get("refresh_token") or previous_refresh_token
    scope = token_response.get("scope") or " ".join(default_scopes or DRIVE_SCOPES)
    return {
        "access_token": token_response["access_token"],
        "refresh_token": refresh_token,
        "expires_at": _expires_at_iso(token_response.get("expires_in")),
        "scopes": scope.split() if isinstance(scope, str) else list(scope),
        "token_type": token_response.get("token_type", "Bearer"),
    }


PersistTokens = Callable[[dict[str, Any]], Awaitable[None]]


class GoogleDriveClient:
    def __init__(
        self,
        settings: Settings,
        user_id: UUID,
        tokens: dict[str, Any],
        persist: PersistTokens | None = None,
    ) -> None:
        self._settings = settings
        self._user_id = user_id
        self._tokens = dict(tokens)
        self._persist = persist
        self._client: httpx.AsyncClient | None = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=120.0, follow_redirects=True)
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _refresh_access_token(self) -> None:
        refresh_token = self._tokens.get("refresh_token")
        if not refresh_token:
            raise DriveError(
                "Google Drive authorization expired and has no refresh token. Reconnect Google Drive.",
                401,
            )
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                self._settings.google_oauth_token_url,
                data={
                    "client_id": self._settings.google_oauth_client_id,
                    "client_secret": self._settings.google_oauth_client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        if response.status_code != 200:
            raise DriveError(
                "Google Drive token refresh failed. Reconnect Google Drive.",
                response.status_code,
            )
        data = response.json()
        if not data.get("access_token"):
            raise DriveError("Google did not return a refreshed access token.", 401)
        refreshed = dict(self._tokens)
        refreshed["access_token"] = data["access_token"]
        refreshed["expires_at"] = _expires_at_iso(data.get("expires_in"))
        if data.get("refresh_token"):
            refreshed["refresh_token"] = data["refresh_token"]
        self._tokens = refreshed
        if self._persist is not None:
            await self._persist(refreshed)

    async def _access_token(self) -> str:
        expires_at = parse_iso_datetime(self._tokens.get("expires_at"))
        if expires_at is None or expires_at <= datetime.now(timezone.utc) + timedelta(seconds=60):
            await self._refresh_access_token()
        token = self._tokens.get("access_token")
        if not token:
            raise DriveError("Google Drive is not connected.", 401)
        return str(token)

    async def _get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        token = await self._access_token()
        response = await self._http().get(
            url, params=params, headers={"Authorization": f"Bearer {token}"}
        )
        if response.status_code != 200:
            raise DriveError(
                f"Google Drive API error (HTTP {response.status_code}): {response.text[:200]}",
                response.status_code,
            )
        return response.json()

    async def list_folders(self, parent_id: str = "root") -> list[dict[str, str]]:
        escaped = parent_id.replace("\\", "\\\\").replace("'", "\\'")
        query = (
            f"'{escaped}' in parents and "
            "mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        )
        folders: list[dict[str, str]] = []
        page_token: str | None = None
        for _ in range(10):
            params: dict[str, Any] = {
                "q": query,
                "fields": "nextPageToken,files(id,name)",
                "pageSize": 100,
                "orderBy": "name",
                "spaces": "drive",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token
            data = await self._get_json(DRIVE_API_URL, params)
            for item in data.get("files") or []:
                if item.get("id") and item.get("name"):
                    folders.append({"id": str(item["id"]), "name": str(item["name"])})
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return folders

    async def list_videos(self, folder_id: str) -> list[dict[str, Any]]:
        escaped = folder_id.replace("\\", "\\\\").replace("'", "\\'")
        query = (
            f"'{escaped}' in parents and trashed = false and "
            "mimeType != 'application/vnd.google-apps.folder'"
        )
        videos: list[dict[str, Any]] = []
        page_token: str | None = None
        for _ in range(20):
            params: dict[str, Any] = {
                "q": query,
                "fields": "nextPageToken,files(id,name,mimeType,size,modifiedTime)",
                "pageSize": 200,
                "spaces": "drive",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page_token:
                params["pageToken"] = page_token
            data = await self._get_json(DRIVE_API_URL, params)
            for item in data.get("files") or []:
                mime = str(item.get("mimeType") or "")
                name = str(item.get("name") or "")
                if mime.startswith("application/vnd.google-apps."):
                    continue
                if not (mime.startswith("video/") or name.lower().endswith(VIDEO_EXTENSIONS)):
                    continue
                try:
                    size = int(item["size"]) if item.get("size") else None
                except (TypeError, ValueError):
                    size = None
                videos.append(
                    {
                        "id": str(item["id"]),
                        "name": name,
                        "mimeType": mime or None,
                        "size": size,
                        "modifiedTime": item.get("modifiedTime"),
                    }
                )
            page_token = data.get("nextPageToken")
            if not page_token:
                break
        return videos

    async def download_file(self, file_id: str, destination: Path) -> None:
        token = await self._access_token()
        destination.parent.mkdir(parents=True, exist_ok=True)
        url = f"{DRIVE_API_URL}/{file_id}"
        try:
            async with self._http().stream(
                "GET",
                url,
                params={"alt": "media", "supportsAllDrives": "true"},
                headers={"Authorization": f"Bearer {token}"},
            ) as response:
                if response.status_code != 200:
                    raise DriveError(
                        f"Google Drive download failed (HTTP {response.status_code}).",
                        response.status_code,
                    )
                with destination.open("wb") as handle:
                    async for chunk in response.aiter_bytes(1024 * 256):
                        handle.write(chunk)
        except httpx.HTTPError as exc:
            raise DriveError("Could not reach Google Drive.") from exc
