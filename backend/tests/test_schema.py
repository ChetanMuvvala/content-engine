from __future__ import annotations

import psycopg

EXPECTED_TABLES = {
    "brand_assets",
    "brand_kits",
    "content_comments",
    "content_items",
    "content_performance",
    "content_publications",
    "creator_videos",
    "creators",
    "edit_blueprints",
    "footage_assets",
    "footage_embeddings",
    "footage_folders",
    "footage_scenes",
    "integration_secrets",
    "processing_jobs",
    "profiles",
    "projects",
    "reference_videos",
    "renders",
    "saved_items",
    "scene_embeddings",
    "style_edits",
    "style_previews",
    "style_songs",
    "suggested_clips",
    "transcript_segments",
    "user_integrations",
}


def test_schema_tables_rls_and_vectors(test_database_url: str) -> None:
    with psycopg.connect(test_database_url) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "select tablename from pg_tables where schemaname = 'public'"
            ).fetchall()
        }
        assert EXPECTED_TABLES <= tables

        for table in EXPECTED_TABLES:
            rls_enabled = conn.execute(
                "select relrowsecurity from pg_class where oid = %s::regclass",
                (f"public.{table}",),
            ).fetchone()[0]
            assert rls_enabled is True, f"RLS is not enabled on {table}"

        policy_count = conn.execute(
            "select count(*) from pg_policies where schemaname = 'public'"
        ).fetchone()[0]
        assert policy_count == len(EXPECTED_TABLES) - 1  # integration_secrets has no client policy

        text_dim = conn.execute(
            "select format_type(atttypid, atttypmod) from pg_attribute "
            "where attrelid = 'public.footage_embeddings'::regclass and attname = 'embedding'"
        ).fetchone()[0]
        visual_dim = conn.execute(
            "select format_type(atttypid, atttypmod) from pg_attribute "
            "where attrelid = 'public.scene_embeddings'::regclass and attname = 'embedding'"
        ).fetchone()[0]
        assert text_dim == "vector(384)"
        assert visual_dim == "vector(512)"

        hnsw = {
            row[0]
            for row in conn.execute(
                "select indexname from pg_indexes where schemaname = 'public' and indexname like '%hnsw%'"
            ).fetchall()
        }
        assert hnsw == {"footage_embeddings_hnsw_idx", "scene_embeddings_hnsw_idx"}

        extension_version = conn.execute(
            "select extversion from pg_extension where extname = 'vector'"
        ).fetchone()[0]
        assert extension_version
