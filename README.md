# AI Content Engine

A standalone platform to turn raw footage into finished short-form content.

It will let you upload and sync footage, transcribe and index it, research outlier
videos, analyze a reference edit into a structured blueprint, recreate that
editing structure with your own footage, apply a Brand Kit, and render the result
with FFmpeg. No external video editor is required.

**Status: Phases 1-8 are complete and verified live against a hosted Supabase
project.** Uploads, transcription, scene cuts, Gemini descriptions/tags,
semantic search and Google Drive OAuth + folder sync run end to end. Phase 3
adds long-form clip suggestions (Gemini), FFmpeg clip extraction and the
Repurpose page. Phase 4 adds reference video analysis: hard cuts, measured
framing/motion/palette/audio, Gemini vision reading of on-screen text and shot
roles, and a versioned editing blueprint on the References page. Phase 5 adds
the recreation engine: content drafts from an analyzed reference, text + visual
footage matching per blueprint shot, a standard JSON timeline with manual clip
picks, and FFmpeg preview/final renders on the Content studio. Phase 6 adds
YouTube creator research: synced channels and public metrics, outlier scores
relative to the creator median, video URL import, a Saved collection for
outliers and blueprints, and the saved-blueprint -> content draft and YouTube
reference flows. Phase 7 adds the Brand Kit editor (colors, bundled fonts,
caption style, logo, watermark, intro/outro, default format, editing style)
and the Production Studio (clip trims, volume, cut/fade transitions, caption
text and style edits). The default Brand Kit applies to new content drafts, and
FFmpeg renders burn ASS captions, logo/watermark overlays, fade transitions and
intro/outro videos into preview and final MP4 files. Phase 8 adds the Insights
page: YouTube OAuth publishing, scheduled uploads through the worker,
performance snapshots and sync, comment sync/reply/ignore, and insights by
platform, content, template and hook. YouTube research uses `YOUTUBE_API_KEY`;
YouTube publishing, statistics and comments use the connected YouTube account.
Phase 9 has started: the Content page has a style menu for a chosen video,
backed by a 10-style registry, real reference clips and timeline schema 1.1.
Talking-head cleanup is in place on the Footage page: it proposes pauses,
filler words, repeated starts and silence from word timestamps, lets the user
choose the cuts, fixes the audio (noise reduction, high-pass and loudness
normalization) and saves a new cleaned clip. All 10 named styles now have a
4 s live preview in the Content style menu: Papercut, Skylight, Graphite,
Eclipse, Lightbox, Amethyst, Cortex, HyperFrames, Gym Edits and Vlog Edits.
Music-only styles (Gym Edits, Vlog Edits) need a song the user owns: the app
uploads it, detects the BPM and beat grid with numpy and FFmpeg, then cuts the
preview on the beat. An analyzed reference blueprint also shows a named style
recipe card in the References page, with a link that preselects that style in
the Content menu.

## Stack

| Layer | Technology |
| --- | --- |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4, shadcn/ui (`frontend/`) |
| Backend | Python 3.12, FastAPI, Pydantic v2, psycopg 3 (`backend/`) |
| Database | Supabase PostgreSQL, Supabase Auth, pgvector |
| Storage | Supabase Storage (private bucket, signed URLs); Cloudflare R2 adapter planned |
| Worker | Python worker + FFmpeg, ffprobe, PySceneDetect, OpenCV, faster-whisper, fastembed (ONNX), numpy audio analysis |
| Queue | Postgres `processing_jobs` with `FOR UPDATE SKIP LOCKED` and lease/backoff; Redis wake-up planned |
| AI | fastembed `all-MiniLM-L6-v2` + CLIP (local); Google Gemini for descriptions/tags, clip suggestions and reference analysis (needs key) |
| Integrations | Google Drive OAuth, YouTube OAuth publishing and comments (needs Google OAuth client and YouTube Data API v3) |
| Deployment (planned) | Vercel (frontend), separate Python API + worker host |

## Repository layout

