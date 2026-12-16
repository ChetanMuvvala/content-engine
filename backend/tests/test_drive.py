from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.main import create_app
from app.services import google_drive
from tests.conftest import auth_headers, make_settings
from tests.helpers import (
    TEST_FFMPEG,
    TEST_FFPROBE,
    InMemoryStorage,
    ffmpeg_available,
    make_video,
    run_queue,
)


def _drive_settings(**overrides):
    key = Fernet.generate_key().decode()
    values: dict[str, object] = {
        "google_oauth_client_id": "test-client-id.apps.googleusercontent.com",
        "google_oauth_client_secret": "test-client-secret",
        "integration_encryption_key": key,
        "api_public_url": "http://localhost:8000",
        "frontend_url": "http://localhost:3000",
    }
    values.update(overrides)
    return make_settings(**values)


def test_token_encryption_and_oauth_state() -> None:
    settings = _drive_settings()
    tokens = {"access_token": "a", "refresh_token": "r", "expires_at": "2030-01-01T00:00:00+00:00"}
    encrypted = google_drive.encrypt_tokens(settings, tokens)
    assert "refresh_token" not in encrypted
    assert google_drive.decrypt_tokens(settings, encrypted) == tokens

    with pytest.raises(google_drive.DriveError):
        google_drive.decrypt_tokens(settings, encrypted[:-2] + "xx")

    state = google_drive.make_oauth_state(settings, __import__("uuid").UUID("11111111-1111-1111-1111-111111111111"))
    assert str(google_drive.verify_oauth_state(settings, state)) == "11111111-1111-1111-1111-111111111111"
    with pytest.raises(google_drive.DriveError):
        google_drive.verify_oauth_state(settings, state + "tamper")
    with pytest.raises(google_drive.DriveError):
        google_drive.verify_oauth_state(_drive_settings(), state)

    url = google_drive.build_authorize_url(settings, __import__("uuid").UUID("11111111-1111-1111-1111-111111111111"))
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "drive.readonly" in url
    assert "redirect_uri=http%3A%2F%2Flocalhost%3A8000%2Fapi%2Fv1%2Fintegrations%2Fgoogle-drive%2Fcallback" in url
    assert "access_type=offline" in url


async def _async_pool(url: str):
    pool = AsyncConnectionPool(
        conninfo=url,
        min_size=1,
        max_size=2,
        open=False,
        kwargs={"row_factory": dict_row, "prepare_threshold": None},
    )
    await pool.open()
    return pool


def test_drive_endpoints_require_configuration(client: TestClient, create_auth_user) -> None:
    _, token = create_auth_user()
    headers = auth_headers(token)
    assert client.get("/api/v1/integrations", headers=headers).json() == {"items": []}
    blocked = client.get("/api/v1/integrations/google-drive/authorize", headers=headers)
    assert blocked.status_code == 503
    assert blocked.json()["error"]["code"] == "drive_not_configured"
    callback = client.get(
        "/api/v1/integrations/google-drive/callback?code=abc&state=bad",
        follow_redirects=False,
    )
    assert callback.status_code == 302
    assert callback.headers["location"] == "http://localhost:3000/footage?drive=error"


