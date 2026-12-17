# Phase 8 - Insights and Automation

Phase 8 adds the Insights page and the automation behind it. You can connect a
YouTube account with OAuth, publish a ready render to YouTube now or on a
schedule, sync performance snapshots, record manual metrics for any platform,
sync comments, reply to comments and ignore them. The page shows totals,
performance by platform, top content, top editing templates, successful hooks
and research outliers.

**Status: complete and verified** on 2026-12-16 against the hosted Supabase
project with a local API and local worker. The live flow was first verified
against a local YouTube-compatible server, then against the real YouTube Data
API v3 with `YOUTUBE_API_KEY` and the owner's connected YouTube channel.

## What changed

### Database

Migration `supabase/migrations/20261216000008_phase8_insights.sql` uses
`content_performance` from the Phase 1 schema and adds:

- `content_performance.source` (`manual`, `youtube`, `instagram`, `tiktok`,
  `other`; default `manual`) and indexes for the latest snapshot per content
  item/platform and per platform post.
- `content_publications`: scheduled, publishing, published, failed and canceled
  posts with content item, render, platform, schedule time, title, description,
  privacy, `made_for_kids`, external post id, URL, error, job id and metadata.
- `content_comments`: synced platform comments with publication, content item,
  author, text, like count, status (`new`, `replied`, `ignored`), reply text and
  reply time. Unique `(publication_id, platform_comment_id)`.

Both new tables have owner RLS policies, `updated_at` triggers and grants for
`authenticated` and `service_role`.

Apply it after the Phase 7 migration:

```bash
psql "$DATABASE_URL" -f supabase/migrations/20261216000008_phase8_insights.sql
```

### Backend

| Area | Files |
| --- | --- |
| Settings | `backend/app/core/config.py` (version `0.8.0`, YouTube upload base URL, OAuth endpoint overrides, comment sync limit, `youtube_publishing` health feature) |
| Contracts | `schemas/insights.py` |
| Repositories | `db/repositories/insights.py`, `db/repositories/jobs.py` (`create_job` accepts `run_after`) |
| Services | `services/insights.py` (aggregation), `services/youtube_account.py` (OAuth refresh, resumable upload, statistics, comments, replies), `services/google_drive.py` (provider-aware signed OAuth state, YouTube authorize URL, configurable OAuth URLs), `services/youtube.py` (API-key statistics and comments) |
| Routes | `api/routes/insights.py`, `api/routes/integrations.py` (YouTube callback branch, `DELETE /integrations/youtube`), `api/routes/health.py` |
| Worker | `app/worker/handlers.py` (`publish_content`, `collect_performance`, `sync_comments`), `app/worker/runner.py` (YouTube account client factory, failed publication marking) |
| Tests | `tests/test_insights.py`, updated `tests/test_health.py`, `tests/test_footage_api.py`, `tests/test_schema.py` |

### YouTube OAuth

YouTube uses the same Google OAuth client as Google Drive. The signed OAuth
state stores the provider, so the existing callback
`/api/v1/integrations/google-drive/callback` handles both providers. For
YouTube it redirects to `<FRONTEND_URL>/insights?youtube=connected` or
`?youtube=error`.

Required Google Cloud setup:

1. Enable **YouTube Data API v3** in the Google Cloud project.
2. Add scopes `youtube.upload`, `youtube.force-ssl` and `youtube.readonly` to
   the OAuth consent screen.
3. Keep the existing redirect URI
   `<API_PUBLIC_URL>/api/v1/integrations/google-drive/callback` (or
   `GOOGLE_OAUTH_REDIRECT_URI`).
4. Set `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` and
   `INTEGRATION_ENCRYPTION_KEY` in `backend/.env`.

Tokens are encrypted in `integration_secrets`. The account label is the Google
account email. `DELETE /api/v1/integrations/youtube` disconnects the account
and removes the stored tokens.

### Publishing

`POST /api/v1/publishing/youtube/schedule` creates a publication and a
`publish_content` job. When `render_id` is omitted, the API picks the newest
ready final render (a ready preview render is used only when no final render
exists). A publication needs a ready render with an output file.

The worker downloads the render from Supabase Storage and uploads it with the
YouTube resumable upload API. New uploads default to `private`. The job result
stores the YouTube video id and URL. On final failure the publication is marked
`failed` with the error text. A scheduled post can be canceled only while it is
still `scheduled`; canceling also cancels its queued job. `scheduled_for` in the
past runs immediately.

