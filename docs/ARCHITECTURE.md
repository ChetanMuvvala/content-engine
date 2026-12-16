# AI Content Engine - Architecture and Technical Plan

This document is the technical plan requested before implementation. It describes
the target system, the database schema, the API surface, background workflows, the
editing timeline contract, limitations and the simplest way to build each phase.

Phases 1-8 are implemented. Later sections are design decisions, not claims of
working code.

## 1. Design principles

1. Keep AI analysis, footage matching, timeline generation and rendering as
   separate services/modules. Each can be tested alone.
2. Use one standard JSON editing timeline between AI, backend, frontend and FFmpeg.
3. Keep the API and worker as separate processes. Long work never runs in a web
   request and never runs in Vercel functions.
4. Store metadata and relationships in PostgreSQL. Never store video binaries in
   PostgreSQL.
5. Keep original footage in Google Drive where possible. Put generated assets
   (proxies, thumbnails, extracted clips, renders, brand assets) in Cloudflare R2.
6. Make all processing idempotent and deduplicated. Never process the same asset
   twice for the same result.
7. Use only official APIs and authorized data. No unauthorized scraping.
8. Never fake AI output or hardcode video results. If data or credentials are
   missing, return a clear error or a flagged missing segment.

## 2. Runtime topology

```
Browser
  |
  |  Next.js on Vercel (server components, server actions, proxy.ts)
  |    - Supabase Auth session in cookies
  |    - calls FastAPI server-side with the user's access token
  v
FastAPI API (Python, separate host)
  |        |                 |
  |        |                 +--> Supabase Auth JWKS / JWT verification
  |        +--> Supabase Postgres (psycopg async pool, explicit user_id scope + RLS)
  |        +--> Redis (job wake-up queue)
  |        +--> R2 / Drive APIs (presigned URLs, file metadata)
  v
Python worker process(es) (same codebase, separate entry point)
  |--> Redis + processing_jobs table (claims, retries, progress)
  |--> FFmpeg / ffprobe, PySceneDetect, OpenCV
  |--> faster-whisper, Sentence Transformers (MiniLM, CLIP)
  |--> Google Gemini API
  |--> Google Drive API, Cloudflare R2, platform APIs (YouTube, Instagram, TikTok)
```

- One FastAPI process and one worker process type at the start. Scale by running
  more worker replicas later. Do not split into microservices until a measured
  bottleneck requires it.
- Supabase is used for PostgreSQL and Auth. The backend talks to PostgreSQL
  directly. Supabase client libraries in the browser are used only for auth.
- Row Level Security (RLS) protects direct Supabase client access. The backend
  uses a trusted connection and filters every query by the authenticated user id.

## 3. Data model

The full schema is in `supabase/migrations/20261215000001_initial_schema.sql`.
It has 22 tables. All user-owned tables have `user_id -> auth.users(id)` and RLS
enabled. 21 tables have an owner policy (`auth.uid() = user_id` for all
commands). `integration_secrets` has RLS enabled, no policy and revoked client
grants, so only the backend can read it.

### 3.1 Identity and workspace

| Table | Purpose |
| --- | --- |
| `profiles` | One row per auth user. Created by trigger `content_engine_on_auth_user_created` on `auth.users`. |
| `projects` | Workspace boundary for footage, references and content. `status` is `active` or `archived`. |
| `user_integrations` | Connection state per provider (Drive, platform accounts). Unique `(user_id, provider)`. |
| `integration_secrets` | OAuth tokens (encrypted payload) for an integration. Backend-only. |
| `processing_jobs` | Durable job records: kind, status, progress 0-100, attempts, max_attempts, dedupe_key, payload, result, error, worker_id, timestamps. |

### 3.2 Footage library

| Table | Purpose |
| --- | --- |
| `footage_folders` | Selected Google Drive folders to sync. Unique `(project_id, provider, provider_folder_id)`. |
| `footage_assets` | One row per video asset or extracted clip. Holds source type (`upload`, `google_drive`, `clip`), storage keys (original, proxy, thumbnail), metadata (duration, size, dimensions, fps, orientation), status, title, description, category, tags, transcript text. `parent_footage_id` links a clip to its long-form source. |
| `footage_scenes` | Scene/shot boundaries per asset with start/end, description, shot type, camera motion, thumbnail key. Unique `(footage_id, scene_index)`. |
| `transcript_segments` | Transcript segments per asset with start/end, text, word timestamps JSON, language. |
| `footage_embeddings` | One text embedding per asset, `vector(384)` (`all-MiniLM-L6-v2`), HNSW cosine index. |
| `scene_embeddings` | One visual embedding per scene, `vector(512)` (CLIP ViT-B/32), HNSW cosine index. |

