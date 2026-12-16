# Phase 1 - Foundation

Status: **complete and verified locally and against a hosted Supabase project**.
Phase 2 has not started.

## 1. What Phase 1 delivers

### Frontend (`frontend/`)

- Next.js 16 app router project with React 19, TypeScript, Tailwind CSS 4 and
  shadcn/ui, dark charcoal theme, Geist fonts, Sonner toasts.
- Login page with split brand panel and email/password form (sign in and sign up).
  Shows an honest setup screen when Supabase environment variables are missing.
- Supabase Auth with `@supabase/ssr` (browser, server and `proxy.ts` session
  refresh via `getClaims()`), `/auth/callback` code exchange, sign out.
- Route protection in `src/proxy.ts`: unauthenticated users go to
  `/login?next=/projects`; signed-in users skip `/login`.
- Dashboard shell (`src/components/shell/app-shell.tsx`):
  - Sidebar with PROJECTS, PRE-PRODUCTION (Footage, Research, Saved), PRODUCTION
    (Content), POST-PRODUCTION (Insights), SETTINGS (Brand Kit).
  - Collapsible desktop sidebar (72 px / 272 px) with state in localStorage
    (`ce_sidebar_collapsed`), active-route highlight, active project panel.
  - Mobile drawer with overlay, close button and navigation.
  - Header with project switcher, breadcrumb, API status pill, user menu.
- Projects page: list own projects, create, edit, archive/unarchive, delete
  (confirmation dialog), set active project. The active project id is stored in
  the `ce_active_project` cookie and shown across the shell.
- Module routes exist with an honest "Not built yet - planned for Phase N"
  placeholder and the list of database tables already created for that module:
  `/footage`, `/research`, `/saved`, `/content`, `/insights`, `/brand-kit`.
- Server-only backend client (`src/lib/api/server.ts`) passes the Supabase access
  token to FastAPI. `BACKEND_URL` is never exposed to the browser.
- Typed API contracts in `src/lib/api/types.ts`; server actions in
  `src/lib/actions/projects.ts`.

### Backend (`backend/`)

- FastAPI app factory (`app/main.py`) with lifespan-managed async psycopg pool,
  CORS allowlist, request logging, typed error handlers and OpenAPI docs.
- Settings via `pydantic-settings` (`app/core/config.py`).
- Supabase JWT verification (`app/core/auth.py`):
  - HS256 with `SUPABASE_JWT_SECRET`.
  - RS256/ES256 with JWKS from `SUPABASE_JWKS_URL` or
    `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`.
  - Checks `exp`, `sub`, audience (`authenticated` by default) and issuer when
    Supabase URL is set. Uses `anyio.to_thread` for JWKS network calls.
- Routes under `/api/v1`:
  - `GET /health` - database latency, schema readiness, auth status.
  - `GET /me` - current profile.
  - `GET/POST /projects`, `GET/PATCH/DELETE /projects/{id}` - scoped by user.
- Error envelope `{"error": {"code", "message", "details?"}}`; 503
  `auth_not_configured` / `database_not_configured` instead of crashes.
- Modules are separate: `api/routes`, `core`, `db/pool`, `db/repositories`,
  `schemas`. New modules attach to `app/api/router.py`.

### Database (`supabase/`)

- `supabase/migrations/20261215000001_initial_schema.sql` creates the full
  22-table schema for all phases:
  `profiles`, `projects`, `user_integrations`, `integration_secrets`,
  `processing_jobs`, `footage_folders`, `footage_assets`, `footage_scenes`,
  `transcript_segments`, `footage_embeddings`, `scene_embeddings`,
  `suggested_clips`, `reference_videos`, `edit_blueprints`, `brand_kits`,
  `brand_assets`, `content_items`, `renders`, `creators`, `creator_videos`,
  `saved_items`, `content_performance`.
- Relationships, check constraints, cascade rules, deduplication unique indexes
  (Drive file id, sha256, active job dedupe), 15 `updated_at` triggers.
- pgvector: `footage_embeddings.embedding vector(384)` (MiniLM) and
  `scene_embeddings.embedding vector(512)` (CLIP), both with HNSW cosine indexes.
- Triggers: `auth.users` insert -> `profiles` row.
- RLS enabled on all 22 tables; owner policy `auth.uid() = user_id` on 21 tables;
  `integration_secrets` has RLS on, no policy, no grants for `authenticated`.
