-- Phase 8 - Insights and automation: publishing, performance snapshots, comments.
--
-- content_performance already exists from the Phase 1 schema. This adds a
-- source column, publishing schedules and synced platform comments.

alter table public.content_performance
  add column if not exists source text not null default 'manual';

alter table public.content_performance
  drop constraint if exists content_performance_source_check;
alter table public.content_performance
  add constraint content_performance_source_check
  check (source in ('manual', 'youtube', 'instagram', 'tiktok', 'other'));

create index if not exists content_performance_latest_idx
  on public.content_performance (user_id, content_item_id, platform, captured_at desc);

create index if not exists content_performance_post_idx
  on public.content_performance (user_id, platform, platform_post_id, captured_at desc);

create table if not exists public.content_publications (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  content_item_id uuid not null references public.content_items(id) on delete cascade,
  render_id uuid references public.renders(id) on delete set null,
  platform text not null check (platform in ('youtube', 'instagram', 'tiktok')),
  status text not null default 'scheduled'
    check (status in ('scheduled', 'publishing', 'published', 'failed', 'canceled')),
  scheduled_for timestamptz not null default now(),
  published_at timestamptz,
  title text not null,
  description text not null default '',
  privacy text not null default 'private'
    check (privacy in ('private', 'unlisted', 'public')),
  made_for_kids boolean not null default false,
  external_post_id text,
  url text,
  error text,
  job_id uuid references public.processing_jobs(id) on delete set null,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists content_publications_user_idx
  on public.content_publications (user_id, created_at desc);

create index if not exists content_publications_content_idx
  on public.content_publications (content_item_id, created_at desc);

create index if not exists content_publications_due_idx
  on public.content_publications (status, scheduled_for);

create table if not exists public.content_comments (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  content_item_id uuid references public.content_items(id) on delete set null,
  publication_id uuid references public.content_publications(id) on delete cascade,
  platform text not null check (platform in ('youtube', 'instagram', 'tiktok')),
  platform_comment_id text not null,
  platform_parent_id text,
  author_name text,
  author_channel_id text,
  text text not null,
  like_count bigint,
  published_at timestamptz,
  status text not null default 'new' check (status in ('new', 'replied', 'ignored')),
  reply_text text,
  replied_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (publication_id, platform_comment_id)
);

create index if not exists content_comments_user_idx
  on public.content_comments (user_id, status, published_at desc);

create index if not exists content_comments_item_idx
  on public.content_comments (content_item_id, published_at desc);

drop trigger if exists set_updated_at on public.content_publications;
create trigger set_updated_at before update on public.content_publications
  for each row execute function public.set_updated_at();

drop trigger if exists set_updated_at on public.content_comments;
create trigger set_updated_at before update on public.content_comments
  for each row execute function public.set_updated_at();

alter table public.content_publications enable row level security;
create policy "content_publications_owner_all" on public.content_publications
  for all to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

alter table public.content_comments enable row level security;
create policy "content_comments_owner_all" on public.content_comments
  for all to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

grant select, insert, update, delete on public.content_publications to authenticated;
grant select, insert, update, delete on public.content_comments to authenticated;
grant all privileges on public.content_publications to service_role;
grant all privileges on public.content_comments to service_role;
