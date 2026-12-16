# Phase 2 - Footage Library

Phase 2 adds the footage library: direct video uploads, Google Drive folder sync,
video metadata, preview copies, thumbnails, scene cuts, transcription with word
timestamps, optional AI descriptions/tags, semantic search and a full Footage page
in the dashboard.

**Status: complete and verified live** against a hosted Supabase project with a
local FastAPI backend, local worker and local FFmpeg, including Gemini analysis,
Google Drive OAuth, folder browse, folder sync and Drive video import. See
[Limits](#limits) for the remaining environment notes.

## What changed

### Database

Migration `supabase/migrations/20261215000002_phase2_footage.sql`:

- Adds `'supabase'` to the `storage_location` checks on `footage_assets`,
  `footage_scenes` and `renders`, because the hosted project uses Supabase Storage.
- Adds `processing_jobs.run_after` and an index for claiming the next runnable job.

Apply it after the Phase 1 migration:

```bash
psql "$DATABASE_URL" -f supabase/migrations/20261215000002_phase2_footage.sql
```

### Backend

| Area | Files |
| --- | --- |
| Settings | `backend/app/core/config.py` (storage, upload limits, worker, media, Whisper, embeddings, Gemini, Google OAuth, public URLs) |
| Services | `services/storage.py` (Supabase Storage REST adapter), `services/media.py` (ffprobe, validation, proxy, thumbnail, audio, scenes), `services/transcription.py` (faster-whisper), `services/embeddings.py` (fastembed), `services/gemini.py`, `services/google_drive.py` |
| Repositories | `db/repositories/jobs.py`, `footage.py`, `integrations.py` |
| Routes | `api/routes/jobs.py`, `footage.py`, `integrations.py`; health now reports feature status |
| Worker | `app/worker/runner.py`, `handlers.py`, `__main__.py` |
| Tests | `tests/test_jobs.py`, `test_footage_api.py`, `test_worker_pipeline.py`, `test_search.py`, `test_drive.py` |

### Worker pipeline

Run the worker as a separate process:

```bash
cd backend
.venv/bin/pip install -e ".[dev,worker]"
.venv/bin/python -m app.worker          # add --once for one job, --worker-id to name it
```

Jobs are stored in `processing_jobs`. The worker claims one job at a time with
`FOR UPDATE SKIP LOCKED`, renews a lease, records progress and errors, and retries
with backoff (3 attempts by default).

| Job | What it does | Next job |
| --- | --- | --- |
| `ingest_footage` | Downloads the original from storage, validates it with ffprobe, writes metadata (duration, size, fps, orientation), makes a 720p-class proxy MP4 and a JPEG thumbnail, detects scenes (PySceneDetect, falls back to one scene), extracts keyframe thumbnails, checks audio with ffmpeg. Marks the asset `ready`. | `transcribe_footage` (if enabled and audio exists), `analyze_footage` (if Gemini is configured), or `embed_footage` |
| `transcribe_footage` | Extracts 16 kHz mono WAV with ffmpeg, runs faster-whisper with word timestamps, stores `transcript_segments` and `footage_assets.transcript_text`. | `embed_footage` |
| `analyze_footage` | Sends the transcript to Gemini with a JSON schema and stores title, description, category and tags. | `embed_footage` |
| `embed_footage` | Embeds transcript + metadata with `all-MiniLM-L6-v2` (384 dims) and keyframe thumbnails with CLIP `ViT-B-32` (512 dims) into `footage_embeddings`. | - |
| `sync_drive_folder` | Lists videos in a connected Drive folder, skips files already imported (`source_file_id`), downloads new files into storage, creates footage rows and queues `ingest_footage` for each. | - |

A visible clip is `ready` after ingest; transcription and indexing continue in the
background, and the UI keeps polling until the latest job for each clip is done.

### Storage and queue choices

- **Storage: Supabase Storage** (private bucket `content-engine`), accessed through
  `SupabaseStorage` with the server-only secret key. The browser uploads directly to
  a signed URL; thumbnails and proxies are served through short-lived signed URLs
  behind authenticated Next.js route handlers. Cloudflare R2 is not enabled on the
  connected Cloudflare account yet; `StorageService` in `services/storage.py` is
  the interface a future `R2Storage` adapter implements. No large binaries are
  stored in Postgres.
- **Queue: Postgres polling** (1 s interval). Redis is not available in this
  environment. A Redis wake-up channel can be added later without changing the job
  table or handlers.
- **Embeddings: fastembed ONNX** (same models in API and worker, cached on disk via
  `MODELS_CACHE_DIR`). Text and image embeddings live in the same table with their
  model name; search currently ranks text embeddings (transcript, title,
  description, tags, category, filename). Image embeddings are stored for later
  visual search and matching.

### API (Phase 2 additions)

All routes need `Authorization: Bearer <Supabase access token>`.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/projects/{id}/uploads` | Validate file name and size, create asset, return signed upload target |
| POST | `/api/v1/footage/{id}/complete` | Check the stored object exists, queue `ingest_footage` |
| GET | `/api/v1/footage` | List own footage (`project_id`, `status`, `category`, `orientation`, `q`, `limit`, `offset`), with latest job |
| GET | `/api/v1/footage/search` | Semantic search (`q`, `project_id`, `category`, `orientation`, `min_duration`, `max_duration`, `limit`, `offset`); 503 when embeddings are disabled |
| GET/PATCH/DELETE | `/api/v1/footage/{id}` | Read, edit metadata (title, description, category, tags), delete asset + stored files |
| POST | `/api/v1/footage/{id}/reprocess` | Queue ingest again (for example after a failure) |
| GET | `/api/v1/footage/{id}/scenes` | Scene list with time ranges |
| GET | `/api/v1/footage/{id}/transcript` | Transcript text and segments with word timestamps |
| GET | `/api/v1/footage/{id}/thumbnail` | 307 redirect to a 5-minute signed thumbnail URL |
| GET | `/api/v1/footage/{id}/proxy` | 307 redirect to a 5-minute signed preview MP4 URL |
| GET | `/api/v1/jobs` | List own jobs (`status`, `kind`, `project_id`, `entity_type`, `entity_id`) |
| GET | `/api/v1/jobs/{id}` | One job with progress, attempts, error and result |
| POST | `/api/v1/jobs/{id}/retry` | Retry a failed or canceled job |
| POST | `/api/v1/jobs/{id}/cancel` | Cancel a queued job |
| GET | `/api/v1/integrations` | List connected integrations (no secrets returned) |
| GET | `/api/v1/integrations/google-drive/authorize` | Start Drive OAuth (503 unless configured) |
| GET | `/api/v1/integrations/google-drive/callback` | OAuth redirect target; stores encrypted tokens |
| DELETE | `/api/v1/integrations/google-drive` | Disconnect and delete tokens |
| GET | `/api/v1/integrations/google-drive/folders` | Browse Drive folders (`parent_id`, default `root`) |
| GET/POST | `/api/v1/projects/{id}/drive-folders` | List or add Drive folders for a project (add queues sync) |
| POST | `/api/v1/drive-folders/{id}/sync` | Queue sync again; existing files are skipped |
| DELETE | `/api/v1/drive-folders/{id}` | Stop syncing a folder (imported footage is kept) |

`/api/v1/health` now includes `checks.features` with `storage`, `transcription`,
`embeddings`, `ai` and `google_drive` status (`configured`, `not_configured` or
`disabled`) and a message that says which variable is missing.

### Frontend

- `frontend/src/app/(app)/footage/page.tsx` - server page for the active project:
  list, semantic search (falls back to text search when embeddings are off),
  feature status, Drive state and folders.
- `frontend/src/components/footage/footage-view.tsx` - drag-and-drop upload area
  with direct signed PUT and progress, upload list with per-file errors, capability
  bar, search and orientation filter, asset grid with status badge, progress bar,
  thumbnail, metadata, tags, preview dialog (HTML5 video, metadata, transcript,
  scenes), reprocess, retry and delete confirmation. The page refreshes every
  3.5 s while clips are pending, processing, transcribing or indexing.
- `frontend/src/components/footage/drive-panel.tsx` - Drive status, configuration
  guidance, connect/disconnect, folder browser dialog, folder list with sync and
  remove.
- `frontend/src/app/api/footage/[id]/thumbnail/route.ts` and
  `.../proxy/route.ts` - authenticated media routes that follow the backend
  redirect and stream the file; the proxy forwards `Range` for seeking.
- `frontend/src/lib/actions/footage.ts` - typed server actions; all inputs are
  validated with zod.
- `frontend/src/lib/api/types.ts` - typed contracts for jobs, footage, scenes,
  transcript, search, integrations and health features.

## Configuration

Add these to `backend/.env` (never commit this file):

### Required for uploads and processing

| Variable | Purpose |
| --- | --- |
| `SUPABASE_SECRET_KEY` | Server-only Supabase secret key (`sb_secret_...`) for the Storage API |
| `SUPABASE_STORAGE_BUCKET` | Private bucket name, default `content-engine` |
| `FFMPEG_BINARY`, `FFPROBE_BINARY` | FFmpeg and ffprobe executables (for example `/usr/bin/ffmpeg`) |
| `API_PUBLIC_URL` | Public backend URL, default `http://localhost:8000` |
| `FRONTEND_URL` | Frontend URL used after OAuth, default `http://localhost:3000` |
| `MODELS_CACHE_DIR` | Optional model cache folder (Whisper and fastembed download on first use) |

Create the bucket once in Supabase Dashboard -> Storage as a private bucket named
`content-engine`. Upload limits: 2 GB per file (`MAX_UPLOAD_BYTES`), 3600 s per
video (`MAX_VIDEO_SECONDS`), MP4/MOV/WebM/MKV/M4V only.

Worker dependencies (installed by `pip install -e ".[dev,worker]"`):
`faster-whisper`, `scenedetect`, `opencv-python-headless`, `pillow`, `numpy`,
plus `fastembed` from the base dependencies. First transcription downloads the
`WHISPER_MODEL` (default `base.en`) from Hugging Face.

### Optional: AI descriptions and tags (Gemini)

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Google AI Studio API key |
| `GEMINI_MODEL` | Default `gemini-3.5-flash-lite` (verified live; `gemini-2.5-flash` returns HTTP 404 "no longer available to new users" for new keys) |

When the key is set, ingest queues `analyze_footage`; the worker sends the
transcript to Gemini with a JSON schema (`title`, `description`, `category`,
`tags`) and saves the result. Without the key, `analyze_footage` is skipped and
the health check reports `ai: not_configured`.

### Optional: Google Drive sync

1. In Google Cloud Console, enable the Google Drive API and create an OAuth client
   (Web application).
2. Add the redirect URI. For local development use
   `http://localhost:8000/api/v1/integrations/google-drive/callback`. When the
   backend is not reachable from your browser (for example the hosted preview),
   use the frontend callback route instead:
   `<FRONTEND_URL>/api/integrations/google-drive/callback`. The frontend route
   forwards the code and state to the backend, then returns the browser to the
   Footage page. Set `GOOGLE_OAUTH_REDIRECT_URI` and `FRONTEND_URL` to the same
   public frontend URL in that case.
3. Generate a Fernet key: `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
4. Set in `backend/.env`:

| Variable | Purpose |
| --- | --- |
| `GOOGLE_OAUTH_CLIENT_ID` | OAuth client ID |
| `GOOGLE_OAUTH_CLIENT_SECRET` | OAuth client secret |
| `INTEGRATION_ENCRYPTION_KEY` | Fernet key that encrypts stored OAuth tokens |
| `GOOGLE_OAUTH_REDIRECT_URI` | Optional override; derived from `API_PUBLIC_URL` by default. Use `<FRONTEND_URL>/api/integrations/google-drive/callback` when the browser cannot reach the backend directly |

OAuth uses `drive.readonly` and `openid email` scopes. Tokens are encrypted with
Fernet before they are stored in `integration_secrets`; API responses never return
them. Without these values the Drive panel shows the setup guidance and the
endpoints return 503 `drive_not_configured`.

## Verification

Run in this workspace on 2026-12-15 against hosted Supabase project
`ai-content-engine` (region `us-east-2`), local backend on :8000, local worker and
static FFmpeg 7.0.2.

| Check | Result |
| --- | --- |
| Backend tests (`TEST_DATABASE_URL` local Postgres, migration 0002 applied) | 39 passed |
| Frontend `npx tsc --noEmit` | passed |
| Frontend `npx eslint src` | passed |
| Frontend `npm run build` | passed |
| `GET /api/v1/health` | `storage`, `transcription`, `embeddings` and `ai` configured; `google_drive` not configured, with setup hints |
| Live Google Drive OAuth (real Google account) | OAuth consent completed for one account; tokens stored encrypted in `integration_secrets`; `GET /integrations` shows `connected`; the preview-host callback route returns the browser to `/footage` (it uses a relative Location because the preview proxy hides the public origin) |
| Live Google Drive browse and sync | Folder browser returned the account's folders; folder `content engine` synced with 0 videos (empty folder); a temporary project synced folder `Google AI Studio` (11 videos): sync job succeeded, 11 Drive files became footage rows, all 11 downloaded from Drive and finished ingest, transcription succeeded for 11, Gemini analysis and embeddings ran, and `video_generation_0` finished all jobs (`b_roll`, tags `silent / footage / b_roll`, 8 s, 720x1280). The temporary project, its 35 stored objects and its jobs were deleted afterwards; the test user's own project, folder `content engine` and Drive files were not changed |
| Live Gemini analysis (real key, hosted storage) | Direct call returned title, description, category `talking_head`, tags and a scene note. Full pipeline: 4 jobs succeeded (`ingest_footage`, `transcribe_footage`, `analyze_footage`, `embed_footage`) in 14.2 s; asset got category, tags, AI description and scene description; semantic search returned the clip |
| Live API + worker pipeline (real speech clip, hosted storage) | Ingest 4.8 s, full pipeline 9.5 s: metadata 540x960 portrait 11 s; 1 scene with keyframe; transcript 1 segment, 22 words with timestamps; semantic search returned the clip at similarity 0.7008; thumbnail JPEG 35 KB; proxy MP4 194 KB; all three jobs succeeded |
| Live Range requests on proxy | `bytes=0-1023` -> 206 `bytes 0-1023/193774`; `bytes=100000-100999` -> 206 `bytes 100000-100999/193774` |
| Browser E2E (Playwright, local next dev + local backend + worker + hosted Supabase) | 15 steps passed, 0 console errors, 0 failed requests: signup, create project, open Footage, Drive guidance, capability bar, reject `.txt` upload, upload + signed PUT, wait for Ready, thumbnail render, semantic search (73% match), preview video (540x960 via proxy), thumbnail route 200 JPEG, proxy route 200 MP4, delete + empty state, no horizontal overflow at 390 px |
| Test data cleanup | All `phase2-check-*` users, projects and stored objects deleted from the hosted project |

Screenshots: [hosted-footage.png](screenshots/hosted-footage.png),
[footage-search.png](screenshots/footage-search.png),
[footage-preview.png](screenshots/footage-preview.png),
[footage-empty.png](screenshots/footage-empty.png).

Automated tests use an in-memory storage fake, a local Postgres database and the
checked-in speech fixture `backend/tests/fixtures/jfk.flac`. Google Drive tests use
a fake Drive client. The Gemini service also has an automated test with a fake HTTP
transport; the live check above used the real API key from project secrets.

## Limits

- **Google Drive setup for this workspace**: the Google Cloud project has the
  Drive API enabled, `Web client 1` has the preview callback URI
  (`<FRONTEND_URL>/api/integrations/google-drive/callback`) plus the local one, and
  the OAuth consent screen is in Testing mode with the owner's Gmail as a test
  user. Testing-mode refresh tokens expire after 7 days, so Drive may need to be
  reconnected weekly unless the app is set to Internal (Google Workspace) or
  published. The preview hostname is temporary; set `FRONTEND_URL` and
  `GOOGLE_OAUTH_REDIRECT_URI` to the real domain and add its callback URI in
  Google Cloud before deployment. The Freebuff Google Drive connection is an
  app-level connection and is not used by the product.
- **Sync imports direct videos only**: a Drive folder sync imports video files in
  that folder, not files in its subfolders. Empty folders finish with
  `files_seen: 0`.
- **Cloudflare R2 is not implemented**: R2 is not enabled on the connected
  Cloudflare account, so storage uses private Supabase Storage through the
  `StorageService` interface. Add an `R2Storage` adapter later without changing
  routes or handlers.
- **No Redis**: the worker polls Postgres `processing_jobs` every second. Throughput
  is one job per worker at a time; run more worker processes for more parallelism.
- **Proxy streaming through Next.js**: preview MP4s are streamed through a Next.js
  route handler (fine for short-form proxies up to a few MB). For large files or
  production scale, serve signed URLs or R2 range requests directly.
- **Image (CLIP) embeddings are stored but not searched**: semantic search ranks
  text embeddings. Visual similarity and footage matching come in Phase 5.
- **Hosted email confirmation is still off** for this review, and the backend and
  worker run locally in this workspace (not deployed to Vercel or a Python host).

## Next milestone: Phase 3 - Long-form repurposing

Transcription segments are ready for Phase 3: select long-form videos, propose
clips from transcript segments and scene boundaries, extract clips with FFmpeg
into new footage rows (`source_type='clip'`, `parent_footage_id`), and save them
for production.
