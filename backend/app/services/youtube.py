"""YouTube Data API v3 adapter (public channel and video metadata only).

The API key is sent in the ``X-Goog-Api-Key`` header so it never appears in
request URLs or logs. The adapter never downloads video files: YouTube does not
provide downloads through the API.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import Settings
from app.services.research import (
    parse_channel_input,
    parse_iso_duration,
    parse_video_url,
)

YOUTUBE_PLATFORM = "youtube"
CHANNELS_PART = "snippet,statistics,contentDetails"
VIDEOS_PART = "snippet,contentDetails,statistics"


class YouTubeError(Exception):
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


@dataclass
class ChannelInfo:
    channel_id: str
    title: str
    handle: str | None
    description: str
    profile_url: str
    avatar_url: str | None
    uploads_playlist_id: str | None
    subscriber_count: int | None
    video_count: int | None
    view_count: int | None


@dataclass
class VideoInfo:
    video_id: str
    channel_id: str
    channel_title: str
    title: str
    description: str
    url: str
    thumbnail_url: str | None
    published_at: datetime | None
    duration_seconds: float | None
    views: int | None
    likes: int | None
    comments: int | None
    raw: dict[str, Any]


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _thumbnail_url(thumbnails: dict[str, Any] | None) -> str | None:
    if not isinstance(thumbnails, dict):
        return None
    for key in ("high", "medium", "standard", "default"):
        entry = thumbnails.get(key)
        if isinstance(entry, dict) and entry.get("url"):
            return str(entry["url"])
    return None


def _parse_published(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class YouTubeClient:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not settings.youtube_api_key:
            raise YouTubeError(
                "YouTube research is not configured on the backend. Set YOUTUBE_API_KEY.",
                code="not_configured",
                status_code=503,
            )
        self._api_key = settings.youtube_api_key
        self._base_url = settings.youtube_api_base_url.rstrip("/") + "/"
        self._transport = transport

    async def _get(self, resource: str, params: dict[str, Any]) -> dict[str, Any]:
        headers = {"X-Goog-Api-Key": self._api_key, "Accept": "application/json"}
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                headers=headers,
                timeout=20.0,
                transport=self._transport,
                follow_redirects=True,
            ) as client:
                response = await client.get(resource, params=params)
        except httpx.TimeoutException as exc:
            raise YouTubeError(
                "The YouTube API did not respond in time. Try again.",
                code="youtube_unavailable",
                status_code=503,
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise YouTubeError(
                "Could not reach the YouTube API. Try again.",
                code="youtube_unavailable",
                status_code=503,
                retryable=True,
            ) from exc
        if response.status_code >= 400:
            raise self._error_from_response(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise YouTubeError(
                "The YouTube API returned an invalid response.",
                code="youtube_error",
                status_code=502,
                retryable=True,
            ) from exc
        return payload if isinstance(payload, dict) else {}

    def _error_from_response(self, response: httpx.Response) -> YouTubeError:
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
        if status == 429 or any(
            token in lowered
            for token in ("quotaexceeded", "dailylimitexceeded", "ratelimitexceeded", "userratelimitexceeded")
        ):
            return YouTubeError(
                "The YouTube API quota is used up for today. Try again later.",
                code="quota_exceeded",
                status_code=429,
            )
        if any(
            token in lowered
            for token in ("keyinvalid", "api key not valid", "key not valid", "accessnotconfigured", "iprefererblocked")
        ):
            return YouTubeError(
                "YouTube rejected the API key. Check YOUTUBE_API_KEY on the backend.",
                code="invalid_key",
                status_code=503,
            )
        if status in (400, 404) and ("notfound" in lowered or status == 404):
            return YouTubeError(
                "YouTube could not find that channel or video. Check the handle or link.",
                code="not_found",
                status_code=404,
            )
        if status in (400, 403):
            return YouTubeError(
                "YouTube rejected the request. Check the channel handle or video link.",
                code="invalid_request",
                status_code=400,
            )
        return YouTubeError(
            "The YouTube API is unavailable right now. Try again.",
            code="youtube_error",
            status_code=502,
            retryable=status >= 500,
        )

    @staticmethod
    def _parse_channel(item: dict[str, Any]) -> ChannelInfo:
        snippet = item.get("snippet") or {}
        statistics = item.get("statistics") or {}
        content = item.get("contentDetails") or {}
        channel_id = str(item.get("id") or snippet.get("channelId") or "")
        raw_handle = str(snippet.get("customUrl") or "").strip()
        handle = None
        if raw_handle:
            handle = raw_handle if raw_handle.startswith("@") else f"@{raw_handle}"
        return ChannelInfo(
            channel_id=channel_id,
            title=str(snippet.get("title") or handle or channel_id),
            handle=handle,
            description=str(snippet.get("description") or ""),
            profile_url=(
                f"https://www.youtube.com/{handle}"
                if handle
                else f"https://www.youtube.com/channel/{channel_id}"
            ),
            avatar_url=_thumbnail_url(snippet.get("thumbnails")),
            uploads_playlist_id=((content.get("relatedPlaylists") or {}).get("uploads") or None),
            subscriber_count=_to_int(statistics.get("subscriberCount")),
            video_count=_to_int(statistics.get("videoCount")),
            view_count=_to_int(statistics.get("viewCount")),
        )

    async def _channels(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        payload = await self._get("channels", params)
        items = payload.get("items")
        return items if isinstance(items, list) else []

    async def _search_channel(self, query: str) -> list[dict[str, Any]]:
        payload = await self._get(
            "search",
            {"part": "snippet", "type": "channel", "q": query, "maxResults": 1},
        )
        items = payload.get("items") if isinstance(payload.get("items"), list) else []
        if not items:
            return []
        first = items[0] if isinstance(items[0], dict) else {}
        channel_id = str(((first.get("id") or {}).get("channelId")) or "")
        if not channel_id:
            return []
        return await self._channels({"part": CHANNELS_PART, "id": channel_id})

    async def resolve_channel(self, account: str) -> ChannelInfo:
        kind, value = parse_channel_input(account)
        if not value:
            raise YouTubeError(
                "Enter a YouTube channel handle, channel URL or search name.",
                code="invalid_request",
                status_code=400,
            )
        items: list[dict[str, Any]] = []
        if kind == "id":
            items = await self._channels({"part": CHANNELS_PART, "id": value})
        elif kind == "handle":
            try:
                items = await self._channels({"part": CHANNELS_PART, "forHandle": value})
            except YouTubeError as exc:
                if exc.code not in ("invalid_request", "not_found"):
                    raise
                items = []
            if not items:
                items = await self._search_channel(value.lstrip("@"))
        else:
            items = await self._search_channel(value)
        if not items:
            raise YouTubeError(
                "No YouTube channel matches that handle or name.",
                code="channel_not_found",
                status_code=404,
            )
        channel = self._parse_channel(items[0])
        if not channel.channel_id:
            raise YouTubeError(
                "YouTube returned a channel without an id.",
                code="youtube_error",
                status_code=502,
                retryable=True,
            )
        return channel

    @staticmethod
    def _parse_video(item: dict[str, Any]) -> VideoInfo:
        snippet = item.get("snippet") or {}
        statistics = item.get("statistics") or {}
        content = item.get("contentDetails") or {}
        video_id = str(item.get("id") or "")
        return VideoInfo(
            video_id=video_id,
            channel_id=str(snippet.get("channelId") or ""),
            channel_title=str(snippet.get("channelTitle") or ""),
            title=str(snippet.get("title") or "Untitled video")[:300],
            description=str(snippet.get("description") or "")[:4000],
            url=f"https://www.youtube.com/watch?v={video_id}",
            thumbnail_url=_thumbnail_url(snippet.get("thumbnails")),
            published_at=_parse_published(snippet.get("publishedAt")),
            duration_seconds=parse_iso_duration(content.get("duration")),
            views=_to_int(statistics.get("viewCount")),
            likes=_to_int(statistics.get("likeCount")),
            comments=_to_int(statistics.get("commentCount")),
            raw={"snippet": snippet, "statistics": statistics, "contentDetails": content},
        )

    async def list_channel_videos(
        self, uploads_playlist_id: str, *, max_results: int = 50
    ) -> list[VideoInfo]:
        video_ids: list[str] = []
        page_token: str | None = None
        limit = max(1, min(max_results, 100))
        while len(video_ids) < limit:
            params: dict[str, Any] = {
                "part": "contentDetails",
                "playlistId": uploads_playlist_id,
                "maxResults": min(50, limit - len(video_ids)),
            }
            if page_token:
                params["pageToken"] = page_token
            payload = await self._get("playlistItems", params)
            items = payload.get("items")
            for entry in items if isinstance(items, list) else []:
                if not isinstance(entry, dict):
                    continue
                video_id = str(((entry.get("contentDetails") or {}).get("videoId")) or "")
                if video_id and video_id not in video_ids:
                    video_ids.append(video_id)
                if len(video_ids) >= limit:
                    break
            next_token = payload.get("nextPageToken")
            page_token = str(next_token) if next_token else None
            if not page_token:
                break

        videos: list[VideoInfo] = []
        for start in range(0, len(video_ids), 50):
            chunk = video_ids[start : start + 50]
            payload = await self._get(
                "videos", {"part": VIDEOS_PART, "id": ",".join(chunk)}
            )
            items = payload.get("items")
            for entry in items if isinstance(items, list) else []:
                if isinstance(entry, dict) and entry.get("id"):
                    videos.append(self._parse_video(entry))
        order = {video_id: index for index, video_id in enumerate(video_ids)}
        videos.sort(key=lambda video: order.get(video.video_id, len(order)))
        return videos

    async def get_video_statistics(self, video_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Public video statistics by id, using the API key (no OAuth needed)."""
        from app.services.youtube_account import parse_video_statistics

        if not video_ids:
            return {}
        payload = await self._get(
            "videos", {"part": "statistics,snippet", "id": ",".join(video_ids[:50])}
        )
        items = payload.get("items")
        return parse_video_statistics(items if isinstance(items, list) else [])

    async def list_comments(
        self, video_id: str, *, max_results: int = 100
    ) -> list[dict[str, Any]]:
        """Public comment threads for a video, using the API key."""
        from app.services.youtube_account import parse_comment_threads

        payload = await self._get(
            "commentThreads",
            {
                "part": "snippet,replies",
                "videoId": video_id,
                "maxResults": max(1, min(int(max_results), 100)),
                "order": "time",
                "textFormat": "plainText",
            },
        )
        items = payload.get("items")
        return parse_comment_threads(items if isinstance(items, list) else [])

    async def get_video(self, url_or_id: str) -> VideoInfo:
        video_id = parse_video_url(url_or_id)
        if not video_id:
            raise YouTubeError(
                "Enter a valid YouTube video link, for example https://www.youtube.com/watch?v=...",
                code="invalid_video_url",
                status_code=400,
            )
        payload = await self._get("videos", {"part": VIDEOS_PART, "id": video_id})
        items = payload.get("items")
        if not isinstance(items, list) or not items:
            raise YouTubeError(
                "YouTube could not find that video. Check the link and that the video is public.",
                code="video_not_found",
                status_code=404,
            )
        video = self._parse_video(items[0])
        if not video.channel_id:
            raise YouTubeError(
                "YouTube returned a video without a channel.",
                code="youtube_error",
                status_code=502,
                retryable=True,
            )
        return video
