-- Phase 2 - Footage library
--
-- 1. Object storage: Phase 2 stores originals, proxies and thumbnails in a
--    private Supabase Storage bucket (R2 is not enabled on the Cloudflare
--    account yet). Allow 'supabase' as a storage_location value.
-- 2. processing_jobs.run_after enables delayed retries (exponential backoff).

alter table public.footage_assets
  drop constraint if exists footage_assets_storage_location_check;
alter table public.footage_assets
  add constraint footage_assets_storage_location_check
  check (storage_location in ('r2', 'google_drive', 'supabase'));

alter table public.reference_videos
  drop constraint if exists reference_videos_storage_location_check;
alter table public.reference_videos
  add constraint reference_videos_storage_location_check
  check (storage_location in ('r2', 'google_drive', 'external', 'supabase'));

alter table public.processing_jobs
  add column if not exists run_after timestamptz not null default now();

create index if not exists processing_jobs_claim_idx
  on public.processing_jobs (status, run_after, created_at)
  where status = 'queued';
create index if not exists processing_jobs_user_idx
  on public.processing_jobs (user_id, created_at desc);
