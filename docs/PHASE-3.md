# Phase 3 - Long-form repurposing

Phase 3 adds clip suggestions and clip extraction for long-form videos. Pick a
ready, transcribed video on the new **Repurpose** page, ask Gemini for short clip
ideas from the transcript, approve the best ones, and the worker cuts each clip
with FFmpeg into a new footage row that goes through the normal processing
pipeline.

**Status: complete and verified live** against the hosted Supabase project
`ai-content-engine` with a local FastAPI backend, local worker, local FFmpeg and
the real Gemini API. See [Limits](#limits) for the remaining notes.

## What changed

### Database

Migration `supabase/migrations/20261215000003_phase3_clips.sql`:

- Adds `suggested_clips_project_idx` for project suggestion lists.
- Adds `suggested_clips_footage_idx` for the extracted footage link.

The `suggested_clips` table itself already exists from the Phase 1 schema (start
and end seconds, title, description, content type, transcript excerpt, score,
rationale, status `suggested` / `approved` / `rejected`, and `footage_id`).

Apply it after the Phase 2 migration:

```bash
psql "$DATABASE_URL" -f supabase/migrations/20261215000003_phase3_clips.sql
```

### Backend

| Area | Files |
| --- | --- |
| Settings | `backend/app/core/config.py` (`CLIP_MIN_SECONDS` default 15, `CLIP_MAX_SECONDS` default 90, `MAX_SUGGESTED_CLIPS` default 8) |
| Services | `services/clips.py` (pure validation and snapping), `services/gemini.py` (`suggest_clips` with structured JSON output), `services/media.py` (`extract_clip` FFmpeg cut and re-encode) |
| Repositories | `db/repositories/clips.py` |
| Routes | `api/routes/clips.py` |
| Worker | `app/worker/handlers.py` (`handle_suggest_clips`, `handle_extract_clip`) |
| Tests | `tests/test_clips.py` |

### Worker pipeline

| Job | What it does | Next job |
| --- | --- | --- |
| `suggest_clips` | Loads the source transcript segments and scene cuts, sends a bounded transcript (60,000 characters) to Gemini with a JSON schema, snaps each idea to real transcript line boundaries, enforces the length limits and removes overlaps, builds the excerpt from the stored transcript, then replaces open suggestions for the source. Approved and rejected suggestions are kept. | - |
| `extract_clip` | On approval: downloads the source original (upload, Drive or stored clip), cuts and re-encodes the range with FFmpeg to H.264/AAC MP4 (`+faststart`), stores it under `projects/<project>/clips/<suggestion>.mp4`, creates a `footage_assets` row with `source_type='clip'`, `parent_footage_id`, source offset metadata and `transcript_text`, links it to the suggestion and queues `ingest_footage`. | `ingest_footage` on the new clip |

The extracted clip then runs the normal Phase 2 pipeline (proxy, thumbnail,
scenes, transcription, Gemini analysis, embeddings), so it is searchable and
available for production like any other footage.

### API (Phase 3 additions)

All routes need `Authorization: Bearer <Supabase access token>`.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/footage/{id}/suggest-clips` | Queue `suggest_clips` for a ready, transcribed video. Returns 202 with the job. 409 `footage_not_ready` / `transcript_not_ready`, 503 `ai_not_configured` |
| GET | `/api/v1/suggested-clips` | List own suggestions (`project_id`, `source_footage_id`, `status`, `limit`, `offset`), each with its latest clip job |
| POST | `/api/v1/suggested-clips/{id}/approve` | Mark approved and queue `extract_clip`; also allowed for a rejected idea ("Save anyway"). Returns the suggestion and job |
| POST | `/api/v1/suggested-clips/{id}/reject` | Reject an unsaved idea and cancel a queued extraction. 409 `clip_already_saved` when the clip is already in Footage |

Error codes keep the standard envelope `{"error": {"code", "message", "details?"}}`.

### Frontend

- `frontend/src/app/(app)/clips/page.tsx` - server page for the active project:
  loads project footage, suggestions and feature status.
- `frontend/src/components/clips/clips-view.tsx` - Repurpose page:
  long-form source list (thumbnail, duration, transcript state, Find clips
  button with progress and retry), selected source panel, suggestion cards
  (content type, time range, length, score, description, rationale, transcript
  excerpt), Save clip / Reject actions, extraction progress with retry, saved
  clip status with Preview dialog and Open Footage link, rejected toggle, and
  polling every 3 s while jobs run.
- `frontend/src/lib/actions/clips.ts` - typed server actions with zod validation.
- `frontend/src/lib/api/types.ts` - typed contracts for suggestions and jobs.
- `frontend/src/components/shell/app-shell.tsx` - **Repurpose** link in the
  Pre-production section.
- `frontend/src/components/footage/footage-view.tsx` - job labels for
  `suggest_clips` and `extract_clip`, and a "Clip" source label.

## Configuration

Phase 3 uses the existing Phase 2 setup (`SUPABASE_SECRET_KEY`,
`FFMPEG_BINARY`, `GEMINI_API_KEY`, transcription and storage) plus three
optional limits:

| Variable | Default | Purpose |
| --- | --- | --- |
| `CLIP_MIN_SECONDS` | `15` | Shortest suggested clip |
| `CLIP_MAX_SECONDS` | `90` | Longest suggested clip |
| `MAX_SUGGESTED_CLIPS` | `8` | Maximum ideas kept per run |

`GEMINI_API_KEY` is required for suggestions: without it the route returns 503
`ai_not_configured` and the page shows a clear notice. Clip extraction uses
FFmpeg and storage, so it still works without Gemini once a suggestion exists.

## Verification

Run in this workspace on 2026-12-15 against hosted Supabase project
`ai-content-engine` (region `us-east-2`), local backend on :8000, local worker
and static FFmpeg 7.0.2.

| Check | Result |
| --- | --- |
| Backend tests (`TEST_DATABASE_URL` local Postgres, migrations 0001-0003) | 42 passed (3 new in `tests/test_clips.py`: snapping/filtering unit test, API validation test, full suggestion + extraction + ingest flow with FFmpeg) |
| Frontend `npx tsc --noEmit` | passed |
| Frontend `npx eslint src` | passed |
| Frontend `npm run build` | passed, `/clips` route built |
| Live pipeline (real Gemini, hosted storage/DB) | Temporary account + project, 34 s portrait speech video uploaded; source ready in 28.9 s with 6 transcript segments; `suggest_clips` job succeeded in 3.3 s with 1 idea (`hook`, 0.0-18.3 s, score 0.95, "Ask Not What Your Country Can Do For You"); `extract_clip` job succeeded in 3.1 s; clip asset `source_type=clip`, `parent_footage_id` linked, 18.375 s, 540x960 portrait, metadata `content_type=hook`, `source_start_seconds=0.0`, `source_end_seconds=18.34`, `source_used=original`; clip finished the full ingest/transcribe/Gemini/embed pipeline in 8.6 s; thumbnail and proxy endpoints returned 307; project footage total 2; test user, project, jobs and stored files deleted afterwards |
| Browser E2E (Playwright, local next dev + backend + worker + hosted Supabase + real Gemini) | 11 steps passed, 0 console errors, 0 failed requests: signup, create project, upload 34 s video, Footage card ready, Repurpose page with source, transcript ready badge, Find clips from UI, suggestion card (Hook, 0:00-0:21, 0:21 long, Score 90%, excerpt), Save clip, Saved to Footage with Preview, preview video loaded 540x960 via `/api/footage/{id}/proxy`, Footage lists 2 clips, no horizontal overflow at 390 px; test data deleted afterwards |
| Test data cleanup | All Phase 3 test users, projects, jobs and stored objects removed from the hosted project; the owner's project `Test`, folder `content engine` and Drive integration were not changed |

Screenshots: [repurpose-suggestions.png](screenshots/repurpose-suggestions.png),
[repurpose-saved.png](screenshots/repurpose-saved.png),
[repurpose-preview.png](screenshots/repurpose-preview.png).

Automated tests use a fake Gemini response and an in-memory storage adapter with
a local Postgres database and FFmpeg; the live check above used the real Gemini
key from project secrets.

## Limits

- **Gemini only**: clip ideas come from Gemini structured output. There is no
  local fallback model; without `GEMINI_API_KEY` the API returns
  `ai_not_configured` and the UI explains what to set.
- **Transcript window**: a single suggestion run sends at most 60,000 characters
  of transcript lines. Very long videos may be cut off at the end for that run.
- **Extraction downloads the original**: the worker downloads the full source
  file to a temporary folder before cutting, so very large Drive long-form
  videos need time and bandwidth proportional to the file size.
- **Fixed clip length range**: suggestions respect `CLIP_MIN_SECONDS` and
  `CLIP_MAX_SECONDS` (15-90 s by default). There is no manual start/end editor
  yet; full timeline trimming comes in Phase 7.
- **Clips are new footage rows**: each saved clip is re-encoded to H.264/AAC
  MP4 at source resolution and runs the normal ingest pipeline (proxy,
  thumbnail, transcription, analysis, embeddings), so it costs worker time like
  an upload.
- **Re-running Find clips replaces open ideas only**: approved and rejected
  suggestions stay. A new run can propose an idea near an already approved clip.
- **Environment notes from Phase 2 still apply**: Gemini model
  `gemini-3.5-flash-lite`, Supabase Storage (R2 not enabled), Postgres polling
  queue (no Redis), preview hostname temporary, nothing deployed outside this
  workspace.

## Next milestone: Phase 4 - Reference analysis

Build `reference_videos`, upload an owned reference video, analyze cuts, frames,
captions and audio into a versioned `edit_blueprints` JSON, and show the
blueprint in the dashboard.
