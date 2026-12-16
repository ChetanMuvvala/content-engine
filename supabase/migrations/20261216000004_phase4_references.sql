-- Phase 4 - Reference analysis (edit blueprints)
--
-- The reference_videos and edit_blueprints tables already exist from the
-- Phase 1 schema. Add lookup indexes for the project reference list, the
-- latest-blueprint lookup and project blueprint lists.

create index if not exists reference_videos_project_idx
  on public.reference_videos (user_id, project_id, created_at desc);

create index if not exists edit_blueprints_reference_idx
  on public.edit_blueprints (reference_video_id, version desc);

create index if not exists edit_blueprints_project_idx
  on public.edit_blueprints (user_id, project_id, created_at desc);
