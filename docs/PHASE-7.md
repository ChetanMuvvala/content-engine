# Phase 7 - Production Studio and Brand Kit

Phase 7 adds the Brand Kit editor and the Production Studio. A Brand Kit stores
colors, fonts, caption style, logo, watermark, intro/outro videos, default video
format and the default editing style. Uploaded logo, watermark, intro and outro
files live in private Supabase Storage. The default Brand Kit is applied to new
content drafts automatically. In the Production Studio you can trim clips, set
clip volume, choose cut or fade transitions, and edit caption text and style.
The worker renders the Brand Kit into preview and final MP4 files with FFmpeg:
ASS captions, logo/watermark overlays, fade transitions and intro/outro videos.

**Status: complete and verified** on 2026-12-16 against the hosted Supabase
project with a local API, local worker, real Gemini reference analysis, real
Supabase Storage uploads and local FFmpeg. Real YouTube research from Phase 6
still waits for `YOUTUBE_API_KEY`.

## What changed

### Database

Migration `supabase/migrations/20261216000007_phase7_brand_kit.sql` uses
`brand_kits` and `brand_assets` from the Phase 1 schema and adds:

- `brand_kits.logo jsonb not null default '{}'` so the logo has its own slot
  next to the watermark slot.
- `brand_kits_user_idx` for per-user kit lists.
- `brand_assets_user_idx` for kit files.
- `content_items_brand_kit_idx` for the content -> kit link.

Apply it after the Phase 6 migration:

```bash
psql "$DATABASE_URL" -f supabase/migrations/20261216000007_phase7_brand_kit.sql
```

### Backend

| Area | Files |
| --- | --- |
| Settings | `backend/app/core/config.py` (version `0.7.0`, Brand Kit limits and fonts path) |
| Contracts | `schemas/brand.py`, `schemas/recreation.py` (`CaptionStyle.highlight_color`, `brand_kit_id`, `ClipEdit`, `CaptionInput`, `CaptionStyleUpdate`, `TimelineEdits`) |
| Repositories | `db/repositories/brand.py`, `db/repositories/recreation.py` (`brand_kit_id` updatable) |
| Services | `services/brand.py` (settings, format dimensions, apply/strip Brand Kit on a timeline), `services/studio.py` (timeline edits), `services/recreation.py` (seeded captions, brand on build), `services/media.py` (ASS subtitles, overlays, fades) |
| Routes | `api/routes/brand.py`, `api/routes/recreation.py` (brand on create/update, studio edits) |
| Worker | `app/worker/handlers.py` (match loads the kit; render applies captions, overlays, intro and outro) |
| Assets | `app/assets/fonts/` (`DejaVuSans.ttf`, `DejaVuSans-Bold.ttf`, `DejaVuSerif-Bold.ttf`, `DejaVuSansMono-Bold.ttf`) |
| Tests | `tests/test_brand.py` |

### Brand Kit settings

Each kit stores these sections as validated JSON. Unknown fields are rejected.

| Section | Fields and defaults |
| --- | --- |
| `colors` | `primary` `#7C3AED`, `secondary` `#22D3EE`, `background` `#0A0A0A`, `text` `#FFFFFF`, `highlight` `#FFD400` (hex `#RRGGBB`) |
| `fonts` | `heading`, `body`, `caption`; one of `DejaVu Sans`, `DejaVu Serif`, `DejaVu Sans Mono` |
| `caption_style` | `preset` (`bold_block`, `word_highlight`, `minimal`, `none`), `font_family`, `font_size` 8-200 (64), `font_weight` 100-900 (800), `color`, `stroke_color`, `stroke_width` 0-20 (4), `background`, `highlight_color`, `uppercase` (true), `max_words_per_line` 1-8 (3) |
| `text_position` | `x` 0-1 (0.5), `y` 0-1 (0.78), `anchor` (`center`, `top`, `bottom`, `top_left`, `top_right`, `bottom_left`, `bottom_right`) |
| `logo` | `enabled`, `asset_id`, `position` (x 0.08, y 0.07, `top_left`), `width` 0.02-0.9 of canvas width (0.18), `opacity` 0.05-1.0 (1.0) |
| `watermark` | `enabled`, `asset_id`, `position` (x 0.92, y 0.06, `top_right`), `width` 0.02-0.9 (0.16), `opacity` 0.05-1.0 (0.85) |
| `intro_outro` | `intro_asset_id`, `outro_asset_id`, `use_intro` (true), `use_outro` (true) |
| `default_format` | `aspect_ratio` (`9:16`, `16:9`, `1:1`, `4:5`), `fps` 15-60 (30), `background` |
| `editing_style` | `default_transition` (`cut` or `fade`), `transition_duration` 0-1 s (0.3) |

