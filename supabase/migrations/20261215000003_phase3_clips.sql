-- Phase 3 - Long-form repurposing (clip suggestions)
--
-- The suggested_clips table already exists from the Phase 1 schema.
-- Add lookup indexes for the project view and for the extracted clip link.

create index if not exists suggested_clips_project_idx
  on public.suggested_clips (user_id, project_id, created_at desc);

create index if not exists suggested_clips_footage_idx
  on public.suggested_clips (footage_id)
  where footage_id is not null;
