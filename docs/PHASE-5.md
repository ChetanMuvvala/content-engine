# Phase 5 - Recreation engine

Phase 5 turns an analyzed reference blueprint into a rendered short-form video
using your own footage. On the new **Content** studio you create a draft from an
analyzed reference, match each blueprint shot to clips in the project library,
change any pick by hand, and render a preview or final MP4 with FFmpeg.

**Status: complete and verified live** against the hosted Supabase project
`ai-content-engine` with a local FastAPI backend, local worker, local FFmpeg and
real Gemini vision plus real embedding models. See [Limits](#limits) for notes.

## What changed

### Database

Migration `supabase/migrations/20261216000005_phase5_recreation.sql` adds three
indexes on tables from the Phase 1 schema:

- `content_items_project_idx` for content lists per project.
- `content_items_blueprint_idx` for content created from a blueprint.
- `renders_status_created_idx` for render polling.

Apply it after the Phase 4 migration:

```bash
psql "$DATABASE_URL" -f supabase/migrations/20261216000005_phase5_recreation.sql
```

### Backend

| Area | Files |
| --- | --- |
| Settings | `backend/app/core/config.py` (Phase 5 limits, version `0.5.0`) |
| Services | `services/recreation.py` (pure matching, scoring, timeline builder, timeline validation), `services/media.py` (`render_timeline` FFmpeg filter graph) |
| Contracts | `schemas/recreation.py` (`TimelineDocument`, `ContentMatches`, `ContentItem`, `Render`, request models) |
| Repositories | `db/repositories/recreation.py` (content and render SQL, text and visual vector lane queries) |
| Routes | `api/routes/recreation.py` |
| Worker | `app/worker/handlers.py` (`handle_match_footage`, `handle_render_video`), `app/worker/runner.py` (marks content/render failed on final failure) |
| Tests | `tests/test_recreation.py` |

### Worker jobs

| Job kind | Entity | Dedupe key | What it does |
| --- | --- | --- | --- |
| `match_footage` | `content_item` | `content:{id}:match` | Loads the reference blueprint and proxy, builds per-shot queries, runs the text and visual lanes, scores and selects candidates, saves matches and rebuilds the timeline |
| `render_video` | `render` | `render:{render_id}` | Renders the content timeline with FFmpeg using `preview` or final quality, probes the output, saves duration/size and stores the MP4 plus a thumbnail |

#### Matching

Each blueprint segment has a semantic query and a visual query. Matching uses
two lanes:

- **Text lane**: embeds `semantic_query` with fastembed MiniLM and compares it
  with `footage_embeddings` in pgvector.
- **Visual lane**: extracts one frame from the stored reference proxy at the
  segment midpoint with FFmpeg, embeds it with fastembed CLIP vision, and
  compares it with the footage `scene_embeddings` in pgvector.

Candidates are scored in Python with `MATCH_WEIGHTS`:

```
score = 0.55 * text_similarity + 0.35 * visual_similarity
      + 0.07 * duration_fit + 0.03 * unused_bonus
```

Duration fit checks that a scene is at least as long as the shot (60 ms
allowance); the chosen source range starts at the scene start. A shot with no
candidate, or a best score below `MATCH_MIN_SCORE` (0.35), is marked missing
with a reason. Selection is greedy in segment order and prefers footage not
already used by an earlier shot. If the reference file cannot be downloaded or
the frame cannot be extracted, matching continues text-only and adds a note to
the matches. Up to `MATCH_CANDIDATES` (8) candidates are saved per shot with
their in/out points and scores, so manual picks need no new search.

#### Timeline builder

`services/recreation.py` builds the timeline from the blueprint and selected
candidates in pure code:

- Output canvas is standard: portrait 1080×1920, landscape 1920×1080, square
  1080×1080, 30 fps, `#0A0A0A` background.
- Clips are contiguous from timeline 0. Missing shots are skipped and listed in
  `missing_segments`.
- Blueprint zoom points are kept in the timeline for later phases; captions,
  overlays, music and Brand Kit styling are not applied yet.
- Audio uses each clip's original audio (`voice_source="clip_original"`,
  volume 1.0).
- Timeline is `{}` when nothing matched.

Content status becomes `ready_to_render` when a timeline exists with no missing
shots, otherwise `draft`. A successful render moves content to `review`.

#### Rendering