Format sizes: `9:16` 1080x1920, `16:9` 1920x1080, `1:1` 1080x1080, `4:5`
1080x1350.

The first kit a user creates becomes the default automatically. Only one kit per
user is default; setting another kit as default clears the old one. A kit
`asset_id` must point to a file of the correct kind uploaded to the same kit.

### Brand assets and limits

| Kind | Accepted extensions | Limit |
| --- | --- | --- |
| `logo`, `watermark` | `.png`, `.jpg`, `.jpeg`, `.webp` | 10 MB |
| `intro`, `outro` | `.mp4`, `.mov`, `.webm`, `.m4v` | 200 MB |

Uploads use a signed storage URL: create the asset record, upload the file
directly to Storage, then call `complete`. `complete` checks the object exists
in Storage, is not empty and is within the limit. Deleting an asset removes the
stored file and clears any kit slot that used it. Deleting a kit removes its
assets and files; content items keep their timeline and renders but lose the
`brand_kit_id` link. Fonts are bundled; font uploads are not supported.

### Apply rules on content

- `POST /api/v1/content` links the first/default kit when `brand_kit_id` is
  omitted, or verifies the given kit. The timeline gets the kit canvas, caption
  style, default transition, logo/watermark overlays and intro/outro metadata.
  `brand.applied` lists what was applied (`canvas`, `captions_style`,
  `transition`, `logo`, `watermark`, `intro`, `outro`).
- Captions are seeded from blueprint `on_screen_text` mapped onto clip timeline
  times. Only segments with text become caption segments.
- `PATCH /api/v1/content/{id}` accepts `brand_kit_id` (UUID to apply, `null` to
  remove) or `timeline_edits`. `brand_kit_id` cannot be combined with
  `timeline_edits` or `selections`. Applying a kit reapplies its canvas, style,
  default transitions, overlays, intro/outro; removing it strips brand overlays,
  intro/outro metadata and resets the canvas to the timeline default.
- Overlays for logo/watermark use storage keys in `overlays`; intro/outro files
  sit in `timeline.metadata.brand_intro` and `brand_outro` with `storage_key`,
  `asset_id`, `mime_type` and `duration_seconds` when probed.

### Production Studio edits

`timeline_edits` supports:

| Field | Behavior |
| --- | --- |
| `clip_edits` | Per clip: `clip_id`, `source_start_seconds`, `source_end_seconds`, `volume` 0-2, `transition_out` (`type` `cut` or `fade`, `duration_seconds` 0-1; `cut` stores 0). Clip start/end must differ by at least 0.05 s. Source end cannot pass the footage duration (error: `Clip clip_1 ends at ... but the footage is only ... s long.`). After trims, clip timeline times and total duration are recalculated in order and zoom points are rescaled to the new span |
| `captions` | Replaces all caption segments (`start_seconds`, `end_seconds`, `text`). `[]` clears captions. Captions clamp to the timeline duration; a start at or after the end is rejected. Each segment keeps the first segment's position and gets the style highlight color |
| `caption_style` | Partial merge into the current style with validation (`preset`, `font_size`, `color`, `highlight_color`, `background`, `uppercase` and the other style fields). Existing segments get the new highlight color; when captions are not sent, existing segments are clamped to a shorter timeline |

### Renderer and worker