Deduplication indexes:

- `footage_assets_drive_dedupe_idx`: unique `(project_id, source_file_id)` for
  Drive assets.
- `footage_assets_hash_dedupe_idx`: unique `(project_id, content_sha256)` for
  uploaded content.
- `processing_jobs_active_dedupe_idx`: unique `(kind, dedupe_key)` while a job is
  `queued` or `running`.

### 3.3 Long-form repurposing

| Table | Purpose |
| --- | --- |
| `suggested_clips` | Clip suggestions for a source asset: start/end, title, description, content type (`hook`, `educational`, `story`, `reaction`, `cta`, `insight`, `other`), transcript excerpt, score, rationale, status (`suggested`, `approved`, `rejected`). When approved, the extracted clip id is stored in `footage_id`. |

### 3.4 Reference analysis

| Table | Purpose |
| --- | --- |
| `reference_videos` | Uploaded or imported reference video. Platform (`upload`, `youtube`, `instagram`, `tiktok`, `other`), storage location (`r2`, `google_drive`, `external`), media metadata, analysis status/error, optional `creator_video_id`. |
| `edit_blueprints` | Versioned structured editing blueprint JSON (`schema_version 1.0`). One reference video can have several versions. `is_template` marks reusable templates. |

### 3.5 Brand and production

| Table | Purpose |
| --- | --- |
| `brand_kits` | Brand settings as JSONB: colors, fonts, caption style, watermark, intro/outro, text position, default format, editing style. One default kit per user (partial unique index). |
| `brand_assets` | Logo, watermark, intro, outro or font files in R2. |
| `content_items` | A generated or edited video: references (reference video, blueprint, brand kit), the standard editing timeline JSON, status (`draft`, `matching`, `ready_to_render`, `rendering`, `review`, `approved`, `exported`, `failed`). |
| `renders` | A render job output: status, progress, output/thumbnail keys, duration, size, timeline snapshot, render options. |

### 3.6 Research, saved items and insights

| Table | Purpose |
| --- | --- |
| `creators` | Tracked creator accounts: platform, account id, handle, follower count, median views, median engagement rate, sync status. Unique `(user_id, platform, platform_account_id)`. |
| `creator_videos` | Videos for a creator: metrics (views, likes, comments, shares, saves), engagement rate, `outlier_score`, raw metrics JSON. Unique `(creator_id, platform_video_id)`. |
| `saved_items` | Saved reference videos, outlier videos, blueprints, content ideas or editing templates. Optional pointers to the source rows. |
| `content_performance` | Performance snapshots per published content item and platform, written by manual entry and modular analytics adapters. `source` records the origin. |
| `content_publications` | Scheduled, publishing, published, failed and canceled posts per content item and platform, with render, title, description, privacy, external post id, URL, error and job id. |
| `content_comments` | Synced platform comments per publication with author, text, like count, status (`new`, `replied`, `ignored`), reply text and reply time. |

### 3.7 Conventions

- Embedding dimensions are fixed per model. A different model needs a migration.
- `updated_at` is maintained by the `set_updated_at` trigger on 15 tables.
- Source URLs and object keys are stored, never binaries.
- Word timestamps are stored as
  `[{"word": "hello", "start": 0.12, "end": 0.4, "probability": 0.98}, ...]`.

## 4. API architecture

- Base prefix: `/api/v1`. Health is also available at `/api/v1/health`.
- Authentication: `Authorization: Bearer <Supabase access token>`. The backend
  verifies HS256 tokens with `SUPABASE_JWT_SECRET` and RS256/ES256 tokens with
  JWKS (`SUPABASE_JWKS_URL`, or `<SUPABASE_URL>/auth/v1/.well-known/jwks.json`).
  Audience defaults to `authenticated`. Missing configuration returns 503
  `auth_not_configured`; bad or missing tokens return 401.
- Error envelope: `{"error": {"code": "...", "message": "...", "details": ...}}`.
- List endpoints return `{"items": [...], "total": n}` and accept `limit`/`offset`.
- Contracts are Pydantic models in `backend/app/schemas/` and matching TypeScript
  types in `frontend/src/lib/api/types.ts`. Keep them in sync on each change.

