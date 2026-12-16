# Phase 4 - Reference analysis

Phase 4 turns a reference video into a structured editing blueprint. Upload a
video you own on the new **References** page, analyze it, and the worker finds
hard cuts, measures each shot and the audio, asks Gemini vision to read the
on-screen text and editing roles, and saves a versioned `edit_blueprints` JSON
document that later phases can reuse to recreate the edit with your own footage.

**Status: complete and verified live** against the hosted Supabase project
`ai-content-engine` with a local FastAPI backend, local worker, local FFmpeg and
the real Gemini API. See [Limits](#limits) for the remaining notes.

## What changed

### Database

Migration `supabase/migrations/20261216000004_phase4_references.sql`:

- Adds `reference_videos_project_idx` for project reference lists.
- Adds `edit_blueprints_reference_idx` for version lookups per reference.
- Adds `edit_blueprints_project_idx` for project blueprint lists.

The `reference_videos` and `edit_blueprints` tables already exist from the
Phase 1 schema. Apply the migration after the Phase 3 migration:

```bash
psql "$DATABASE_URL" -f supabase/migrations/20261216000004_phase4_references.sql
```

### Backend

| Area | Files |
| --- | --- |
| Settings | `backend/app/core/config.py` (Phase 4 limits, version `0.4.0`) |
| Services | `services/frame_analysis.py` (OpenCV frame measurement), `services/audio_analysis.py` (spectral flux onsets, tempo, loudness), `services/references.py` (pacing, transcript slicing, blueprint merge), `services/gemini.py` (`analyze_reference` with structured output and still frames), `services/media.py` (`detect_scenes` threshold/minimum scene length) |
| Contracts | `schemas/references.py` (`BlueprintDocument` with strict validation, API models) |
| Repositories | `db/repositories/references.py` (references, versioned blueprints, rename) |
| Routes | `api/routes/references.py` |
| Worker | `app/worker/handlers.py` (`handle_analyze_reference`), `app/worker/runner.py` (sets `analysis_status='failed'` on final failure) |
| Tests | `tests/test_references.py` |

### Worker pipeline

Job kind `analyze_reference`, entity `reference_video`, dedupe key
`reference:{id}:analyze`.

| Step | What it does |
| --- | --- |
| Download and probe | Downloads the stored original, probes it and checks length/format against `REFERENCE_MAX_SECONDS`. |
| Proxy and thumbnail | Builds an H.264/AAC proxy MP4 and a JPEG thumbnail, stored under the reference's storage prefix. |
| Cut detection | PySceneDetect `ContentDetector` hard cuts on the proxy using `REFERENCE_CUT_THRESHOLD` and `REFERENCE_MIN_CUT_SECONDS`. Cuts beyond `REFERENCE_MAX_SEGMENTS` merge into the last segment and add a note. |
| Frame measurement | OpenCV samples frames per segment: Haar face detection (framing, screen position, headroom, face coverage), Farneback optical flow (camera motion type/intensity, zoom start/end, pan/tilt/handheld/static), brightness, sharpness and a deterministic dominant color palette. |
| Audio analysis | Extracts a 16 kHz mono WAV, runs faster-whisper for the transcript, and measures spectral-flux onsets, beat markers, estimated BPM, loudness and background level with numpy. |
| Gemini vision pass | Sends measured facts, transcript lines and up to `REFERENCE_MAX_AI_FRAMES` JPEG stills to Gemini with a JSON schema. Gemini returns the summary (topic, hook, conclusion, structure), per-shot role/shot type/energy, replacement queries, on-screen text (text, role, visibility fraction, color, position, animation), caption style, music style and notes. |
| Merge and validate | Pure code merges measured facts with Gemini results: visibility fractions become seconds clamped to the segment, cut times and motion/palette/transcript stay measured, and the result is validated as `BlueprintDocument` (`schema_version="1.0"`). |
| Save version | Inserts a new `edit_blueprints` row; the version increments and old versions stay. The new row keeps the latest blueprint name, so a user rename survives re-analysis. |
| Mark ready | Sets the reference `analysis_status='ready'`, `duration`, dimensions, fps, orientation and metadata. Previous blueprint stays visible while a re-analysis runs. |

### Blueprint document

`schema_version="1.0"` with these top-level keys:

- `canvas`: width, height, fps, aspect ratio.
- `summary`: topic, hook, conclusion, structure roles.
- `pacing`: cuts per minute, median cut seconds, opening cut seconds.
- `segments`: index, start/end/duration seconds, shot type, framing, camera
  motion, zoom, transitions (`cut`), on-screen text items, audio flags,
  content (transcript and role), replacement requirement (semantic query,
  visual query, must include/avoid, target duration/aspect/energy), and
  `measured` facts (brightness, sharpness, motion, faces, palette).
- `captions`: present, style preset/uppercase, summary.
- `audio_summary`: voiceover, music BPM, music style, SFX count, background
  audio and level.
- `metadata`: model, generated time, transcript language/segments, notes.

### API (Phase 4 additions)

All routes need `Authorization: Bearer <Supabase access token>`.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/references/uploads` | Create a reference row and a signed upload target. Validates MP4/MOV/WebM/MKV/M4V, size and extension |
| POST | `/api/v1/references/{id}/complete` | Confirm the upload; marks the reference uploaded and ready to analyze |
| POST | `/api/v1/references/{id}/analyze` | Queue `analyze_reference`; sets status `pending`. 503 `ai_not_configured` / `storage_not_configured` |
| GET | `/api/v1/references` | List own references (`project_id`, `limit`, `offset`) with latest blueprint brief |
| GET | `/api/v1/references/{id}` | Read one reference with latest job |
| DELETE | `/api/v1/references/{id}` | Delete the reference, blueprint versions, stored files and open job |
| GET | `/api/v1/references/{id}/blueprint` | Latest blueprint, or a specific `?version=`; 404 `blueprint_not_ready` |
| PATCH | `/api/v1/blueprints/{id}` | Rename a blueprint or toggle `is_template` |
| GET | `/api/v1/references/{id}/thumbnail` | 307 redirect to signed thumbnail URL |
| GET | `/api/v1/references/{id}/proxy` | 307 redirect to signed preview MP4 URL |

### Frontend

- `frontend/src/app/(app)/references/page.tsx` - server page for the active
  project: loads references, feature status and the selected reference.
- `frontend/src/components/references/references-view.tsx` - References page:
  upload drop zone, upload queue with progress, reference cards (thumbnail,
  title, duration, orientation, blueprint version, status badge, Preview,
  Analyze / Analyze again, Delete with confirm), polling while jobs run, and
  the blueprint side panel.
- `frontend/src/components/references/blueprint-panel.tsx` - blueprint view:
  name edit with Save, version badge, summary structure chips, canvas/pacing/
  structure/captions/voice/music stat tiles, clickable colored timeline, shot
  list with expandable details (framing, camera, transitions, audio, transcript,
  on-screen text, replacement requirement, measured facts), Expand/Collapse all.
- `frontend/src/lib/actions/references.ts` - typed server actions with zod
  validation.
- `frontend/src/lib/api/types.ts` - typed contracts for references, blueprints,
  jobs and uploads.
- `frontend/src/app/api/references/[id]/proxy/route.ts` and
  `.../thumbnail/route.ts` - authenticated media proxies for the browser.
- `frontend/src/components/shell/app-shell.tsx` - **References** link in the
  Pre-production section after Repurpose.

## Configuration

Phase 4 uses the existing Phase 2/3 setup (`SUPABASE_SECRET_KEY`,
`FFMPEG_BINARY`, `FFPROBE_BINARY`, transcription, `GEMINI_API_KEY`) plus five
optional settings:

| Variable | Default | Purpose |
| --- | --- | --- |
| `REFERENCE_MAX_SECONDS` | `900` | Longest reference video accepted for analysis |
| `REFERENCE_MAX_SEGMENTS` | `80` | Maximum shots kept in one blueprint; extra cuts merge into the last segment |
| `REFERENCE_MAX_AI_FRAMES` | `16` | Maximum still frames sent to Gemini vision in one run |
| `REFERENCE_CUT_THRESHOLD` | `27` | PySceneDetect content threshold |
| `REFERENCE_MIN_CUT_SECONDS` | `0.35` | Shortest shot the cut detector accepts |

`GEMINI_API_KEY` is required for analysis: without it the route returns 503
`ai_not_configured` and the page shows a clear notice.

## Verification

Run in this workspace on 2026-12-16 against hosted Supabase project
`ai-content-engine` (region `us-east-2`), local backend on :8000, local worker
and static FFmpeg 7.0.2.

| Check | Result |
| --- | --- |
| Backend tests (`TEST_DATABASE_URL` local Postgres, migrations 0001-0004) | 46 passed (4 new in `tests/test_references.py`: merge/pacing/aspect unit test, audio onsets/tempo test, API validation test, full FFmpeg + OpenCV + PySceneDetect + fake transcription + fake Gemini flow including re-analyze v2, rename, 307 media redirects, delete cascade and storage cleanup) |
| Frontend `npx tsc --noEmit` | passed |
| Frontend `npx eslint src` | passed |
| Frontend `npm run build` | passed, `/references`, `/api/references/[id]/proxy`, `/api/references/[id]/thumbnail` routes built |
| Live pipeline (real Gemini vision, hosted storage/DB) | Temporary account + project, 12 s portrait 540x960 test reference with four 3 s shots, four burned-in text overlays and real speech. Upload complete set status `pending`; `analyze_reference` job succeeded in 9.3 s; reference `ready` with 4 segments at 0-3, 3-6, 6-9, 9-12 s, 4 frames sent, 2 transcript segments, 15 cuts/min, median cut 3.0 s, opening cut 3.0 s. Gemini read all four on-screen texts with roles (`STOP DOING THIS` hook yellow `#FFFF00` at 0.5/0.85, `HERE IS WHY` emphasis white `#FFFFFF` at 0.5/0.15, `SAVE FIRST` emphasis white `#FFFFFF`, `FOLLOW FOR MORE` cta `#80FFB3`), each clamped to its shot range; measured palette hex per shot (red, blue, green, purple), static camera 0%, faces 0; transcript real speech; audio summary voiceover true, background true at -40.1 dB, SFX 0, BPM null (no clear beat in speech); metadata includes model, probe, cuts, transcript language and notes. Thumbnail and proxy returned 307; PATCH blueprint renamed and set `is_template=true`; DELETE returned 204; test user, project, reference and stored files cleaned up |
| Browser E2E (Playwright, local next dev + backend + worker + hosted Supabase + real Gemini vision) | 14 steps passed, 0 console errors, 0 failed requests: signup, create project, open References from the sidebar, upload 12 s video (Ready to analyze), Analyze from the UI with progress, blueprint appeared with timeline/pacing/measured facts, Expand all showed all four on-screen texts, Preview dialog loaded 540x960 via `/api/references/{id}/proxy`, rename blueprint through the UI, Analyze again produced v2 while keeping the blueprint visible and the custom name, no horizontal overflow at 390 px, Delete returned to the empty state; test data deleted afterwards |
| Hosted data cleanup | All Phase 4 test users, projects, jobs, references/blueprints and stored objects removed; the owner's account and project `Test` were not changed |

Screenshots: [references-blueprint.png](screenshots/references-blueprint.png),
[references-segments.png](screenshots/references-segments.png),
[references-preview.png](screenshots/references-preview.png),
[references-mobile.png](screenshots/references-mobile.png).

Automated tests use fake transcription and a fake Gemini response with local
Postgres and FFmpeg; the live check above used the real Gemini key from project
secrets. Two UI issues were found by the E2E run and fixed: the blueprint panel
heading kept the old name after rename until reload (now uses local display
state), and a new blueprint version reset a custom name to the Gemini topic (the
worker now keeps the latest blueprint name).

## Limits

- **Gemini required**: roles, on-screen text, captions style, music style and
  replacement queries come from Gemini vision. Without `GEMINI_API_KEY` the API
  returns `ai_not_configured`; there is no local fallback model.
- **Hard cuts only**: shot boundaries come from PySceneDetect content
  detection. Dissolves, wipes and fast flashes may not split; fades are not
  classified. Every transition is reported as `cut`.
- **No SFX classifier**: `audio_summary.sfx_count` is always `0`. Spectral-flux
  onsets and beat markers are measured, but classifying them as effects is not
  implemented.
- **Tempo can be missing**: `music_bpm` is `null` when the audio has no clear
  periodic beat (for example plain speech).
- **Face measurement is lightweight**: OpenCV Haar detection on sampled frames.
  Small, turned or dark faces can be missed, giving `subject: "unknown"`; the
  measured framing fields are best-effort, not biometric.
- **On-screen text from sampled frames**: Gemini sees at most
  `REFERENCE_MAX_AI_FRAMES` still frames, one per segment when there are more
  segments than frames. Text visibility is a fraction reported by Gemini and
  converted to seconds clamped to the segment; no OCR engine is used.
- **Length and segment caps**: analysis rejects videos longer than
  `REFERENCE_MAX_SECONDS` (900 s by default). Extra cuts above
  `REFERENCE_MAX_SEGMENTS` merge into the last segment and add a note.
- **No template library yet**: `is_template` can be stored, but matching and
  recreation with your own footage arrives in Phase 5.
- **Environment notes from Phase 2/3 still apply**: Gemini model
  `gemini-3.5-flash-lite`, Supabase Storage (R2 not enabled), Postgres polling
  queue (no Redis), preview hostname temporary, nothing deployed outside this
  workspace.

## Next milestone: Phase 5 - Recreation engine

Match blueprint segments to footage from the library (semantic and visual
search), generate an editing timeline with the Brand Kit, render with FFmpeg,
and let the user preview and adjust the result.