`media.render_timeline` now builds the FFmpeg graph with these extra inputs:

- **Captions**: an ASS subtitle file is written with `PlayResX`/`PlayResY` equal
  to the canvas. Font size scales from the 1080-wide reference. Presets:
  `bold_block` (background box), `word_highlight` (first word in highlight color,
  rest in text color), `minimal` (outline only), `none` (skipped). Text is
  uppercased when `uppercase` is true and wrapped at `max_words_per_line`.
  Burned with `subtitles=filename=...:fontsdir=<brand fonts dir>`.
- **Overlays**: logo and watermark images are added as looped inputs and scaled
  to `width * canvas width` with the slot opacity, then composited at the slot
  anchor position. They start with the main video and run through the outro.
- **Fade transitions**: when a clip has `fade`, video gets `fade` out/in and
  audio gets `afade` out/in for `duration_seconds` at the clip boundaries.
- **Intro and outro**: `render_video` downloads the brand intro/outro storage
  keys, probes them, trims each to `BRAND_INTRO_MAX_SECONDS` (15 s), builds them
  to the canvas and joins them before/after the main timeline. Captions and
  overlays shift by the intro duration. Total planned length must fit
  `RENDER_MAX_SECONDS + 2 * BRAND_INTRO_MAX_SECONDS`.
- **Job result**: adds `captions` (burned caption count), `overlays` (composited
  overlay count), `intro_seconds`, `outro_seconds` and `clips` (main clip count).
- The `match_footage` worker loads the content item's Brand Kit and assets so a
  fresh timeline applies the kit after matching.

### API (Phase 7 additions)

All routes need `Authorization: Bearer <Supabase access token>`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/v1/brand-kits` | List own brand kits with assets |
| POST | `/api/v1/brand-kits` | Create a kit (`name`, optional `project_id`, sections); first kit becomes default (201) |
| GET | `/api/v1/brand-kits/{id}` | Read one kit with assets |
| PATCH | `/api/v1/brand-kits/{id}` | Update `name`, `is_default` or any settings section; validates asset ids |
| DELETE | `/api/v1/brand-kits/{id}` | Delete kit, asset rows and stored files (204) |
| GET | `/api/v1/brand-kits/{id}/assets` | List a kit's uploaded files |
| POST | `/api/v1/brand-kits/{id}/assets` | Create an asset record and signed upload target (`kind`, `filename`, `size_bytes`, `mime_type`) (201) |
| POST | `/api/v1/brand-kits/{id}/assets/{asset_id}/complete` | Confirm upload after checking the stored object |
| DELETE | `/api/v1/brand-kits/{id}/assets/{asset_id}` | Delete asset, stored file and clear kit references (204) |
| GET | `/api/v1/brand-assets/{asset_id}/file` | 307 redirect to a short-lived signed asset URL |

Content changes:

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/content` | Accepts optional `brand_kit_id`; uses the default kit when omitted |
| PATCH | `/api/v1/content/{id}` | Now also accepts `brand_kit_id` (apply/clear) or `timeline_edits` (`clip_edits`, `captions`, `caption_style`) |

### Frontend

- `frontend/src/app/(app)/brand-kit/page.tsx` and
  `components/brand/brand-kit-view.tsx` - real Brand Kit editor:
  - Kit list with default badge, New brand kit, Set default, Delete (confirm).
  - Name, colors with color + hex inputs, fonts, caption style with a live
    caption preview, text position, logo and watermark slots with width, opacity
    and x/y controls, intro/outro slots, default format, editing style.
  - Asset upload buttons (direct to signed URL), preview thumbnails, asset
    selectors, file size and delete asset.
  - Save changes calls the API and shows a toast; upload hints say to save.