### Performance tracking

- **Manual snapshots**: `POST /api/v1/performance/snapshots` records views,
  likes, comments, shares and saves for any content item and platform
  (`youtube`, `instagram`, `tiktok`, `other`). At least one metric is required.
  The engagement rate is `(likes + comments + shares + saves) / views`.
- **YouTube sync**: `POST /api/v1/performance/sync` queues
  `collect_performance`. The worker uses the connected YouTube account when
  available, otherwise `YOUTUBE_API_KEY`. It fetches statistics in batches of
  50 video ids and stores one snapshot per published post with source
  `youtube`. YouTube statistics provide views, likes and comments; shares and
  saves stay empty.
- **Latest snapshot wins**: insights use the newest snapshot per content item
  and platform. Older snapshots stay in `content_performance` as history.

### Comments

`POST /api/v1/comments/sync` queues `sync_comments`. The worker fetches comment
threads for published YouTube posts (up to `COMMENTS_SYNC_MAX_RESULTS` per
video) and upserts them by publication and platform comment id. Existing
comments keep their `replied` or `ignored` status.

`POST /api/v1/comments/{id}/reply` posts the reply through the connected
YouTube account and stores the reply text, time and reply id. Replies need a
connected YouTube account; `YOUTUBE_API_KEY` alone is not enough.
`POST /api/v1/comments/{id}/ignore` marks a comment ignored; a comment that
already has a reply cannot be ignored.

### Insights aggregation

`GET /api/v1/insights` returns:

| Section | Content |
| --- | --- |
| `summary` | Content items, published posts, tracked posts, snapshot count, total views/likes/comments/shares/saves and overall engagement rate |
| `platforms` | Per platform: posts, views, likes, comments, shares, saves, engagement rate and last capture time |
| `top_content` | Up to 10 posts ranked by views, with platform, URL, metrics, hook and template name |
| `top_templates` | Up to 5 editing templates grouped by blueprint, with tracked posts, views and engagement rate |
| `top_hooks` | Up to 5 hooks ranked by views. The hook is the first caption segment text, or the content title when there are no captions |
| `research` | Tracked creators, research videos, outlier count and top outlier videos |

`project_id` and `platform` filters apply to the content, snapshot and research
queries.

### API (Phase 8 additions)

All routes need `Authorization: Bearer <Supabase access token>`.

| Method | Path | Description |
| --- | --- | --- |
| GET | `/api/v1/insights` | Aggregated insights (`project_id`, `platform`) |
| POST | `/api/v1/integrations/{provider}/connect` | Start OAuth for a publishing provider; only `youtube` (501 for others) |
| DELETE | `/api/v1/integrations/youtube` | Disconnect YouTube and delete stored tokens |
| POST | `/api/v1/performance/snapshots` | Record a manual performance snapshot (201) |
| POST | `/api/v1/performance/sync` | Queue `collect_performance` for published YouTube posts |
| POST | `/api/v1/comments/sync` | Queue `sync_comments` for published YouTube posts |
| GET | `/api/v1/comments` | List synced comments (`project_id`, `content_item_id`, `status`, `limit`, `offset`) |
| POST | `/api/v1/comments/{id}/reply` | Post a reply to a YouTube comment |
| POST | `/api/v1/comments/{id}/ignore` | Mark a comment ignored |
| POST | `/api/v1/publishing/{provider}/schedule` | Schedule a render for publishing; only `youtube` (201) |
| GET | `/api/v1/publishing` | List publications with latest job (`project_id`, `content_item_id`, `status`, `limit`, `offset`) |
| POST | `/api/v1/publishing/{id}/cancel` | Cancel a scheduled publication |

Common errors: `501 provider_not_supported` for Instagram/TikTok publishing or
automatic sync, `503 youtube_not_configured` when OAuth publishing settings are
missing, `409 youtube_not_connected` when the account is not connected or the
token expired, `409 render_not_ready` when no ready render exists,
`409 no_published_posts` when syncing before publishing, and
`429 youtube_quota_exceeded` when YouTube reports quota limits.

### Frontend

