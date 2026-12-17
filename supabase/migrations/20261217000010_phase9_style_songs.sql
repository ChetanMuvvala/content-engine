-- Phase 9 - User songs for music-only styles (Gym Edits, Vlog Edits).
--
-- The user uploads a song they own. The backend stores it and analyzes beats
-- (tempo, beat grid, downbeats) so the beat editor and previews can cut on it.

create table if not exists public.style_songs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  filename text not null,
  mime_type text,
  size_bytes bigint,
  storage_key text not null,
  status text not null default 'uploading'
    check (status in ('uploading', 'ready', 'failed')),
  duration_seconds double precision,
  bpm double precision,
  beats jsonb not null default '[]'::jsonb,
  downbeats jsonb not null default '[]'::jsonb,
  error text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists style_songs_user_idx
  on public.style_songs (user_id, created_at desc);

drop trigger if exists set_updated_at on public.style_songs;
create trigger set_updated_at before update on public.style_songs
  for each row execute function public.set_updated_at();

alter table public.style_songs enable row level security;
create policy "style_songs_owner_all" on public.style_songs
  for all to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

grant select, insert, update, delete on public.style_songs to authenticated;
grant all privileges on public.style_songs to service_role;
