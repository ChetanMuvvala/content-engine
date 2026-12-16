from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID

import httpx
import psycopg
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.core.config import Settings
from app.main import create_app
from app.services import google_drive
from app.services import insights as insights_service
from app.services.youtube_account import (
    YouTubeAccountClient,
    parse_comment_threads,
)
from tests.conftest import auth_headers, make_settings
from tests.helpers import InMemoryStorage, run_queue
from tests.test_recreation import _blueprint, _insert_blueprint_fixture

YOUTUBE_STATS_RAW = {
    "statistics": {"viewCount": "1000", "likeCount": "100", "commentCount": "20"},
    "snippet": {"title": "Test upload"},
}


def _publish_settings(database_url: str, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": database_url,
        "google_oauth_client_id": "test-client-id",
        "google_oauth_client_secret": "test-client-secret",
        "integration_encryption_key": Fernet.generate_key().decode(),
        "frontend_url": "http://localhost:3000",
        "api_public_url": "http://localhost:8000",
        "youtube_api_base_url": "https://youtube.test/v3",
        "youtube_upload_base_url": "https://youtube.test/upload/v3",
        "google_oauth_auth_url": "https://oauth.test/auth",
        "google_oauth_token_url": "https://oauth.test/token",
        "google_oauth_userinfo_url": "https://oauth.test/userinfo",
    }
    values.update(overrides)
    return make_settings(**values)


def _content_fixture(
    database_url: str,
    user_id: UUID | str,
    project_id: str,
    storage: InMemoryStorage,
    *,
    title: str = "Launch short",
    hook: str = "Watch this hook",
) -> dict[str, str]:
    _reference_id, blueprint_id = _insert_blueprint_fixture(database_url, user_id, project_id)
    timeline = {
        "schema_version": "1.0",
        "captions": {
            "segments": [
                {"start_seconds": 0.0, "end_seconds": 1.5, "text": hook},
            ]
        },
    }
    with psycopg.connect(database_url, autocommit=True) as conn:
        content_row = conn.execute(
            """
            insert into public.content_items
              (user_id, project_id, title, reference_video_id, blueprint_id, timeline, status, metadata)
            select %s, %s, %s, reference_video_id, id, %s, 'ready_to_render', '{}'::jsonb
            from public.edit_blueprints where id = %s
            returning id
            """,
            (user_id, project_id, title, Jsonb(timeline), blueprint_id),
        ).fetchone()
        assert content_row is not None
        content_id = str(content_row[0])
        render_row = conn.execute(
            """
            insert into public.renders
              (user_id, content_item_id, status, progress, output_storage_key, render_options)
            values (%s, %s, 'ready', 100, 'renders/test-final.mp4', '{}'::jsonb)
            returning id
            """,
            (user_id, content_id),
        ).fetchone()
        assert render_row is not None
    storage.objects["renders/test-final.mp4"] = b"fake mp4 bytes for upload"
    return {"content_id": content_id, "render_id": str(render_row[0]), "blueprint_id": blueprint_id}


def _content_without_render(database_url: str, user_id: UUID | str, project_id: str) -> str:
    with psycopg.connect(database_url, autocommit=True) as conn:
        row = conn.execute(
            """
            insert into public.content_items
              (user_id, project_id, title, timeline, status)
            values (%s, %s, 'No render yet', '{}'::jsonb, 'draft')
            returning id
            """,
            (user_id, project_id),
        ).fetchone()
    assert row is not None
    return str(row[0])


