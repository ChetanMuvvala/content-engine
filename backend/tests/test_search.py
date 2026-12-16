from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.services.embeddings import EmbeddingService
from tests.conftest import auth_headers


async def _seed_assets(url: str, user_id, project_id, rows: list[dict], settings) -> list[str]:
    service = EmbeddingService(settings)
    ids: list[str] = []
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
            for row in rows:
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        insert into public.footage_assets
                          (user_id, project_id, source_type, filename, title, description, status,
                           duration_seconds, width, height, orientation, category, tags)
                        values (%s, %s, 'upload', %s, %s, %s, 'ready', %s, 1080, 1920, %s, %s, %s)
                        returning id
                        """,
                        (
                            user_id,
                            project_id,
                            row["filename"],
                            row["title"],
                            row["description"],
                            row["duration"],
                            row["orientation"],
                            row["category"],
                            row["tags"],
                        ),
                    )
                    asset_id = (await cur.fetchone())["id"]
                ids.append(str(asset_id))
                vector = service.embed_query(
                    f"{row['title']} {row['description']} {row['category']} {' '.join(row['tags'])}"
                )
                text = "[" + ",".join(f"{value:.7f}" for value in vector) + "]"
                async with conn.cursor() as cur:
                    await cur.execute(
                        """
                        insert into public.footage_embeddings (footage_id, user_id, model, embedding)
                        values (%s, %s, 'sentence-transformers/all-MiniLM-L6-v2', %s::vector)
                        """,
                        (asset_id, user_id, text),
                    )
    finally:
        await pool.close()
    return ids


@pytest.fixture
def seeded_search(client: TestClient, create_auth_user):
    try:
        import fastembed  # noqa: F401
    except Exception:  # pragma: no cover
        pytest.skip("fastembed is not installed")

    user_id, token = create_auth_user()
    other_id, other_token = create_auth_user()
    headers = auth_headers(token)
    settings = client.app.state.settings
    project_id = client.post("/api/v1/projects", json={"name": "Search"}, headers=headers).json()["id"]
    other_project = (
        client.post("/api/v1/projects", json={"name": "Other"}, headers=auth_headers(other_token))
        .json()["id"]
    )
    rows = [
        {
            "filename": "pasta.mp4",
            "title": "Cooking pasta in a kitchen",
            "description": "A chef boils pasta and makes tomato sauce on a stove.",
            "duration": 12.0,
            "orientation": "portrait",
            "category": "tutorial",
            "tags": ["cooking", "pasta", "food"],
        },
        {
            "filename": "marketing.mp4",
            "title": "Marketing strategy meeting",
            "description": "A founder explains advertising and business growth to the camera.",
            "duration": 30.0,
            "orientation": "landscape",
            "category": "talking_head",
            "tags": ["marketing", "business"],
        },
        {
            "filename": "beach.mp4",
            "title": "Ocean waves on a beach",
            "description": "Drone footage of blue sea and sand at sunset.",
            "duration": 20.0,
            "orientation": "landscape",
            "category": "b_roll",
            "tags": ["ocean", "nature", "drone"],
        },
    ]
    ids = asyncio.run(_seed_assets(settings.database_url, user_id, project_id, rows, settings))
    asyncio.run(_seed_assets(settings.database_url, other_id, other_project, [rows[0]], settings))
    return {
        "headers": headers,
        "other_headers": auth_headers(other_token),
        "project_id": project_id,
        "ids": ids,
    }


def test_semantic_search_ranks_by_meaning(client: TestClient, seeded_search) -> None:
    headers = seeded_search["headers"]
    project_id = seeded_search["project_id"]
    ids = seeded_search["ids"]

    pasta = client.get(
        f"/api/v1/footage/search?project_id={project_id}&q=cooking%20food%20recipe%20in%20the%20kitchen",
        headers=headers,
    )
    assert pasta.status_code == 200, pasta.text
    body = pasta.json()
    assert body["semantic"] is True
    assert body["total"] == 3
    assert body["items"][0]["id"] == ids[0]
    assert body["items"][0]["similarity"] > body["items"][1]["similarity"]
    assert -1.0 <= body["items"][-1]["similarity"] <= 1.0

    business = client.get(
        f"/api/v1/footage/search?project_id={project_id}&q=advertising%20and%20business%20growth%20advice",
        headers=headers,
    ).json()
    assert business["items"][0]["id"] == ids[1]

    nature = client.get(
        f"/api/v1/footage/search?project_id={project_id}&q=drone%20footage%20of%20the%20ocean",
        headers=headers,
    ).json()
    assert nature["items"][0]["id"] == ids[2]


def test_semantic_search_filters_and_isolation(client: TestClient, seeded_search) -> None:
    headers = seeded_search["headers"]
    project_id = seeded_search["project_id"]
    ids = seeded_search["ids"]

    filtered = client.get(
        f"/api/v1/footage/search?project_id={project_id}&q=cooking%20pasta&orientation=landscape&category=b_roll",
        headers=headers,
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["id"] == ids[2]

    duration = client.get(
        f"/api/v1/footage/search?project_id={project_id}&q=video&min_duration=15&max_duration=25",
        headers=headers,
    ).json()
    assert duration["total"] == 1
    assert duration["items"][0]["id"] == ids[2]

    paged = client.get(
        f"/api/v1/footage/search?project_id={project_id}&q=video&limit=1&offset=1",
        headers=headers,
    ).json()
    assert paged["total"] == 3
    assert len(paged["items"]) == 1

    # Another user never sees these assets, even with the same project id.
    other = client.get(
        f"/api/v1/footage/search?project_id={project_id}&q=cooking%20pasta",
        headers=seeded_search["other_headers"],
    ).json()
    assert other["total"] == 0

    unknown_project = uuid4()
    empty = client.get(
        f"/api/v1/footage/search?project_id={unknown_project}&q=anything", headers=headers
    ).json()
    assert empty["total"] == 0

    assert client.get("/api/v1/footage/search?q=", headers=headers).status_code == 422
    assert client.get("/api/v1/footage/search", headers=headers).status_code == 422
    assert client.get("/api/v1/footage/search?q=hello").status_code == 401
