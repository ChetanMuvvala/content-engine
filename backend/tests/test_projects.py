from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from tests.conftest import auth_headers


def test_project_crud_flow(client: TestClient, create_auth_user) -> None:
    user_id, token = create_auth_user("alice@example.com")
    headers = auth_headers(token)

    me = client.get("/api/v1/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["id"] == str(user_id)
    assert me.json()["email"] == "alice@example.com"

    empty = client.get("/api/v1/projects", headers=headers)
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "total": 0}

    created = client.post(
        "/api/v1/projects",
        json={"name": "  Q1 Campaign  ", "description": "  Launch videos  "},
        headers=headers,
    )
    assert created.status_code == 201
    project = created.json()
    assert project["name"] == "Q1 Campaign"
    assert project["description"] == "Launch videos"
    assert project["status"] == "active"
    assert project["user_id"] == str(user_id)
    project_id = project["id"]

    fetched = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == project_id

    updated = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "Renamed", "status": "archived"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Renamed"
    assert updated.json()["status"] == "archived"

    assert client.get("/api/v1/projects?status=active", headers=headers).json()["total"] == 0
    archived = client.get("/api/v1/projects?status=archived", headers=headers).json()
    assert archived["total"] == 1
    assert archived["items"][0]["id"] == project_id

    cleared = client.patch(f"/api/v1/projects/{project_id}", json={"description": None}, headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["description"] is None

    deleted = client.delete(f"/api/v1/projects/{project_id}", headers=headers)
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get(f"/api/v1/projects/{project_id}", headers=headers).status_code == 404
    assert client.delete(f"/api/v1/projects/{project_id}", headers=headers).status_code == 404


def test_project_validation_errors(client: TestClient, create_auth_user) -> None:
    _, token = create_auth_user()
    headers = auth_headers(token)

    blank = client.post("/api/v1/projects", json={"name": "   "}, headers=headers)
    assert blank.status_code == 422
    body = blank.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"][0]["loc"] == ["body", "name"]

    too_long = client.post("/api/v1/projects", json={"name": "x" * 121}, headers=headers)
    assert too_long.status_code == 422

    missing = client.post("/api/v1/projects", json={}, headers=headers)
    assert missing.status_code == 422

    created = client.post("/api/v1/projects", json={"name": "Valid"}, headers=headers).json()
    empty_patch = client.patch(f"/api/v1/projects/{created['id']}", json={}, headers=headers)
    assert empty_patch.status_code == 422

    null_name = client.patch(f"/api/v1/projects/{created['id']}", json={"name": None}, headers=headers)
    assert null_name.status_code == 422

    bad_uuid = client.get("/api/v1/projects/not-a-uuid", headers=headers)
    assert bad_uuid.status_code == 422


def test_projects_are_isolated_per_user(client: TestClient, create_auth_user) -> None:
    _, token_a = create_auth_user()
    _, token_b = create_auth_user()
    headers_a = auth_headers(token_a)
    headers_b = auth_headers(token_b)

    project = client.post("/api/v1/projects", json={"name": "Private"}, headers=headers_a).json()
    project_id = project["id"]

    assert client.get("/api/v1/projects", headers=headers_b).json() == {"items": [], "total": 0}
    assert client.get(f"/api/v1/projects/{project_id}", headers=headers_b).status_code == 404
    assert (
        client.patch(f"/api/v1/projects/{project_id}", json={"name": "Hijacked"}, headers=headers_b).status_code
        == 404
    )
    assert client.delete(f"/api/v1/projects/{project_id}", headers=headers_b).status_code == 404

    still_there = client.get(f"/api/v1/projects/{project_id}", headers=headers_a).json()
    assert still_there["name"] == "Private"


def test_unknown_route_and_method_return_error_envelope(client: TestClient) -> None:
    missing = client.get("/api/v1/does-not-exist")

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    wrong_method = client.put("/api/v1/projects")
    assert wrong_method.status_code in (401, 405)
