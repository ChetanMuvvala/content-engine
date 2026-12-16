from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from tests.conftest import auth_headers


def _create_project(client: TestClient, headers: dict[str, str], name: str = "Footage") -> str:
    response = client.post("/api/v1/projects", json={"name": name}, headers=headers)
    assert response.status_code == 201
    return response.json()["id"]


def test_upload_validation_and_errors(storage_client, create_auth_user) -> None:
    client, storage = storage_client
    _, token = create_auth_user()
    headers = auth_headers(token)
    project_id = _create_project(client, headers)

    bad_type = client.post(
        f"/api/v1/projects/{project_id}/uploads",
        json={"filename": "notes.txt", "size_bytes": 100},
        headers=headers,
    )
    assert bad_type.status_code == 422
    assert bad_type.json()["error"]["code"] == "validation_error"

    too_large = client.post(
        f"/api/v1/projects/{project_id}/uploads",
        json={"filename": "huge.mp4", "size_bytes": 5 * 1024 * 1024 * 1024},
        headers=headers,
    )
    assert too_large.status_code == 413
    assert too_large.json()["error"]["code"] == "file_too_large"

    zero = client.post(
        f"/api/v1/projects/{project_id}/uploads",
        json={"filename": "empty.mp4", "size_bytes": 0},
        headers=headers,
    )
    assert zero.status_code == 422

    missing_project = client.post(
        "/api/v1/projects/00000000-0000-0000-0000-000000000000/uploads",
        json={"filename": "a.mp4", "size_bytes": 100},
        headers=headers,
    )
    assert missing_project.status_code == 404

    # File names are reduced to a base name and sanitized in the storage key.
    created = client.post(
        f"/api/v1/projects/{project_id}/uploads",
        json={
            "filename": "C:\\Videos\\My Clip (final).MP4",
            "size_bytes": 2048,
            "mime_type": "video/mp4",
        },
        headers=headers,
    )
    assert created.status_code == 201
    body = created.json()
    asset = body["asset"]
    upload = body["upload"]
    assert asset["filename"] == "My Clip (final).MP4"
    assert asset["status"] == "pending"
    assert asset["storage_location"] == "supabase"
    assert upload["method"] == "PUT"
    assert upload["url"].startswith("https://storage.test/upload/")
    assert "/originals/" in upload["storage_key"]
    assert " " not in upload["storage_key"]
    assert upload["storage_key"].endswith(".MP4")

    # Completing before the bytes exist fails clearly.
    missing_bytes = client.post(f"/api/v1/footage/{asset['id']}/complete", headers=headers)
    assert missing_bytes.status_code == 409
    assert missing_bytes.json()["error"]["code"] == "upload_missing"

    # Simulate the browser PUT to the signed URL.
    storage.objects[upload["storage_key"]] = b"fake video bytes"
    completed = client.post(f"/api/v1/footage/{asset['id']}/complete", headers=headers)
    assert completed.status_code == 200
    job = completed.json()["job"]
    assert job["kind"] == "ingest_footage"
    assert job["status"] == "queued"
    assert completed.json()["asset"]["size_bytes"] == len(b"fake video bytes")

    # Completing again is idempotent and does not create a second active job.
    again = client.post(f"/api/v1/footage/{asset['id']}/complete", headers=headers)
    assert again.status_code == 200
    assert again.json()["job"]["id"] == job["id"]
    jobs = client.get("/api/v1/jobs?entity_type=footage", headers=headers).json()
    assert jobs["total"] == 1