- `supabase/local/bootstrap.sql` is a local-only shim for tests (auth schema,
  `auth.uid()`, roles). Never apply it to Supabase.

### Documentation (`docs/`)

- `docs/ARCHITECTURE.md`: technical plan, schema, API surface, background
  workflows, timeline JSON v1.0, blueprint shape, matching, research adapters,
  limitations, simplest implementation path, security, testing.
- This file.

## 2. What is deliberately not implemented

- No video upload, Drive connection, transcription, AI analysis, search, clip
  extraction, reference analysis, matching, FFmpeg rendering, research adapters,
  Brand Kit editing or insights. Module pages say this clearly.
- No Redis worker process yet. The `processing_jobs` table and job dedupe index
  exist; worker code starts in Phase 2.
- No fake integrations or hardcoded AI/video output.
- The Supabase Auth protocol test double used for local browser verification was
  temporary, lived outside the committed tree, and was deleted after testing.

## 3. Environment variables

Frontend (`frontend/.env.local`, see `frontend/.env.example`):

| Variable | Required | Notes |
| --- | --- | --- |
| `NEXT_PUBLIC_SUPABASE_URL` | Yes | Supabase project URL |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Yes | Publishable key; legacy `NEXT_PUBLIC_SUPABASE_ANON_KEY` also accepted |
| `BACKEND_URL` | Yes | FastAPI URL used by Next server code only |

Backend (`backend/.env`, see `backend/.env.example`):

| Variable | Required | Notes |
| --- | --- | --- |
| `DATABASE_URL` | Yes | Postgres connection string (session pooler or direct) |
| `SUPABASE_URL` | Yes* | Project URL; enables issuer check and JWKS derivation |
| `SUPABASE_JWT_SECRET` | Optional | HS256 legacy JWT secret |
| `SUPABASE_JWKS_URL` | Optional | Overrides derived JWKS URL |
| `SUPABASE_JWT_AUDIENCE` | No | Default `authenticated` |
| `CORS_ORIGINS` | No | Comma-separated browser origins |
| `ENVIRONMENT` | No | `development` (default), `test`, `production` |
| `LOG_LEVEL` | No | Default `INFO` |
| `DB_MIN_POOL_SIZE`, `DB_MAX_POOL_SIZE` | No | Defaults 1 and 10 |

\* At least one auth method must be configured (`SUPABASE_JWT_SECRET` or JWKS via
`SUPABASE_URL`/`SUPABASE_JWKS_URL`). Otherwise `/api/v1/health` reports
`degraded` and protected routes return 503 `auth_not_configured`.

## 4. Supabase setup steps (done for the hosted project)

Hosted project: `ai-content-engine`, ref `vgxxapstddlelrvnihpm`, region
`us-east-2`, org `Commis`. Created with the Supabase integration on 2026-12-15.

1. Created the project (status `ACTIVE_HEALTHY`).
2. Applied `supabase/migrations/20261215000001_initial_schema.sql` over the
   session pooler. Checked on the hosted database: 22 tables, RLS on all 22,
   21 owner policies, pgvector 0.8.2, both HNSW indexes, the `auth.users`
   trigger, and `anon` / `authenticated` have no access to
   `integration_secrets`.
3. Project URL and publishable key are in `frontend/.env.local` (gitignored).
4. `DATABASE_URL` uses the IPv4 session pooler
   (`aws-0-us-east-2.pooler.supabase.com:5432`, user
   `postgres.vgxxapstddlelrvnihpm`) because the direct host is IPv6-only in this
   VM. `SUPABASE_URL` is set. The project signs user tokens with an ES256 key,
   so the backend verifies them through JWKS; `SUPABASE_JWT_SECRET` stays empty.
   The database password is only in `backend/.env` (gitignored).
5. Email provider is enabled. "Confirm email" is turned off
   (`mailer_autoconfirm: true`) so the app can be checked without SMTP, which
   Supabase's built-in mailer does not provide for real delivery. Turn it on and
   add SMTP before production.
6. URL Configuration: Site URL `http://localhost:3000`; redirect allow list has
   `http://localhost:3000/auth/callback`,
   `http://127.0.0.1:3000/auth/callback`, the Freebuff preview origin and
   `/auth/callback` patterns. Add the Vercel domain when it exists.
