-- Phase 6 - Research: creators, outlier videos and saved items.

create index if not exists creators_project_idx
  on public.creators (project_id, created_at desc);

create index if not exists creator_videos_user_published_idx
  on public.creator_videos (user_id, published_at desc);

create index if not exists saved_items_project_idx
  on public.saved_items (project_id, created_at desc);

-- One saved item per target and type for each user.
create unique index if not exists saved_items_unique_video_idx
  on public.saved_items (user_id, item_type, creator_video_id)
  where creator_video_id is not null;

create unique index if not exists saved_items_unique_blueprint_idx
  on public.saved_items (user_id, item_type, edit_blueprint_id)
  where edit_blueprint_id is not null;

create unique index if not exists saved_items_unique_reference_idx
  on public.saved_items (user_id, item_type, reference_video_id)
  where reference_video_id is not null;
