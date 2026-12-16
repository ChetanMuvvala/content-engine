"""Insights aggregation: latest performance snapshots, templates and hooks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.schemas.insights import (
    HookInsight,
    InsightsResponse,
    InsightsSummary,
    PlatformInsight,
    ResearchInsight,
    ResearchVideoInsight,
    TemplateInsight,
    TopContentInsight,
)


def engagement_rate(
    views: int | None,
    likes: int | None,
    comments: int | None,
    shares: int | None,
    saves: int | None,
) -> float | None:
    """(likes + comments + shares + saves) / views; None when views is missing or 0."""
    if views is None or views <= 0:
        return None
    total = sum(value or 0 for value in (likes, comments, shares, saves))
    return round(total / views, 6)


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _hook_from_timeline(timeline: Any) -> str | None:
    if not isinstance(timeline, dict):
        return None
    captions = timeline.get("captions")
    if not isinstance(captions, dict):
        return None
    segments = captions.get("segments")
    if not isinstance(segments, list):
        return None
    for segment in segments:
        if isinstance(segment, dict):
            text = str(segment.get("text") or "").strip()
            if text:
                return text[:200]
    return None


def _template_name(
    content: dict[str, Any],
    blueprints: dict[str, dict[str, Any]],
    reference_titles: dict[str, str],
) -> str | None:
    blueprint_id = content.get("blueprint_id")
    if blueprint_id is not None:
        blueprint = blueprints.get(str(blueprint_id))
        if blueprint:
            name = str(blueprint.get("name") or "").strip()
            if name:
                return name
            reference_title = str(blueprint.get("reference_title") or "").strip()
            if reference_title:
                return reference_title
        return "Editing template"
    reference_id = content.get("reference_video_id")
    if reference_id is not None and str(reference_id) in reference_titles:
        return reference_titles[str(reference_id)]
    return None


def build_insights(
    *,
    content_items: list[dict[str, Any]],
    snapshots: list[dict[str, Any]],
    blueprints: list[dict[str, Any]],
    reference_titles: dict[str, str],
    research_videos: list[dict[str, Any]],
    research_counts: dict[str, int],
    snapshot_count: int,
    generated_at: datetime | None = None,
) -> InsightsResponse:
    """Build the insights response from the latest snapshot per content item and platform."""
    content_by_id = {str(item["id"]): item for item in content_items}
    blueprint_map = {str(row["id"]): row for row in blueprints}

    # Keep only the newest snapshot for each (content item, platform).
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for snapshot in snapshots:
        content_id = snapshot.get("content_item_id")
        if content_id is None:
            continue
        key = (str(content_id), str(snapshot.get("platform") or "other"))
        current = latest.get(key)
        if current is None:
            latest[key] = snapshot
            continue
        current_time = current.get("captured_at") or datetime.min.replace(tzinfo=timezone.utc)
        new_time = snapshot.get("captured_at") or datetime.min.replace(tzinfo=timezone.utc)
        if new_time >= current_time:
            latest[key] = snapshot

    total_views = total_likes = total_comments = total_shares = total_saves = 0
    platform_totals: dict[str, dict[str, Any]] = {}
    top_content: list[TopContentInsight] = []
    template_totals: dict[str, dict[str, Any]] = {}
    hook_rows: list[HookInsight] = []

    for (content_id, platform), snapshot in latest.items():
        content = content_by_id.get(content_id)
        if content is None:
            continue
        views = _int(snapshot.get("views"))
        likes = _int(snapshot.get("likes"))
        comments = _int(snapshot.get("comments"))
        shares = _int(snapshot.get("shares"))
        saves = _int(snapshot.get("saves"))
        rate = snapshot.get("engagement_rate")
        if rate is None:
            rate = engagement_rate(views, likes, comments, shares, saves)
        total_views += views
        total_likes += likes
        total_comments += comments
        total_shares += shares
        total_saves += saves

        bucket = platform_totals.setdefault(
            platform,
            {
                "posts": 0,
                "views": 0,
                "likes": 0,
                "comments": 0,
                "shares": 0,
                "saves": 0,
                "last_captured_at": None,
            },
        )
        bucket["posts"] += 1
        bucket["views"] += views
        bucket["likes"] += likes
        bucket["comments"] += comments
        bucket["shares"] += shares
        bucket["saves"] += saves
        captured_at = snapshot.get("captured_at")
        if captured_at is not None and (
            bucket["last_captured_at"] is None or captured_at > bucket["last_captured_at"]
        ):
            bucket["last_captured_at"] = captured_at

        hook = _hook_from_timeline(content.get("timeline")) or str(content.get("title") or "")
        template_name = _template_name(content, blueprint_map, reference_titles)
        top_content.append(
            TopContentInsight(
                content_item_id=content["id"],
                title=str(content.get("title") or "Untitled video"),
                platform=platform,
                url=snapshot.get("url"),
                views=views,
                likes=likes,
                comments=comments,
                shares=shares,
                saves=saves,
                engagement_rate=rate,
                captured_at=captured_at,
                published_at=snapshot.get("published_at"),
                hook=hook or None,
                template_name=template_name,
            )
        )
        hook_rows.append(
            HookInsight(
                hook=hook or str(content.get("title") or "Untitled video"),
                content_item_id=content["id"],
                title=str(content.get("title") or "Untitled video"),
                platform=platform,
                views=views,
                engagement_rate=rate,
            )
        )

        blueprint_id = content.get("blueprint_id")
        template_key = str(blueprint_id) if blueprint_id is not None else "none"
        template_bucket = template_totals.setdefault(
            template_key,
            {
                "blueprint_id": blueprint_id,
                "name": template_name or "No template",
                "posts": 0,
                "views": 0,
                "engagements": 0,
            },
        )
        template_bucket["posts"] += 1
        template_bucket["views"] += views
        template_bucket["engagements"] += likes + comments + shares + saves

    platforms = [
        PlatformInsight(
            platform=platform,
            posts=data["posts"],
            views=data["views"],
            likes=data["likes"],
            comments=data["comments"],
            shares=data["shares"],
            saves=data["saves"],
            engagement_rate=engagement_rate(
                data["views"], data["likes"], data["comments"], data["shares"], data["saves"]
            ),
            last_captured_at=data["last_captured_at"],
        )
        for platform, data in sorted(platform_totals.items(), key=lambda item: -item[1]["views"])
    ]

    top_content.sort(key=lambda item: (-item.views, -(item.engagement_rate or 0)))
    top_templates = [
        TemplateInsight(
            blueprint_id=data["blueprint_id"],
            name=data["name"],
            posts=data["posts"],
            views=data["views"],
            engagement_rate=(
                round(data["engagements"] / data["views"], 6) if data["views"] > 0 else None
            ),
        )
        for data in sorted(template_totals.values(), key=lambda item: -item["views"])[:5]
    ]
    hook_rows.sort(key=lambda item: (-item.views, -(item.engagement_rate or 0)))
    top_hooks = hook_rows[:5]

    summary = InsightsSummary(
        content_items=len(content_items),
        published_posts=len(latest),
        tracked_posts=len({content_id for content_id, _ in latest}),
        snapshots=snapshot_count,
        total_views=total_views,
        total_likes=total_likes,
        total_comments=total_comments,
        total_shares=total_shares,
        total_saves=total_saves,
        engagement_rate=engagement_rate(
            total_views, total_likes, total_comments, total_shares, total_saves
        ),
    )
    research = ResearchInsight(
        creators=research_counts.get("creators", 0),
        videos=research_counts.get("videos", 0),
        outliers=research_counts.get("outliers", 0),
        top_videos=[
            ResearchVideoInsight(
                id=row["id"],
                title=row.get("title"),
                creator=row.get("creator"),
                views=row.get("views"),
                outlier_score=row.get("outlier_score"),
                url=row.get("url"),
            )
            for row in research_videos
        ],
    )
    return InsightsResponse(
        summary=summary,
        platforms=platforms,
        top_content=top_content[:10],
        top_templates=top_templates,
        top_hooks=top_hooks,
        research=research,
        generated_at=generated_at or datetime.now(timezone.utc),
    )
