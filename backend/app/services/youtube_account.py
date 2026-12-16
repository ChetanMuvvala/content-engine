"""YouTube Data API v3 account client for publishing, statistics and comments.

Uses OAuth tokens stored (encrypted) in ``integration_secrets`` for the user's
own YouTube channel. The API key client in ``services/youtube.py`` still covers
public research. Nothing here logs token values.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from uuid import UUID

import httpx

from app.core.config import Settings
from app.services.google_drive import DriveError, _expires_at_iso, parse_iso_datetime

YOUTUBE_CATEGORY_ID = "22"


class YouTubeAccountError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "youtube_error",
        status_code: int = 502,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable


PersistTokens = Callable[[dict[str, Any]], Awaitable[None]]


def _error_from_response(response: httpx.Response) -> YouTubeAccountError:
    message = ""
    reason = ""
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = body.get("error") if isinstance(body, dict) else {}
    if isinstance(error, dict):
        message = str(error.get("message") or "")
        errors = error.get("errors") or []
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            reason = str(errors[0].get("reason") or "")
    lowered = f"{reason} {message}".lower()
    status = response.status_code
    if status == 401 or "invalid_grant" in lowered or "invalid credentials" in lowered:
        return YouTubeAccountError(
            "YouTube authorization is no longer valid. Connect YouTube again.",
            code="youtube_auth_error",
            status_code=401,
        )
    if status == 429 or any(
        token in lowered
        for token in (
            "quotaexceeded",
            "dailylimitexceeded",
            "ratelimitexceeded",
            "userratelimitexceeded",
        )
    ):
        return YouTubeAccountError(
            "The YouTube API quota is used up for today. Try again later.",
            code="quota_exceeded",
            status_code=429,
        )
    if any(
        token in lowered
        for token in (
            "insufficientpermissions",
            "forbidden",
            "youtube.upload",
            "youtube.force-ssl",
            "unauthorized",
        )
    ):
        return YouTubeAccountError(
            "YouTube refused this action. Check that the connected account owns the channel "
            "and granted upload and comment permissions.",
            code="youtube_forbidden",
            status_code=403,
        )
    if status in (400, 404):
        return YouTubeAccountError(
            message or "YouTube rejected the request. Check the video details and try again.",
            code="invalid_request",
            status_code=422,
        )
    return YouTubeAccountError(
        "The YouTube API is unavailable right now. Try again.",
        code="youtube_unavailable",
        status_code=503,
        retryable=status >= 500,
    )


def parse_comment_threads(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn commentThreads.list items into flat comment rows."""
    comments: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        thread_snippet = item.get("snippet") if isinstance(item.get("snippet"), dict) else {}
        top = thread_snippet.get("topLevelComment") if isinstance(thread_snippet.get("topLevelComment"), dict) else {}
        snippet = top.get("snippet") if isinstance(top.get("snippet"), dict) else {}
        comment_id = str(top.get("id") or thread_snippet.get("topLevelCommentId") or "")
        if not comment_id:
            continue
        author_channel = snippet.get("authorChannelId")
        if isinstance(author_channel, dict):
            author_channel_id = str(author_channel.get("value") or "") or None
        else:
            author_channel_id = None
        text = str(snippet.get("textOriginal") or snippet.get("textDisplay") or "").strip()
        if not text:
            continue
        published_at = None
        raw_published = snippet.get("publishedAt")
        if raw_published:
            try:
                parsed = datetime.fromisoformat(str(raw_published).replace("Z", "+00:00"))
                published_at = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
            except ValueError:
                published_at = None
        like_count = snippet.get("likeCount")
        try:
            likes = int(like_count) if like_count is not None else None
        except (TypeError, ValueError):
            likes = None
        replies_raw = (item.get("replies") or {}).get("comments") if isinstance(item.get("replies"), dict) else []
        replies: list[dict[str, Any]] = []
        for reply in replies_raw if isinstance(replies_raw, list) else []:
            if not isinstance(reply, dict):
                continue
            reply_snippet = reply.get("snippet") if isinstance(reply.get("snippet"), dict) else {}
            replies.append(
                {
                    "id": str(reply.get("id") or ""),
                    "author": str(reply_snippet.get("authorDisplayName") or ""),
                    "text": str(reply_snippet.get("textOriginal") or reply_snippet.get("textDisplay") or ""),
                    "published_at": reply_snippet.get("publishedAt"),
                }
            )
        comments.append(
            {
                "platform_comment_id": comment_id,
                "platform_parent_id": str(thread_snippet.get("videoId") or "") or None,
                "author_name": str(snippet.get("authorDisplayName") or "") or None,
                "author_channel_id": author_channel_id,
                "text": text[:8000],
                "like_count": likes,
                "published_at": published_at,
                "metadata": {
                    "thread_id": str(item.get("id") or ""),
                    "reply_count": int(thread_snippet.get("totalReplyCount") or 0),
                    "replies": replies,
                },
            }
        )
    return comments