7. Verified: `GET /api/v1/health` returns `"status": "ok"`, database `ok` with
   `schema_ready: true`, auth `configured` with method `jwks`.

## 4b. Google Drive integration

Google Drive is connected in Freebuff (account `googledrive_freck-father`, with
folders such as "Syndicate Videos" and "Casino Habit System"). Phase 1 does not
use Drive: there is no Drive code or UI yet. Phase 2B adds the product's own
OAuth connect flow and folder sync. The Freebuff app connection is for agent
access and is not an OAuth client for end users.

## 5. Running locally

```bash
# Backend
cd backend
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/uvicorn app.main:app --reload --port 8000

# Frontend (second terminal)
cd frontend
npm install
npm run dev
```

## 6. Verification performed

Environment: cloud Linux VM, local PostgreSQL 16.2 with pgvector 0.8.0, Python
3.12, Node 24.

| Check | Result |
| --- | --- |
| Frontend production build (`npm run build`) | Exit 0. Routes: `/`, `/login`, `/auth/callback`, `/projects`, `/footage`, `/research`, `/saved`, `/content`, `/insights`, `/brand-kit`. |
| Frontend lint (`npx eslint src`) | Exit 0, no warnings. |
| Backend tests (`pytest`, 23 tests) | 23 passed. Covers token verification (HS256, claims, JWKS config), health, projects CRUD/validation/isolation, schema tables/RLS/vector dimensions/HNSW, RLS enforcement and `integration_secrets` isolation, profile trigger. |
| Migration applied to fresh local database | 22 tables, RLS on all tables, owner policies on 21, HNSW indexes and triggers created. |
| Backend health with local Postgres | `GET /api/v1/health` returned `status: ok`, database `ok` and `schema_ready: true`, auth `configured` with `hs256`. |
| Browser end-to-end flow (headless Chromium, local Supabase Auth protocol test double) | Passed with 0 console errors and 0 failed requests. Steps below. |
| Frontend without Supabase env | `/login` renders the setup-required screen; no crash. |
| Hosted Supabase schema | 22 tables, RLS on all 22, 21 policies, pgvector 0.8.2, HNSW indexes, trigger, `integration_secrets` blocked for `anon`/`authenticated`. |
| Hosted Supabase backend health | `status: ok`, database `ok`, `schema_ready: true`, auth `configured` (`jwks`, ES256 token verification). |
| Hosted Supabase RLS (anon REST) | `GET /rest/v1/projects` with the publishable key returned 401 `permission denied for table projects`. |
| Hosted browser E2E (headless Chromium, real Supabase Auth + FastAPI + Postgres) | 12 steps passed, 0 console errors, 0 failed requests. Steps below. Test users and projects were deleted afterwards (0 rows left). |
| Google Drive, R2, Gemini, Redis workers, FFmpeg | **Not verified** - not part of Phase 1 and not configured. |

Browser flow verified end to end:

1. Unauthenticated `/projects` redirects to `/login?next=%2Fprojects`.
2. Sign in with email and password -> session cookie -> `/projects`; header shows
   API online, user email, and no active project.
3. Create "Launch Videos" and "Q2 Shorts"; cards and header switcher update.
4. Switch active project from the header switcher; header, sidebar and project
   card badge all show "Q2 Shorts".
5. Collapse sidebar; width 272 -> 72; after reload it stays 72 (localStorage).
6. Expand sidebar; open Footage placeholder via sidebar; header breadcrumb shows
   Footage with the active project.
7. Edit "Launch Videos" -> "Launch Videos 2027"; archive "Q2 Shorts"; delete
   active "Launch Videos 2027"; remaining project becomes active automatically.
8. Mobile viewport (390x844): desktop sidebar hidden; drawer opens; navigate to
   Research; drawer closes.
9. Sign out -> `/login`; `/projects` then redirects to login again.

Hosted flow verified in the browser:

1. Unauthenticated `/projects` redirects to `/login?next=%2Fprojects`.
2. Login form renders (no setup screen) with hosted Supabase config.
3. Create account with a new email and password -> session cookie -> `/projects`.
4. Header shows API online and the signed-in email; empty state shown.
5. Create "Launch Videos" and "Q2 Shorts"; both appear as cards.
6. Switch the active project from the header switcher; header and reload keep it.
7. Open the Footage placeholder; header breadcrumb shows the active project.
8. Sign out -> `/login`; `/projects` then redirects to login again.
9. Sign in again with the same account; both projects load from hosted Supabase.
10. Delete both projects -> empty state.

