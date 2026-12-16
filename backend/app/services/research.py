"""Pure research helpers: URL parsing, outlier scoring and labels.

The outlier score compares a video's views with the creator's median views in a
trailing window (the newest N videos from the last D days before the latest
upload). Scores need at least ``min_videos`` videos with views data.
"""

from __future__ import annotations

import re
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qs, urlparse

OUTLIER_LABEL_THRESHOLDS = (("outlier", 3.0), ("above_average", 1.5))

_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_ISO_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+(?:\.\d+)?)D)?"
    r"(?:T(?:(?P<hours>\d+(?:\.\d+)?)H)?(?:(?P<minutes>\d+(?:\.\d+)?)M)?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?$"
)


def parse_channel_input(value: str) -> tuple[str, str]:
    """Return ("id" | "handle" | "query", value) for a channel URL, handle or text."""
    text = (value or "").strip()
    if not text:
        return ("query", "")
    if text.startswith("@"):
        handle = text.split("/", 1)[0].split("?", 1)[0]
        return ("handle", handle if handle.startswith("@") else f"@{handle}")
    if _CHANNEL_ID_RE.match(text):
        return ("id", text)
    parsed = urlparse(text if "://" in text else f"https://{text}")
    host = (parsed.netloc or "").lower().removeprefix("www.").removeprefix("m.")
    if host in ("youtube.com", "youtu.be"):
        segments = [segment for segment in parsed.path.split("/") if segment]
        if segments:
            first = segments[0]
            if first == "channel" and len(segments) > 1 and _CHANNEL_ID_RE.match(segments[1]):
                return ("id", segments[1])
            if first.startswith("@"):
                return ("handle", first.split("?", 1)[0])
            if first in ("c", "user") and len(segments) > 1:
                return ("query", segments[1])
        query = parse_qs(parsed.query).get("q")
        if query and query[0].strip():
            return ("query", query[0].strip())
    return ("query", text)


def parse_video_url(value: str) -> str | None:
    """Extract an 11-character YouTube video id from a URL or raw id."""
    text = (value or "").strip()
    if not text:
        return None
    if _VIDEO_ID_RE.match(text):
        return text
    parsed = urlparse(text if "://" in text else f"https://{text}")
    host = (parsed.netloc or "").lower().removeprefix("www.").removeprefix("m.")
    if host == "youtu.be":
        segments = [segment for segment in parsed.path.split("/") if segment]
        if segments and _VIDEO_ID_RE.match(segments[0]):
            return segments[0]
        return None
    if host == "youtube.com":
        segments = [segment for segment in parsed.path.split("/") if segment]
        if segments:
            first = segments[0]
            if first in ("shorts", "embed", "live", "v") and len(segments) > 1:
                candidate = segments[1]
            elif first == "watch":
                candidate = (parse_qs(parsed.query).get("v") or [""])[0]
            else:
                candidate = ""
            if _VIDEO_ID_RE.match(candidate):
                return candidate
    return None


def parse_iso_duration(value: str | None) -> float | None:
    """Convert an ISO 8601 duration such as PT1M2.5S to seconds."""
    if not value:
        return None
    match = _ISO_DURATION_RE.match(value.strip())
    if not match:
        return None
    parts = {key: float(raw) if raw else 0.0 for key, raw in match.groupdict().items()}
    total = (
        parts["days"] * 86400
        + parts["hours"] * 3600
        + parts["minutes"] * 60
        + parts["seconds"]
    )
    return round(total, 3)


def _to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def engagement_rate(
    views: int | float | None,
    likes: int | float | None,
    comments: int | float | None,
    shares: int | float | None = None,
    saves: int | float | None = None,
) -> float | None:
    """(likes + comments + shares + saves) / views; missing metrics count as 0."""
    if views is None or views <= 0:
        return None
    total = sum(value or 0 for value in (likes, comments, shares, saves))
    return round(total / views, 6)


def outlier_label(score: float | None) -> str:
    if score is None:
        return "unrated"
    for label, threshold in OUTLIER_LABEL_THRESHOLDS:
        if score >= threshold:
            return label
    return "normal"


def score_creator_videos(
    videos: list[dict[str, Any]],
    *,
    window_videos: int = 30,
    window_days: int = 90,
    min_videos: int = 5,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute per-video engagement/outlier scores and creator medians.

    Each input item needs: platform_video_id, views, likes, comments (optional
    shares/saves) and published_at (datetime or ISO string, may be None).
    """
    anchor_now = now or datetime.now(timezone.utc)
    prepared: list[dict[str, Any]] = []
    for item in videos:
        prepared.append(
            {
                **item,
                "published_at": _parse_datetime(item.get("published_at")),
                "views": _safe_int(item.get("views")),
                "likes": _safe_int(item.get("likes")),
                "comments": _safe_int(item.get("comments")),
                "shares": _safe_int(item.get("shares")),
                "saves": _safe_int(item.get("saves")),
            }
        )
    prepared.sort(
        key=lambda item: item["published_at"] or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    dated = [item["published_at"] for item in prepared if item["published_at"] is not None]
    anchor = max(dated) if dated else anchor_now
    cutoff = anchor - timedelta(days=window_days)
    window = [
        item
        for item in prepared
        if item["published_at"] is None or item["published_at"] >= cutoff
    ][: max(1, window_videos)]
    window_ids = {item["platform_video_id"] for item in window}

    with_views = [item for item in window if item["views"] is not None]
    median_views: int | None = None
    median_engagement: float | None = None
    if len(with_views) >= max(1, min_videos):
        median_views = int(round(statistics.median(item["views"] for item in with_views)))
        engagement_values = []
        for item in with_views:
            rate = engagement_rate(
                item["views"], item["likes"], item["comments"], item["shares"], item["saves"]
            )
            if rate is not None:
                engagement_values.append(rate)
        if engagement_values:
            median_engagement = round(statistics.median(engagement_values), 6)

    scores: dict[str, dict[str, Any]] = {}
    for item in prepared:
        video_id = str(item.get("platform_video_id") or "")
        if not video_id:
            continue
        rate = engagement_rate(
            item["views"], item["likes"], item["comments"], item["shares"], item["saves"]
        )
        score: float | None = None
        if median_views is not None and item["views"] is not None and video_id in window_ids:
            score = round(item["views"] / max(median_views, 1), 4)
        scores[video_id] = {
            "engagement_rate": rate,
            "outlier_score": score,
            "outlier_label": outlier_label(score),
        }
    return {
        "scores": scores,
        "median_views": median_views,
        "median_engagement_rate": median_engagement,
        "window_size": len(window),
        "scored_videos": len(with_views),
    }


def _safe_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        parsed = _to_float(value)
        return int(parsed) if parsed is not None else None