def test_drive_integration_and_folder_endpoints(
    test_database_url: str, create_auth_user
) -> None:
    from app.db.repositories import integrations as integrations_repo

    settings = _drive_settings(database_url=test_database_url)
    app = create_app(settings)
    user_id, token = create_auth_user()
    headers = auth_headers(token)

    with TestClient(app) as client:
        authorize = client.get("/api/v1/integrations/google-drive/authorize", headers=headers)
        assert authorize.status_code == 200
        assert authorize.json()["authorize_url"].startswith("https://accounts.google.com/o/oauth2/v2/auth?")

        # Not connected yet.
        folders = client.get("/api/v1/integrations/google-drive/folders", headers=headers)
        assert folders.status_code == 409
        assert folders.json()["error"]["code"] == "drive_not_connected"

        project_id = client.post("/api/v1/projects", json={"name": "Drive"}, headers=headers).json()["id"]
        not_connected = client.post(
            f"/api/v1/projects/{project_id}/drive-folders",
            json={"folder_id": "folder-1", "name": "Videos"},
            headers=headers,
        )
        assert not_connected.status_code == 409

        # Simulate a completed OAuth connection (tokens encrypted in the backend-only table).
        bundle = google_drive.token_bundle(
            {"access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 3600}
        )

        async def connect():
            pool = await _async_pool(test_database_url)
            try:
                async with pool.connection() as conn:
                    await integrations_repo.upsert_integration_with_secret(
                        conn,
                        user_id,
                        google_drive.GOOGLE_DRIVE_PROVIDER,
                        account_label="owner@example.com",
                        scopes=bundle["scopes"],
                        expires_at=google_drive.parse_iso_datetime(bundle["expires_at"]),
                        encrypted_payload=google_drive.encrypt_tokens(settings, bundle),
                    )
            finally:
                await pool.close()

        asyncio.run(connect())
        listed = client.get("/api/v1/integrations", headers=headers).json()
        assert listed["items"][0]["provider"] == "google_drive"
        assert listed["items"][0]["status"] == "connected"
        assert listed["items"][0]["account_label"] == "owner@example.com"
        assert "encrypted_payload" not in listed["items"][0]

        added = client.post(
            f"/api/v1/projects/{project_id}/drive-folders",
            json={"folder_id": "folder-1", "name": "Footage", "path": "My Drive/Footage"},
            headers=headers,
        )
        assert added.status_code == 201
        folder = added.json()["folder"]
        job = added.json()["job"]
        assert folder["provider"] == "google_drive"
        assert job["kind"] == "sync_drive_folder"
        assert job["status"] == "queued"

        # Adding the same folder again updates it and reuses the active sync job.
        again = client.post(
            f"/api/v1/projects/{project_id}/drive-folders",
            json={"folder_id": "folder-1", "name": "Footage renamed"},
            headers=headers,
        )
        assert again.status_code == 201
        assert again.json()["folder"]["id"] == folder["id"]
        assert again.json()["folder"]["name"] == "Footage renamed"
        assert again.json()["job"]["id"] == job["id"]

        listed_folders = client.get(f"/api/v1/projects/{project_id}/drive-folders", headers=headers).json()
        assert len(listed_folders["items"]) == 1
        assert listed_folders["items"][0]["provider_folder_id"] == "folder-1"

        sync = client.post(f"/api/v1/drive-folders/{folder['id']}/sync", headers=headers)
        assert sync.status_code == 200
        assert sync.json()["id"] == job["id"]

        # Another user cannot access the project's folders or integration.
        _, other_token = create_auth_user()
        other_headers = auth_headers(other_token)
        assert client.get(f"/api/v1/projects/{project_id}/drive-folders", headers=other_headers).status_code == 404
        assert client.post(f"/api/v1/drive-folders/{folder['id']}/sync", headers=other_headers).status_code == 404
        assert client.delete(f"/api/v1/drive-folders/{folder['id']}", headers=other_headers).status_code == 404
        assert client.delete("/api/v1/integrations/google-drive", headers=other_headers).status_code == 404

        disconnected = client.delete("/api/v1/integrations/google-drive", headers=headers)
        assert disconnected.status_code == 200
        assert disconnected.json()["status"] == "disconnected"

        removed = client.delete(f"/api/v1/drive-folders/{folder['id']}", headers=headers)
        assert removed.status_code == 204
        assert client.get(f"/api/v1/projects/{project_id}/drive-folders", headers=headers).json()["items"] == []


class FakeDriveClient:
    """Drive API double: lists configured videos and serves bytes from disk."""

    def __init__(self, files: list[dict], video_path: Path) -> None:
        self._files = files
        self._video_path = video_path

    async def list_videos(self, folder_id: str) -> list[dict]:
        return list(self._files)

    async def download_file(self, file_id: str, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(self._video_path.read_bytes())

    async def close(self) -> None:
        return None


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is needed for media pipeline tests")
def test_drive_sync_ingests_once_without_duplicates(
    test_database_url: str, create_auth_user, tmp_path
) -> None:
    from app.db.repositories import integrations as integrations_repo
    from app.db.repositories import jobs as jobs_repo

    settings = _drive_settings(
        database_url=test_database_url,
        ffmpeg_binary=TEST_FFMPEG,
        ffprobe_binary=TEST_FFPROBE,
        transcription_enabled=False,
        embeddings_enabled=False,
        job_backoff_seconds=0.0,
    )
    user_id, token = create_auth_user()
    video_path = make_video(tmp_path / "drive_clip.mp4", duration=2.0, audio="tone")
    storage = InMemoryStorage()
    drive_files = [
        {"id": "drive-file-1", "name": "drive_clip.mp4", "mimeType": "video/mp4", "size": 1234, "modifiedTime": "2026-01-01T00:00:00Z"},
        {"id": "drive-file-2", "name": "second clip.mp4", "mimeType": "video/mp4", "size": 4321, "modifiedTime": "2026-01-01T00:00:00Z"},
    ]
    fake = FakeDriveClient(drive_files, video_path)

    async def factory(uid):
        assert uid == user_id
        return fake

    async def connect():
        pool = await _async_pool(test_database_url)
        try:
            async with pool.connection() as conn:
                await integrations_repo.upsert_integration_with_secret(
                    conn,
                    user_id,
                    google_drive.GOOGLE_DRIVE_PROVIDER,
                    account_label="owner@example.com",
                    scopes=google_drive.DRIVE_SCOPES,
                    expires_at=None,
                    encrypted_payload="unused-in-fake-drive-test",
                )
        finally:
            await pool.close()

    asyncio.run(connect())

    app = create_app(settings)
    with TestClient(app) as client:
        headers = auth_headers(token)
        project_id = client.post("/api/v1/projects", json={"name": "DriveSync"}, headers=headers).json()["id"]
        added = client.post(
            f"/api/v1/projects/{project_id}/drive-folders",
            json={"folder_id": "folder-xyz", "name": "Drive Videos"},
            headers=headers,
        ).json()
        folder_id = added["folder"]["id"]
    processed = asyncio.run(run_queue(settings, storage, drive_client_factory=factory))
    assert processed == 3  # 1 sync + 2 ingest

    async def read_state():
        pool = await _async_pool(test_database_url)
        try:
            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(
                        "select id, status, source_type, storage_location, proxy_storage_key, original_storage_key, source_file_id, duration_seconds from public.footage_assets where project_id = %s order by filename",
                        (project_id,),
                    )
                    assets = await cur.fetchall()
                    await cur.execute(
                        "select last_synced_at, metadata from public.footage_folders where id = %s",
                        (folder_id,),
                    )
                    folder = await cur.fetchone()
                    await cur.execute(
                        "select kind, status from public.processing_jobs where project_id = %s order by created_at",
                        (project_id,),
                    )
                    jobs = await cur.fetchall()
            return assets, folder, jobs
        finally:
            await pool.close()

    assets, folder, jobs = asyncio.run(read_state())
    assert len(assets) == 2
    assert all(asset["status"] == "ready" for asset in assets)
    assert all(asset["source_type"] == "google_drive" for asset in assets)
    assert all(asset["storage_location"] == "google_drive" for asset in assets)
    assert all(asset["original_storage_key"] is None for asset in assets)  # originals stay in Drive
    assert all(asset["proxy_storage_key"] in storage.objects for asset in assets)
    assert folder["last_synced_at"] is not None
    assert folder["metadata"]["files_seen"] == 2
    assert folder["metadata"]["files_added"] == 2
    assert sum(1 for job in jobs if job["kind"] == "ingest_footage" and job["status"] == "succeeded") == 2

    # Run the sync again: no new assets, no new ingest jobs.
    async def enqueue_sync():
        pool = await _async_pool(test_database_url)
        try:
            async with pool.connection() as conn:
                await jobs_repo.create_job(
                    conn,
                    user_id=user_id,
                    project_id=__import__("uuid").UUID(project_id),
                    kind="sync_drive_folder",
                    payload={"folder_id": folder_id},
                    entity_type="drive_folder",
                    entity_id=__import__("uuid").UUID(folder_id),
                    dedupe_key=f"folder:{folder_id}:sync",
                )
        finally:
            await pool.close()

    asyncio.run(enqueue_sync())
    processed_again = asyncio.run(run_queue(settings, storage, drive_client_factory=factory))
    assert processed_again == 1  # only the sync job; no ingest jobs were created

    assets2, folder2, jobs2 = asyncio.run(read_state())
    assert len(assets2) == 2
    assert folder2["metadata"]["files_added"] == 0
    assert len(jobs2) == len(jobs) + 1
    assert time.time() > 0  # keep import used