### 4.1 Implemented in Phase 1

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/` | Service index |
| GET | `/health` | Liveness |
| GET | `/api/v1/health` | DB latency + `schema_ready`, auth status and methods |
| GET | `/api/v1/me` | Profile of the token subject |
| GET | `/api/v1/projects` | Filter by `status`, paginate |
| POST | `/api/v1/projects` | Create |
| GET/PATCH/DELETE | `/api/v1/projects/{id}` | Read, update, delete own project |

### 4.2 Planned endpoint surface

| Module | Endpoints (prefix `/api/v1`) | Phase |
| --- | --- | --- |
| Footage | `POST /projects/{id}/uploads` (presigned R2 PUT + asset record), `POST /uploads/{id}/complete`, `GET /footage`, `GET/PATCH/DELETE /footage/{id}`, `POST /footage/{id}/reprocess`, `GET /footage/{id}/scenes`, `GET /footage/{id}/transcript`, `GET /footage/search` (semantic + filters) | 2 |
| Google Drive | `GET /integrations/google-drive/authorize`, `GET /integrations/google-drive/callback`, `GET /integrations`, `GET /integrations/google-drive/folders`, `POST /projects/{id}/drive-folders` (select folders), `POST /drive-folders/{id}/sync`, `DELETE /drive-folders/{id}` | 2 |
| Jobs | `GET /jobs` (filter by kind/status/entity), `GET /jobs/{id}`, `POST /jobs/{id}/retry`, `POST /jobs/{id}/cancel` | 2 |
| Long-form | `POST /footage/{id}/suggest-clips`, `GET /suggested-clips`, `POST /suggested-clips/{id}/approve`, `POST /suggested-clips/{id}/reject` | 3 |
| References | `POST /references/uploads`, `POST /references/complete`, `POST /references/{id}/analyze`, `GET /references`, `GET /references/{id}`, `GET /references/{id}/blueprint`, `PATCH /blueprints/{id}` | 4 |
| Recreation | `POST /content` (reference + blueprint + brand kit), `GET /content`, `GET/PATCH /content/{id}` (timeline), `POST /content/{id}/match`, `POST /content/{id}/render`, `GET /content/{id}/renders`, `POST /renders/{id}/retry` | 5 |
| Research | `GET /research/creators`, `POST /research/creators`, `POST /research/creators/{id}/sync`, `DELETE /research/creators/{id}`, `GET /research/videos` (sort by outlier/views/date), `POST /research/videos/import`, `POST /research/videos/{id}/reference` | 6 |
| Saved | `GET /saved`, `POST /saved`, `DELETE /saved/{id}` | 6 |
| Brand Kit | `GET/POST /brand-kits`, `GET/PATCH/DELETE /brand-kits/{id}`, `POST /brand-kits/{id}/assets` (presigned upload), `GET /brand-kits/{id}/assets` | 7 |
| Insights | `GET /insights`, `POST /integrations/{provider}/connect`, `DELETE /integrations/youtube`, `POST /performance/snapshots`, `POST /performance/sync`, `POST /comments/sync`, `GET /comments`, `POST /comments/{id}/reply`, `POST /comments/{id}/ignore`, `POST /publishing/{provider}/schedule`, `GET /publishing`, `POST /publishing/{id}/cancel` | 8 |

## 5. Background processing

### 5.1 Job model

- PostgreSQL `processing_jobs` is the source of truth for status, progress, error
  and attempts.
- Redis lists/streams wake workers. A worker pops a job id, then claims the row
  with `UPDATE ... WHERE id = $1 AND status = 'queued' ... RETURNING *` to prevent
  double processing. Use `FOR UPDATE SKIP LOCKED` for periodic orphan scans.
- Deduplication: set `dedupe_key` (for example `footage:{id}:analyze:v1`). The
  partial unique index blocks a second active job of the same kind.
- Workers set `status='running'`, `worker_id`, `locked_at`, `started_at`, and
  update `progress` and `result`/`error`. On crash, jobs with an old `locked_at`
  return to `queued`.
- Retry: on a handled error, increment `attempts`. If `attempts < max_attempts`,
  set `status='queued'` and schedule with exponential backoff; otherwise set
  `status='failed'`. Keep the error text. Retries are manual via API after that.
- Each handler is idempotent: check existing rows and storage keys before work.
  Mark per-step completion in `footage_assets.status`/JSON or job payload.

### 5.2 Workflows

| Job kind | Steps |
| --- | --- |
| `ingest_footage` | Download/copy source (or use uploaded R2 object) -> validate container, duration and size limits -> ffprobe metadata -> generate H.264 preview proxy (e.g. 720p) and JPEG/WebP thumbnail -> update asset -> enqueue enrichment steps. |
| `sync_drive_folder` | List folder files via Drive API (incremental using `last_scanned_at`/modifiedTime) -> ignore unsupported MIME types -> upsert `footage_assets` by `source_file_id` -> enqueue `ingest_footage` for new files -> update folder timestamps. Drive originals stay in Drive; worker downloads to a temp file only for processing. |
| `transcribe_footage` | Extract audio with FFmpeg -> faster-whisper with word timestamps -> insert `transcript_segments` -> store `transcript_text`, language -> enqueue description/categorization and text embeddings. |
| `analyze_footage` | PySceneDetect shot boundaries -> sample frames with OpenCV -> Gemini structured output (description, category, tags, shot types) -> update `footage_assets` and `footage_scenes` -> enqueue embedding jobs. |
| `embed_footage` | MiniLM embedding of title + description + transcript (384) -> upsert `footage_embeddings`. CLIP embedding of scene keyframes (512) -> upsert `scene_embeddings`. |
| `suggest_clips` | Reuse transcript segments -> group into candidate segments -> Gemini structured output: hooks, educational, story, reaction, CTA; title, rationale, start/end -> validate times against transcript and duration -> insert `suggested_clips`. |
| `extract_clip` | On approval: FFmpeg re-encode/cut from source or proxy -> store clip in R2 -> create `footage_assets` row with `source_type='clip'`, `parent_footage_id`, source offset metadata -> mark `suggested_clips.status='approved'`, set `footage_id`; optionally copy `suggested_clips` transcript excerpt into `transcript_text` for search. |
| `analyze_reference` | PySceneDetect cuts -> OpenCV framing/zoom/motion features -> OCR on caption frames (e.g. Tesseract or Gemini vision) -> audio beat/SFX analysis -> Gemini structured pass with frames + transcript -> produce `edit_blueprints.blueprint` v1.0. |
| `match_footage` | For each blueprint segment, build text + visual queries -> pgvector cosine search in `footage_embeddings` and `scene_embeddings`, filtered by project/orientation/duration -> rank -> store candidate scores; mark missing segments. |
| `build_timeline` | Choose best non-conflicting clips and source in/out points -> build timeline JSON v1.0 with brand kit -> save `content_items.timeline`, set `ready_to_render` or flag missing segments. |
| `render_video` | Validate timeline -> resolve source objects (drive/R2) -> build FFmpeg filter graph (trim/concat, scale/crop, zoom, transitions, overlays, captions, audio mix) -> encode MP4 H.264/AAC (1080x1920 by default) -> upload to R2 -> create `renders` row, update `content_items.status`. |
| `sync_creator` | Platform adapter fetches creator videos and metrics -> upsert `creator_videos` -> recompute `creators.median_views`/median engagement -> recompute outlier scores. |
| `publish_content` | Download the ready render from storage -> upload to YouTube with the connected account (resumable upload) -> mark the publication published with video id and URL, or failed on final error. |
| `collect_performance` | Analytics adapter fetches snapshots for published posts (connected YouTube account or API key) -> insert `content_performance` rows. |
| `sync_comments` | Fetch comment threads for published YouTube posts -> upsert `content_comments` rows, keeping replied/ignored status. |

### 5.3 Upload path

- Do not send large files through Next.js server actions or serverless functions.
- The API creates the asset row and returns a short-lived presigned R2 PUT URL
  (or a multipart upload for large files). The browser uploads directly to R2.
- Limits are enforced twice: client-side for UX and in the API/worker for truth.
  Initial limits to make configurable: allowed containers MP4/MOV/WebM/MKV/M4V,
  max 2 GB per file, max 60 minutes per video, max 10 concurrent uploads.
- Validate content by ffprobe (not only by extension or MIME header).

## 6. Standard editing timeline (schema version 1.0)

All editing uses one JSON document stored in `content_items.timeline`. AI analysis
produces instructions, the Python engine executes them with FFmpeg, and the
frontend reads and edits the same structure.

Conventions:

- All times are seconds (float) relative to the timeline or source, half-open
  intervals `[start, end)`.
- Positions are normalized `0..1` so the timeline is resolution independent.
- Each clip references a concrete footage asset (or brand asset). The renderer
  must fail or report if a source is missing. It must never substitute randomly.
- `missing_segments` lists unresolved blueprint requirements. A content item with
  missing segments can be previewed as a draft but is marked as incomplete.

```json
{
  "schema_version": "1.0",
  "duration_seconds": 18.0,
  "canvas": {
    "width": 1080,
    "height": 1920,
    "fps": 30,
    "aspect_ratio": "9:16",
    "background": "#0A0A0A"
  },
  "tracks": [
    {"id": "video_main", "type": "video"},
    {"id": "captions", "type": "captions"},
    {"id": "overlays", "type": "overlay"},
    {"id": "audio_voice", "type": "audio"},
    {"id": "audio_music", "type": "audio"},
    {"id": "audio_sfx", "type": "audio"}
  ],
  "clips": [
    {
      "id": "clip_1",
      "track_id": "video_main",
      "source": {
        "type": "footage",
        "footage_id": "00000000-0000-0000-0000-000000000000",
        "scene_id": null,
        "storage_location": "r2",
        "storage_key": "projects/<project>/proxies/<asset>.mp4",
        "source_start_seconds": 12.4,
        "source_end_seconds": 15.9
      },
      "timeline_start_seconds": 0.0,
      "timeline_end_seconds": 3.5,
      "fit": "cover",
      "transform": {"x": 0.0, "y": 0.0, "scale": 1.0},
      "zoom": [{"at_seconds": 0.0, "scale": 1.0}, {"at_seconds": 3.5, "scale": 1.08}],
      "speed": 1.0,
      "volume": 0.0,
      "transition_out": {"type": "cut", "duration_seconds": 0.0}
    }
  ],
  "captions": {
    "style": {
      "preset": "brand_caption_style",
      "font_family": "Inter",
      "font_size": 64,
      "font_weight": 800,
      "color": "#FFFFFF",
      "stroke_color": "#000000",
      "stroke_width": 4,
      "background": null,
      "uppercase": true,
      "max_words_per_line": 3
    },
    "segments": [
      {
        "start_seconds": 0.1,
        "end_seconds": 2.4,
        "text": "THIS CHANGED EVERYTHING",
        "words": [{"word": "THIS", "start": 0.1, "end": 0.35}],
        "position": {"x": 0.5, "y": 0.78, "anchor": "center"},
        "animation": {"in": "pop", "out": "none"},
        "highlight": {"mode": "word", "color": "#FFD400"}
      }
    ]
  },
  "overlays": [
    {
      "id": "logo_1",
      "asset_kind": "logo",
      "brand_asset_id": null,
      "storage_key": "brand/<user>/logo.png",
      "start_seconds": 0.0,
      "end_seconds": 18.0,
      "position": {"x": 0.08, "y": 0.07, "anchor": "top_left"},
      "size": {"width": 0.18},
      "opacity": 1.0
    }
  ],
  "audio": {
    "voice_source": "clip_original",
    "music": {
      "storage_key": null,
      "start_seconds": 0.0,
      "volume": 0.12,
      "duck_under_voice": true,
      "fade_in_seconds": 0.3,
      "fade_out_seconds": 0.5
    },
    "sfx": []
  },
  "brand": {"brand_kit_id": null, "applied": []},
  "missing_segments": [],
  "metadata": {
    "created_by": "build_timeline",
    "blueprint_id": null,
    "reference_video_id": null
  }
}
```

Renderer mapping: each clip becomes `trim`/`atrim`, `setpts`/`asetpts`,
`scale`+`crop` (fit), `zoompan` or scale expressions (zoom), `xfade` (transitions),
`overlay` (logo/watermark), `subtitles` with ASS styling (captions, karaoke tags)
and `amix`/`volume` (audio). Encode to MP4 (H.264, AAC, `+faststart`, yuv420p) for
browser playback. Preview renders use a 540x960 proxy and a lower preset; final
renders use the Brand Kit default format.

## 7. Reference analysis blueprint

Stored in `edit_blueprints.blueprint` (JSONB) with `schema_version` = `"1.0"`.
This is not a generic video description. It is a timestamped instruction set.

Top-level shape:

```json
{
  "schema_version": "1.0",
  "duration_seconds": 18.0,
  "canvas": {"width": 1080, "height": 1920, "fps": 30, "aspect_ratio": "9:16"},
  "summary": {"topic": "...", "hook": "...", "conclusion": "...", "structure": ["hook", "problem", "proof", "cta"]},
  "pacing": {"cuts_per_minute": 42.0, "median_cut_seconds": 1.1, "opening_cut_seconds": 0.8},
  "segments": [
    {
      "index": 0,
      "start_seconds": 0.0,
      "end_seconds": 1.2,
      "duration_seconds": 1.2,
      "shot_type": "talking_head_closeup",
      "framing": {"subject": "person", "screen_position": "center", "headroom": 0.12},
      "camera_motion": {"type": "push_in", "intensity": 0.3},
      "zoom": {"start_scale": 1.0, "end_scale": 1.12},
      "transition_in": {"type": "cut", "duration_seconds": 0.0},
      "transition_out": {"type": "cut", "duration_seconds": 0.0},
      "on_screen_text": [
        {"text": "STOP DOING THIS", "role": "hook", "position": {"x": 0.5, "y": 0.72}, "font": {"family_class": "bold_sans", "uppercase": true, "size_ratio": 0.07}, "animation": "pop", "color": "#FFFFFF", "highlight_color": "#FFD400", "start_seconds": 0.05, "end_seconds": 1.2}
      ],
      "audio": {"speech": true, "music": true, "beat_markers": [0.0, 0.6], "sfx": [{"at_seconds": 0.0, "kind": "whoosh"}]},
      "content": {"transcript": "...", "role": "hook"},
      "replacement_requirement": {
        "semantic_query": "person explaining a mistake in a close-up selfie shot, energetic",
        "visual_query": "close up face talking to camera indoors",
        "must_include": ["person"],
        "avoid": ["text overlay in source"],
        "orientation": "portrait",
        "min_source_seconds": 1.2,
        "energy": "high"
      }
    }
  ],
  "captions": {"present": true, "style": {"preset": "word_highlight", "uppercase": true}, "summary": "..."},
  "audio_summary": {"has_voiceover": true, "music_bpm": 120, "music_style": "upbeat", "sfx_count": 4}
}
```

Analysis pipeline (Phase 4):

1. PySceneDetect / content-aware cut detection -> exact cut timestamps.
2. OpenCV frame sampling per shot -> framing, face/subject presence, zoom trend,
   motion energy, color palette.
3. Caption analysis -> OCR over dense frames (for example Tesseract, or Gemini
   vision when OCR confidence is low), positions, font class, uppercase, colors,
   word-by-word timing where readable.
4. Audio analysis -> speech transcript (faster-whisper) and music/SFX cues
   (beat markers, loudness envelope; optional beat tracking in Phase 4).
5. Gemini structured output with sampled frames + transcript + measured facts to
   fill semantic fields (`shot_type`, `role`, `replacement_requirement`) and to
   check the structure. Measured timestamps always come from code, not from the
   LLM.
6. Validate with a Pydantic blueprint schema. Reject or repair invalid output.
   Store the versioned blueprint.

## 8. Footage matching and recreation

1. For each blueprint segment, use `replacement_requirement`.
2. Text lane: embed `semantic_query` with MiniLM (384) -> cosine search in
   `footage_embeddings`.
3. Visual lane: embed `visual_query` (or a reference frame keyframe) with CLIP
   (512) -> cosine search in `scene_embeddings`.
4. Hard filters: same project, orientation, source scene duration >= required
   duration, ready status, not the reference footage itself.
5. Rank: combine text and visual cosine similarity with small deterministic
   bonuses (duration fit, resolution, unused asset preference, category match).
   Exact weights need tuning on real footage; keep weights in one config object.
6. Thresholds: if the best score is below a configured minimum, or no candidate
   exists, add the segment to `missing_segments` with reason and query. Never
   fill it with an unrelated clip.
7. For each chosen scene, pick in/out points that fit the required duration,
   preferring scene start and avoiding cuts inside the clip.
8. Build the timeline JSON with deterministic code (not an LLM): clip timings,
   transitions, zoom, captions from the reference style mapped to Brand Kit rules,
   logos/watermarks, music volume.
9. Render through the FFmpeg service. Preview first with proxies. Allow manual
   replacement in the Production Studio: the user picks another candidate or
   searches footage; the timeline is patched and rendered again.

## 9. Research adapters and outlier scoring

Each platform is a separate adapter module with one protocol, for example:
`authenticate`, `list_creators`/`resolve_account`, `list_videos(account, since)`,
`fetch_video_metrics(video_ids)`, `get_video_download_url` (only when permitted).

| Platform | Official source | Reality and limits |
| --- | --- | --- |
| YouTube | YouTube Data API v3 (API key, OAuth for private data) | Channels and public video statistics are available. Quota is 10,000 units/day by default; cache and batch. Downloads are not provided by the API. The user must upload or provide an authorized file for reference analysis. |
| Instagram | Instagram Graph API for Business/Creator accounts | Only the authenticated user's own accounts or accounts they are authorized to manage. General third-party creator discovery is restricted. Do not scrape. If an account is not authorized, show that it is unsupported and allow manual reference upload/URL where permitted. |
| TikTok | TikTok Login Kit / Display API for authorized accounts; Research API where approved | Third-party account and video access requires authorization or approved research access. Do not scrape. |

Manual URL import: store the URL and metadata the platform officially exposes;
download/analyze only when the user has rights and the platform permits it, or ask
the user to upload the file.

Outlier score (initial formula, computed per creator):

- Consider the creator's videos in a trailing window (default 30 videos, last 90
  days). Require at least 5 videos with views data; otherwise mark score null.
- `median_views = median(views)` of that window (exclude the video itself
  optionally; start with all videos for simplicity).
- `outlier_score = views / max(median_views, 1)`.
- `engagement_rate = (likes + comments + shares + saves) / views`, missing
  metrics treated as 0. Store null if views is 0/null.
- Labels for UI: `>= 3.0` outlier, `>= 1.5` above average, else normal.
- Store the raw metric payload and collection time for audit. Recompute after
  every sync.

## 10. Brand Kit and rendering

- `brand_kits` holds JSONB settings; `brand_assets` holds uploaded files in R2.
- The renderer loads the selected kit and applies: canvas size/format, colors for
  highlights/captions, fonts (user-provided or bundled open-source fonts), caption
  style and text position, watermark/logo, intro/outro clips, default transitions
  and editing style preferences.
- Captions: generate ASS subtitles for libass (`subtitles` filter) for reliable
  styling, outline, bold, uppercase, positioning and word highlighting. Complex
  animations (pop, bounce) can be approximated with ASS override tags first;
  pixel-exact per-frame overlays via Pillow are a later refinement.
- Fonts in R2 are downloaded to a temp font directory for FFmpeg.
- Output: MP4 H.264/AAC, `+faststart`, `yuv420p`. The preview browser uses the
  generated proxy file; the final render is a separate row in `renders`.

## 11. Technical limitations and expensive operations

| Area | Cost / limit | Mitigation |
| --- | --- | --- |
| Transcription | faster-whisper on CPU is slow for long videos (roughly real-time or slower depending on model and CPU). Word timestamps add cost. | Default to a small/base int8 model, run in workers, cache segments, never re-transcribe unchanged audio. GPU optional. |
| Gemini | Video upload + processing is billed and has file size/duration limits; long prompts cost more. | Send transcript + sampled frames first; send native video only when needed. Structured output with schema, retries with limits, cache by content hash. |
| FFmpeg render | CPU heavy; 1080p renders take longer than real time on small VMs. | Preview renders at low resolution, final renders queued with limited concurrency. Use hardware encoders only when available. |
| Embeddings | CLIP on CPU is slower than MiniLM; re-embedding the library after a model change is expensive. | Embed once per asset/scene; store model name; batch scene frames; keep dimensions in migrations. |
| Large uploads | Vercel functions limit request body (~4.5 MB) and duration; proxying video through the API wastes bandwidth. | Presigned direct upload to R2; worker pulls objects. Enforce limits in API and worker. |
| Supabase connections | Transaction pooler does not support all session features; many API/worker instances can exhaust connections. | Use session pooler/direct connection with psycopg pool capped (default 10); one pool per process. |
| Google Drive | OAuth app verification is needed for restricted scopes; users must connect their own account; files can be moved or unshared; download quotas apply. | Request `drive.readonly` (or narrower), store refresh tokens encrypted in `integration_secrets`, handle 404/permission errors per asset, keep proxies. |
| Platform APIs | YouTube daily quota; Instagram/TikTok third-party discovery is restricted. | Adapters isolate platforms, cache responses, honor rate limits, state unsupported cases clearly. No scraping. |
| pgvector search | HNSW is approximate; unfiltered search can cross tenants. | Always filter by `user_id`/project and other SQL filters; tune HNSW parameters after real data exists; iterative scans for filtered queries. |
| R2 / storage | Storage and operations cost money; egress is cheap. | Store proxies/thumbnails not duplicate originals; delete temp files; lifecycle rules for abandoned uploads. |
| Copyright / platform terms | Recreating structure must not copy the reference footage, audio or music. | Reference media is analysis input only. Renderer uses project footage and licensed/owned music. Allow user-owned references only. |
| LLM reliability | Model output can be invalid or generic. | Pydantic validation, measured timestamps from signal processing, retry then mark job failed, show missing segments. |
| Preview playback | Codec/container support varies in browsers. | Standardize preview proxies and renders on MP4 H.264/AAC. |
| Local dev on Windows/CPU | No GPU, limited RAM; full pipeline may be slow. | Works with GPU-less defaults; keep models small; avoid loading several models in one process unless needed (lazy load per worker type). |

## 12. Simplest implementation that meets the requirements

1. One FastAPI app with clear modules (`footage`, `drive`, `jobs`, `clips`,
   `references`, `recreation`, `research`, `brand`, `render`) and one Python worker
   entry point with a handler map by job kind. Separate API and worker processes,
   same package.
2. PostgreSQL `processing_jobs` + a lightweight Redis list for dispatch. No Celery
   or heavy workflow engine in the first pass. Add a scheduler or cron only for
   Drive polling and research sync.
3. Supabase handles Auth and Postgres. Do not build custom auth or user tables.
4. R2 with boto3 (S3-compatible API) and presigned URLs. Google Drive remains the
   original source for synced files.
5. Processing libraries: `faster-whisper` (transcription), `sentence-transformers`
   with `all-MiniLM-L6-v2` and `clip-ViT-B-32`, `scenedetect`, `opencv-python-headless`,
   FFmpeg/ffprobe via subprocess, Google Gemini SDK. Install them in the worker's
   environment, not in the API's minimal dependency set (Phase 2+ can load worker
   deps only where needed).
6. Deploy the API and worker as containers on one host with FFmpeg installed;
   Vercel hosts only the Next.js frontend. No Kubernetes.
7. Store computed values in the existing tables instead of adding a cache service.
   Use `content_sha256` and active-job dedupe keys to avoid repeated work.
8. Timeline editing in Production Studio starts with structured forms/controls
   (clip in/out, replace footage, caption text/style, audio levels) that patch the
   JSON timeline. A full drag-and-drop NLE is not required.

## 13. Security

- RLS on all user tables; owner policies use `auth.uid() = user_id`.
- `integration_secrets` is backend-only (no client policy, no grants).
- Backend queries always include the authenticated user id. RLS is defense in
  depth for direct Supabase client access.
- OAuth tokens must be encrypted at rest in Phase 2 with a backend-only key
  (planned env var, for example `INTEGRATION_ENCRYPTION_KEY`). Never log tokens.
- Secrets only in environment files or a secret manager. `.env*` files are
  gitignored; only `.env.example` files are committed.
- Signed URLs are short-lived. Validate uploads by content, size and duration.
- CORS uses an explicit origin allowlist.
- Log request metadata, not tokens, passwords or signed URLs.

## 14. Observability and testing

- The backend emits JSON logs and `/api/v1/health` reports database status and
  auth configuration. Each job records status, attempts, error and timestamps.
- Tests:
  - Unit tests for pure functions: timeline building/validation, matching and
    ranking, outlier score, cut/segment logic, caption timing.
  - Backend API tests with a test database (as in Phase 1).
  - Schema/RLS tests against Postgres (as in Phase 1).
  - Worker handler tests with a temporary directory and fake storage adapters.
  - Contract tests that validate timeline/blueprint JSON examples.
- Do not call paid APIs in CI. Use recorded fixtures or fake adapters at the
  boundary, and keep one manual smoke test for each live integration.

## 15. Next phase (Phase 2 - Footage Library)

The next milestone adds storage, job processing and footage enrichment. See
`docs/PHASE-1.md` for the proposed slices, acceptance criteria and required
credentials.