```
frontend/                       Next.js app (dashboard, auth, footage UI, typed API client)
backend/                        FastAPI API + worker
  app/
    api/routes/                 health, me, projects, footage, clips, references, recreation, research, saved, brand, insights, jobs, integrations
    core/                       settings, JWT verification, errors, logging
    db/                         async pool, SQL repositories
    schemas/                    Pydantic API contracts
    services/                   storage, media, transcription, embeddings, gemini, clips, frame_analysis, audio_analysis, references, recreation, brand, studio, research, youtube, youtube_account, google_drive, insights
    worker/                     runner, handlers, CLI entry (python -m app.worker)
  tests/                        auth, health, projects, jobs, footage, clips, references, recreation, brand, research, insights, worker pipeline, search, drive
supabase/
  migrations/                   Phase 1 schema + Phase 2 footage + Phase 3 clips + Phase 4 reference indexes + Phase 5 recreation indexes + Phase 6 research indexes + Phase 7 brand kit + Phase 8 insights
  local/bootstrap.sql           plain-Postgres shim for local tests only (never apply to Supabase)
docs/
  ARCHITECTURE.md               technical plan, schema, API, workers, timeline, limits
  PHASE-1.md                    foundation scope, setup and verification
  PHASE-2.md                    footage library scope, config, verification and limits
  PHASE-3.md                    long-form clip repurposing scope, config, verification and limits
  PHASE-4.md                    reference analysis scope, blueprint format, config, verification and limits
  PHASE-5.md                    recreation engine scope, matching, timeline, render config, verification and limits
  PHASE-6.md                    research scope, YouTube adapter, outlier scoring, saved items, config, verification and limits
  PHASE-7.md                    Brand Kit and Production Studio scope, settings, assets, renderer, config, verification and limits
  PHASE-8.md                    Insights and automation scope, publishing, performance, comments, config, verification and limits
  PLAN-SHORT-FORM.md            Plan after Phase 8: short-form B-roll, word-level captions, Auto Edit, reference styles, resources
  SPIKE-HYPERFRAMES.md          HyperFrames spike: verified setup, render results, limits and Phase 9 renderer decisions
  spikes/hyperframes/           Spike proof: rendered MP4, frame sheet and test composition HTML
  screenshots/                  screens from local and hosted verification
```

## Quick start

### 1. Create a Supabase project and apply the schema

1. Create a project at supabase.com.
2. Run the migrations in order in the SQL Editor (or with
   `psql "$DATABASE_URL" -f <file>`):
   `20261215000001_initial_schema.sql`,
   `20261215000002_phase2_footage.sql`,
   `20261215000003_phase3_clips.sql`,
   `20261216000004_phase4_references.sql`,
   `20261216000005_phase5_recreation.sql`,
   `20261216000006_phase6_research.sql`,
   `20261216000007_phase7_brand_kit.sql`,
   `20261216000008_phase8_insights.sql`.
3. Create a **private** Storage bucket named `content-engine`
   (Storage -> New bucket).
4. Copy the Project URL, publishable key and secret key from the dashboard
   (Settings -> API Keys).
5. Copy the database connection string (Connect -> Session pooler or Direct).
6. In Authentication -> URL Configuration, set the Site URL to `http://localhost:3000`
   and add `http://localhost:3000/auth/callback` (and your Vercel URL with
   `/auth/callback`) to the redirect URLs.

### 2. Configure environment files

```bash
cp frontend/.env.example frontend/.env.local
cp backend/.env.example backend/.env
```

| File | Variable | Purpose |
| --- | --- | --- |
| `frontend/.env.local` | `NEXT_PUBLIC_SUPABASE_URL` | Supabase project URL |
| | `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Publishable (or legacy anon) key |
| | `BACKEND_URL` | FastAPI base URL, e.g. `http://localhost:8000` |
| `backend/.env` | `DATABASE_URL` | Postgres connection string (psycopg) |
| | `SUPABASE_URL`, `SUPABASE_JWT_SECRET` (optional), `SUPABASE_JWKS_URL` (optional) | Auth token verification |
| | `SUPABASE_SECRET_KEY`, `SUPABASE_STORAGE_BUCKET` | Server-only storage access (bucket default `content-engine`) |
| | `FFMPEG_BINARY`, `FFPROBE_BINARY` | FFmpeg and ffprobe executables |
| | `API_PUBLIC_URL`, `FRONTEND_URL` | Public URLs, used for Drive OAuth redirect and callbacks |
| | `MODELS_CACHE_DIR` | Optional cache folder for Whisper and fastembed models |
| | `GEMINI_API_KEY` (optional) | Turns on AI title, description, category and tags, clip suggestions, and reference analysis |
| | `CLIP_MIN_SECONDS`, `CLIP_MAX_SECONDS`, `MAX_SUGGESTED_CLIPS` (optional) | Clip suggestion length limits (defaults 15 s, 90 s, 8 ideas) |
| | `REFERENCE_MAX_SECONDS`, `REFERENCE_MAX_SEGMENTS`, `REFERENCE_MAX_AI_FRAMES`, `REFERENCE_CUT_THRESHOLD`, `REFERENCE_MIN_CUT_SECONDS` (optional) | Reference analysis limits (defaults 900 s, 80 shots, 16 frames, threshold 27, shortest shot 0.35 s) |
| | `MATCH_CANDIDATES`, `MATCH_MIN_SCORE`, `RENDER_MAX_SECONDS`, `RENDER_PREVIEW_MAX_EDGE` (optional) | Recreation limits: saved candidates per shot (8), lowest accepted match score (0.35), render length cap (300 s), preview shorter-side cap (540 px) |
| | `YOUTUBE_API_KEY`, `YOUTUBE_API_BASE_URL` (optional) | Turns on YouTube research (YouTube Data API v3, key sent in `X-Goog-Api-Key` header); base URL override defaults to `https://www.googleapis.com/youtube/v3` |
| | `RESEARCH_MAX_VIDEOS`, `RESEARCH_WINDOW_VIDEOS`, `RESEARCH_WINDOW_DAYS`, `RESEARCH_MIN_VIDEOS` (optional) | Creator sync and outlier limits (defaults 50 fetched, window 30 videos / 90 days, minimum 5 videos with views) |
| | `BRAND_FONTS_DIR`, `BRAND_IMAGE_MAX_BYTES`, `BRAND_VIDEO_MAX_BYTES`, `BRAND_INTRO_MAX_SECONDS` (optional) | Brand Kit limits: bundled font folder for FFmpeg subtitles (default `app/assets/fonts`), logo/watermark size (10 MB), intro/outro size (200 MB), intro/outro trim length (15 s) |
| | `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`, `INTEGRATION_ENCRYPTION_KEY` (optional) | Turns on Google Drive OAuth, folder sync, and YouTube OAuth publishing/comments |
| | `YOUTUBE_UPLOAD_BASE_URL`, `GOOGLE_OAUTH_AUTH_URL`, `GOOGLE_OAUTH_TOKEN_URL`, `GOOGLE_OAUTH_USERINFO_URL`, `COMMENTS_SYNC_MAX_RESULTS` (optional) | Phase 8 endpoint overrides for YouTube upload and Google OAuth (defaults are the official Google URLs) and max comments per video per sync (default 100) |
| | `CORS_ORIGINS`, `ENVIRONMENT`, `LOG_LEVEL` | Runtime mode and log level |

