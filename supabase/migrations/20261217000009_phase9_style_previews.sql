-- Phase 9 - Live style previews on the user's footage.
--
-- One preview per footage and style. A preview is rendered by a worker job and
-- stored in Supabase Storage so the style menu can stream the real MP4.

create table if not exists public.style_previews (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid not null references public.projects(id) on delete cascade,
  footage_id uuid not null references public.footage_assets(id) on delete cascade,
  style_id text not null,
  job_id uuid references public.processing_jobs(id) on delete set null,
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
  updated_at timestamptz not null default now(),
  unique (footage_id, style_id)
);

create index if not exists style_previews_user_idx
  on public.style_previews (user_id, created_at desc);

create index if not exists style_previews_footage_idx
  on public.style_previews (footage_id);

drop trigger if exists set_updated_at on public.style_previews;
create trigger set_updated_at before update on public.style_previews
  for each row execute function public.set_updated_at();

alter table public.style_previews enable row level security;
create policy "style_previews_owner_all" on public.style_previews
  for all to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

grant select, insert, update, delete on public.style_previews to authenticated;
grant all privileges on public.style_previews to service_role;
