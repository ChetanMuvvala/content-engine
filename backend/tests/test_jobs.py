from __future__ import annotations

import asyncio
from uuid import uuid4

from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.db.repositories import jobs as jobs_repo
from tests.conftest import auth_headers


def _run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


async def _with_conn(url: str, fn):  # type: ignore[no-untyped-def]
    pool = AsyncConnectionPool(
        conninfo=url,
        min_size=1,
        max_size=2,
        open=False,
        kwargs={"row_factory": dict_row, "prepare_threshold": None},
    )
    await pool.open()
    try:
        async with pool.connection() as conn:
            return await fn(conn)
    finally:
        await pool.close()


def test_job_claim_retry_leash_and_dedupe(test_database_url: str, create_auth_user) -> None:
    user_id, _ = create_auth_user()

    async def scenario(conn):
        job, created = await jobs_repo.create_job(
            conn,
            user_id=user_id,
            project_id=None,
            kind="ingest_footage",
            payload={"footage_id": str(uuid4())},
            entity_type="footage",
            dedupe_key=f"footage:{uuid4()}:ingest",
            max_attempts=3,
        )
        assert created is True
        assert job["status"] == "queued"

        # A second active job with the same dedupe key returns the first one.
        same, created_again = await jobs_repo.create_job(
            conn,
            user_id=user_id,
            project_id=None,
            kind="ingest_footage",
            payload={},
            dedupe_key=job["dedupe_key"],
        )
        assert created_again is False
        assert same["id"] == job["id"]

        claimed = await jobs_repo.claim_next_job(conn, "worker-a", 60)
        assert claimed is not None
        assert claimed["id"] == job["id"]
        assert claimed["status"] == "running"
        assert claimed["attempts"] == 1
        assert claimed["worker_id"] == "worker-a"
        assert claimed["locked_at"] is not None

        # Nothing else is claimable while the job runs.
        assert await jobs_repo.claim_next_job(conn, "worker-b", 60) is None

        # First failure: back to the queue with a delay, error recorded.
        failed = await jobs_repo.fail_job(conn, job["id"], "temporary issue", backoff_seconds=5.0)
        assert failed is not None
        assert failed["status"] == "queued"
        assert failed["error"] == "temporary issue"
        assert failed["finished_at"] is None
        assert failed["run_after"] > failed["updated_at"]
        assert await jobs_repo.claim_next_job(conn, "worker-a", 60) is None  # backoff not elapsed

        # Force the retry to be due again.
        async with conn.cursor() as cur:
            await cur.execute("update public.processing_jobs set run_after = now() where id = %s", (job["id"],))
        second = await jobs_repo.claim_next_job(conn, "worker-a", 60)
        assert second["attempts"] == 2
        failed2 = await jobs_repo.fail_job(conn, job["id"], "still failing", backoff_seconds=5.0)
        assert failed2["status"] == "queued"

        async with conn.cursor() as cur:
            await cur.execute("update public.processing_jobs set run_after = now() where id = %s", (job["id"],))
        third = await jobs_repo.claim_next_job(conn, "worker-a", 60)
        assert third["attempts"] == 3
        final = await jobs_repo.fail_job(conn, job["id"], "final failure", backoff_seconds=5.0)
        assert final["status"] == "failed"
        assert final["finished_at"] is not None

        # A finished job no longer blocks a new job with the same dedupe key.
        fresh, created_fresh = await jobs_repo.create_job(
            conn,
            user_id=user_id,
            project_id=None,
            kind="ingest_footage",
            payload={},
            dedupe_key=job["dedupe_key"],
        )
        assert created_fresh is True
        assert fresh["id"] != job["id"]

        # Manual retry resets the failed job (cancel the newer queued duplicate first).
        await jobs_repo.cancel_job(conn, user_id, fresh["id"])
        retried = await jobs_repo.retry_job(conn, user_id, job["id"])
        assert retried is not None
        assert retried["status"] == "queued"
        assert retried["attempts"] == 0
        assert retried["error"] is None

        canceled = await jobs_repo.cancel_job(conn, user_id, job["id"])
        assert canceled["status"] == "canceled"
        # A running job cannot be canceled through the API helper.
        running_job, _ = await jobs_repo.create_job(
            conn,
            user_id=user_id,
            project_id=None,
            kind="transcribe_footage",
            payload={},
        )
        claimed_running = await jobs_repo.claim_next_job(conn, "worker-a", 60)
        assert claimed_running is not None
        assert await jobs_repo.cancel_job(conn, user_id, claimed_running["id"]) is None

        # A succeeded job records its result.
        done = await jobs_repo.succeed_job(conn, claimed_running["id"], {"segments": 2})
        assert done["status"] == "succeeded"
        assert done["progress"] == 100
        assert done["result"] == {"segments": 2}
        assert done["finished_at"] is not None
        del running_job

    _run(_with_conn(test_database_url, scenario))


