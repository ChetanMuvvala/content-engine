-- AI Content Engine - initial schema (Phase 1)
--
-- Applies to Supabase PostgreSQL (auth schema, roles and pgvector present).
-- For plain local PostgreSQL, run supabase/local/bootstrap.sql first.
--
-- Conventions:
--   * Every user-owned table has user_id -> auth.users(id), RLS enabled and
--     one owner policy: auth.uid() = user_id.
--   * Large binaries are never stored here. Only object storage keys
--     (Cloudflare R2 / Google Drive ids) are kept.
--   * Embedding dimensions are fixed per model:
--       text   -> vector(384)  (sentence-transformers/all-MiniLM-L6-v2)
--       visual -> vector(512)  (sentence-transformers/clip-ViT-B-32)
--     Changing a model dimension requires a new migration.

create extension if not exists vector;

-- ---------------------------------------------------------------------------
-- Shared helpers
-- ---------------------------------------------------------------------------

create or replace function public.set_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- Identity
-- ---------------------------------------------------------------------------

create table public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  email text,
  full_name text,
  avatar_url text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Creates a profile row when a Supabase Auth user is created.
create or replace function public.content_engine_handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id, email, full_name, avatar_url)
  values (
    new.id,
    new.email,
    coalesce(new.raw_user_meta_data ->> 'full_name', new.raw_user_meta_data ->> 'name'),
    new.raw_user_meta_data ->> 'avatar_url'
  )
  on conflict (id) do nothing;
  return new;
end;
$$;

drop trigger if exists content_engine_on_auth_user_created on auth.users;
create trigger content_engine_on_auth_user_created
  after insert on auth.users
  for each row execute function public.content_engine_handle_new_user();

-- ---------------------------------------------------------------------------
-- Projects
-- ---------------------------------------------------------------------------