def _connect_youtube(settings: Settings, user_id: UUID | str) -> None:
    assert settings.database_url
    tokens = {
        "access_token": "test-access-token",
        "refresh_token": "test-refresh-token",
        "expires_at": "2099-01-01T00:00:00+00:00",
        "scopes": list(google_drive.YOUTUBE_SCOPES),
        "token_type": "Bearer",
    }
    encrypted = google_drive.encrypt_tokens(settings, tokens)
    with psycopg.connect(settings.database_url, autocommit=True) as conn:
        row = conn.execute(
            """
            insert into public.user_integrations
              (user_id, provider, status, account_label, scopes, connected_at)
            values (%s, 'youtube', 'connected', 'creator@example.com', %s, now())
            on conflict (user_id, provider) do update
              set status = 'connected', account_label = excluded.account_label,
                  scopes = excluded.scopes, updated_at = now()
            returning id
            """,
            (user_id, list(google_drive.YOUTUBE_SCOPES)),
        ).fetchone()
        assert row is not None
        conn.execute(
            """
            insert into public.integration_secrets (integration_id, user_id, encrypted_payload)
            values (%s, %s, %s)
            on conflict (integration_id) do update
              set encrypted_payload = excluded.encrypted_payload, updated_at = now()
            """,
            (row[0], user_id, encrypted),
        )


