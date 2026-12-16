from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qs

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.main import create_app
from app.services import research as research_service
from app.services.youtube import YouTubeClient
from tests.conftest import auth_headers, make_settings
from tests.helpers import InMemoryStorage, run, run_queue

CHANNEL_ONE_ID = "UC" + "A" * 22
CHANNEL_ONE_UPLOADS = "UU" + "A" * 22
CHANNEL_TWO_ID = "UC" + "B" * 22
CHANNEL_TWO_UPLOADS = "UU" + "B" * 22
VIDEO_BASE = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def _video_id(index: int) -> str:
    return f"vid{index:08d}"


def _video_item(
    video_id: str,
    *,
    channel_id: str,
    channel_title: str,
    title: str,
    views: int,
    likes: int,
    comments: int,
    published_at: datetime,
    duration: str = "PT45S",
) -> dict[str, Any]:
    return {
        "id": video_id,
        "snippet": {
            "channelId": channel_id,
            "channelTitle": channel_title,
            "title": title,
            "description": f"Description for {title}",
            "publishedAt": published_at.isoformat().replace("+00:00", "Z"),
            "thumbnails": {"high": {"url": f"https://img.test/{video_id}.jpg"}},
        },
        "contentDetails": {"duration": duration},
        "statistics": {
            "viewCount": str(views),
            "likeCount": str(likes),
            "commentCount": str(comments),
        },
    }


