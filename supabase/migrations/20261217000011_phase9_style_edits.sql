-- Phase 9 - Full-length style edits.
--
-- A style edit renders the whole chosen clip in a named style. The worker job
-- removes dead space when transcript words exist, remaps the words, renders
-- the full style plan and stores the MP4 in Supabase Storage.

create table if not exists public.style_edits (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid not null references public.projects(id) on delete cascade,
  footage_id uuid not null references public.footage_assets(id) on delete cascade,
  style_id text not null,
  song_id uuid references public.style_songs(id) on delete set null,
  job_id uuid references public.processing_jobs(id) on delete set null,
  title text not null default 'Style edit',
  options jsonb not null default '{}'::jsonb,
  cut_dead_space boolean not null default true,
  status text not null default 'queued'
    check (status in ('queued', 'processing', 'ready', 'failed')),
  progress integer not null default 0 check (progress between 0 and 100),
  storage_key text,
  duration_seconds double precision,
  width integer,
  height integer,
  plan jsonb not null default '{}'::jsonb,
  error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists style_edits_user_idx
  on public.style_edits (user_id, created_at desc);

create index if not exists style_edits_project_idx
  on public.style_edits (project_id, created_at desc);

create index if not exists style_edits_footage_idx
  on public.style_edits (footage_id);

drop trigger if exists set_updated_at on public.style_edits;
create trigger set_updated_at before update on public.style_edits
  for each row execute function public.set_updated_at();

alter table public.style_edits enable row level security;
create policy "style_edits_owner_all" on public.style_edits
  for all to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

grant select, insert, update, delete on public.style_edits to authenticated;
grant all privileges on public.style_edits to service_role;