`render_timeline` in `services/media.py` builds one FFmpeg command:

- Trims each clip with input `-ss` and `-t` at the source in/out points.
- Scales and crops each clip to cover the canvas, then normalizes video to
  30 fps and audio to 48 kHz stereo float (with silence padding when a clip has
  no audio).
- Concatenates the clips and encodes H.264/AAC with `+faststart`.
- Preview renders cap the shorter side at `RENDER_PREVIEW_MAX_EDGE` (540 → 540×960
  for a portrait canvas) with CRF 28; final renders use the full canvas with
  CRF 20. Both use preset `veryfast`.
- Output files: `projects/{project_id}/renders/{render_id}/render.mp4` and
  `thumbnail.jpg`.

A failed render marks the render and content `failed`. Retrying is manual with
`POST /api/v1/renders/{id}/retry`.

### API (Phase 5 additions)

All routes need `Authorization: Bearer <Supabase access token>`.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/content` | Create a content draft from `{project_id, reference_video_id}` and its latest blueprint |
| GET | `/api/v1/content` | List content items (`project_id`, `limit`, `offset`) with latest render |
| GET/PATCH/DELETE | `/api/v1/content/{id}` | Read, rename (`title`), apply manual clip picks (`selections`), or delete content with renders and stored files |
| POST | `/api/v1/content/{id}/match` | Queue `match_footage`; rejected while matching, rendering or when a render is active |
| POST | `/api/v1/content/{id}/render` | Queue `render_video` with `{preview: bool}`; needs a ready timeline and no active render |
| GET | `/api/v1/content/{id}/renders` | List renders for a content item, newest first |
| POST | `/api/v1/renders/{id}/retry` | Queue a failed render again |
| GET | `/api/v1/renders/{id}/video` | 307 redirect to signed MP4 URL |
| GET | `/api/v1/renders/{id}/thumbnail` | 307 redirect to signed JPEG URL |

### Frontend

- `frontend/src/app/(app)/content/page.tsx` - server page for the active
  project: loads feature status, references with a blueprint, content items and
  the selected item with its renders.
- `frontend/src/components/content/content-view.tsx` - Content studio:
  - Left column: create-from-reference card with analyzed references and
    **Create draft**, then content items with thumbnail, duration/shots, missing
    count and status badge.
  - Main panel: title edit with Save, Match footage / Match again, Render
    preview, Render final, Delete with confirm. Shows matching and rendering
    progress, errors and notices when storage or embeddings are not configured.
  - Matches: colored timeline strip (missing shots in amber), stat tiles,
    notes, and one card per shot with role badge, semantic and visual queries,
    and top candidate clips with thumbnails, scores, source range and **Use clip**
    for manual picks.
  - Renders: preview/final cards with thumbnail, resolution, duration, size,
    status progress, Play in a dialog via `/api/renders/{id}/video`, Download,
    and Retry for failed renders.
  - Polls every 2.5 s while matching, rendering or a job is active.
- `frontend/src/lib/actions/content.ts` - typed server actions with zod
  validation.
- `frontend/src/lib/api/types.ts` - typed contracts for content, matches,
  timeline and renders.
- `frontend/src/app/api/renders/[id]/video/route.ts` and
  `.../thumbnail/route.ts` - authenticated media proxies for the browser.
- `frontend/src/lib/modules.ts` - updated Content module summary.

## Configuration

Phase 5 uses the existing setup (`SUPABASE_SECRET_KEY`, `FFMPEG_BINARY`,
`FFPROBE_BINARY`, `EMBEDDINGS_ENABLED`, `MODELS_CACHE_DIR`, `GEMINI_API_KEY` for
matching preparation) plus optional settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `MATCH_CANDIDATES` | `8` | Candidates kept per shot |
| `MATCH_MIN_SCORE` | `0.35` | Lowest score accepted as a match; lower scores are marked missing |
| `RENDER_MAX_SECONDS` | `300` | Longest timeline accepted for one render |
| `RENDER_PREVIEW_MAX_EDGE` | `540` | Shorter-side cap for preview renders |

## Verification

Run in this workspace on 2026-12-16 against hosted Supabase project
`ai-content-engine`, local backend on :8000, local worker and static FFmpeg
7.0.2.

| Check | Result |
| --- | --- |
| Backend tests (`TEST_DATABASE_URL` local Postgres, migrations 0001-0005) | 49 passed (3 new in `tests/test_recreation.py`: scoring/canvas/timeline unit test; API validation with a SQL blueprint fixture; full flow with FakeEmbeddings and real FFmpeg covering 3 matched + 1 missing shot, manual pick completing the timeline, preview 540×960 and final 1080×1920 probing, failed render and retry, text-only rematch when the reference is missing, and delete cleanup) |
| Frontend `npx tsc --noEmit` | passed |
| Frontend `npx eslint src` | passed |
| Frontend `npm run build` | passed, `/content`, `/api/renders/[id]/video` and `/api/renders/[id]/thumbnail` routes built |
| Live pipeline (real Gemini vision, hosted DB/storage, real embeddings, worker, FFmpeg) | Temporary account + project. 12 s reference analyzed into 4 shots. Four 4 s own clips with matching colors, different burned-in text and speech were uploaded, transcribed, described and embedded. Content draft created, `match_footage` succeeded with 4/4 shots matched (scores 0.47-0.58; text 0.06-0.31; visual 0.92-0.997), 4 distinct clips, timeline 12.0 s, canvas 1080×1920, 4 clips at 0-3/3-6/6-9/9-12 s. Manual swap of shot 1 to another candidate changed the timeline and restored it. `match_footage` result status `ready_to_render`; rename to `Live recreation`; preview render succeeded in 3.9 s (540×960, 30 fps, 12.0 s, H.264 + audio, 235 KB, CRF 28); final render succeeded in 7.7 s (1080×1920, 30 fps, 12.0 s, 293 KB, CRF 20); render rows `ready`, 307 video and thumbnail redirects returned 200; content status `review` with a thumbnail. Deleted test data |
| Browser E2E (Playwright, local next dev + backend + worker + hosted Supabase) | 10 steps passed, 0 console errors, 0 failed requests: login, open Content from sidebar with empty state and create card, Create draft from analyzed reference, Match footage (4/4 matched, timeline shown), Use clip for shot 1, rename to `E2E reel`, Render preview and wait for Play, open Preview dialog and load 540×960 video via `/api/renders/{id}/video`, no horizontal overflow at 390 px, Delete content returned to the empty state |
| Hosted data cleanup | All Phase 5 test users, projects, content, footage, references, renders and 19 stored objects removed; only the owner's account, project `Test` and its 4 footage rows remain |

Screenshots: [content-studio.png](screenshots/content-studio.png),
[content-preview-dialog.png](screenshots/content-preview-dialog.png),
[content-mobile.png](screenshots/content-mobile.png).

## Limits

- **No Brand Kit, captions or music yet**: renders keep clip original audio at
  full volume and apply no caption, overlay, music or Brand Kit styling. Zoom
  points stay in the timeline for later phases. Phase 7 adds timeline editing
  and Brand Kit rendering.
- **Visual lane needs the reference proxy**: the visual lane compares a frame
  from the reference proxy with footage scene embeddings. Without a stored
  reference file the worker falls back to text-only matching and adds a note.
  Footage must be embedded (`EMBEDDINGS_ENABLED=true`).
- **CLIP text model not installed**: the visual lane uses CLIP vision on a
  reference frame rather than CLIP text against scene embeddings. Visual query
  text is saved in the matches for later use.
- **Shots start at the scene start**: a matched clip always uses the scene start
  plus the shot duration; there is no smart in-point search inside a scene.
- **Greedy selection**: candidates are chosen in segment order with an unused
  bonus, not a global optimum assignment. Manual picks can override any shot.
- **Hard-cut timeline**: each clip is trimmed and concatenated as a straight
  cut; transitions are not rendered.
- **One render at a time per content item**: matching and rendering are rejected
  while another job is active on the same content item. Failed renders need a
  manual retry.
- **Render cap**: timelines longer than `RENDER_MAX_SECONDS` (300 s) are
  rejected.
- **Environment notes from Phases 2-4 still apply**: Gemini model
  `gemini-3.5-flash-lite`, Supabase Storage (R2 not enabled), Postgres polling
  queue (no Redis), preview hostname temporary, nothing deployed outside this
  workspace.

## Next milestone: Phase 6 - Research

Research outlier videos: YouTube and creator tracking, outlier scoring, saved
references and a recreate flow that feeds the Phase 4 and Phase 5 pipeline.
