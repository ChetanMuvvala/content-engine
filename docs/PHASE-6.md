# Phase 6 - Research and Saved

Phase 6 adds YouTube creator research. Add a creator by handle, channel URL or
search name, or import one public video link. A background job syncs the
channel and stores public metrics. Each video gets an outlier score relative to
the creator's median views. Save outlier videos, blueprints, references and
ideas in one **Saved** collection, then send them back into the pipeline.

**Status: complete and verified** against the hosted Supabase project with a
local API and worker. The YouTube Data API client was verified against a local
YouTube-API-compatible mock server (HTTP, not a fake Python stub) because no
`YOUTUBE_API_KEY` exists in this workspace. Set `YOUTUBE_API_KEY` in
`backend/.env` (or Freebuff secrets) to sync real YouTube channels. See
[Limits](#limits).

## What changed

### Database

Migration `supabase/migrations/20261216000006_phase6_research.sql` uses tables
from the Phase 1 schema and adds:

- `creators_project_idx` for per-project creator lists.
- `creator_videos_user_published_idx` for date ordering.
- `saved_items_project_idx` for the saved collection.
- `saved_items_unique_video_idx`, `saved_items_unique_blueprint_idx` and
  `saved_items_unique_reference_idx` so the same target is saved once per type.

Apply it after the Phase 5 migration:

```bash
psql "$DATABASE_URL" -f supabase/migrations/20261216000006_phase6_research.sql
```

### Backend

| Area | Files |
| --- | --- |
| Settings | `backend/app/core/config.py` (Phase 6 limits, version `0.6.0`), health feature `youtube` |
| Services | `services/youtube.py` (YouTube Data API v3 adapter), `services/research.py` (URL parsing, ISO durations, outlier scoring, labels) |
| Contracts | `schemas/research.py`, `schemas/saved.py` |
| Repositories | `db/repositories/research.py`, `db/repositories/saved.py` |
| Routes | `api/routes/research.py`, `api/routes/saved.py` |
| Worker | `app/worker/handlers.py` (`handle_sync_creator`), `app/worker/runner.py` (marks creator `status='error'` and saves `sync_error` on final failure) |
| Tests | `tests/test_research.py` |

### YouTube adapter

`services/youtube.py` calls YouTube Data API v3 with an API key. The key is sent
in the `X-Goog-Api-Key` header, not in the URL, so it never appears in request
logs. Supported calls:

- `channels.list` by channel id or `forHandle`, and `search.list` with
  `type=channel` as a fallback for names, `/c/` and `/user/` links.
- `playlistItems.list` on the channel uploads playlist to list video ids.
- `videos.list` for titles, descriptions, thumbnails, publish dates, ISO 8601
  durations and public statistics (views, likes, comments).
- `get_video` parses `watch?v=`, `youtu.be/`, `/shorts/`, `/embed/`, `/live/`
  links or a raw video id.

Errors are typed: missing configuration, invalid key, quota exceeded, not found,
bad request and retryable upstream failures. Network and 5xx failures retry
with the worker backoff; quota, key and not-found errors fail at once and mark
the creator with a clear message. No video files are downloaded.

### Outlier scoring

Pure code in `services/research.py`, computed after every creator sync:

- **Window**: the newest `RESEARCH_WINDOW_VIDEOS` (30) uploads published within
  `RESEARCH_WINDOW_DAYS` (90) days before the creator's latest upload.
- **Minimum**: at least `RESEARCH_MIN_VIDEOS` (5) videos with views data.
  Otherwise `median_views`, outlier scores and labels are empty (`Not rated`).
- `median_views = median(views)` of videos in the window with views data.
- `outlier_score = views / max(median_views, 1)`.
- `engagement_rate = (likes + comments + shares + saves) / views`; missing
  metrics count as 0 and views of 0 or null give `null`.
- Labels: `>= 3.0` **Outlier**, `>= 1.5` **Above average**, else **Normal**.
- Creator `median_engagement_rate` is the median engagement rate of the window.

### Worker job

Job kind `sync_creator`, entity `creator`, dedupe key `creator:{id}:sync`.

| Step | What it does |
| --- | --- |
| Resolve channel | Refreshes channel title, handle, avatar, follower count and uploads playlist |
| List uploads | Fetches up to `RESEARCH_MAX_VIDEOS` (50) latest videos with public metrics |
| Score | Computes the outlier window, medians and per-video labels in pure code |
| Upsert | Writes `creator_videos` rows with metrics, engagement, outlier score and raw payload; updates creator profile, medians, `last_synced_at`, `status='active'` and `sync_error=null` |
| Result | Returns videos fetched/scored, median views, median engagement and outlier count |

### API (Phase 6 additions)

All routes need `Authorization: Bearer <Supabase access token>`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/v1/research/creators` | List tracked creators (`project_id`) with latest sync job and video count |
| POST | `/api/v1/research/creators` | Add a creator by `{project_id, account}` (handle, URL or search name); resolves the channel and queues `sync_creator`. 503 `youtube_not_configured` without a key |
| POST | `/api/v1/research/creators/{id}/sync` | Queue `sync_creator` again (202) |
| DELETE | `/api/v1/research/creators/{id}` | Delete creator, its videos and saved outlier items (204) |
| GET | `/api/v1/research/videos` | List research videos with creator brief, label and saved flag (`project_id`, `creator_id`, `sort=outlier\|views\|date`, paging) plus stats |
| POST | `/api/v1/research/videos/import` | Import one public video by `{project_id, url}`; stores video + channel and queues a sync |
| POST | `/api/v1/research/videos/{id}/reference` | Save the video as a YouTube reference link in `reference_videos` (idempotent); analysis needs an uploaded file |
| GET | `/api/v1/saved` | List saved items (`project_id`, `item_type`, paging) |
| POST | `/api/v1/saved` | Save an `outlier_video`, `edit_blueprint`, `editing_template`, `reference_video` or `content_idea`; idempotent per target and type |
| DELETE | `/api/v1/saved/{id}` | Remove a saved item (source stays) |

`/api/v1/health` now includes `checks.features.youtube`.

### Frontend

- `frontend/src/app/(app)/research/page.tsx` and
  `components/research/research-view.tsx` - Research studio:
  - Track a creator card (handle, URL or name) and import-video-link card.
  - Creator list with avatar, handle, followers, median views, sync progress,
    last sync, Sync and Delete (with confirm).
  - Stats tiles: creators, videos, outliers (3× or more) and above average
    (1.5× or more).
  - Sort tabs (Outliers, Most views, Newest), video cards with thumbnail,
    creator, outlier badge, views/likes/comments/engagement/duration, Open on
    YouTube, Save and Use as reference. Polls every 2.5 s while a sync runs.
  - Clear notice when YouTube is not configured.
- `frontend/src/app/(app)/saved/page.tsx` and
  `components/saved/saved-view.tsx` - Saved collection:
  - Type filter chips with counts, item cards with type badge, snapshot data
    and notes.
  - **Create draft** for saved blueprints and templates opens Content with a new
    draft; **Use as reference** turns a saved outlier video into a YouTube
    reference link; Remove with confirm.
- `frontend/src/components/references/references-view.tsx` and
  `blueprint-panel.tsx` - YouTube links show as `YouTube link` with a
  `Link only` button, an explanation note and no fake analysis; blueprints get
  a **Save template** button.
- `frontend/src/lib/actions/research.ts` and `saved.ts` - typed server actions.
- `frontend/src/lib/api/types.ts` - types for creators, research videos, stats
  and saved items.
- `frontend/src/lib/modules.ts` - updated Research and Saved module text.

## Configuration

Phase 6 adds these optional settings to `backend/.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `YOUTUBE_API_KEY` | empty | YouTube Data API v3 key. Without it research endpoints return 503 `youtube_not_configured` and the pages show a notice |
| `YOUTUBE_API_BASE_URL` | `https://www.googleapis.com/youtube/v3` | Override for tests or a proxy |
| `RESEARCH_MAX_VIDEOS` | `50` | Latest uploads fetched per creator sync |
| `RESEARCH_WINDOW_VIDEOS` | `30` | Outlier window size |
| `RESEARCH_WINDOW_DAYS` | `90` | Outlier window length before the latest upload |
| `RESEARCH_MIN_VIDEOS` | `5` | Minimum videos with views data for scores |

To get a key: open Google Cloud Console, enable **YouTube Data API v3**, create
an API key and restrict it to that API. Add `YOUTUBE_API_KEY` to `backend/.env`
(or Freebuff Settings -> Project settings -> Secrets) and restart the API and
worker.

## Verification

Run in this workspace on 2026-12-16 against hosted Supabase project
`ai-content-engine` (region `us-east-2`), local API on :8000, local worker and
real Gemini vision for the reference analysis in the saved-blueprint flow.

| Check | Result |
| --- | --- |
| Backend tests (`TEST_DATABASE_URL` local Postgres, migrations 0001-0006) | 52 passed (3 new in `tests/test_research.py`: URL/duration/scoring unit test; API + worker flow with a mock YouTube transport covering add creator, sync, medians, outlier labels, sorts, import URL, saved items and validation, external reference idempotency, analyze block, blueprint save, cross-user isolation, quota failure marking, delete cascade; and unconfigured worker failure) |
| Frontend `npx tsc --noEmit` | passed |
| Frontend `npx eslint src` | passed |
| Frontend `npm run build` | passed, `/research` and `/saved` routes built |
| Live API + worker flow (hosted DB, real worker, real Gemini, local YouTube-API-compatible mock server) | Temporary user + project. Added `@creatorone`: sync job succeeded in ~2 s with 8 videos, median 1025 views, median engagement 5.48%, top outlier `Creator One video 7` with 100000 views, score 97.56× (label outlier), 1 outlier, 0 above average; sort by views and date returned the expected first videos. Imported `https://www.youtube.com/watch?v=importvid01`: creator `@creatortwo` synced 5 videos, imported video 50000 views, score 45.45× outlier. Saved the outlier (duplicate returned 200 with the same id). Created an external YouTube reference (idempotent, `storage_location=external`, no file; analyze returned 409 `upload_missing`). Uploaded and analyzed a 12 s reference with real Gemini vision, saved its 4-shot blueprint, and created a content draft from the saved blueprint. Cleaned up through the API |
| Browser E2E (Playwright, local next dev + API + worker + hosted Supabase + mock YouTube API) | 14 steps passed, 0 console errors, 0 failed requests: login, Research empty state, add `@creatorone` (8 videos, top outlier 97.6×), sort Newest and Outliers, Save outlier, Use as reference (In References), import video link (Creator Two, 13 videos), no horizontal overflow at 390 px, References shows the YouTube link as `Link only` with the explanation, Save template from blueprint panel, Saved page lists both items, type filter works, outlier reused as reference, Create draft from saved blueprint opened Content, removed saved outlier, deleted both creators and returned to the empty state |
| Hosted data cleanup | All Phase 6 test users, projects, creators, videos, saved items, references, content and stored objects removed; only the owner's account, project `Test` and its 4 footage rows remain |

Screenshots: [research-studio.png](screenshots/research-studio.png),
[research-mobile.png](screenshots/research-mobile.png),
[research-youtube-link.png](screenshots/research-youtube-link.png),
[saved-collection.png](screenshots/saved-collection.png).

Two UI issues found by the E2E run and fixed: the References panel button said
"Analyze" next to the explanation instead of "Link only", and the generic
"Upload complete. Click Analyze..." hint was still shown for a YouTube link.

## Limits

- **Real YouTube needs `YOUTUBE_API_KEY`**: no key exists in this workspace.
  The adapter, worker and UI were verified against a local server that
  implements the YouTube Data API v3 endpoints used by the adapter (with the
  same header auth and payload shapes). A live run against
  `googleapis.com/youtube/v3` is pending a real key. Add it and restart the API
  and worker.
- **YouTube only**: Instagram and TikTok discovery are not implemented because
  their APIs restrict third-party accounts. The database accepts those
  platforms for later authorized-account support; the UI shows YouTube only.
- **No downloads**: YouTube does not provide video downloads through the API.
  A research video saved as a reference is a link only; to analyze it, upload
  a video file you own. The References page blocks analysis for link-only rows.
- **Quota**: the default YouTube quota is 10,000 units per day. Adding a creator
  or importing a video uses a few `list` calls (search fallback costs 100 units
  when a handle cannot be resolved directly); each sync uses 1-3 units. Quota
  errors mark the creator with an error and clear on the next sync.
- **Public data only**: hidden like counts, shares and saves are not exposed by
  the YouTube API. Engagement uses the metrics that exist; missing ones count
  as 0.
- **Window anchor**: the 90-day window is measured back from the creator's
  latest upload, so dormant channels with enough videos still get scores.
- **Upsert only**: sync adds and updates the latest `RESEARCH_MAX_VIDEOS`
  uploads. Videos removed on YouTube stay in the local table until the creator
  is deleted.
- **One project per creator**: a creator row belongs to one project. Adding the
  same channel from another project moves it there.
- **Thumbnails and avatars** load from YouTube's public image servers in the
  browser (`i.ytimg.com`); no proxy is used.
- **Environment notes from earlier phases still apply**: Gemini model
  `gemini-3.5-flash-lite`, Supabase Storage (R2 not enabled), Postgres polling
  queue (no Redis), preview hostname temporary, nothing deployed outside this
  workspace.

## Next milestone: Phase 7 - Production Studio and Brand Kit

Add Brand Kit settings and assets, timeline editing with captions and
transitions, and apply the Brand Kit in rendering and export.