Never put secret keys (`service_role`, Supabase secret key, database password)
in `NEXT_PUBLIC_*` variables. See `backend/.env.example` for all Phase 2 settings
and [docs/PHASE-2.md](docs/PHASE-2.md#configuration) for their meaning.

### 3. Run the backend and worker

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -e ".[dev,worker]"     # omit ",worker" if you only call the API
.venv/bin/uvicorn app.main:app --reload --port 8000
```

In a second terminal, start the worker from `backend/` (it reads `backend/.env`):

```bash
cd backend
.venv/bin/python -m app.worker                # --once for one job, --worker-id to name it
```

Health check: `curl http://localhost:8000/api/v1/health` (includes feature status).
Interactive API docs: http://localhost:8000/docs.

### 4. Run the frontend

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. Without Supabase env values, the login page shows a
setup screen instead of a form.

## Implemented API

All `/api/v1/*` routes except health need `Authorization: Bearer <Supabase access token>`.
Errors use the envelope `{"error": {"code", "message", "details?"}}`.

### Foundation (Phase 1)

| Method | Path | Description |
| --- | --- | --- |
| GET | `/`, `/health` | Service index and liveness |
| GET | `/api/v1/health` | Database, auth and feature status |
| GET | `/api/v1/me` | Current user profile |
| GET/POST | `/api/v1/projects` | List (`status`, `limit`, `offset`) and create |
| GET/PATCH/DELETE | `/api/v1/projects/{id}` | Read, update or delete own project |

### Footage library (Phase 2)

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/projects/{id}/uploads` | Create asset + signed upload target |
| POST | `/api/v1/footage/{id}/complete` | Confirm upload and queue processing |
| GET | `/api/v1/footage` | List footage with metadata, status and latest job |
| GET | `/api/v1/footage/search` | Semantic search with filters |
| GET/PATCH/DELETE | `/api/v1/footage/{id}` | Read, edit metadata or delete clip + files |
| POST | `/api/v1/footage/{id}/reprocess` | Queue processing again |
| GET | `/api/v1/footage/{id}/scenes` | Scenes with time ranges |
| GET | `/api/v1/footage/{id}/transcript` | Transcript text and word-timestamped segments |
| GET | `/api/v1/footage/{id}/thumbnail` | 307 redirect to signed thumbnail URL |
| GET | `/api/v1/footage/{id}/proxy` | 307 redirect to signed preview MP4 URL |
| GET | `/api/v1/jobs`, `/api/v1/jobs/{id}` | List jobs and read one job |
| POST | `/api/v1/jobs/{id}/retry`, `/api/v1/jobs/{id}/cancel` | Retry failed job, cancel queued job |
| GET | `/api/v1/integrations` | List integrations (no secrets) |
| GET | `/api/v1/integrations/google-drive/authorize` | Start Drive OAuth (503 unless configured) |
| GET | `/api/v1/integrations/google-drive/callback` | OAuth redirect target |
| DELETE | `/api/v1/integrations/google-drive` | Disconnect Drive |
| GET | `/api/v1/integrations/google-drive/folders` | Browse Drive folders |
| GET/POST | `/api/v1/projects/{id}/drive-folders` | List or add Drive folders |
| POST | `/api/v1/drive-folders/{id}/sync` | Sync again without duplicates |
| DELETE | `/api/v1/drive-folders/{id}` | Stop syncing a folder |

### Long-form repurposing (Phase 3)

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/footage/{id}/suggest-clips` | Queue Gemini clip suggestions for a ready, transcribed video |
| GET | `/api/v1/suggested-clips` | List suggestions (`project_id`, `source_footage_id`, `status`), with latest clip job |
| POST | `/api/v1/suggested-clips/{id}/approve` | Approve an idea and queue FFmpeg clip extraction into new footage |
| POST | `/api/v1/suggested-clips/{id}/reject` | Reject an unsaved idea |

### Reference analysis (Phase 4)

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/references/uploads` | Create a reference video + signed upload target |
| POST | `/api/v1/references/{id}/complete` | Confirm upload; marks the reference ready to analyze |
| POST | `/api/v1/references/{id}/analyze` | Queue `analyze_reference`; 503 unless Gemini and storage are configured |
| GET | `/api/v1/references` | List references with latest blueprint brief |
| GET/DELETE | `/api/v1/references/{id}` | Read one reference or delete it with blueprints and stored files |
| GET | `/api/v1/references/{id}/blueprint` | Latest blueprint, optionally `?version=N` |
| PATCH | `/api/v1/blueprints/{id}` | Rename a blueprint or toggle `is_template` |
| GET | `/api/v1/references/{id}/thumbnail` | 307 redirect to signed thumbnail URL |
| GET | `/api/v1/references/{id}/proxy` | 307 redirect to signed preview MP4 URL |

### Content recreation (Phase 5)

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/content` | Create a content draft from `project_id` and `reference_video_id` (latest blueprint) |
| GET | `/api/v1/content` | List content items with latest render |
| GET/PATCH/DELETE | `/api/v1/content/{id}` | Read, rename (`title`), apply manual clip picks (`selections`), apply/clear a Brand Kit (`brand_kit_id`), apply Production Studio edits (`timeline_edits`: clip trims/volume/transitions, captions, caption style), or delete content with renders and stored files |
| POST | `/api/v1/content/{id}/match` | Queue `match_footage` for every blueprint shot |
| POST | `/api/v1/content/{id}/render` | Queue `render_video` with `{preview: bool}` |
| GET | `/api/v1/content/{id}/renders` | List renders for a content item |
| POST | `/api/v1/renders/{id}/retry` | Queue a failed render again |
| GET | `/api/v1/renders/{id}/video` | 307 redirect to signed render MP4 URL |
| GET | `/api/v1/renders/{id}/thumbnail` | 307 redirect to signed render thumbnail URL |

### Research and Saved (Phase 6)

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/v1/research/creators` | List tracked creators with latest sync job and video count |
| POST | `/api/v1/research/creators` | Add a YouTube creator by handle, channel URL or search name; queues `sync_creator` (503 unless `YOUTUBE_API_KEY` is set) |
| POST | `/api/v1/research/creators/{id}/sync` | Queue a creator sync again |
| DELETE | `/api/v1/research/creators/{id}` | Delete creator, its videos and saved outlier items |
| GET | `/api/v1/research/videos` | List research videos with outlier labels and saved flag (`sort=outlier\|views\|date`) plus stats |
| POST | `/api/v1/research/videos/import` | Import one public YouTube video by URL |
| POST | `/api/v1/research/videos/{id}/reference` | Save a research video as a YouTube reference link (idempotent; analysis needs an uploaded file) |
| GET | `/api/v1/saved` | List saved items (`project_id`, `item_type`) |
| POST | `/api/v1/saved` | Save an outlier video, blueprint, template, reference or content idea |
| DELETE | `/api/v1/saved/{id}` | Remove a saved item (source stays) |

### Brand Kit and Production Studio (Phase 7)

| Method | Path | Description |
| --- | --- | --- |
| GET/POST | `/api/v1/brand-kits` | List own kits with assets; create a kit (first kit becomes default) |
| GET/PATCH/DELETE | `/api/v1/brand-kits/{id}` | Read, update settings/slots/is_default, or delete kit with assets and stored files |
| GET/POST | `/api/v1/brand-kits/{id}/assets` | List files; create an asset record + signed upload URL (`kind`: logo, watermark, intro, outro) |
| POST | `/api/v1/brand-kits/{id}/assets/{asset_id}/complete` | Confirm upload after storage check |
| DELETE | `/api/v1/brand-kits/{id}/assets/{asset_id}` | Delete asset, stored file and clear kit references |
| GET | `/api/v1/brand-assets/{asset_id}/file` | 307 redirect to a short-lived signed brand asset URL |

`POST /api/v1/content` accepts optional `brand_kit_id` and uses the default kit
when omitted. `PATCH /api/v1/content/{id}` accepts `brand_kit_id` or
`timeline_edits` (`clip_edits`, `captions`, `caption_style`); they cannot be
combined with each other or with `selections`.

### Insights and automation (Phase 8)

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/v1/insights` | Aggregated insights (`project_id`, `platform`) |
| POST | `/api/v1/integrations/{provider}/connect` | Start OAuth for a publishing provider; only `youtube` (501 for others) |
| DELETE | `/api/v1/integrations/youtube` | Disconnect YouTube and delete stored tokens |
| POST | `/api/v1/performance/snapshots` | Record a manual performance snapshot |
| POST | `/api/v1/performance/sync` | Queue `collect_performance` for published YouTube posts |
| POST | `/api/v1/comments/sync` | Queue `sync_comments` for published YouTube posts |
| GET | `/api/v1/comments` | List synced comments (`project_id`, `content_item_id`, `status`) |
| POST | `/api/v1/comments/{id}/reply` | Post a reply to a YouTube comment |
| POST | `/api/v1/comments/{id}/ignore` | Mark a comment ignored |
| POST | `/api/v1/publishing/{provider}/schedule` | Schedule a ready render for publishing; only `youtube` |
| GET | `/api/v1/publishing` | List scheduled, published, failed and canceled posts |
| POST | `/api/v1/publishing/{id}/cancel` | Cancel a scheduled post |

YouTube publishing uses the Google OAuth client. Enable YouTube Data API v3
and add the scopes `youtube.upload`, `youtube.force-ssl` and `youtube.readonly`.
The OAuth callback stays `/api/v1/integrations/google-drive/callback`; the
signed state stores the provider. Instagram and TikTok publishing return 501;
use manual performance snapshots for those platforms.

### Named styles (Phase 9)

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/v1/styles` | List the 10 named styles with family, engine, real reference clip info and preview contract |
| GET | `/api/v1/styles/{id}/preview` | Stream the style's reference clip (auth, range supported; 404 when the kit has no clip) |
| GET | `/api/v1/styles/{id}/poster` | Poster frame for a style card |
| POST | `/api/v1/styles/{id}/previews` | Queue or regenerate a 4 s live preview on a ready footage clip with word timestamps; Gym Edits and Vlog Edits need `song_id` and optional `options` (`word` / `title` / `place`) |
| GET | `/api/v1/style-previews/{preview_id}` | Preview status, progress, dimensions, plan and error |
| GET | `/api/v1/style-previews/{preview_id}/video` | Redirect to a short-lived signed MP4 URL when the preview is ready |
| POST | `/api/v1/styles/{id}/edits` | Queue a full-length style edit on a ready clip; talking-head styles need word timestamps, Gym Edits and Vlog Edits need `song_id`, and an optional `song_id` on a talking-head style adds a ducked music bed; `cut_dead_space` defaults true and `options` match previews |
| GET | `/api/v1/style-edits?project_id=` | List recent full-length style edits for a project |
| GET | `/api/v1/style-edits/{edit_id}` | Full edit status, progress, dimensions, plan and error |
| GET | `/api/v1/style-edits/{edit_id}/video` | Redirect to a short-lived signed MP4 URL when the full edit is ready |
| POST | `/api/v1/style-songs` | Start a song upload (presigned PUT target for MP3, WAV, M4A, AAC, OGG or FLAC, up to 60 MB) |
| POST | `/api/v1/style-songs/{song_id}/complete` | Check the uploaded song, analyze BPM, beats and downbeats, mark it ready |
| GET | `/api/v1/style-songs/{song_id}` | Song status, duration, BPM and beat grid |
| GET | `/api/v1/edit-blueprints/{blueprint_id}/style-recipe` | Pick the closest named style from the measured blueprint, with reasons, measured params and alternates |

Previews run in the worker job `render_style_preview`, which dispatches to a
per-style engine module (`style_<id>.py`) or the Graphite adapter. All engines
read their templates and assets from `style-kit/` (never from `~/.claude` or
`~/.gym-edits`). Papercut, Skylight, Graphite, Eclipse, Lightbox, Amethyst and
HyperFrames use the shared HyperFrames renderer (version `0.10.46` by default);
Cortex, Gym Edits and Vlog Edits render with FFmpeg and OpenCV/PIL. The worker
needs Node.js with `npx` and Chromium for the HyperFrames styles and FFmpeg for
all styles. Optional settings: `HYPERFRAMES_BINARY` (use a local CLI instead of
`npx`), `HYPERFRAMES_VERSION`, `HYPERFRAMES_BROWSER_PATH`,
`HYPERFRAMES_LIBRARY_PATH` and `HYPERFRAMES_FONTCONFIG_FILE`. If they are unset,
the renderer checks common local paths such as `/tmp/chromium`,
`/tmp/hf-chrome/libs/lib` and `/tmp/fonts/fonts.conf`. A failure shows a clear
error in the style menu.

The preview engines are a v1: no ML person matte (they use CSS masks or
full-frame flashes), landscape and square clips letterbox the vertical kit
layouts (HyperFrames is responsive), and Cortex, Eclipse and Lightbox use
simplified card scenes. Song beat detection needs FFmpeg; the song migration
is `20261217000010_phase9_style_songs.sql`. The full-edit migration is
`20261217000011_phase9_style_edits.sql`.

Full-length edits run in the worker job `render_style_edit` and save to
`style_edits` (migration `20261217000011_phase9_style_edits.sql`). For a
talking-head style, the worker builds enabled cleanup cuts from word timestamps
(stutters, filler, pauses), cuts and fixes the audio with FFmpeg, remaps the
remaining words onto the cleaned timeline, then renders the whole clip with the
style engine in full mode (`full=True`). Papercut cycles talk/paper/grid shots,
Skylight alternates aroll/chart scenes, Eclipse cycles poster/face scenes,
Lightbox repeats its spotlight scene between face beats, Amethyst repeats its
poster scenes, HyperFrames adds a new card every ~2.5 s, Graphite covers the
clip with its talk/card plan, and Cortex keeps its opening card plus captions to
the end. The edit canvas is 1080x1920 for portrait, 1920x1080 for landscape and
1080x1080 for square clips. If a song is chosen for a talking-head edit, the
worker loops it from a downbeat and mixes it under the voice with a sidechain
compressor. Gym Edits and Vlog Edits render the clip cut on the song's beat for
the full length (the shorter of the clip and the song). Full edits are capped at
90 seconds (`STYLE_EDIT_MAX_SECONDS`). The Content style menu shows a
**Full-length edit** card with the cut-dead-space toggle, optional music bed,
progress, a video player, an MP4 download and the recent full edits for the
project. Web B-roll fetching and generated animations are not used; full edits
reuse the kit's own textures, type and objects.

### Talking-head cleanup (Phase 9)

| Method | Path | Description |
| --- | --- | --- |
| POST | `/api/v1/footage/{id}/cleanup/plan` | Build a deterministic cleanup plan from transcript word timestamps (pauses over 0.35 s, fillers, repeated starts, leading/trailing silence) with default audio fixes |
| POST | `/api/v1/footage/{id}/cleanup` | Apply only the user-approved cuts and audio fixes; queues `cleanup_footage`, creates a new `(clean)` child clip and ingests it |

The Footage preview dialog shows the plan with a checkbox for each cut and
toggles for noise reduction, low-rumble high-pass and loudness normalization
(-14 LUFS). The cleaned output keeps its own proxy, thumbnail, transcript and
search index. The original footage is not changed.

The timeline accepts `schema_version 1.1`, which adds a required `style` block
(`id`, `family`, optional `engine`, `params`). `schema_version 1.0` timelines
stay valid. The style menu is on the Content page. Select any of the 10 styles,
choose a ready video, click **Preview on my video**, and the menu shows the
render progress, then the real 4 s preview with playback controls. For Gym Edits
and Vlog Edits, add a song you own first (the menu shows the filename, BPM, beat
count and duration), and optionally set the big word or title and place name.
The References page shows a **Named style recipe** card for an analyzed
blueprint; **Open in style menu** goes to `/content?style=<id>` and preselects
that style. Deleting a footage clip also removes its stored style previews and
full edits. Full-length style edits are built (v1). The full beat editor
(manual BPM and beat edits), web B-roll generation and a full-length reference
render that applies measured params are not built yet.

The dashboard serves footage, reference and render thumbnails and previews through
authenticated Next.js routes: `GET /api/footage/{id}/thumbnail`,
`GET /api/footage/{id}/proxy`, `GET /api/references/{id}/thumbnail`,
`GET /api/references/{id}/proxy`, `GET /api/renders/{id}/video`,
`GET /api/renders/{id}/thumbnail`, `GET /api/brand-assets/{id}`,
`GET /api/style-previews/{previewId}/video` and
`GET /api/style-edits/{editId}/video`.
Research thumbnails and avatars load from public YouTube image URLs.

## Checks

```bash
# Frontend
cd frontend && npx tsc --noEmit && npx eslint src && npm run build

# Backend (needs a Postgres database with all migrations applied)
cd backend
TEST_DATABASE_URL="postgresql://postgres:<password>@<host>:5432/postgres" \
  .venv/bin/python -m pytest -q
```

Last results in this workspace: backend 140 passed and 6 skipped (146 tests
collected; skipped tests need live-render flags or external services); frontend
typecheck, lint and production build passed; live API + worker pipeline and
browser E2E passed against the hosted Supabase project (including real Gemini
clip suggestions and vision reference analysis, FFmpeg clip extraction,
blueprint versioning and rename, Phase 9 talking-head cleanup plan review and
cleaned-clip render, real 4 s live previews for all 10 styles through the live
API + worker (540x960, 4.0 s each, video + audio), song upload + beat detection
(120 BPM, 24 beats) and Gym Edits / Vlog Edits previews, full-length style
edits for all 10 styles through the live API + worker (1080x1920; talking-head
edits 8.03 s after cutting 2 dead-space sections and remapping words, with a
ducked music bed where a song was given; Gym Edits and Vlog Edits 10.0 s cut on
the beat; all with video + audio), browser check of the style menu (all 10
cards built, Gym Edits song gate, song upload from the UI, Gym Edits and
Papercut live previews with no console errors, full-edit card rendering a
Papercut edit in the browser at 1080x1920, playback, MP4 download and recent
edits list), and the blueprint Named style recipe card with
`/content?style=gym-edits` preselection), Phase 5
footage matching with real embeddings and FFmpeg preview/final renders,
Phase 6 research/saved flows against a local YouTube-API-compatible mock
server, Phase 7 Brand Kit uploads, studio edits and branded renders with
burned captions, logo/watermark overlays, fade transitions and intro/outro, and
Phase 8 YouTube OAuth publishing, performance sync/manual snapshots, comments
sync/reply/ignore and insights against a local YouTube-compatible server).
Details are in [docs/PHASE-8.md](docs/PHASE-8.md#verification).

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - phased plan, database schema, API
  architecture, background workflows, editing timeline JSON, limitations and the
  simplest implementation choices.
- [docs/PHASE-1.md](docs/PHASE-1.md) - Phase 1 scope, setup, verification results.
- [docs/PHASE-2.md](docs/PHASE-2.md) - Phase 2 scope, worker pipeline, storage/queue
  choices, configuration, verification results and limits.
- [docs/PHASE-3.md](docs/PHASE-3.md) - Phase 3 long-form repurposing scope,
  clip jobs, configuration, verification results and limits.
- [docs/PHASE-4.md](docs/PHASE-4.md) - Phase 4 reference analysis scope, worker
  pipeline, blueprint document, configuration, verification results and limits.
- [docs/PHASE-5.md](docs/PHASE-5.md) - Phase 5 recreation engine scope, matching,
  timeline builder, render pipeline, API, configuration, verification results and limits.
- [docs/PHASE-6.md](docs/PHASE-6.md) - Phase 6 research scope, YouTube adapter,
  outlier scoring, saved items, API, configuration, verification results and limits.
- [docs/PHASE-7.md](docs/PHASE-7.md) - Phase 7 Brand Kit and Production Studio
  scope, settings sections, assets, renderer, API, configuration, verification
  results and limits.
- [docs/PHASE-8.md](docs/PHASE-8.md) - Phase 8 Insights and automation scope,
  YouTube OAuth publishing, performance tracking, comments, insights
  aggregation, API, configuration, verification results and limits.
- [docs/SPIKE-HYPERFRAMES.md](docs/SPIKE-HYPERFRAMES.md) - HyperFrames spike on
  this VM: setup, render results, limits and Phase 9 renderer decisions.

## Phase roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| 1 | Foundation: init, dashboard, navigation, schema, auth, backend architecture | Complete (hosted + local verification) |
| 2 | Footage Library: uploads, Drive sync, metadata, transcription, categorization, search | Complete (hosted + local verification, including live Gemini and Drive sync) |
| 3 | Long-form repurposing: transcription, segments, clip extraction, saving clips | Complete (hosted + local verification, including live Gemini and browser E2E) |
| 4 | Reference analysis: frames, cuts, captions, structured editing blueprint | Complete (hosted + local verification, including real Gemini vision and browser E2E) |
| 5 | Recreation engine: footage matching, timeline generation, FFmpeg rendering, preview (Brand Kit styling moves to Phase 7) | Complete (hosted + local verification, including real embeddings, FFmpeg renders and browser E2E) |
| 6 | Research: YouTube, creator tracking, outliers, saved references, recreate flow | Complete (hosted + local verification with a local YouTube API-compatible mock; real YouTube needs `YOUTUBE_API_KEY`) |
| 7 | Production Studio and Brand Kit: timeline edits, captions, transitions, brand overlays, export | Complete (hosted + local verification, including real storage uploads, studio edits, FFmpeg branded renders and browser E2E) |
| 8 | Insights and automation: performance tracking, publishing, comments | Complete (hosted + local verification; real YouTube connect, upload, performance sync, comments and reply verified on the owner's channel) |

## Current verification limits

Phase 2 is verified against the hosted Supabase project `ai-content-engine`
(region `us-east-2`) with a local backend, local worker and local FFmpeg: uploads
to private Supabase Storage, ingest, proxy/thumbnail generation, scene detection,
faster-whisper transcription, Gemini descriptions/tags, fastembed indexing,
semantic search, preview streaming with Range, reprocess/delete, the Footage UI,
Google Drive OAuth, folder browse and folder sync with real Drive videos (11-file
folder imported and processed in a temporary project, then cleaned up). Email
confirmation is still turned off for this review; turn it on and configure SMTP
before production.

Remaining environment notes: Google Drive runs through the preview callback route
with the OAuth app in Testing mode (refresh tokens expire after 7 days unless the
app is Internal or published); the preview hostname is temporary and must be
replaced by the real domain for deployment. Cloudflare R2 is not enabled on the
connected account, so Supabase Storage is the active adapter; Redis is not
available, so the worker polls Postgres; nothing is deployed outside this workspace
yet. See [docs/PHASE-2.md](docs/PHASE-2.md#limits) for details.

Phase 4 is verified with the same hosted project and a local worker: a 12 s
portrait test reference with four shots, burned-in text and speech was uploaded,
analyzed in 9.3 s with real Gemini vision (all four on-screen texts read with
colors, positions and roles), re-analyzed to blueprint v2, renamed, previewed and
deleted through the browser UI. Analysis needs a Gemini key; cut detection uses
hard cuts only, SFX classification is not implemented (`sfx_count` stays 0), and
face framing is best-effort Haar detection. See
[docs/PHASE-4.md](docs/PHASE-4.md#limits) for details.

Phase 5 is verified with the same hosted project and a local worker: a 12 s
reference blueprint was matched against four uploaded own clips; all 4 shots
matched with real MiniLM + CLIP embeddings, a manual clip swap rebuilt the
timeline, a preview render produced 540×960 in 3.9 s and a final render produced
1080×1920 in 7.7 s with clip audio, and the Content studio E2E passed with zero
console or request errors. Phase 5 renders did not apply Brand Kit, captions,
overlays or music; Phase 7 now applies the Brand Kit, captions, overlays, fade
transitions and intro/outro in renders. Background music is still not
implemented, and the visual lane uses a reference frame because the CLIP text
model is not installed. See [docs/PHASE-5.md](docs/PHASE-5.md#limits) for
details.

Phase 6 is verified with the same hosted project and a local worker: creator
sync, outlier scoring, video URL import, saved items, external YouTube
references and the saved-blueprint to content draft flow ran end to end, and the
Research/Saved browser E2E passed 14 steps with zero console or request errors.
The YouTube Data API client was verified against a local server that implements
the same endpoints, header auth and payloads. `YOUTUBE_API_KEY` is now set in
`backend/.env` (from Freebuff secrets) and a live `videos.list` probe returned
HTTP 200; the full creator research flow has not been re-run live. Instagram
and TikTok discovery stay unsupported, and research videos are link-only
because YouTube does not provide downloads. See
[docs/PHASE-6.md](docs/PHASE-6.md#limits) for details.

Phase 7 is verified with the same hosted project and a local worker: a default
Brand Kit with uploaded logo, watermark, intro and outro was auto-applied to a
new content draft, 4 of 4 shots matched, studio trims/captions/style edits saved
(duration 12.0 s -> 10.4 s), and a preview render produced 540x960 in 12.6 s
with 2 burned captions, 2 overlays, a 1.2 s intro and a 1.0 s outro; the brand
frame showed the logo, watermark and highlighted caption. The Brand Kit and
Studio E2E passed 13 steps with zero console or request errors. Captions use
only the bundled DejaVu fonts, `word_highlight` colors the first word of each
segment, fade transitions are dip-to-black, captions come only from blueprint
on-screen text plus studio edits, and music/SFX tracks are not implemented. See
[docs/PHASE-7.md](docs/PHASE-7.md#limits) for details.

Phase 8 is verified with the same hosted project and a local worker: YouTube
OAuth connect and callback stored encrypted tokens, a publish job uploaded a
real 14,451-byte render, performance sync and a manual Instagram snapshot gave
a 1.9K-view breakdown across 3 snapshots, comments sync stored 2 comments with
one reply posted and one ignored, and a newer snapshot replaced the older one
in insights. The Insights browser E2E saved a manual snapshot (totals updated to
1.8K views, 4 snapshots), clicked Publish now (worker uploaded a second video)
and found no horizontal overflow at 1280 px or 390 px with 0 console errors.
The real YouTube flow was then verified on 2026-12-16 with `YOUTUBE_API_KEY` and
the owner's connected channel `UClT_78n4vzHS_foTnAWMMYA`: the worker uploaded a
temporary unlisted video, performance sync stored `source=youtube` snapshots,
comments sync stored 2 real test comments, one reply was posted and verified,
and one comment was marked ignored. Cleanup deleted the test video, comments,
storage object and rows; owner data stayed intact. Instagram and TikTok
publishing return 501; manual snapshots cover them. See
[docs/PHASE-8.md](docs/PHASE-8.md#limits) for details.