- `frontend/src/app/(app)/insights/page.tsx` and
  `components/insights/insights-view.tsx` - real Insights page:
  - YouTube connection card with Connect/Disconnect and Refresh.
  - Summary cards: published posts, total views, engagement rate, snapshots.
  - Performance by platform, top content, top editing templates, successful
    hooks.
  - Publish to YouTube form: content item, title, description, privacy,
    optional schedule time, Publish now.
  - Manual performance tracking form: content item, platform, post link and
    metrics.
  - Publishing queue with status, privacy, published/scheduled time, View post
    link, Sync performance and Cancel for scheduled posts.
  - Comments list with Sync comments, reply form, Reply and Ignore actions.
  - A note when `YOUTUBE_API_KEY` is not set.
- `frontend/src/lib/actions/insights.ts` - typed server actions.
- `frontend/src/lib/api/types.ts` - Phase 8 types.
- `frontend/src/lib/modules.ts` - Insights module text.

## Configuration

Phase 8 adds these optional settings to `backend/.env`:

| Variable | Default | Purpose |
| --- | --- | --- |
| `YOUTUBE_UPLOAD_BASE_URL` | `https://www.googleapis.com/upload/youtube/v3` | YouTube resumable upload base URL (override for tests or proxies) |
| `GOOGLE_OAUTH_AUTH_URL` | `https://accounts.google.com/o/oauth2/v2/auth` | OAuth authorize endpoint override |
| `GOOGLE_OAUTH_TOKEN_URL` | `https://oauth2.googleapis.com/token` | OAuth token endpoint override |
| `GOOGLE_OAUTH_USERINFO_URL` | `https://openidconnect.googleapis.com/v1/userinfo` | OAuth userinfo endpoint override |
| `COMMENTS_SYNC_MAX_RESULTS` | `100` | Max comments fetched per video per sync (1-100) |

YouTube publishing also uses `GOOGLE_OAUTH_CLIENT_ID`,
`GOOGLE_OAUTH_CLIENT_SECRET`, `GOOGLE_OAUTH_REDIRECT_URI` and
`INTEGRATION_ENCRYPTION_KEY` from earlier phases. `YOUTUBE_API_KEY` is optional
for publishing and comments (the connected account is used), but it is needed
for public research and API-key-only syncs.

## Verification

Run in this workspace on 2026-12-16 against hosted Supabase project
`ai-content-engine` (region `us-east-2`), local API on :8000, local worker,
local Next.js dev server and a local YouTube-compatible server on
`127.0.0.1:8787` (OAuth authorize/token/userinfo, resumable upload, video
statistics, comment threads and comment replies). The API and worker used
temporary environment overrides for the local server URLs and
`FRONTEND_URL=http://localhost:3000`; after verification they were restarted
with the normal `backend/.env`.