def parse_video_statistics(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Map videos.list items to simple statistics dicts keyed by video id."""
    stats: dict[str, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        video_id = str(item.get("id") or "")
        if not video_id:
            continue
        raw_statistics = item.get("statistics") if isinstance(item.get("statistics"), dict) else {}

        def _to_int(value: Any) -> int | None:
            if value is None or isinstance(value, bool):
                return None
            try:
                return int(value)
            except (TypeError, ValueError):
                return None

        stats[video_id] = {
            "video_id": video_id,
            "views": _to_int(raw_statistics.get("viewCount")),
            "likes": _to_int(raw_statistics.get("likeCount")),
            "comments": _to_int(raw_statistics.get("commentCount")),
            "raw": {"statistics": raw_statistics, "snippet": item.get("snippet") or {}},
        }
    return stats


class YouTubeAccountClient:
    """OAuth client for the connected user's own YouTube channel."""

    def __init__(
        self,
        settings: Settings,
        user_id: UUID,
        tokens: dict[str, Any],
        persist: PersistTokens | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._user_id = user_id
        self._tokens = dict(tokens)
        self._persist = persist
        self._transport = transport
        self._api_base = settings.youtube_api_base_url.rstrip("/")
        self._upload_base = settings.youtube_upload_base_url.rstrip("/")

    async def _refresh_access_token(self) -> None:
        refresh_token = self._tokens.get("refresh_token")
        if not refresh_token:
            raise YouTubeAccountError(
                "YouTube authorization expired and has no refresh token. Connect YouTube again.",
                code="youtube_auth_error",
                status_code=401,
            )
        try:
            async with httpx.AsyncClient(
                timeout=30.0, transport=self._transport, follow_redirects=True
            ) as client:
                response = await client.post(
                    self._settings.google_oauth_token_url,
                    data={
                        "client_id": self._settings.google_oauth_client_id,
                        "client_secret": self._settings.google_oauth_client_secret,
                        "refresh_token": refresh_token,
                        "grant_type": "refresh_token",
                    },
                )
        except httpx.HTTPError as exc:
            raise YouTubeAccountError(
                "Could not reach Google to refresh YouTube access. Try again.",
                code="youtube_unavailable",
                status_code=503,
                retryable=True,
            ) from exc
        if response.status_code != 200:
            if response.status_code in (400, 401):
                raise YouTubeAccountError(
                    "YouTube authorization expired. Connect YouTube again.",
                    code="youtube_auth_error",
                    status_code=401,
                )
            raise YouTubeAccountError(
                "Google could not refresh the YouTube token right now. Try again.",
                code="youtube_unavailable",
                status_code=503,
                retryable=True,
            )
        data = response.json()
        if not data.get("access_token"):
            raise YouTubeAccountError(
                "Google did not return a refreshed access token. Connect YouTube again.",
                code="youtube_auth_error",
                status_code=401,
            )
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
            raise YouTubeAccountError(
                "YouTube is not connected.", code="youtube_auth_error", status_code=401
            )
        return str(token)

    async def _send(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        content: bytes | None = None,
        extra_headers: dict[str, str] | None = None,
        timeout: float = 120.0,
        allow_statuses: tuple[int, ...] = (200, 201),
    ) -> httpx.Response:
        token = await self._access_token()
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if extra_headers:
            headers.update(extra_headers)
        try:
            async with httpx.AsyncClient(
                timeout=timeout, transport=self._transport, follow_redirects=True
            ) as client:
                response = await client.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    content=content,
                    headers=headers,
                )
        except httpx.TimeoutException as exc:
            raise YouTubeAccountError(
                "The YouTube API did not respond in time. Try again.",
                code="youtube_unavailable",
                status_code=503,
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise YouTubeAccountError(
                "Could not reach the YouTube API. Try again.",
                code="youtube_unavailable",
                status_code=503,
                retryable=True,
            ) from exc
        if response.status_code >= 400:
            raise _error_from_response(response)
        if response.status_code not in allow_statuses and not (200 <= response.status_code < 300):
            raise YouTubeAccountError(
                f"YouTube returned an unexpected status ({response.status_code}).",
                code="youtube_error",
                status_code=502,
            )
        return response

    @staticmethod
    def _json(response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise YouTubeAccountError(
                "The YouTube API returned an invalid response.",
                code="youtube_error",
                status_code=502,
                retryable=True,
            ) from exc
        return payload if isinstance(payload, dict) else {}

    async def upload_video(
        self,
        video_path: Path,
        *,
        title: str,
        description: str,
        privacy: str,
        made_for_kids: bool,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Upload an MP4 with the resumable upload protocol."""
        data = video_path.read_bytes()
        metadata = {
            "snippet": {
                "title": title[:100],
                "description": description[:5000],
                "tags": tags or [],
                "categoryId": YOUTUBE_CATEGORY_ID,
            },
            "status": {
                "privacyStatus": privacy,
                "selfDeclaredMadeForKids": made_for_kids,
            },
        }
        initiate = await self._send(
            "POST",
            f"{self._upload_base}/videos",
            params={"uploadType": "resumable", "part": "snippet,status"},
            json_body=metadata,
            extra_headers={
                "X-Upload-Content-Length": str(len(data)),
                "X-Upload-Content-Type": "video/mp4",
            },
            allow_statuses=(200, 201),
        )
        location = initiate.headers.get("location") or initiate.headers.get("Location")
        if not location:
            raise YouTubeAccountError(
                "YouTube did not start the upload. Try again.",
                code="youtube_error",
                status_code=502,
                retryable=True,
            )
        upload = await self._send(
            "PUT",
            str(location),
            content=data,
            extra_headers={
                "Content-Type": "video/mp4",
                "Content-Length": str(len(data)),
            },
            timeout=300.0,
        )
        payload = self._json(upload)
        video_id = str(payload.get("id") or "")
        if not video_id:
            raise YouTubeAccountError(
                "YouTube did not return a video id for the upload.",
                code="youtube_error",
                status_code=502,
                retryable=True,
            )
        return {
            "video_id": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "raw": payload,
        }

    async def fetch_video_statistics(self, video_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not video_ids:
            return {}
        response = await self._send(
            "GET",
            f"{self._api_base}/videos",
            params={"part": "statistics,snippet", "id": ",".join(video_ids[:50])},
        )
        payload = self._json(response)
        items = payload.get("items")
        return parse_video_statistics(items if isinstance(items, list) else [])

    async def list_comments(
        self, video_id: str, *, max_results: int = 100
    ) -> list[dict[str, Any]]:
        response = await self._send(
            "GET",
            f"{self._api_base}/commentThreads",
            params={
                "part": "snippet,replies",
                "videoId": video_id,
                "maxResults": max(1, min(int(max_results), 100)),
                "order": "time",
                "textFormat": "plainText",
            },
        )
        payload = self._json(response)
        items = payload.get("items")
        return parse_comment_threads(items if isinstance(items, list) else [])

    async def reply_to_comment(self, parent_id: str, text: str) -> dict[str, Any]:
        response = await self._send(
            "POST",
            f"{self._api_base}/comments",
            params={"part": "snippet"},
            json_body={"snippet": {"parentId": parent_id, "textOriginal": text}},
            allow_statuses=(200, 201),
        )
        payload = self._json(response)
        reply_id = str(payload.get("id") or "")
        return {"comment_id": reply_id, "raw": payload}


async def load_youtube_account_client(
    pool: Any, settings: Settings, user_id: UUID
) -> YouTubeAccountClient | None:
    """Build an OAuth client from the stored integration, or None when not connected."""
    from app.db.repositories import integrations as integrations_repo

    async with pool.connection() as conn:
        row = await integrations_repo.get_integration_with_secret(
            conn, user_id, "youtube"
        )
    if row is None or row["status"] != "connected":
        return None
    try:
        tokens = decrypt_youtube_tokens(settings, row["encrypted_payload"])
    except DriveError:
        return None

    async def persist(new_tokens: dict[str, Any]) -> None:
        from app.services.google_drive import encrypt_tokens

        payload = encrypt_tokens(settings, new_tokens)
        async with pool.connection() as conn:
            await integrations_repo.update_integration_tokens(
                conn,
                user_id,
                "youtube",
                expires_at=parse_iso_datetime(new_tokens.get("expires_at")),
                encrypted_payload=payload,
            )

    return YouTubeAccountClient(settings, user_id, tokens, persist)


def decrypt_youtube_tokens(settings: Settings, ciphertext: str) -> dict[str, Any]:
    from app.services.google_drive import decrypt_tokens

    try:
        return decrypt_tokens(settings, ciphertext)
    except DriveError as exc:
        raise YouTubeAccountError(
            "Stored YouTube credentials cannot be decrypted. Connect YouTube again.",
            code="youtube_auth_error",
            status_code=401,
        ) from exc