The backend log had no 4xx or 5xx responses during this run. The profile trigger
created a profile row for each new user, and cleanup removed the cascaded rows.

Screens:

- [Login](screenshots/login.png) (local run; same UI)
- [Projects dashboard](screenshots/hosted-projects.png) (hosted Supabase run)
- [Footage placeholder](screenshots/hosted-footage-placeholder.png) (hosted Supabase run)
- [Local projects dashboard](screenshots/projects.png)
- [Mobile navigation](screenshots/mobile-nav.png)

Issues found and fixed during verification:

- Hydration race in the first browser run (form submitted natively before React
  hydrated). Fixed by waiting for hydration in the test; no app bug.
- Project card active badge did not follow a header project switch until reload.
  `ProjectsView` now derives the active id from the server-resolved prop and
  refreshes after server actions.
- Next.js dev indicator overlapped the bottom-left sidebar toggle. Disabled with
  `devIndicators: false` in `next.config.ts`.

## 7. Known notes

- In this workspace both servers run with the hosted env files: backend on
  `:8000` started from `backend/` (so `backend/.env` loads) and Next dev on
  `:3000` started from `frontend/` (so `.env.local` loads). `next.config.ts`
  lists the Freebuff preview hosts in `allowedDevOrigins`.
- `mailer_autoconfirm` is on for the hosted project. This lets anyone sign up
  without email confirmation. Turn it off and configure SMTP before production.
- The backend test suite needs a PostgreSQL database with the migration applied
  (`TEST_DATABASE_URL`). For plain local Postgres, apply
  `supabase/local/bootstrap.sql` first, then the migration. This is test-only.
- `StarletteDeprecationWarning` appears for `httpx` in the test client; tests
  pass. No action needed for Phase 1.
- `frontend/src/lib/api/types.ts` is maintained by hand alongside Pydantic
  schemas. Update both when a contract changes.
- The projects page is the only working module. All other navigation routes are
  honest placeholders.

## 8. Next milestone: Phase 2 - Footage Library

Goal: ingest real video files and synced Google Drive folders, process them in a
Python worker, and make them searchable.

Proposed slices (implement in order, each tested):

1. **2A - Upload, storage and worker skeleton**
   - Worker entry point, Redis dispatch, job claim/lease/retry, `GET /jobs` API.
   - R2 client (boto3, S3-compatible) and presigned PUT uploads with limits.
   - `POST /projects/{id}/uploads`, complete-upload endpoint, asset record + job.
   - `ingest_footage`: ffprobe metadata, thumbnail, low-resolution H.264 proxy.
   - Footage page: upload dropzone with progress, asset grid, status, preview.
2. **2B - Google Drive sync**
   - OAuth connect flow with encrypted token storage (`integration_secrets`).
   - Folder browser, select folders, initial + incremental sync jobs, dedupe.
   - Google Drive connection UI and sync status.
3. **2C - Enrichment and search**
   - faster-whisper transcription with word timestamps.
   - PySceneDetect scenes + OpenCV keyframes.
   - Gemini structured descriptions, categories and tags.
   - MiniLM asset embeddings and CLIP scene embeddings.
   - `GET /footage/search` with semantic + metadata filters; footage filters UI
     (category, duration, orientation); manual reprocess action.

Acceptance criteria:

- A real MP4 upload becomes `ready` with metadata, thumbnail, proxy and scenes.
- A synced Drive file is ingested once and re-synced without duplicates.
- Transcript segments have word timestamps; embeddings are stored with the right
  dimensions; natural-language search returns ranked footage.
- Failed jobs show status, error and retry option; active duplicate jobs are not
  created.
- Tests cover job claim/retry logic, worker pipeline functions (with fixtures)
  and new API endpoints.

Credentials/services needed before or during Phase 2:

- Hosted Supabase project with the migration applied - done.
- Cloudflare R2 bucket, access key id and secret, account endpoint.
- Redis instance (local Docker or hosted URL).
- FFmpeg installed on the API/worker host (worker only needs it for processing).
- Google Cloud OAuth client (Drive readonly scope) for 2B.
- Gemini API key for 2C.

Phase 2 starts only after approval.