def test_expired_job_lease_returns_to_queue(test_database_url: str, create_auth_user) -> None:
    user_id, _ = create_auth_user()

    async def scenario(conn):
        job, _ = await jobs_repo.create_job(
            conn, user_id=user_id, project_id=None, kind="embed_footage", payload={}
        )
        claimed = await jobs_repo.claim_next_job(conn, "worker-dead", 60)
        assert claimed["id"] == job["id"]
        async with conn.cursor() as cur:
            await cur.execute(
                "update public.processing_jobs set locked_at = now() - interval '2 hours' where id = %s",
                (job["id"],),
            )
        requeued = await jobs_repo.requeue_expired_jobs(conn, 60)
        assert requeued >= 1
        async with conn.cursor() as cur:
            await cur.execute("select status, worker_id, locked_at from public.processing_jobs where id = %s", (job["id"],))
            row = await cur.fetchone()
        assert row["status"] == "queued"
        assert row["worker_id"] is None
        assert row["locked_at"] is None

    _run(_with_conn(test_database_url, scenario))


def test_jobs_api_filters_isolation_and_actions(
    client: TestClient, create_auth_user
) -> None:
    user_a, token_a = create_auth_user()
    _, token_b = create_auth_user()
    headers_a = auth_headers(token_a)
    headers_b = auth_headers(token_b)

    async def make_jobs(conn):
        failed, _ = await jobs_repo.create_job(
            conn, user_id=user_a, project_id=None, kind="ingest_footage", payload={"n": 1}
        )
        await jobs_repo.claim_next_job(conn, "w", 60)
        await jobs_repo.fail_job(conn, failed["id"], "boom", retryable=False)
        queued, _ = await jobs_repo.create_job(
            conn, user_id=user_a, project_id=None, kind="embed_footage", payload={"n": 2}
        )
        return failed["id"], queued["id"]

    failed_id, queued_id = _run(_with_conn(client.app.state.settings.database_url, make_jobs))  # type: ignore[attr-defined]

    listed = client.get("/api/v1/jobs", headers=headers_a)
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 2
    assert {item["id"] for item in body["items"]} == {str(failed_id), str(queued_id)}

    only_failed = client.get("/api/v1/jobs?status=failed&kind=ingest_footage", headers=headers_a).json()
    assert only_failed["total"] == 1
    assert only_failed["items"][0]["id"] == str(failed_id)

    # Another user cannot see or act on these jobs.
    assert client.get("/api/v1/jobs", headers=headers_b).json() == {"items": [], "total": 0}
    assert client.get(f"/api/v1/jobs/{failed_id}", headers=headers_b).status_code == 404
    assert client.post(f"/api/v1/jobs/{failed_id}/retry", headers=headers_b).status_code == 404

    # Retry only works for failed or canceled jobs.
    retried = client.post(f"/api/v1/jobs/{failed_id}/retry", headers=headers_a)
    assert retried.status_code == 200
    assert retried.json()["status"] == "queued"
    assert retried.json()["attempts"] == 0
    assert client.post(f"/api/v1/jobs/{failed_id}/retry", headers=headers_a).status_code == 409

    canceled = client.post(f"/api/v1/jobs/{queued_id}/cancel", headers=headers_a)
    assert canceled.status_code == 200
    assert canceled.json()["status"] == "canceled"
    assert client.post(f"/api/v1/jobs/{queued_id}/cancel", headers=headers_a).status_code == 409

    assert client.get("/api/v1/jobs/not-a-uuid", headers=headers_a).status_code == 422