def _build_dataset() -> dict[str, Any]:
    channels: dict[str, dict[str, Any]] = {}
    channel_videos: dict[str, list[str]] = {}
    videos: dict[str, dict[str, Any]] = {}

    def add_channel(
        channel_id: str,
        uploads: str,
        handle: str,
        title: str,
        description: str,
    ) -> None:
        channels[channel_id] = {
            "id": channel_id,
            "snippet": {
                "title": title,
                "customUrl": handle,
                "description": description,
                "thumbnails": {"high": {"url": f"https://img.test/{channel_id}.jpg"}},
            },
            "statistics": {
                "subscriberCount": "12000",
                "videoCount": "10",
                "viewCount": "500000",
            },
            "contentDetails": {"relatedPlaylists": {"uploads": uploads}},
        }

    add_channel(CHANNEL_ONE_ID, CHANNEL_ONE_UPLOADS, "@creatorone", "Creator One", "First demo channel")
    add_channel(CHANNEL_TWO_ID, CHANNEL_TWO_UPLOADS, "@creatortwo", "Creator Two", "Second demo channel")

    one_views = [1200, 1100, 1050, 1000, 950, 900, 100000, 800]
    one_ids: list[str] = []
    for index, views in enumerate(one_views):
        vid = _video_id(index)
        one_ids.append(vid)
        videos[vid] = _video_item(
            vid,
            channel_id=CHANNEL_ONE_ID,
            channel_title="Creator One",
            title=f"Creator One video {index}",
            views=views,
            likes=max(1, views // 20),
            comments=max(0, views // 200),
            published_at=VIDEO_BASE - timedelta(days=index),
            duration="PT1M2S" if index == 6 else "PT45S",
        )
    channel_videos[CHANNEL_ONE_ID] = one_ids

    two_specs = [
        ("importvid01", "Imported outlier video", 50000, 0),
        (_video_id(101), "Creator Two video 1", 900, 1),
        (_video_id(102), "Creator Two video 2", 1000, 2),
        (_video_id(103), "Creator Two video 3", 1100, 3),
        (_video_id(104), "Creator Two video 4", 1200, 4),
    ]
    two_ids: list[str] = []
    for vid, title, views, day in two_specs:
        two_ids.append(vid)
        videos[vid] = _video_item(
            vid,
            channel_id=CHANNEL_TWO_ID,
            channel_title="Creator Two",
            title=title,
            views=views,
            likes=max(1, views // 25),
            comments=max(0, views // 250),
            published_at=VIDEO_BASE - timedelta(days=day),
        )
    channel_videos[CHANNEL_TWO_ID] = two_ids
    return {"channels": channels, "channel_videos": channel_videos, "videos": videos}


class FakeYouTube:
    """Mock YouTube Data API v3 transport driven by an in-memory dataset."""

    def __init__(self) -> None:
        dataset = _build_dataset()
        self.channels = dataset["channels"]
        self.channel_videos = dataset["channel_videos"]
        self.videos = dataset["videos"]
        self.handle_map = {
            channel["snippet"]["customUrl"]: channel_id
            for channel_id, channel in self.channels.items()
        }
        self.mode = "ok"
        self.requests: list[str] = []

    def _error(self, request: httpx.Request, status: int, reason: str, message: str) -> httpx.Response:
        return httpx.Response(
            status,
            json={"error": {"code": status, "message": message, "errors": [{"reason": reason}]}},
            request=request,
        )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-goog-api-key") == "test-youtube-key"
        assert "key=" not in str(request.url)
        path = request.url.path
        params = parse_qs(request.url.query.decode())
        self.requests.append(f"{path}?{request.url.query.decode()}")
        if self.mode == "quota":
            return self._error(request, 403, "quotaExceeded", "The request cannot be completed because you have exceeded your quota.")
        if self.mode == "invalid_key":
            return self._error(request, 400, "keyInvalid", "API key not valid. Please pass a valid API key.")
        def one(name: str) -> str:
            return (params.get(name) or [""])[0]

        if path == "/v3/channels":
            if one("forHandle"):
                handle = one("forHandle") if one("forHandle").startswith("@") else f"@{one('forHandle')}"
                channel_id = self.handle_map.get(handle)
                if not channel_id:
                    return self._error(request, 400, "invalidParameter", "Invalid handle")
                return httpx.Response(200, json={"items": [self.channels[channel_id]]}, request=request)
            channel_id = one("id")
            if channel_id in self.channels:
                return httpx.Response(200, json={"items": [self.channels[channel_id]]}, request=request)
            return self._error(request, 404, "notFound", "Channel not found")
        if path == "/v3/search":
            query = one("q")
            for handle, channel_id in self.handle_map.items():
                if query.lower() in (handle.lstrip("@").lower(), self.channels[channel_id]["snippet"]["title"].lower()):
                    return httpx.Response(
                        200,
                        json={"items": [{"id": {"channelId": channel_id}}]},
                        request=request,
                    )
            return httpx.Response(200, json={"items": []}, request=request)
        if path == "/v3/playlistItems":
            playlist_id = one("playlistId")
            for channel_id, uploads in (
                (CHANNEL_ONE_ID, CHANNEL_ONE_UPLOADS),
                (CHANNEL_TWO_ID, CHANNEL_TWO_UPLOADS),
            ):
                if playlist_id == uploads:
                    items = [
                        {"contentDetails": {"videoId": vid}}
                        for vid in self.channel_videos[channel_id]
                    ]
                    return httpx.Response(200, json={"items": items}, request=request)
            return httpx.Response(200, json={"items": []}, request=request)
        if path == "/v3/videos":
            ids = [part for part in one("id").split(",") if part]
            items = [self.videos[vid] for vid in ids if vid in self.videos]
            return httpx.Response(200, json={"items": items}, request=request)
        return self._error(request, 404, "notFound", "Unknown endpoint")


def _worker_settings(test_database_url: str, **overrides: object):
    values: dict[str, object] = {
        "database_url": test_database_url,
        "youtube_api_key": "test-youtube-key",
        "youtube_api_base_url": "https://youtube.test/v3",
        "job_backoff_seconds": 0.0,
        "worker_poll_interval": 0.05,
        "transcription_enabled": False,
        "embeddings_enabled": False,
    }
    values.update(overrides)
    return make_settings(**values)


def _drain(settings: Any, fake: FakeYouTube) -> int:
    return run(
        run_queue(
            settings,
            InMemoryStorage(),
            youtube_client_factory=lambda: YouTubeClient(
                settings, transport=httpx.MockTransport(fake)
            ),
        )
    )


def _api_app(test_database_url: str, **overrides: object):
    values: dict[str, object] = {
        "database_url": test_database_url,
        "youtube_api_key": "test-youtube-key",
        "youtube_api_base_url": "https://youtube.test/v3",
    }
    values.update(overrides)
    return create_app(make_settings(**values))


def test_research_parsing_and_outlier_scoring() -> None:
    assert research_service.parse_channel_input("@CreatorOne") == ("handle", "@CreatorOne")
    assert research_service.parse_channel_input("https://www.youtube.com/@foo/videos") == (
        "handle",
        "@foo",
    )
    channel_url = f"https://www.youtube.com/channel/{CHANNEL_ONE_ID}"
    assert research_service.parse_channel_input(channel_url) == ("id", CHANNEL_ONE_ID)
    assert research_service.parse_channel_input(CHANNEL_ONE_ID) == ("id", CHANNEL_ONE_ID)
    assert research_service.parse_channel_input("https://www.youtube.com/c/FooBar") == (
        "query",
        "FooBar",
    )
    assert research_service.parse_channel_input("creator one") == ("query", "creator one")

    assert research_service.parse_video_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert research_service.parse_video_url("https://youtu.be/dQw4w9WgXcQ?t=10") == "dQw4w9WgXcQ"
    assert research_service.parse_video_url("https://www.youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert research_service.parse_video_url("dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert research_service.parse_video_url("https://example.com/watch?v=dQw4w9WgXcQ") is None
    assert research_service.parse_video_url("https://www.youtube.com/watch?v=short") is None

    assert research_service.parse_iso_duration("PT45S") == 45.0
    assert research_service.parse_iso_duration("PT1M2.5S") == 62.5
    assert research_service.parse_iso_duration("P1DT2H") == 93600.0
    assert research_service.parse_iso_duration("P0D") == 0.0
    assert research_service.parse_iso_duration("not-a-duration") is None

    assert research_service.engagement_rate(1000, 50, 10) == pytest.approx(0.06)
    assert research_service.engagement_rate(1000, 50, 10, 20, 20) == pytest.approx(0.1)
    assert research_service.engagement_rate(0, 50, 10) is None
    assert research_service.engagement_rate(None, 50, 10) is None

    assert research_service.outlier_label(3.0) == "outlier"
    assert research_service.outlier_label(5.2) == "outlier"
    assert research_service.outlier_label(1.5) == "above_average"
    assert research_service.outlier_label(1.2) == "normal"
    assert research_service.outlier_label(None) == "unrated"

    anchor = datetime(2026, 12, 1, tzinfo=timezone.utc)
    videos = [
        {
            "platform_video_id": f"v{index}",
            "views": views,
            "likes": views // 10,
            "comments": views // 100,
            "published_at": anchor - timedelta(days=index),
        }
        for index, views in enumerate([100, 100, 100, 100, 100, 500])
    ]
    result = research_service.score_creator_videos(videos, now=anchor)
    assert result["median_views"] == 100
    assert result["scored_videos"] == 6
    assert result["scores"]["v5"]["outlier_score"] == 5.0
    assert result["scores"]["v5"]["outlier_label"] == "outlier"
    assert result["scores"]["v0"]["outlier_label"] == "normal"
    assert result["scores"]["v0"]["engagement_rate"] == pytest.approx(0.11)

    # Fewer than min_videos with views -> no median and no scores.
    tiny = research_service.score_creator_videos(videos[:4], now=anchor)
    assert tiny["median_views"] is None
    assert tiny["median_engagement_rate"] is None
    assert all(item["outlier_score"] is None for item in tiny["scores"].values())
    assert all(item["outlier_label"] == "unrated" for item in tiny["scores"].values())

    # Window: 30 videos / 90 days relative to the newest upload.
    windowed = [
        {
            "platform_video_id": "old",
            "views": 999999,
            "likes": 0,
            "comments": 0,
            "published_at": anchor - timedelta(days=200),
        },
        *videos,
    ]
    result = research_service.score_creator_videos(windowed, now=anchor)
    assert result["window_size"] == 6
    assert result["scores"]["old"]["outlier_score"] is None
    assert result["scores"]["old"]["outlier_label"] == "unrated"
    # Newest 3 videos only.
    limited = research_service.score_creator_videos(
        videos, window_videos=3, min_videos=3, now=anchor
    )
    assert limited["window_size"] == 3
    assert limited["median_views"] == 100
    assert limited["scores"]["v0"]["outlier_score"] == 1.0
    assert limited["scores"]["v5"]["outlier_score"] is None
    assert limited["scores"]["v5"]["outlier_label"] == "unrated"


def test_research_api_and_worker_flow(test_database_url: str, create_auth_user) -> None:
    user_id, token = create_auth_user()
    headers = auth_headers(token)
    fake = FakeYouTube()

    # Unconfigured backend returns a clear 503 and reports the feature.
    plain_app = create_app(make_settings(database_url=test_database_url))
    with TestClient(plain_app) as plain:
        health = plain.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["checks"]["features"]["youtube"]["status"] == "not_configured"
        blocked = plain.post(
            "/api/v1/research/creators",
            json={"project_id": "00000000-0000-0000-0000-000000000000", "account": "@creatorone"},
            headers=headers,
        )
        assert blocked.status_code == 503
        assert blocked.json()["error"]["code"] == "youtube_not_configured"

    with TestClient(_api_app(test_database_url)) as client:
        client.app.state.youtube_client_factory = lambda: YouTubeClient(
            client.app.state.settings, transport=httpx.MockTransport(fake)
        )
        project = client.post("/api/v1/projects", headers=headers, json={"name": "Research Demo"})
        assert project.status_code == 201, project.text
        project_id = project.json()["id"]

        # Add a creator by handle -> creator row + queued sync job.
        added = client.post(
            "/api/v1/research/creators",
            headers=headers,
            json={"project_id": project_id, "account": "@creatorone"},
        )
        assert added.status_code == 201, added.text
        creator_one = added.json()
        assert creator_one["handle"] == "@creatorone"
        assert creator_one["display_name"] == "Creator One"
        assert creator_one["profile_url"] == "https://www.youtube.com/@creatorone"
        assert creator_one["follower_count"] == 12000
        assert creator_one["job"]["kind"] == "sync_creator"
        assert creator_one["job"]["status"] == "queued"

        # Worker sync computes medians and outlier scores from the mock API.
        worker_settings = _worker_settings(test_database_url)
        processed = _drain(worker_settings, fake)
        assert processed >= 1

        creators = client.get(
            f"/api/v1/research/creators?project_id={project_id}", headers=headers
        ).json()
        assert creators["total"] == 1
        synced = creators["items"][0]
        assert synced["status"] == "active"
        assert synced["sync_error"] is None
        assert synced["last_synced_at"] is not None
        assert synced["video_count"] == 8
        assert synced["median_views"] == 1025
        assert synced["median_engagement_rate"] is not None
        assert synced["job"]["kind"] == "sync_creator"
        assert synced["job"]["status"] == "succeeded"

        # Videos sorted by outlier score with labels, stats and metrics.
        videos = client.get(
            f"/api/v1/research/videos?project_id={project_id}&sort=outlier", headers=headers
        ).json()
        assert videos["total"] == 8
        assert videos["stats"] == {
            "creators": 1,
            "videos": 8,
            "outliers": 1,
            "above_average": 0,
        }
        top = videos["items"][0]
        assert top["platform_video_id"] == _video_id(6)
        assert top["title"] == "Creator One video 6"
        assert top["views"] == 100000
        assert top["duration_seconds"] == 62.0
        assert top["outlier_label"] == "outlier"
        assert top["outlier_score"] == pytest.approx(97.561, rel=1e-3)
        assert top["creator"]["handle"] == "@creatorone"
        assert top["saved"] is False
        assert top["url"] == f"https://www.youtube.com/watch?v={_video_id(6)}"
        assert top["thumbnail_url"] == f"https://img.test/{_video_id(6)}.jpg"

        by_views = client.get(
            f"/api/v1/research/videos?project_id={project_id}&sort=views", headers=headers
        ).json()
        assert by_views["items"][0]["platform_video_id"] == _video_id(6)
        by_date = client.get(
            f"/api/v1/research/videos?project_id={project_id}&sort=date", headers=headers
        ).json()
        assert by_date["items"][0]["platform_video_id"] == _video_id(0)

        # Save an outlier video (idempotent on a second save).
        saved = client.post(
            "/api/v1/saved",
            headers=headers,
            json={"item_type": "outlier_video", "creator_video_id": top["id"]},
        )
        assert saved.status_code == 201, saved.text
        saved_video = saved.json()
        assert saved_video["title"] == "Creator One video 6"
        assert saved_video["data"]["url"] == top["url"]
        assert saved_video["data"]["outlier_label"] == "outlier"
        assert saved_video["data"]["views"] == 100000
        duplicate = client.post(
            "/api/v1/saved",
            headers=headers,
            json={"item_type": "outlier_video", "creator_video_id": top["id"]},
        )
        assert duplicate.status_code == 200
        assert duplicate.json()["id"] == saved_video["id"]
        videos_after_save = client.get(
            f"/api/v1/research/videos?project_id={project_id}", headers=headers
        ).json()
        assert videos_after_save["items"][0]["saved"] is True

        # Import a single video by URL -> second creator + queued sync.
        invalid = client.post(
            "/api/v1/research/videos/import",
            headers=headers,
            json={"project_id": project_id, "url": "https://example.com/not-a-video"},
        )
        assert invalid.status_code == 422
        missing = client.post(
            "/api/v1/research/videos/import",
            headers=headers,
            json={"project_id": project_id, "url": "https://www.youtube.com/watch?v=missingvid1"},
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "video_not_found"

        imported = client.post(
            "/api/v1/research/videos/import",
            headers=headers,
            json={
                "project_id": project_id,
                "url": "https://www.youtube.com/watch?v=importvid01",
            },
        )
        assert imported.status_code == 201, imported.text
        imported_body = imported.json()
        assert imported_body["video"]["platform_video_id"] == "importvid01"
        assert imported_body["video"]["title"] == "Imported outlier video"
        assert imported_body["creator"]["handle"] == "@creatortwo"
        assert imported_body["job"]["kind"] == "sync_creator"
        imported_video_id = imported_body["video"]["id"]
        creator_two_id = imported_body["creator"]["id"]

        _drain(worker_settings, fake)
        two_videos = client.get(
            f"/api/v1/research/videos?project_id={project_id}&creator_id={creator_two_id}",
            headers=headers,
        ).json()
        assert two_videos["total"] == 5
        assert two_videos["items"][0]["platform_video_id"] == "importvid01"
        assert two_videos["items"][0]["outlier_label"] == "outlier"
        assert two_videos["items"][0]["outlier_score"] == pytest.approx(45.4545, rel=1e-3)

        # Save the imported video as a YouTube reference link (idempotent).
        reference = client.post(
            f"/api/v1/research/videos/{imported_video_id}/reference",
            headers=headers,
            json={"project_id": project_id},
        )
        assert reference.status_code == 201, reference.text
        ref = reference.json()["reference"]
        assert ref["platform"] == "youtube"
        assert ref["storage_location"] == "external"
        assert ref["source_url"] == "https://www.youtube.com/watch?v=importvid01"
        assert ref["original_storage_key"] is None
        assert ref["metadata"]["external_only"] is True
        assert ref["metadata"]["creator_handle"] == "@creatortwo"
        again = client.post(
            f"/api/v1/research/videos/{imported_video_id}/reference",
            headers=headers,
            json={"project_id": project_id},
        )
        assert again.status_code == 201
        assert again.json()["reference"]["id"] == ref["id"]
        listed_refs = client.get(
            f"/api/v1/references?project_id={project_id}", headers=headers
        ).json()
        assert listed_refs["total"] == 1
        analyze = client.post(f"/api/v1/references/{ref['id']}/analyze", headers=headers)
        assert analyze.status_code == 409
        assert analyze.json()["error"]["code"] == "upload_missing"

        # Save a blueprint as an editing template (SQL fixture) and a reference.
        with psycopg.connect(test_database_url, autocommit=True) as conn:
            row = conn.execute(
                "insert into public.edit_blueprints "
                "(user_id, reference_video_id, project_id, name, schema_version, version, status, blueprint) "
                "values (%s, %s, %s, %s, '1.0', 1, 'ready', %s) returning id",
                (
                    user_id,
                    ref["id"],
                    project_id,
                    "Demo template",
                    Jsonb({"segments": [{"index": 0}, {"index": 1}]}),
                ),
            ).fetchone()
            assert row is not None
            blueprint_id = str(row[0])
        saved_bp = client.post(
            "/api/v1/saved",
            headers=headers,
            json={"item_type": "edit_blueprint", "edit_blueprint_id": blueprint_id},
        )
        assert saved_bp.status_code == 201, saved_bp.text
        assert saved_bp.json()["title"] == "Demo template"
        assert saved_bp.json()["data"]["shots"] == 2
        assert saved_bp.json()["data"]["version"] == 1
        assert saved_bp.json()["project_id"] == project_id
        saved_ref = client.post(
            "/api/v1/saved",
            headers=headers,
            json={"item_type": "reference_video", "reference_video_id": ref["id"]},
        )
        assert saved_ref.status_code == 201
        assert saved_ref.json()["data"]["platform"] == "youtube"
        saved_idea = client.post(
            "/api/v1/saved",
            headers=headers,
            json={"item_type": "content_idea", "title": "Try a 3-shot hook", "notes": "Test idea"},
        )
        assert saved_idea.status_code == 201
        assert saved_idea.json()["title"] == "Try a 3-shot hook"
        no_target = client.post(
            "/api/v1/saved", headers=headers, json={"item_type": "outlier_video"}
        )
        assert no_target.status_code == 422

        saved_list = client.get(
            f"/api/v1/saved?project_id={project_id}", headers=headers
        ).json()
        assert saved_list["total"] == 4
        only_videos = client.get(
            f"/api/v1/saved?project_id={project_id}&item_type=outlier_video", headers=headers
        ).json()
        assert only_videos["total"] == 1

        # Another user cannot read or delete these saved items.
        _, other_token = create_auth_user()
        other_headers = auth_headers(other_token)
        other_delete = client.delete(f"/api/v1/saved/{saved_video['id']}", headers=other_headers)
        assert other_delete.status_code == 404
        other_creators = client.get("/api/v1/research/creators", headers=other_headers).json()
        assert other_creators["total"] == 0

        # Quota failure marks the creator as error with the API message.
        fake.mode = "quota"
        sync = client.post(
            f"/api/v1/research/creators/{creator_one['id']}/sync", headers=headers
        )
        assert sync.status_code == 202, sync.text
        _drain(worker_settings, fake)
        failed_creator = client.get(
            f"/api/v1/research/creators?project_id={project_id}", headers=headers
        ).json()["items"]
        one_row = next(item for item in failed_creator if item["id"] == creator_one["id"])
        assert one_row["status"] == "error"
        assert "quota" in (one_row["sync_error"] or "").lower()
        assert one_row["job"]["status"] == "failed"
        fake.mode = "ok"

        # Delete saved item.
        removed = client.delete(f"/api/v1/saved/{saved_idea.json()['id']}", headers=headers)
        assert removed.status_code == 204
        assert client.delete(f"/api/v1/saved/{saved_idea.json()['id']}", headers=headers).status_code == 404

        # Delete creator one: videos and saved outlier item cascade; reference stays.
        deleted_creator = client.delete(
            f"/api/v1/research/creators/{creator_one['id']}", headers=headers
        )
        assert deleted_creator.status_code == 204
        remaining = client.get(
            f"/api/v1/research/videos?project_id={project_id}", headers=headers
        ).json()
        assert remaining["total"] == 5
        remaining_saved = client.get(
            f"/api/v1/saved?project_id={project_id}", headers=headers
        ).json()
        assert all(item["item_type"] != "outlier_video" for item in remaining_saved["items"])
        assert client.get(f"/api/v1/references/{ref['id']}", headers=headers).status_code == 200


def test_sync_creator_not_configured_marks_error(test_database_url: str, create_auth_user) -> None:
    user_id, token = create_auth_user()
    headers = auth_headers(token)
    with psycopg.connect(test_database_url, autocommit=True) as conn:
        project_id = conn.execute(
            "insert into public.projects (user_id, name) values (%s, 'No key') returning id",
            (user_id,),
        ).fetchone()[0]
        creator_id = conn.execute(
            "insert into public.creators (user_id, project_id, platform, platform_account_id, handle) "
            "values (%s, %s, 'youtube', 'UCnokey', '@nokey') returning id",
            (user_id, project_id),
        ).fetchone()[0]
        conn.execute(
            "insert into public.processing_jobs "
            "(user_id, project_id, kind, entity_type, entity_id, payload, dedupe_key) "
            "values (%s, %s, 'sync_creator', 'creator', %s, %s, %s)",
            (user_id, project_id, creator_id, Jsonb({"creator_id": str(creator_id)}), f"creator:{creator_id}:sync"),
        )
    settings = _worker_settings(test_database_url, youtube_api_key=None)
    processed = run(run_queue(settings, InMemoryStorage()))
    assert processed == 1
    with TestClient(_api_app(test_database_url)) as client:
        creators = client.get(
            f"/api/v1/research/creators?project_id={project_id}", headers=headers
        ).json()
        row = creators["items"][0]
        assert row["status"] == "error"
        assert "YOUTUBE_API_KEY" in (row["sync_error"] or "")
        assert row["job"]["status"] == "failed"
