-- Phase 5 - Recreation engine (content items, matching and renders)
--
-- The content_items and renders tables already exist from the Phase 1 schema.
-- Add lookup indexes for project content lists, blueprint links and render lists.

create index if not exists content_items_project_idx
  on public.content_items (user_id, project_id, created_at desc);

create index if not exists content_items_blueprint_idx
  on public.content_items (blueprint_id)
  where blueprint_id is not null;

create index if not exists renders_status_created_idx
  on public.renders (user_id, status, created_at desc);