- `frontend/src/components/content/content-view.tsx` - Production Studio card:
  - Brand Kit selector with Apply brand kit and Edit kits link, applied tags
    (`canvas`, `captions_style`, `transition`, `logo`, `watermark`, `intro`,
    `outro`), note to render preview after changes.
  - Per-clip source start/end, volume, transition (cut/fade) and fade duration
    with Save clip buttons.
  - Caption rows (text, start, end), Add caption, Remove, Save captions,
    Clear all; caption style preset, font size, colors, uppercase, Save style.
  - Draft controls are derived from the saved timeline, so saved edits show at
    once; failed saves keep the draft for correction.
- `frontend/src/lib/actions/brand.ts`, `frontend/src/lib/actions/content.ts` -
  typed server actions (`updateContent` adds `brandKitId` and `timelineEdits`).
- `frontend/src/app/api/brand-assets/[id]/route.ts` - authenticated proxy for
  brand asset previews.
- `frontend/src/lib/api/types.ts` - types for timeline captions/overlays, brand
  kits, brand assets and studio edit inputs.
- `frontend/src/app/(app)/content/page.tsx` loads the user's kits for the studio
  selector; `frontend/src/lib/modules.ts` updates Content and Brand Kit text.

## Configuration

Phase 7 adds these optional settings to `backend/.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `BRAND_FONTS_DIR` | `backend/app/assets/fonts` | Font folder passed to FFmpeg `fontsdir` |
| `BRAND_IMAGE_MAX_BYTES` | `10485760` (10 MB) | Max logo/watermark upload |
| `BRAND_VIDEO_MAX_BYTES` | `209715200` (200 MB) | Max intro/outro upload |
| `BRAND_INTRO_MAX_SECONDS` | `15` | Intro and outro are trimmed to this length |

Fonts are DejaVu (DejaVu Fonts license, free to use and redistribute). FFmpeg
must include `libass` / the `subtitles` filter with `fontsdir`; the static
FFmpeg build in this workspace supports it.

## Verification

Run in this workspace on 2026-12-16 against hosted Supabase project
`ai-content-engine` (region `us-east-2`), local API on :8000, local worker,
real Gemini vision for the reference analysis, real Supabase Storage uploads and
local FFmpeg 7.0.2.

| Check | Result |
| --- | --- |
| Backend tests (`TEST_DATABASE_URL` local Postgres, migrations 0001-0007) | 54 passed (2 new in `tests/test_brand.py`: pure brand/studio/ASS test; full API + worker + render test covering kit defaults, asset upload/complete/delete, asset isolation, timeline apply/strip, studio trims/captions/style, validation errors, brand render with captions/overlays/fades/intro/outro) |
| Frontend `npx tsc --noEmit` | passed |
| Frontend `npx eslint src` | passed |
| Frontend `npm run build` | passed, `/brand-kit` and `/content` routes built |
| Live API + worker flow (hosted DB, real storage, real worker, real Gemini, FFmpeg) | Temporary user + project. Created kit `Phase 7 Brand` (auto default) and uploaded logo, watermark, 1.2 s intro and 1.0 s outro through signed Storage URLs; listed kit with 4 assets and checked the 307 asset URL redirect. Uploaded and analyzed a 12 s reference with real Gemini; processed 4 own clips. Created content draft: it got the default kit automatically. Match job succeeded (4 matched, 0 missing); timeline applied `canvas`, `captions_style`, `transition`, `logo`, `watermark`, `intro`, `outro` with 1080x1920 9:16 canvas, fade 0.25 s on every clip, 2 overlays (`brand_logo`, `brand_watermark`), intro/outro storage keys and 1 seeded caption. Studio edits trimmed clip 1 to 1.4 s, muted it, set clip 2 to cut, replaced captions with 2 segments and changed the style to `word_highlight`, 68 px, no uppercase: duration changed 12.0 s -> 10.4 s. Preview render finished: reply had `captions=2`, `overlays=2`, `intro_seconds=1.2`, `outro_seconds=1.0`; render duration 12.6 s; downloaded MP4 was 540x960, had audio, 269,615 bytes. A frame at 2.0 s showed the purple logo top-left, cyan watermark top-right and the caption `PHASE 7 LIVE CAPTION` with the yellow word highlight |
| Browser E2E (Playwright, local next dev + API + worker + hosted Supabase + real Gemini) | 13 steps passed, 0 console errors, 0 failed requests: login, Brand Kit page shows the default kit, 4 asset options and loaded previews; edit name to `Phase 7 Brand Studio`, primary color, caption font size 72; upload a new watermark and save; no horizontal overflow on Brand Kit at 390 px; Content shows Production Studio with 4 of 4 shots matched and all 7 brand tags; remove and re-apply the brand kit from the studio; trim clip 2 from 3.00 s to 2.60 s and set its transition to cut; edit caption 2, add caption 3 and save; save caption style (70 px, uppercase on); render preview, open the Play dialog and load the 540x960 video; no horizontal overflow on Content at 390 px; delete the brand kit and see the empty state |
| Hosted data cleanup | All Phase 7 test users, projects, brand kits, assets, references, footage, content, renders and stored objects removed; only the owner's account, project `Test` and its 4 footage rows remain |

Screenshots: [brand-kit.png](screenshots/brand-kit.png),
[brand-kit-mobile.png](screenshots/brand-kit-mobile.png),
[production-studio.png](screenshots/production-studio.png),
[production-studio-mobile.png](screenshots/production-studio-mobile.png),
[branded-render.png](screenshots/branded-render.png),
[branded-frame.png](screenshots/branded-frame.png).

## Limits

- **Bundled fonts only**: captions use the DejaVu fonts in
  `backend/app/assets/fonts`. The `font_family` values are `DejaVu Sans`,
  `DejaVu Serif` and `DejaVu Sans Mono`; uploaded font files are not supported.
  `DejaVu Sans Mono` renders with the bold mono face.
- **Word highlight is per segment**: `word_highlight` colors the first word of
  each caption segment. Captions from the studio have no word timestamps, so
  timed karaoke highlighting is not implemented. Segments from blueprints carry
  empty `words` unless the blueprint provides them, and the renderer does not
  use word timestamps.
- **Two transitions only**: clips use `cut` or `fade`. Fade is a dip to black or
  the canvas background (`fade`/`afade`), not a crossfade between two clips, and
  transitions do not overlap clip durations.
- **Seeded captions depend on the blueprint**: captions are seeded from
  `on_screen_text` in the analyzed blueprint. A blueprint with no on-screen text
  starts with no captions; add them in the studio.
- **No audio tracks yet**: clip volume, mute (volume 0) and clip fade audio are
  supported. Background music, SFX and ducking are not. `audio.music` stays a
  placeholder in the timeline.
- **Caption anchor**: caption segments are burned centered at `text_position`
  x/y with `\an5`; the `anchor` value is stored but the renderer always centers
  the text block on that point.
- **Preview and final sizes**: preview renders cap the shorter edge at 540 px
  (540x960 for 9:16). Final renders use the kit format size. Intro and outro are
  fit to the same canvas and trimmed to 15 s each; the main timeline must fit
  `RENDER_MAX_SECONDS` (300 s) plus the intro/outro allowance.
- **Asset files are not decoded on upload**: extension and MIME checks run at
  upload; invalid image or video content fails at render time in FFmpeg. Image
  files are not checked for transparency or pixel dimensions.
- **Kits are per user**: brand kits belong to the user, not the project.
  Project-level kit scoping is not implemented.
- **Applying a kit resets clip transitions**: applying a kit sets every clip to
  the kit's default transition and restores the kit's caption style. Studio
  clip transitions and caption style edits made before a re-apply are replaced.
- **Real YouTube key still pending**: Phase 6 research needs `YOUTUBE_API_KEY`
  for live YouTube channels. All other Phase 6 flows were verified against a
  local YouTube-API-compatible server.
- **Environment notes from earlier phases still apply**: Gemini model
  `gemini-3.5-flash-lite`, Supabase Storage (R2 not enabled), Postgres polling
  queue (no Redis), preview hostname temporary, nothing deployed outside this
  workspace.

## Next milestone: Phase 8 - Insights and automation

Performance tracking, publishing adapters and comment workflows.