create table public.projects (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  description text check (char_length(description) <= 2000),
  status text not null default 'active' check (status in ('active', 'archived')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index projects_user_created_idx on public.projects (user_id, created_at desc);

-- ---------------------------------------------------------------------------
-- External integrations (Google Drive, research platforms, R2, ...)
-- ---------------------------------------------------------------------------

create table public.user_integrations (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  provider text not null,
  status text not null default 'disconnected'
    check (status in ('connected', 'disconnected', 'error')),
  account_label text,
  scopes text[] not null default '{}',
  expires_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  connected_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, provider)
);

-- OAuth tokens live in a separate table with RLS enabled and no client policy.
-- Only the backend (postgres / service_role) can read these rows.
create table public.integration_secrets (
  integration_id uuid primary key references public.user_integrations(id) on delete cascade,
  user_id uuid not null references auth.users(id) on delete cascade,
  encrypted_payload text not null,
  updated_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Background jobs (Redis queue fronted by this durable job table)
-- ---------------------------------------------------------------------------

create table public.processing_jobs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid references public.projects(id) on delete set null,
  kind text not null,
  status text not null default 'queued'
    check (status in ('queued', 'running', 'succeeded', 'failed', 'canceled')),
  progress smallint not null default 0 check (progress between 0 and 100),
  attempts smallint not null default 0 check (attempts >= 0),
  max_attempts smallint not null default 3 check (max_attempts >= 1),
  dedupe_key text,
  entity_type text,
  entity_id uuid,
  payload jsonb not null default '{}'::jsonb,
  result jsonb,
  error text,
  worker_id text,
  locked_at timestamptz,
  started_at timestamptz,
  finished_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index processing_jobs_status_created_idx on public.processing_jobs (status, created_at);
create index processing_jobs_entity_idx on public.processing_jobs (entity_type, entity_id);
-- Prevent duplicate active jobs for the same piece of work.
create unique index processing_jobs_active_dedupe_idx
  on public.processing_jobs (kind, dedupe_key)
  where dedupe_key is not null and status in ('queued', 'running');

-- ---------------------------------------------------------------------------
-- Footage library
-- ---------------------------------------------------------------------------

create table public.footage_folders (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid not null references public.projects(id) on delete cascade,
  provider text not null default 'google_drive',
  provider_folder_id text not null,
  name text,
  path text,
  sync_enabled boolean not null default true,
  last_scanned_at timestamptz,
  last_synced_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (project_id, provider, provider_folder_id)
);

create table public.footage_assets (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid not null references public.projects(id) on delete cascade,
  folder_id uuid references public.footage_folders(id) on delete set null,
  -- Long-form source asset for extracted clips.
  parent_footage_id uuid references public.footage_assets(id) on delete set null,
  source_type text not null default 'upload' check (source_type in ('upload', 'google_drive', 'clip')),
  filename text not null check (char_length(btrim(filename)) between 1 and 500),
  mime_type text,
  size_bytes bigint check (size_bytes >= 0),
  content_sha256 text,
  -- Provider file id, e.g. the Google Drive file id.
  source_file_id text,
  storage_location text not null default 'r2' check (storage_location in ('r2', 'google_drive')),
  original_storage_key text,
  proxy_storage_key text,
  thumbnail_storage_key text,
  duration_seconds double precision check (duration_seconds >= 0),
  width integer check (width > 0),
  height integer check (height > 0),
  fps double precision check (fps >= 0),
  orientation text not null default 'unknown'
    check (orientation in ('landscape', 'portrait', 'square', 'unknown')),
  status text not null default 'pending'
    check (status in ('pending', 'processing', 'ready', 'failed')),
  processing_error text,
  title text,
  description text,
  category text,
  tags text[] not null default '{}',
  language text,
  transcript_text text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index footage_assets_project_idx on public.footage_assets (user_id, project_id, created_at desc);
create index footage_assets_parent_idx on public.footage_assets (parent_footage_id) where parent_footage_id is not null;
create index footage_assets_folder_idx on public.footage_assets (folder_id) where folder_id is not null;
create index footage_assets_status_idx on public.footage_assets (status);
create index footage_assets_category_idx on public.footage_assets (category) where category is not null;
create index footage_assets_tags_idx on public.footage_assets using gin (tags);
-- Avoid re-ingesting the same Drive file or identical uploaded bytes in a project.
create unique index footage_assets_drive_dedupe_idx
  on public.footage_assets (project_id, source_file_id)
  where source_type = 'google_drive' and source_file_id is not null;
create unique index footage_assets_hash_dedupe_idx
  on public.footage_assets (project_id, content_sha256)
  where content_sha256 is not null;

create table public.footage_scenes (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  footage_id uuid not null references public.footage_assets(id) on delete cascade,
  scene_index integer not null check (scene_index >= 0),
  start_seconds double precision not null check (start_seconds >= 0),
  end_seconds double precision not null,
  description text,
  shot_type text,
  camera_motion text,
  thumbnail_storage_key text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  check (end_seconds > start_seconds),
  unique (footage_id, scene_index)
);

create table public.transcript_segments (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  footage_id uuid not null references public.footage_assets(id) on delete cascade,
  segment_index integer not null check (segment_index >= 0),
  start_seconds double precision not null check (start_seconds >= 0),
  end_seconds double precision not null,
  text text not null,
  -- [{"word": "hello", "start": 0.12, "end": 0.4, "probability": 0.98}, ...]
  words jsonb not null default '[]'::jsonb,
  language text,
  created_at timestamptz not null default now(),
  check (end_seconds >= start_seconds),
  unique (footage_id, segment_index)
);

create index transcript_segments_footage_idx on public.transcript_segments (footage_id, segment_index);

-- Semantic search embedding per asset (all-MiniLM-L6-v2 -> 384 dims).
create table public.footage_embeddings (
  footage_id uuid primary key references public.footage_assets(id) on delete cascade,
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  model text not null,
  embedding vector(384) not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index footage_embeddings_hnsw_idx
  on public.footage_embeddings using hnsw (embedding vector_cosine_ops);

-- Visual embedding per scene (CLIP ViT-B/32 -> 512 dims).
create table public.scene_embeddings (
  scene_id uuid primary key references public.footage_scenes(id) on delete cascade,
  footage_id uuid not null references public.footage_assets(id) on delete cascade,
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  model text not null,
  embedding vector(512) not null,
  created_at timestamptz not null default now()
);

create index scene_embeddings_hnsw_idx
  on public.scene_embeddings using hnsw (embedding vector_cosine_ops);
create index scene_embeddings_footage_idx on public.scene_embeddings (footage_id);

-- ---------------------------------------------------------------------------
-- Long-form repurposing
-- ---------------------------------------------------------------------------

create table public.suggested_clips (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid not null references public.projects(id) on delete cascade,
  source_footage_id uuid not null references public.footage_assets(id) on delete cascade,
  -- Set when the user approves the suggestion and the clip is extracted.
  footage_id uuid references public.footage_assets(id) on delete set null,
  start_seconds double precision not null check (start_seconds >= 0),
  end_seconds double precision not null,
  title text not null,
  description text,
  content_type text not null default 'other'
    check (content_type in ('hook', 'educational', 'story', 'reaction', 'cta', 'insight', 'other')),
  transcript_excerpt text,
  score double precision,
  rationale text,
  status text not null default 'suggested'
    check (status in ('suggested', 'approved', 'rejected')),
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (end_seconds > start_seconds)
);

create index suggested_clips_source_idx on public.suggested_clips (source_footage_id);
create index suggested_clips_status_idx on public.suggested_clips (user_id, status);

-- ---------------------------------------------------------------------------
-- Reference video analysis + blueprints
-- ---------------------------------------------------------------------------

create table public.reference_videos (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid references public.projects(id) on delete set null,
  title text,
  platform text not null default 'upload'
    check (platform in ('upload', 'youtube', 'instagram', 'tiktok', 'other')),
  source_url text,
  source_video_id text,
  storage_location text not null default 'r2'
    check (storage_location in ('r2', 'google_drive', 'external')),
  original_storage_key text,
  proxy_storage_key text,
  thumbnail_storage_key text,
  mime_type text,
  size_bytes bigint check (size_bytes >= 0),
  content_sha256 text,
  duration_seconds double precision check (duration_seconds >= 0),
  width integer check (width > 0),
  height integer check (height > 0),
  fps double precision check (fps >= 0),
  orientation text not null default 'unknown'
    check (orientation in ('landscape', 'portrait', 'square', 'unknown')),
  analysis_status text not null default 'pending'
    check (analysis_status in ('pending', 'processing', 'ready', 'failed')),
  analysis_error text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create unique index reference_videos_hash_idx
  on public.reference_videos (user_id, content_sha256)
  where content_sha256 is not null;
create index reference_videos_user_idx on public.reference_videos (user_id, created_at desc);

create table public.edit_blueprints (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  reference_video_id uuid not null references public.reference_videos(id) on delete cascade,
  project_id uuid references public.projects(id) on delete set null,
  name text not null default 'Untitled blueprint',
  schema_version text not null default '1.0',
  version integer not null default 1 check (version >= 1),
  status text not null default 'draft' check (status in ('draft', 'ready', 'failed')),
  blueprint jsonb not null default '{}'::jsonb,
  is_template boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (reference_video_id, version)
);

create index edit_blueprints_user_idx on public.edit_blueprints (user_id, created_at desc);

-- ---------------------------------------------------------------------------
-- Brand kits
-- ---------------------------------------------------------------------------

create table public.brand_kits (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid references public.projects(id) on delete set null,
  name text not null check (char_length(btrim(name)) between 1 and 120),
  is_default boolean not null default false,
  colors jsonb not null default '{}'::jsonb,
  fonts jsonb not null default '{}'::jsonb,
  caption_style jsonb not null default '{}'::jsonb,
  watermark jsonb not null default '{}'::jsonb,
  intro_outro jsonb not null default '{}'::jsonb,
  text_position jsonb not null default '{}'::jsonb,
  default_format jsonb not null default '{}'::jsonb,
  editing_style jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create unique index brand_kits_one_default_per_user_idx
  on public.brand_kits (user_id) where is_default;

create table public.brand_assets (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  brand_kit_id uuid not null references public.brand_kits(id) on delete cascade,
  kind text not null check (kind in ('logo', 'watermark', 'intro', 'outro', 'font')),
  name text not null,
  storage_key text not null,
  mime_type text,
  size_bytes bigint check (size_bytes >= 0),
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index brand_assets_kit_idx on public.brand_assets (brand_kit_id);

-- ---------------------------------------------------------------------------
-- Production studio: content items (timelines) and renders
-- ---------------------------------------------------------------------------

create table public.content_items (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid references public.projects(id) on delete set null,
  title text not null default 'Untitled video',
  reference_video_id uuid references public.reference_videos(id) on delete set null,
  blueprint_id uuid references public.edit_blueprints(id) on delete set null,
  brand_kit_id uuid references public.brand_kits(id) on delete set null,
  -- Standardized editing timeline JSON (schema_version 1.0), see docs/ARCHITECTURE.md.
  timeline jsonb not null default '{}'::jsonb,
  status text not null default 'draft'
    check (status in ('draft', 'matching', 'ready_to_render', 'rendering', 'review', 'approved', 'exported', 'failed')),
  thumbnail_storage_key text,
  error text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index content_items_user_idx on public.content_items (user_id, created_at desc);
create index content_items_project_idx on public.content_items (project_id);

create table public.renders (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  content_item_id uuid not null references public.content_items(id) on delete cascade,
  job_id uuid references public.processing_jobs(id) on delete set null,
  status text not null default 'queued'
    check (status in ('queued', 'processing', 'ready', 'failed', 'canceled')),
  progress smallint not null default 0 check (progress between 0 and 100),
  output_storage_key text,
  thumbnail_storage_key text,
  duration_seconds double precision,
  size_bytes bigint,
  error text,
  timeline_snapshot jsonb not null default '{}'::jsonb,
  render_options jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  completed_at timestamptz
);

create index renders_content_idx on public.renders (content_item_id, created_at desc);

-- ---------------------------------------------------------------------------
-- Creator research
-- ---------------------------------------------------------------------------

create table public.creators (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid references public.projects(id) on delete set null,
  platform text not null check (platform in ('youtube', 'instagram', 'tiktok')),
  platform_account_id text not null,
  handle text,
  display_name text,
  profile_url text,
  avatar_url text,
  follower_count bigint,
  median_views bigint,
  median_engagement_rate double precision,
  status text not null default 'active' check (status in ('active', 'paused', 'error')),
  last_synced_at timestamptz,
  sync_error text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, platform, platform_account_id)
);

create index creators_user_idx on public.creators (user_id, platform);

create table public.creator_videos (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  creator_id uuid not null references public.creators(id) on delete cascade,
  platform text not null check (platform in ('youtube', 'instagram', 'tiktok')),
  platform_video_id text not null,
  url text,
  title text,
  description text,
  thumbnail_url text,
  published_at timestamptz,
  duration_seconds double precision,
  views bigint,
  likes bigint,
  comments bigint,
  shares bigint,
  saves bigint,
  engagement_rate double precision,
  -- Initial score = performance relative to creator median (see docs/ARCHITECTURE.md).
  outlier_score double precision,
  metrics_collected_at timestamptz,
  raw_metrics jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (creator_id, platform_video_id)
);

create index creator_videos_creator_idx on public.creator_videos (creator_id, published_at desc);
create index creator_videos_outlier_idx on public.creator_videos (user_id, outlier_score desc);

-- A creator video can be converted into a reference video for the recreation flow.
alter table public.reference_videos
  add column creator_video_id uuid references public.creator_videos(id) on delete set null;
create index reference_videos_creator_video_idx on public.reference_videos (creator_video_id);

-- ---------------------------------------------------------------------------
-- Saved collection
-- ---------------------------------------------------------------------------

create table public.saved_items (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  project_id uuid references public.projects(id) on delete set null,
  item_type text not null
    check (item_type in ('reference_video', 'outlier_video', 'edit_blueprint', 'content_idea', 'editing_template')),
  title text not null,
  notes text,
  reference_video_id uuid references public.reference_videos(id) on delete cascade,
  creator_video_id uuid references public.creator_videos(id) on delete cascade,
  edit_blueprint_id uuid references public.edit_blueprints(id) on delete cascade,
  content_item_id uuid references public.content_items(id) on delete cascade,
  data jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  constraint saved_items_has_target check (
    reference_video_id is not null
    or creator_video_id is not null
    or edit_blueprint_id is not null
    or content_item_id is not null
    or item_type = 'content_idea'
  )
);

create index saved_items_user_idx on public.saved_items (user_id, item_type, created_at desc);

-- ---------------------------------------------------------------------------
-- Insights: performance snapshots (modular analytics adapters write here)
-- ---------------------------------------------------------------------------

create table public.content_performance (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  content_item_id uuid references public.content_items(id) on delete set null,
  platform text not null check (platform in ('youtube', 'instagram', 'tiktok', 'other')),
  platform_post_id text,
  url text,
  published_at timestamptz,
  captured_at timestamptz not null default now(),
  views bigint,
  likes bigint,
  comments bigint,
  shares bigint,
  saves bigint,
  engagement_rate double precision,
  raw_metrics jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index content_performance_user_idx on public.content_performance (user_id, captured_at desc);
create index content_performance_item_idx on public.content_performance (content_item_id, captured_at desc);

-- ---------------------------------------------------------------------------
-- updated_at triggers
-- ---------------------------------------------------------------------------

do $$
declare
  tbl text;
begin
  foreach tbl in array array[
    'profiles',
    'projects',
    'user_integrations',
    'integration_secrets',
    'processing_jobs',
    'footage_folders',
    'footage_assets',
    'footage_embeddings',
    'suggested_clips',
    'reference_videos',
    'edit_blueprints',
    'brand_kits',
    'content_items',
    'creators',
    'creator_videos'
  ]
  loop
    execute format('drop trigger if exists set_updated_at on public.%I', tbl);
    execute format(
      'create trigger set_updated_at before update on public.%I for each row execute function public.set_updated_at()',
      tbl
    );
  end loop;
end
$$;

-- ---------------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------------

alter table public.profiles enable row level security;
create policy "profiles_owner_all" on public.profiles
  for all to authenticated
  using ((select auth.uid()) = id)
  with check ((select auth.uid()) = id);

do $$
declare
  tbl text;
begin
  foreach tbl in array array[
    'projects',
    'user_integrations',
    'processing_jobs',
    'footage_folders',
    'footage_assets',
    'footage_scenes',
    'transcript_segments',
    'footage_embeddings',
    'scene_embeddings',
    'suggested_clips',
    'reference_videos',
    'edit_blueprints',
    'brand_kits',
    'brand_assets',
    'content_items',
    'renders',
    'creators',
    'creator_videos',
    'saved_items',
    'content_performance'
  ]
  loop
    execute format('alter table public.%I enable row level security', tbl);
    execute format(
      'create policy %I on public.%I for all to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id)',
      tbl || '_owner_all',
      tbl
    );
  end loop;
end
$$;

-- Secrets table: RLS on, zero policies for anon/authenticated.
alter table public.integration_secrets enable row level security;

-- ---------------------------------------------------------------------------
-- Privileges
-- ---------------------------------------------------------------------------

grant usage on schema public to authenticated, service_role;
grant select, insert, update, delete on all tables in schema public to authenticated;
grant all privileges on all tables in schema public to service_role;
revoke all on all tables in schema public from anon;
revoke all on table public.integration_secrets from authenticated;
