-- Phase 7 - Production Studio and Brand Kit
--
-- brand_kits and brand_assets already exist from the Phase 1 schema.
-- This adds a separate logo slot next to the watermark slot and lookup indexes.

alter table public.brand_kits
  add column if not exists logo jsonb not null default '{}'::jsonb;

create index if not exists brand_kits_user_idx
  on public.brand_kits (user_id, created_at desc);

create index if not exists brand_assets_user_idx
  on public.brand_assets (user_id, brand_kit_id);

create index if not exists content_items_brand_kit_idx
  on public.content_items (brand_kit_id);
