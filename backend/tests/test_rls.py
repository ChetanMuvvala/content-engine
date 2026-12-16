from __future__ import annotations

import json

import psycopg
import pytest


def test_rls_scopes_rows_to_jwt_subject(test_database_url: str, create_auth_user) -> None:
    user_a, _ = create_auth_user()
    user_b, _ = create_auth_user()

    with psycopg.connect(test_database_url, autocommit=True) as conn:
        conn.execute(
            "insert into public.projects (user_id, name) values (%s, %s), (%s, %s)",
            (user_a, "Project A", user_b, "Project B"),
        )

    with psycopg.connect(test_database_url) as conn:
        conn.execute("set local role authenticated")
        conn.execute(
            "select set_config('request.jwt.claims', %s, true)",
            (json.dumps({"sub": str(user_a), "role": "authenticated"}),),
        )

        visible = [row[0] for row in conn.execute("select name from public.projects").fetchall()]
        assert visible == ["Project A"]

        # Writing a row owned by another user must fail the RLS WITH CHECK clause.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "insert into public.projects (user_id, name) values (%s, %s)",
                (user_b, "Sneaky project"),
            )
        conn.rollback()


def test_integration_secrets_are_not_readable_by_clients(test_database_url: str, create_auth_user) -> None:
    user_id, _ = create_auth_user()

    with psycopg.connect(test_database_url) as conn:
        conn.execute("set local role authenticated")
        conn.execute(
            "select set_config('request.jwt.claims', %s, true)",
            (json.dumps({"sub": str(user_id)}),),
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("select * from public.integration_secrets")
        conn.rollback()


def test_profile_is_created_for_new_auth_user(test_database_url: str, create_auth_user) -> None:
    user_id, _ = create_auth_user("trigger@example.com")

    with psycopg.connect(test_database_url) as conn:
        row = conn.execute(
            "select email from public.profiles where id = %s",
            (user_id,),
        ).fetchone()

    assert row is not None
    assert row[0] == "trigger@example.com"