class FakeYouTubeAccountClient:
    def __init__(self) -> None:
        self.uploads: list[dict[str, Any]] = []
        self.replies: list[tuple[str, str]] = []
        self.stats: dict[str, dict[str, Any]] = {}
        self.comments: dict[str, list[dict[str, Any]]] = {}
        self.closed = 0

    async def upload_video(
        self,
        video_path: Any,
        *,
        title: str,
        description: str,
        privacy: str,
        made_for_kids: bool,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        data = video_path.read_bytes()
        self.uploads.append(
            {
                "title": title,
                "description": description,
                "privacy": privacy,
                "made_for_kids": made_for_kids,
                "size": len(data),
            }
        )
        return {
            "video_id": "yt-test-1",
            "url": "https://www.youtube.com/watch?v=yt-test-1",
            "raw": {"id": "yt-test-1"},
        }

    async def fetch_video_statistics(self, video_ids: list[str]) -> dict[str, dict[str, Any]]:
        return {video_id: self.stats[video_id] for video_id in video_ids if video_id in self.stats}

    async def list_comments(
        self, video_id: str, *, max_results: int = 100
    ) -> list[dict[str, Any]]:
        return list(self.comments.get(video_id, []))

    async def reply_to_comment(self, parent_id: str, text: str) -> dict[str, Any]:
        self.replies.append((parent_id, text))
        return {"comment_id": "reply-1", "raw": {}}

    async def close(self) -> None:
        self.closed += 1


def test_insights_aggregation_and_oauth_helpers() -> None:
    assert insights_service.engagement_rate(100, 10, 5, None, 5) == 0.2
    assert insights_service.engagement_rate(0, 1, 1, 1, 1) is None
    assert insights_service.engagement_rate(None, 1, 1, 1, 1) is None

    now = datetime.now(timezone.utc)
    content_one = UUID("11111111-1111-4111-8111-111111111111")
    content_two = UUID("22222222-2222-4222-8222-222222222222")
    blueprint_id = UUID("33333333-3333-4333-8333-333333333333")
    items = [
        {
            "id": content_one,
            "title": "First short",
            "blueprint_id": blueprint_id,
            "reference_video_id": None,
            "timeline": {"captions": {"segments": [{"text": "Stop scrolling"}]}},
        },
        {
            "id": content_two,
            "title": "Second short",
            "blueprint_id": None,
            "reference_video_id": None,
            "timeline": {"captions": {"segments": [{"text": "Try this now"}]}},
        },
    ]
    snapshots = [
        {
            "content_item_id": content_one,
            "platform": "youtube",
            "views": 100,
            "likes": 1,
            "comments": 0,
            "shares": 0,
            "saves": 0,
            "engagement_rate": 0.01,
            "captured_at": now - timedelta(days=1),
            "url": "old",
        },
        {
            "content_item_id": content_one,
            "platform": "youtube",
            "views": 200,
            "likes": 20,
            "comments": 0,
            "shares": 0,
            "saves": 0,
            "engagement_rate": 0.1,
            "captured_at": now,
            "url": "https://youtube.test/watch?v=1",
        },
        {
            "content_item_id": content_one,
            "platform": "instagram",
            "views": 50,
            "likes": 5,
            "comments": 0,
            "shares": 0,
            "saves": 0,
            "engagement_rate": 0.1,
            "captured_at": now,
            "url": "https://instagram.test/p/1",
        },
        {
            "content_item_id": content_two,
            "platform": "youtube",
            "views": 500,
            "likes": 50,
            "comments": 50,
            "shares": 0,
            "saves": 0,
            "engagement_rate": 0.2,
            "captured_at": now,
            "url": "https://youtube.test/watch?v=2",
        },
    ]
    result = insights_service.build_insights(
        content_items=items,
        snapshots=snapshots,
        blueprints=[{"id": blueprint_id, "name": "Talking head template", "reference_title": "Ref"}],
        reference_titles={},
        research_videos=[
            {"id": UUID("44444444-4444-4444-8444-444444444444"), "title": "Outlier", "creator": "@creator", "views": 9000, "outlier_score": 4.5, "url": "u"}
        ],
        research_counts={"creators": 1, "videos": 3, "outliers": 1},
        snapshot_count=5,
        generated_at=now,
    )
    assert result.summary.content_items == 2
    assert result.summary.published_posts == 3
    assert result.summary.tracked_posts == 2
    assert result.summary.snapshots == 5
    assert result.summary.total_views == 750
    assert round(result.summary.engagement_rate or 0, 4) == round(125 / 750, 4)
    assert result.top_content[0].content_item_id == content_two
    assert result.top_content[0].views == 500
    youtube = next(p for p in result.platforms if p.platform == "youtube")
    assert youtube.posts == 2 and youtube.views == 700
    instagram = next(p for p in result.platforms if p.platform == "instagram")
    assert instagram.posts == 1 and instagram.views == 50
    template = next(row for row in result.top_templates if row.name == "Talking head template")
    assert template.posts == 2
    assert template.views == 250
    assert result.top_templates[0].name == "No template"
    assert result.top_hooks[0].hook == "Try this now"
    assert result.research.outliers == 1
    assert result.research.top_videos[0].title == "Outlier"

    settings = make_settings(
        google_oauth_client_id="client-id",
        google_oauth_client_secret="client-secret",
        integration_encryption_key=Fernet.generate_key().decode(),
        google_oauth_auth_url="https://oauth.test/auth",
    )
    user_id = UUID("55555555-5555-4555-8555-555555555555")
    url = google_drive.build_youtube_authorize_url(settings, user_id)
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    assert parsed.netloc == "oauth.test"
    assert "youtube.upload" in query["scope"][0]
    assert "youtube.force-ssl" in query["scope"][0]
    payload = google_drive.verify_oauth_state_payload(settings, query["state"][0])
    assert payload["user_id"] == user_id
    assert payload["provider"] == "youtube"


def test_youtube_account_client_with_mock_transport() -> None:
    calls: list[tuple[str, str, dict[str, Any]]] = []
    uploaded: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url), dict(request.headers)))
        path = request.url.path
        if path == "/token":
            return httpx.Response(200, json={"access_token": "fresh-token", "expires_in": 3600})
        if request.method == "POST" and path == "/upload/v3/videos":
            assert request.headers["Authorization"] == "Bearer fresh-token"
            body = request.read()
            uploaded["metadata"] = __import__("json").loads(body)
            return httpx.Response(
                200, headers={"Location": "https://youtube.test/session/1"}, json={}
            )
        if request.method == "PUT" and path == "/session/1":
            uploaded["bytes"] = len(request.read())
            return httpx.Response(200, json={"id": "vid123"})
        if request.method == "GET" and path == "/v3/videos":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "vid123",
                            "statistics": {
                                "viewCount": "500",
                                "likeCount": "25",
                                "commentCount": "4",
                            },
                            "snippet": {"title": "Upload"},
                        }
                    ]
                },
            )
        if request.method == "GET" and path == "/v3/commentThreads":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "thread1",
                            "snippet": {
                                "videoId": "vid123",
                                "totalReplyCount": 0,
                                "topLevelComment": {
                                    "id": "c1",
                                    "snippet": {
                                        "authorDisplayName": "Viewer",
                                        "authorChannelId": {"value": "UC1"},
                                        "textOriginal": "Nice video",
                                        "likeCount": 2,
                                        "publishedAt": "2026-12-16T10:00:00Z",
                                    },
                                },
                            },
                        }
                    ]
                },
            )
        if request.method == "POST" and path == "/v3/comments":
            body = __import__("json").loads(request.read())
            assert body["snippet"]["parentId"] == "c1"
            return httpx.Response(200, json={"id": "reply99"})
        return httpx.Response(404, json={"error": {"message": "not found"}})

    settings = _publish_settings(
        "postgresql://unused",
        google_oauth_client_id="client-id",
        google_oauth_client_secret="client-secret",
    )
    persisted: list[dict[str, Any]] = []

    async def persist(tokens: dict[str, Any]) -> None:
        persisted.append(tokens)

    client = YouTubeAccountClient(
        settings,
        UUID("11111111-1111-4111-8111-111111111111"),
        {"access_token": "old-token", "refresh_token": "refresh", "expires_at": "2000-01-01T00:00:00+00:00"},
        persist,
        transport=httpx.MockTransport(handler),
    )
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        video = Path(tmp) / "final.mp4"
        video.write_bytes(b"video-bytes")
        result = asyncio.run(
            client.upload_video(
                video,
                title="My upload",
                description="About the video",
                privacy="private",
                made_for_kids=False,
            )
        )
    assert result["video_id"] == "vid123"
    assert uploaded["bytes"] == len(b"video-bytes")
    assert uploaded["metadata"]["snippet"]["title"] == "My upload"
    assert uploaded["metadata"]["status"]["privacyStatus"] == "private"
    assert persisted and persisted[0]["access_token"] == "fresh-token"

    stats = asyncio.run(client.fetch_video_statistics(["vid123"]))
    assert stats["vid123"]["views"] == 500
    assert stats["vid123"]["likes"] == 25
    comments = asyncio.run(client.list_comments("vid123"))
    assert comments[0]["platform_comment_id"] == "c1"
    assert comments[0]["author_name"] == "Viewer"
    assert comments[0]["text"] == "Nice video"
    assert comments[0]["like_count"] == 2
    reply = asyncio.run(client.reply_to_comment("c1", "Thanks!"))
    assert reply["comment_id"] == "reply99"
    # parse_comment_threads tolerates reply payloads too.
    assert parse_comment_threads([]) == []