| Check | Result |
| --- | --- |
| Backend tests (`TEST_DATABASE_URL` local Postgres, migrations 0001-0008) | 58 passed (4 new in `tests/test_insights.py`: aggregation and OAuth helper test; mock-transport `YouTubeAccountClient` test; full API + worker publish/sync/comments/insights flow; configured requirements test) |
| Frontend `npx tsc --noEmit` | passed |
| Frontend `npx eslint src` | passed |
| Frontend `npm run build` | passed, `/insights` route built |
| Live API + worker flow (hosted DB, real storage, real worker, local YouTube-compatible server) | Temporary user + project + content item with a real 14,451-byte MP4 render in Supabase Storage. OAuth connect returned the local authorize URL, callback stored encrypted tokens and redirected to `/insights?youtube=connected`; integration showed `connected` with account label. Publish job uploaded the render (`yt-live-1`, 14,451 bytes, title `Phase 8 live upload`, privacy `unlisted`). Performance sync stored 1 snapshot: 1200 views, 96 likes, 12 comments, engagement 0.09. Manual Instagram snapshot (400 views, 40 likes, 4 comments, 2 shares, 4 saves) gave 2 published posts and platform breakdown. Comments sync stored 2 comments; reply posted to the local server and was stored as `replied`; second comment marked `ignored`. A newer stats snapshot (1500 views, 120 likes, 15 comments) replaced the older one in insights: total views 1900, 3 snapshots |
| Browser E2E (Playwright, local next dev + API + worker + hosted Supabase + local YouTube-compatible server) | Logged in as the temporary user and opened `/insights`: YouTube card showed Connected, summary showed 2 published posts, 1.9K views, 9.7% engagement, 3 snapshots; platform rows YouTube 1.5K and Instagram 400; top content, template and hooks rendered; publishing queue showed the published upload; comments showed the reply and ignored comment. Saved a manual Instagram snapshot (250 views, 25 likes) from the form: toast `Performance snapshot saved.`, totals updated to 1.8K views, 145 likes, 15 comments, 9.1% engagement, 4 snapshots. Clicked Publish now: toast `Publish queued.`, worker uploaded `yt-live-2` (private, 14,451 bytes) to the local server; Refresh showed 2 published posts in the queue. No horizontal overflow at 1280 px or 390 px; 0 console errors |
| Hosted data cleanup | All 4 Phase 8 test users (including failed-run users), their projects, content, renders, publications, comments and stored objects removed; only the owner's account, project `Test` and its 4 footage rows remain |
| Real YouTube flow (hosted DB, real worker, real YouTube Data API v3, owner's connected channel `UClT_78n4vzHS_foTnAWMMYA`) | `YOUTUBE_API_KEY` set and API health shows `youtube: configured`; connect URL accepted by Google (302 to sign-in, no `redirect_uri_mismatch` or `invalid_scope`). Worker published a temporary 14,451-byte render as unlisted video `d-0432yvVRU` (`uploadStatus=uploaded`, title and channel verified with `videos.list`). Performance sync stored snapshots with `source=youtube` (0 views / 0 likes / 0 comments at first, then 3 comments after a reply). Comments sync stored 2 real test comments; one reply was posted and verified with `comments.list` (`parentId` matches), the second comment was marked ignored. Cleanup deleted the reply, both comments and the video from YouTube (confirmed gone), removed the storage object and all test rows; owner data left as before (1 content item, 1 render, 4 footage rows, 1 project, 0 publications/performance/comments, both integrations connected) |

Screenshots: [insights.png](screenshots/insights.png),
[insights-automation.png](screenshots/insights-automation.png),
[insights-mobile.png](screenshots/insights-mobile.png).

## Limits

- **YouTube publishing only**: Instagram and TikTok publishing return
  `501 provider_not_supported`. Those platforms need approved platform access
  and app review. Use manual performance snapshots for them.
- **Manual sync only**: performance sync and comment sync run when you click
  Sync performance or Sync comments. There is no background schedule that
  syncs automatically.
- **YouTube metrics only**: automatic snapshots store views, likes and
  comments. Shares and saves stay empty for YouTube snapshots. Manual snapshots
  can store all five metrics.
- **Real YouTube is verified**: uploads, statistics and comments run against
  YouTube Data API v3 when `YOUTUBE_API_KEY` is set and the YouTube account is
  connected with the `youtube.upload`, `youtube.force-ssl` and
  `youtube.readonly` scopes. The daily Google Cloud quota applies. YouTube can
  keep uploads from unaudited API projects private even when Public or
  Unlisted is selected.
- **OAuth app testing mode**: while the Google OAuth app is in Testing mode,
  refresh tokens expire after 7 days unless the app is Internal or published.
  Reconnect YouTube when the token expires.
- **Publishing picks one render**: the schedule form uses the newest ready
  final render of the content item (or the newest ready preview when no final
  render exists). You cannot choose a specific render from the UI; the API
  accepts `render_id`.
- **No upload extras**: titles, descriptions, privacy and `made_for_kids` are
  supported. Thumbnails, playlists, captions/subtitles and Shorts-specific
  settings are not uploaded.
- **Comments are top-level threads**: sync stores the comment threads returned
  by YouTube (up to 100 per video per sync). Replies posted from the app are
  stored on the comment row; nested reply threads are not shown separately.
- **Templates group by blueprint**: top templates use the content item's
  blueprint name. Content items without a blueprint are grouped under
  `No template`.
- **Hooks come from captions or title**: the hook is the first caption segment
  text, or the content title when the timeline has no captions. There is no
  separate hook field.
- **Scheduled posts need the worker**: a scheduled publication runs when the
  worker is running and the job's `run_after` time has passed. Canceling works
  only before the worker starts the upload.
- **Environment notes from earlier phases still apply**: Gemini model
  `gemini-3.5-flash-lite`, Supabase Storage (R2 not enabled), Postgres polling
  queue (no Redis), preview hostname temporary, nothing deployed outside this
  workspace.

## Next milestone

Phase 8 completes the planned roadmap. Later work can add automatic sync
schedules, more publishing providers after platform approval, and production
deployment.