def test_footage_lifecycle_isolation_and_filters(storage_client, create_auth_user) -> None:
    client, storage = storage_client
    user_a, token_a = create_auth_user()
    _, token_b = create_auth_user()
    headers_a = auth_headers(token_a)
    headers_b = auth_headers(token_b)
    project_id = _create_project(client, headers_a)
    other_project = _create_project(client, headers_a, "Other")

    created = client.post(
        f"/api/v1/projects/{project_id}/uploads",
        json={"filename": "clip one.mp4", "size_bytes": 1000, "mime_type": "video/mp4"},
        headers=headers_a,
    ).json()
    asset_id = created["asset"]["id"]
    storage.objects[created["upload"]["storage_key"]] = b"x" * 1000
    client.post(f"/api/v1/footage/{asset_id}/complete", headers=headers_a)

    # Not visible to another user.
    assert client.get("/api/v1/footage", headers=headers_b).json() == {"items": [], "total": 0}
    assert client.get(f"/api/v1/footage/{asset_id}", headers=headers_b).status_code == 404
    assert client.patch(f"/api/v1/footage/{asset_id}", json={"title": "Hijack"}, headers=headers_b).status_code == 404
    assert client.delete(f"/api/v1/footage/{asset_id}", headers=headers_b).status_code == 404
    assert client.post(f"/api/v1/footage/{asset_id}/reprocess", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/footage/{asset_id}/scenes", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/footage/{asset_id}/transcript", headers=headers_b).status_code == 404

    listed = client.get(f"/api/v1/footage?project_id={project_id}", headers=headers_a).json()
    assert listed["total"] == 1
    item = listed["items"][0]
    assert item["id"] == asset_id
    assert item["job"]["kind"] == "ingest_footage"
    assert item["job"]["status"] == "queued"

    assert client.get(f"/api/v1/footage?project_id={other_project}", headers=headers_a).json()["total"] == 0
    assert client.get("/api/v1/footage?status=ready", headers=headers_a).json()["total"] == 0
    assert client.get("/api/v1/footage?status=pending", headers=headers_a).json()["total"] == 1
    assert client.get("/api/v1/footage?q=clip%20one", headers=headers_a).json()["total"] == 1
    assert client.get("/api/v1/footage?q=nomatch", headers=headers_a).json()["total"] == 0

    # Manual metadata edits.
    patched = client.patch(
        f"/api/v1/footage/{asset_id}",
        json={"title": "Interview hook", "description": "Opening line", "category": "interview", "tags": ["Hook", "hook", " founder "]},
        headers=headers_a,
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Interview hook"
    assert patched.json()["category"] == "interview"
    assert patched.json()["tags"] == ["hook", "founder"]
    assert client.patch(f"/api/v1/footage/{asset_id}", json={}, headers=headers_a).status_code == 422
    assert client.get("/api/v1/footage?category=interview", headers=headers_a).json()["total"] == 1

    # Scenes and transcript endpoints return empty lists before processing.
    scenes = client.get(f"/api/v1/footage/{asset_id}/scenes", headers=headers_a).json()
    assert scenes == {"items": [], "total": 0}
    transcript = client.get(f"/api/v1/footage/{asset_id}/transcript", headers=headers_a).json()
    assert transcript["items"] == [] and transcript["total"] == 0

    # Reprocess while a job is active returns the same job.
    first_job_id = item["job"]["id"]
    reprocessed = client.post(f"/api/v1/footage/{asset_id}/reprocess", headers=headers_a)
    assert reprocessed.status_code == 200
    assert reprocessed.json()["job"]["id"] == first_job_id

    # Missing stored file (e.g. deleted in storage) blocks processing with a clear error.
    storage.objects.pop(created["upload"]["storage_key"], None)
    missing = client.post(f"/api/v1/footage/{asset_id}/reprocess", headers=headers_a)
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "upload_missing"
    storage.objects[created["upload"]["storage_key"]] = b"x" * 1000

    # Media redirects before processing has produced files.
    assert client.get(f"/api/v1/footage/{asset_id}/thumbnail", headers=headers_a).status_code == 404
    assert client.get(f"/api/v1/footage/{asset_id}/proxy", headers=headers_a).status_code == 404

    # After processing produced files, the redirects return signed URLs.
    storage.objects[f"projects/{project_id}/thumbnails/{asset_id}.jpg"] = b"jpg"
    storage.objects[f"projects/{project_id}/proxies/{asset_id}.mp4"] = b"mp4"
    async def mark_ready():
        from app.db.repositories import footage as footage_repo
        from psycopg.rows import dict_row
        from psycopg_pool import AsyncConnectionPool

        pool = AsyncConnectionPool(
            conninfo=client.app.state.settings.database_url,
            min_size=1,
            max_size=2,
            open=False,
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
        )
        await pool.open()
        try:
            async with pool.connection() as conn:
                await footage_repo.update_asset(
                    conn,
                    user_a,
                    __import__("uuid").UUID(asset_id),
                    {
                        "status": "ready",
                        "thumbnail_storage_key": f"projects/{project_id}/thumbnails/{asset_id}.jpg",
                        "proxy_storage_key": f"projects/{project_id}/proxies/{asset_id}.mp4",
                    },
                )
        finally:
            await pool.close()

    asyncio.run(mark_ready())
    thumb = client.get(f"/api/v1/footage/{asset_id}/thumbnail", headers=headers_a, follow_redirects=False)
    assert thumb.status_code == 307
    assert thumb.headers["location"].startswith("https://storage.test/download/")
    proxy = client.get(f"/api/v1/footage/{asset_id}/proxy", headers=headers_a, follow_redirects=False)
    assert proxy.status_code == 307

    deleted = client.delete(f"/api/v1/footage/{asset_id}", headers=headers_a)
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/footage/{asset_id}", headers=headers_a).status_code == 404
    # All stored objects for the asset were removed.
    assert f"projects/{project_id}/thumbnails/{asset_id}.jpg" in storage.deleted
    assert f"projects/{project_id}/proxies/{asset_id}.mp4" in storage.deleted
    assert created["upload"]["storage_key"] in storage.deleted


def test_health_reports_feature_status(client: TestClient) -> None:
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    features = health.json()["checks"]["features"]
    assert set(features) == {
        "storage",
        "transcription",
        "embeddings",
        "ai",
        "google_drive",
        "youtube",
        "youtube_publishing",
    }
    # Test settings have no storage or AI credentials configured.
    assert features["storage"]["status"] == "not_configured"
    assert features["ai"]["status"] == "not_configured"
    assert features["google_drive"]["status"] == "not_configured"
    assert features["youtube"]["status"] == "not_configured"
    assert features["youtube_publishing"]["status"] == "not_configured"
    assert features["embeddings"]["status"] == "configured"