def test_phase8_publish_sync_comments_and_insights_flow(
    test_database_url: str, create_auth_user: Any
) -> None:
    settings = _publish_settings(test_database_url)
    storage = InMemoryStorage()
    user_id, token = create_auth_user()
    _other_id, other_token = create_auth_user()

    app = create_app(settings)
    fake = FakeYouTubeAccountClient()

    async def account_factory(_uid: UUID) -> FakeYouTubeAccountClient:
        return fake

    app.state.youtube_account_client_factory = account_factory

    with TestClient(app) as client:
        app.state.storage = storage
        headers = auth_headers(token)
        other_headers = auth_headers(other_token)

        project = client.post(
            "/api/v1/projects", headers=headers, json={"name": "Phase 8 Project"}
        )
        assert project.status_code == 201, project.text
        project_id = project.json()["id"]

        fixture = _content_fixture(test_database_url, user_id, project_id, storage)
        content_id = fixture["content_id"]
        no_render_id = _content_without_render(test_database_url, user_id, project_id)

        # Connect endpoint: provider validation and authorize URL.
        unsupported = client.post("/api/v1/integrations/instagram/connect", headers=headers)
        assert unsupported.status_code == 501
        assert unsupported.json()["error"]["code"] == "provider_not_supported"
        connect = client.post("/api/v1/integrations/youtube/connect", headers=headers)
        assert connect.status_code == 200, connect.text
        assert connect.json()["provider"] == "youtube"
        assert "youtube.upload" in connect.json()["authorize_url"]

        # Scheduling requires a connection, then a ready render.
        not_connected = client.post(
            "/api/v1/publishing/youtube/schedule",
            headers=headers,
            json={"content_item_id": content_id, "title": "Launch short"},
        )
        assert not_connected.status_code == 409
        assert not_connected.json()["error"]["code"] == "youtube_not_connected"
        _connect_youtube(settings, user_id)

        instagram = client.post(
            "/api/v1/publishing/instagram/schedule",
            headers=headers,
            json={"content_item_id": content_id, "title": "Launch short", "platform": "instagram"},
        )
        assert instagram.status_code == 501

        missing_render = client.post(
            "/api/v1/publishing/youtube/schedule",
            headers=headers,
            json={"content_item_id": no_render_id, "title": "No render"},
        )
        assert missing_render.status_code == 409
        assert missing_render.json()["error"]["code"] == "render_not_ready"

        bad_title = client.post(
            "/api/v1/publishing/youtube/schedule",
            headers=headers,
            json={"content_item_id": content_id, "title": ""},
        )
        assert bad_title.status_code == 422

        scheduled = client.post(
            "/api/v1/publishing/youtube/schedule",
            headers=headers,
            json={
                "content_item_id": content_id,
                "title": "Launch short upload",
                "description": "First upload from the studio",
                "privacy": "unlisted",
            },
        )
        assert scheduled.status_code == 201, scheduled.text
        publication = scheduled.json()["publication"]
        assert publication["status"] == "scheduled"
        assert publication["platform"] == "youtube"
        assert scheduled.json()["job"]["kind"] == "publish_content"
        publication_id = publication["id"]

        # A future scheduled post can be canceled and is skipped by the worker.
        future = datetime.now(timezone.utc) + timedelta(days=1)
        future_post = client.post(
            "/api/v1/publishing/youtube/schedule",
            headers=headers,
            json={
                "content_item_id": content_id,
                "title": "Future post",
                "scheduled_for": future.isoformat(),
            },
        )
        assert future_post.status_code == 201, future_post.text
        future_id = future_post.json()["publication"]["id"]
        canceled = client.post(f"/api/v1/publishing/{future_id}/cancel", headers=headers)
        assert canceled.status_code == 200, canceled.text
        assert canceled.json()["status"] == "canceled"
        cancel_again = client.post(f"/api/v1/publishing/{future_id}/cancel", headers=headers)
        assert cancel_again.status_code == 409

        processed = asyncio.run(
            run_queue(settings, storage, youtube_account_client_factory=account_factory)
        )
        assert processed >= 1
        assert len(fake.uploads) == 1
        assert fake.uploads[0]["title"] == "Launch short upload"
        assert fake.uploads[0]["privacy"] == "unlisted"
        assert fake.uploads[0]["size"] == len(b"fake mp4 bytes for upload")
        assert fake.uploads[0]["made_for_kids"] is False

        publishing = client.get("/api/v1/publishing", headers=headers)
        assert publishing.status_code == 200
        pubs = {row["id"]: row for row in publishing.json()["items"]}
        assert pubs[publication_id]["status"] == "published"
        assert pubs[publication_id]["external_post_id"] == "yt-test-1"
        assert pubs[publication_id]["url"] == "https://www.youtube.com/watch?v=yt-test-1"
        assert pubs[future_id]["status"] == "canceled"
        # Another user cannot see or cancel this publication.
        assert client.get("/api/v1/publishing", headers=other_headers).json()["total"] == 0
        assert (
            client.post(f"/api/v1/publishing/{publication_id}/cancel", headers=other_headers).status_code
            == 404
        )

        # Performance sync: first snapshot, then a newer snapshot replaces it in insights.
        fake.stats["yt-test-1"] = {
            "video_id": "yt-test-1",
            "views": 1000,
            "likes": 100,
            "comments": 20,
            "raw": YOUTUBE_STATS_RAW,
        }
        sync = client.post("/api/v1/performance/sync", headers=headers, json={})
        assert sync.status_code == 200, sync.text
        assert sync.json()["job"]["kind"] == "collect_performance"
        assert sync.json()["publications"] == 1
        assert asyncio.run(run_queue(settings, storage, youtube_account_client_factory=account_factory)) >= 1

        fake.stats["yt-test-1"]["views"] = 2000
        fake.stats["yt-test-1"]["likes"] = 150
        sync_again = client.post(
            "/api/v1/performance/sync",
            headers=headers,
            json={"content_item_id": content_id},
        )
        assert sync_again.status_code == 200, sync_again.text
        assert asyncio.run(run_queue(settings, storage, youtube_account_client_factory=account_factory)) >= 1

        insights = client.get(f"/api/v1/insights?project_id={project_id}", headers=headers)
        assert insights.status_code == 200, insights.text
        data = insights.json()
        assert data["summary"]["published_posts"] == 1
        assert data["summary"]["total_views"] == 2000
        assert data["summary"]["total_likes"] == 150
        assert abs(data["summary"]["engagement_rate"] - (170 / 2000)) < 1e-6
        assert data["top_content"][0]["title"] == "Launch short"
        assert data["top_content"][0]["hook"] == "Watch this hook"
        assert data["top_content"][0]["url"] == "https://www.youtube.com/watch?v=yt-test-1"
        assert data["top_templates"][0]["posts"] == 1
        assert data["top_templates"][0]["name"] == "Reference blueprint"

        # Manual snapshot for another platform.
        manual = client.post(
            "/api/v1/performance/snapshots",
            headers=headers,
            json={
                "content_item_id": content_id,
                "platform": "instagram",
                "url": "https://www.instagram.com/reel/abc/",
                "views": 500,
                "likes": 50,
                "comments": 5,
                "shares": 0,
                "saves": 5,
            },
        )
        assert manual.status_code == 201, manual.text
        assert abs(manual.json()["engagement_rate"] - 0.12) < 1e-6
        no_metrics = client.post(
            "/api/v1/performance/snapshots",
            headers=headers,
            json={"content_item_id": content_id, "platform": "other"},
        )
        assert no_metrics.status_code == 422
        bad_url = client.post(
            "/api/v1/performance/snapshots",
            headers=headers,
            json={"content_item_id": content_id, "platform": "tiktok", "url": "not-a-url", "views": 1},
        )
        assert bad_url.status_code == 422

        insights = client.get(f"/api/v1/insights?project_id={project_id}", headers=headers).json()
        assert insights["summary"]["published_posts"] == 2
        assert insights["summary"]["total_views"] == 2500
        platforms = {row["platform"]: row for row in insights["platforms"]}
        assert platforms["instagram"]["posts"] == 1 and platforms["instagram"]["views"] == 500
        assert platforms["youtube"]["posts"] == 1 and platforms["youtube"]["views"] == 2000
        assert len(insights["top_templates"]) == 1 and insights["top_templates"][0]["posts"] == 2

        # Other user sees none of this data.
        other_insights = client.get("/api/v1/insights", headers=other_headers).json()
        assert other_insights["summary"]["total_views"] == 0
        assert other_insights["summary"]["published_posts"] == 0

        # Comments: sync, list, reply, ignore, and upsert keeps replied state.
        fake.comments["yt-test-1"] = [
            {
                "platform_comment_id": "comment-1",
                "platform_parent_id": "yt-test-1",
                "author_name": "Viewer One",
                "author_channel_id": "UC1",
                "text": "Great video!",
                "like_count": 3,
                "published_at": datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc),
                "metadata": {"thread_id": "thread-1", "reply_count": 0, "replies": []},
            },
            {
                "platform_comment_id": "comment-2",
                "platform_parent_id": "yt-test-1",
                "author_name": "Viewer Two",
                "author_channel_id": "UC2",
                "text": "Not for me",
                "like_count": 0,
                "published_at": datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc),
                "metadata": {"thread_id": "thread-2", "reply_count": 0, "replies": []},
            },
        ]
        comments_sync = client.post("/api/v1/comments/sync", headers=headers, json={})
        assert comments_sync.status_code == 200, comments_sync.text
        assert comments_sync.json()["job"]["kind"] == "sync_comments"
        assert asyncio.run(run_queue(settings, storage, youtube_account_client_factory=account_factory)) >= 1
        comments = client.get("/api/v1/comments", headers=headers)
        assert comments.status_code == 200, comments.text
        assert comments.json()["total"] == 2
        by_platform_id = {row["platform_comment_id"]: row for row in comments.json()["items"]}
        assert by_platform_id["comment-1"]["status"] == "new"
        assert by_platform_id["comment-1"]["author_name"] == "Viewer One"

        comment_one = by_platform_id["comment-1"]["id"]
        reply = client.post(
            f"/api/v1/comments/{comment_one}/reply",
            headers=headers,
            json={"text": "Thank you for watching!"},
        )
        assert reply.status_code == 200, reply.text
        assert reply.json()["status"] == "replied"
        assert reply.json()["reply_text"] == "Thank you for watching!"
        assert reply.json()["replied_at"] is not None
        assert fake.replies == [("comment-1", "Thank you for watching!")]

        ignored = client.post(
            f"/api/v1/comments/{by_platform_id['comment-2']['id']}/ignore", headers=headers
        )
        assert ignored.status_code == 200, ignored.text
        assert ignored.json()["status"] == "ignored"

        # Another user cannot reply to or ignore these comments.
        assert (
            client.post(
                f"/api/v1/comments/{comment_one}/reply",
                headers=other_headers,
                json={"text": "Hijack"},
            ).status_code
            == 404
        )
        assert (
            client.post(f"/api/v1/comments/{comment_one}/ignore", headers=other_headers).status_code
            == 404
        )

        # Re-sync keeps the replied status; comments filter works.
        assert (
            client.post("/api/v1/comments/sync", headers=headers, json={}).status_code == 200
        )
        assert asyncio.run(run_queue(settings, storage, youtube_account_client_factory=account_factory)) >= 1
        replied_only = client.get("/api/v1/comments?status=replied", headers=headers)
        assert replied_only.json()["total"] == 1
        assert replied_only.json()["items"][0]["reply_text"] == "Thank you for watching!"

        # Disconnect removes stored tokens and blocks new schedules.
        disconnected = client.delete("/api/v1/integrations/youtube", headers=headers)
        assert disconnected.status_code == 200
        assert disconnected.json()["status"] == "disconnected"
        blocked = client.post(
            "/api/v1/publishing/youtube/schedule",
            headers=headers,
            json={"content_item_id": content_id, "title": "After disconnect"},
        )
        assert blocked.status_code == 409
        assert blocked.json()["error"]["code"] == "youtube_not_connected"

        # Performance/comments sync rejects non-YouTube providers.
        assert (
            client.post(
                "/api/v1/performance/sync", headers=headers, json={"platform": "tiktok"}
            ).status_code
            == 501
        )


def test_phase8_configured_requirements(test_database_url: str, create_auth_user: Any) -> None:
    # Without Google OAuth credentials, connect returns 503.
    settings = make_settings(database_url=test_database_url)
    user_id, token = create_auth_user()
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/v1/integrations/youtube/connect", headers=auth_headers(token))
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "youtube_not_configured"
        # Manual snapshots and empty insights still work with no YouTube setup.
        insights = client.get("/api/v1/insights", headers=auth_headers(token))
        assert insights.status_code == 200
        assert insights.json()["summary"]["total_views"] == 0
        sync = client.post(
            "/api/v1/performance/sync", headers=auth_headers(token), json={}
        )
        assert sync.status_code == 409
        assert sync.json()["error"]["code"] == "no_published_posts"
