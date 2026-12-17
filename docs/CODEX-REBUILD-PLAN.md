# Codex rebuild plan: short-form content engine

This document is the build brief for recreating the project with Codex. It
keeps the working parts of the current repo, adds the flows in the new product
outline, and cuts features that are not needed for the first release.

Codex is the build tool. The running app does not call Codex at runtime. All
editing styles and skills must live in the repo as prompts, templates, scripts
and engine code that the backend worker can run on a server.

---

## 1. Product goal

One web app that turns raw footage into finished short-form videos.

The app has these tabs:

| Tab | What it does |
| --- | --- |
| **Footage** | Shows **MOF** (talking-head clips) and **TOF** (B-roll montage clips) in two separate sections. The user uploads all B-roll here. The user also uploads a long-form video and the app cuts it into B-roll pieces (TOF) and talking-head clips (MOF). |
| **Research** | The user enters an Instagram, TikTok or YouTube creator link. The app lists that creator's short-form videos with views, likes and comments. The user sorts by any metric to find outlier videos. |
| **Saved** | Videos saved from Research. Each saved item has a **Recreate** button. Recreate uses the saved **recreate-content skill** to read the reference editing style, then edits the user's footage to match it: picks source clips, finds the best moments, grades every clip to match, cuts to the beat, and sends the result to Content. |
| **Edit** | The user picks a clip or long video from Footage and picks one saved editing skill. There are 7 MOF talking-head skills and 2 TOF montage skills (Gym Edits and Vlog Edits). The worker renders the full edit and sends it to Content. |
| **Style Menu** | A separate tab with one card per style. Each card shows a short preview of that editing style. For styles that have a kit reference video, play that clip. For all styles, allow a real 4 s preview on the user's chosen clip. |
| **Content** | Finished videos from Recreate and Edit. Shows status, player, download and source. This is the output tab. |

The four-part short-form method inside every MOF edit:

1. Cut dead space (pauses, fillers, stutters, repeated starts).
2. Add captions, 2-3 words per line, lower third, active word highlighted.
3. Add word-mapped B-roll or cards every 2-3 s.
4. Add music under the voice, with ducking when the voice speaks.

TOF edits are music-only: cut the clips on the beat of a song the user owns.

---

## 2. Decisions needed before coding

Answer these first. They change the data model and the worker.

1. **Which 7 styles are the MOF skills?**
   The current repo has 8 talking-head style kits: Papercut, Skylight, Graphite,
   Eclipse, Lightbox, Amethyst, Cortex and HyperFrames. It also has 2 TOF kits:
   Gym Edits and Vlog Edits. The new outline says 7 MOF + 2 TOF = 9 skills.
   Confirm which talking-head kit is not a skill, or add the missing 8th skill.
2. **Where do the 9 editing skills and the recreate-content skill come from?**
   Provide the skill folders or zips (for Claude Code these are usually
   `SKILL.md` plus `scripts/`, `references/` and `assets/`). Codex cannot read
   skills saved in a Claude account. They must be copied into this repo or
   supplied as files.
3. **What is the data source for Instagram and TikTok?**
   Official APIs only expose accounts the user owns and authorizes. They do not
   allow public creator discovery. Pick one:
   - **A:** YouTube is automatic through the official YouTube Data API. Instagram
     and TikTok creators are added manually with links and metrics the user
     enters. No scraping.
   - **B:** Use a licensed third-party social data provider for public
     Instagram/TikTok stats. This adds a paid account and API key.
   - **C:** Connect only the user's own Instagram Business and TikTok accounts
     through their official APIs. This does not cover other creators.
4. **Start fresh or reuse the current repo?**
   Recommended: start a clean app and copy proven code from this repo:
   - media helpers, cleanup, word remapping, style engines and recipe logic;
   - the `style-kit/` folder;
   - the existing Supabase migrations as schema reference;
   - the backend tests as behavior reference.
   Do not copy the old nav, old page layout or unused phases.
5. **Single user or full accounts?** Recommended: Supabase Auth is kept, but
   there is one workspace per user. Drop the project switcher for v1.

---

## 3. Cut from v1 (do not build)

These were built in the old repo. They are not part of the new outline. Skip
them to reduce build time and bugs.

- Google Drive OAuth and folder sync. Use direct upload only.
- Insights, YouTube publishing, scheduling, performance snapshots, comment sync
  and comment replies.
- Brand Kit editor and Production Studio (logos, watermarks, intros/outros,
  extra studio trims). Add later only if a style needs them.
- Projects page and project switcher. Use one workspace per signed-in user.
- Separate Repurpose page and Gemini "clip ideas" (15-90 s). Replace with the
  Footage long-form split into MOF and TOF.
- AI script writer, AI voiceover/TTS, and multi-take voice selection.
- Manual beat-grid editor. Auto BPM and beat detection is enough for v1.
- Cloudflare R2 adapter, Redis queue, deployment pipelines.
- Fake previews, placeholder metrics, scraped social data.

Keep from the old repo:

- Supabase Auth + private Storage uploads + Postgres job queue.
- FFmpeg/ffprobe media helpers, proxy/thumbnails, scene detection.
- faster-whisper word timestamps.
- Talking-head cleanup plan and audio fix.
- Word remapping onto the cleaned timeline.
- All 10 style engines and 4 s live previews.
- Song upload + BPM/beat/downbeat detection + ducked music mix.
- Reference analysis blueprint and named style recipe (extend them for
  Recreate).
- FastAPI + Next.js structure, typed API client, auth proxy routes.

---

## 4. Architecture

Keep the same proven shape:

```
frontend/                 Next.js 16, React 19, TypeScript, Tailwind 4
backend/                  FastAPI + Python worker
  app/api/routes/         HTTP routes
  app/services/           media, transcription, research, styles, editing
  app/worker/             Postgres queue worker, one handler per job type
style-kit/                style assets and skills (user licensed)
skills/                   editing skills and recreate-content skill (new)
supabase/migrations/      ordered SQL migrations
docs/                     plan, decisions, checks
```

| Layer | Choice |
| --- | --- |
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4, shadcn/ui |
| API | Python 3.12, FastAPI, Pydantic v2, psycopg 3 |
| Database | Supabase PostgreSQL + pgvector |
| Auth | Supabase Auth (email/password) |
| Storage | Supabase Storage, private bucket, signed URLs |
| Queue | Postgres `processing_jobs` table, `FOR UPDATE SKIP LOCKED` |
| Worker | Python process + FFmpeg + faster-whisper + fastembed + OpenCV/PIL |
| Motion graphics | HyperFrames CLI (headless Chromium + FFmpeg) |
| AI analysis | Gemini API (vision + text) for reference style reading and tags |

No separate server for rendering. The worker runs the full edit and writes the
MP4 to storage.

---

## 5. Data model (minimum tables)

Use UUID primary keys and `user_id` ownership on every user-facing row.

| Table | Key fields |
| --- | --- |
| `footage` | `id`, `user_id`, `kind` (`long_form`, `mof`, `tof`), `source`, `status`, `duration_seconds`, `width`, `height`, `storage_key`, `proxy_key`, `thumb_key`, `transcript_status`, `created_at` |
| `footage_segments` | `id`, `footage_id`, `kind` (`mof` or `tof`), `start_seconds`, `end_seconds`, `text`, `description`, `has_face`, `has_speech`, `quality_flags`, `embedding_text`, `embedding_visual`, `source_scene_id` |
| `transcripts` | `footage_id`, `language`, `text`, `words` JSONB (`word`, `start`, `end`), `segments` JSONB |
| `processing_jobs` | `id`, `user_id`, `type`, `status`, `payload` JSONB, `result` JSONB, `attempts`, `lease_until`, `error` |
| `research_creators` | `id`, `user_id`, `platform` (`youtube`, `instagram`, `tiktok`), `handle`, `profile_url`, `external_id`, `last_synced_at`, `status`, `error` |
| `research_videos` | `id`, `user_id`, `creator_id`, `platform`, `external_id`, `url`, `thumbnail_url`, `caption`, `published_at`, `duration_seconds`, `views`, `likes`, `comments`, `outlier_score`, `outlier_label`, `metrics_source` (`api` or `manual`), `raw_metrics` JSONB |
| `saved_items` | `id`, `user_id`, `research_video_id`, `note`, `created_at` |
| `reference_videos` | `id`, `user_id`, `saved_item_id`, `storage_key`, `status`, `duration_seconds` |
| `style_blueprints` | `id`, `user_id`, `reference_video_id`, `version`, `blueprint` JSONB (cuts, shots, captions, palette, motion, audio/BPM), `style_recipe` JSONB, `status` |
| `style_previews` | `id`, `user_id`, `style_id`, `footage_id`, `options` JSONB, `status`, `storage_key`, `plan` JSONB, `error` |
| `style_songs` | `id`, `user_id`, `filename`, `duration_seconds`, `bpm`, `beats` JSONB, `downbeats` JSONB, `storage_key`, `status` |
| `style_edits` | `id`, `user_id`, `style_id`, `skill_id`, `footage_id`, `mode` (`edit` or `recreate`), `reference_video_id`, `blueprint_id`, `options` JSONB, `status`, `progress`, `plan` JSONB, `storage_key`, `error` |
| `content_items` | `id`, `user_id`, `source_type` (`edit` or `recreate`), `source_id`, `title`, `status`, `duration_seconds`, `width`, `height`, `video_key`, `poster_key`, `created_at` |

Add indexes on `footage(user_id, kind)`, `footage_segments(footage_id, kind)`,
`research_videos(creator_id, views DESC)`, `research_videos(creator_id, likes
DESC)`, `research_videos(creator_id, comments DESC)`, and vector indexes for the
two embedding columns.

Add storage cleanup: deleting footage or content removes its proxy, thumb,
render and job files.

---

## 6. Build phases and acceptance checks

Build one phase at a time. Run the checks before moving on. Do not start the
next phase with a broken build.

### Phase 0: Bring in assets and confirm decisions

- Copy `style-kit/` into the new repo. Keep the license files.
- Extract the 9 editing skills and the recreate-content skill into `skills/`.
  Keep each skill's original folder, `SKILL.md`, scripts, references and assets.
- Write `docs/DECISIONS.md` with the answers from section 2.
- Pick sample media for local checks: one long video with speech, one B-roll
  folder, one reference video, one owned song.

**Check:** list of styles matches the skills. Every skill folder has readable
instructions and no secret values.

### Phase 1: Foundation

- Next.js app, FastAPI API, worker process, Supabase project and private bucket.
- Auth, one workspace per user, signed upload flow, job table and worker loop.
- Migrations applied in order; backend test database helper.
- Health route. No placeholder modules.

**Check:** sign up, sign in, upload a file, see it in storage, worker claims a
job and writes a result.

### Phase 2: Footage tab and long-form split

- Upload page for long-form videos and B-roll files.
- Ingest job: probe, proxy, thumbnail, scene cuts, transcription with word
  timestamps, text and visual embeddings.
- Long-form split:
  - **MOF pieces:** windows with speech and a visible speaker, cut on sentence
    boundaries, 10-90 s each.
  - **TOF pieces:** visual B-roll windows, 2-8 s each, no speech required.
  - Save each piece in `footage_segments` and allow extracting a piece as a
    standalone clip.
- Footage tab shows two clear sections: **MOF (talking head)** and **TOF
  (B-roll)**, with filters, thumbnails, duration, transcript text, tags and
  delete. A B-roll upload goes straight into TOF.
- Manual move between MOF/TOF, trim and rename.

**Check:** upload one long-form video; it produces both MOF and TOF pieces. The
TOF section shows the uploaded B-roll. Search by text and visual tags returns
relevant pieces.

### Phase 3: Style Menu tab and style previews

- Style registry with the confirmed 9 or 10 styles, family, engine and inputs.
- Separate `/styles` tab. Each card shows name, family, short description and a
  real preview:
  - kit reference clip when one exists;
  - poster frame otherwise;
  - **Preview on my clip** renders the real 4 s preview on a chosen MOF/TOF
    clip.
- Reuse the existing per-style engines and templates from the old repo. All
  assets come from `style-kit/`. Never read from `~/.claude` or `~/.gym-edits`.
- Song upload for Gym Edits and Vlog Edits: BPM, beat grid and downbeat
  detection. Show filename, BPM and duration.
- 1080x1920 final, 540x960 preview, 30 fps. Save MP4 and poster in storage.

**Check:** all styles render a real preview with video and audio. Gym/Vlog do
not render without a song. No placeholder previews.

### Phase 4: Edit tab and Content tab

- Edit tab: choose a MOF or TOF clip (or a long video), then choose a skill.
  - MOF skills = the 7 talking-head styles.
  - TOF skills = Gym Edits and Vlog Edits.
  - Show only valid inputs for the chosen skill.
- Port each Claude editing skill into worker code:
  - keep the skill's creative rules in a data file and prompt template;
  - replace Claude-only file tools with server functions;
  - render with the existing style engine + FFmpeg.
- MOF full edit job:
  1. Build cleanup cuts from word timestamps; remove dead space and fix audio
     (noise reduction, high-pass, loudness normalization).
  2. Remap words onto the cleaned timeline.
  3. Group captions to 2-3 words per line, lower third, active word highlight.
  4. Cycle B-roll or cards every 2-3 s, mapped to the spoken words, using the
     kit's own assets or TOF clips when the skill needs B-roll.
  5. Render the full clip in the chosen style, canvas 1080x1920 for portrait,
     1920x1080 for landscape, 1080x1080 for square.
  6. Mix an optional user song under the voice with sidechain ducking.
  7. Cap length at 90 s.
- TOF full edit job:
  - cut selected TOF clips on the detected beats/downbeats;
  - use the shorter of clip length and song length;
  - apply the skill's typography, overlays, transitions and grade.
- Every finished edit creates a `content_items` row.
- Content tab: list, filter by source, status, video player, download, delete.

**Check:** one MOF edit and one TOF edit through API + worker + UI. Check real
duration, resolution, audio, captions, beat cuts and download.

### Phase 5: Research tab and Saved tab

- Creator input accepts a YouTube handle, channel URL or search name.
- YouTube sync job uses official YouTube Data API v3: list short videos (<= 3
  min), read views, likes, comments, published date and thumbnail.
- Compute outlier score per creator: compare each video with the creator
  median (or a robust median of the last 30 videos / 90 days). Label outliers
  (for example `3x median`). No score with fewer than 5 videos that have views.
- Research table: sort by outlier, views, likes, comments, date. Filters:
  platform, creator, duration. Show outlier badge and metrics.
- Add Instagram/TikTok per the decision in section 2. If option A, allow manual
  creator and video entries; mark `metrics_source=manual`. Do not scrape.
- Save button on any research video. Saved tab lists saved items with
  thumbnail, metrics, creator, open link and Recreate button.
- Deleting a creator or saved item removes only its rows, not shared data.

**Check:** add a real YouTube creator and see sorted videos; import a YouTube
video URL; save an item and see it in Saved. Check sorting by every metric.

### Phase 6: Recreate flow

This is the main new feature. It connects Saved, reference analysis, style
recipes, footage matching and grading.

1. The user clicks **Recreate** on a saved video.
2. If the reference file is not uploaded yet, ask for the reference video file.
   Platform APIs do not provide downloads for YouTube, Instagram or TikTok.
   Store the file and link it to the saved item.
3. Reference analysis job:
   - hard cuts with PySceneDetect;
   - per-shot frames, framing, motion, palette;
   - on-screen text and shot role with Gemini vision;
   - caption look (words per line, casing, position, highlight), zoom,
     transitions, grade;
   - audio/BPM/beat grid and cut-on-beat score.
4. Save a versioned style blueprint. Run the **recreate-content skill** on the
   blueprint to produce a style recipe: style family, closest named style,
   parameters (cut length, text style, palette/grade, beat, zoom, transitions).
   Keep timing and measurements deterministic in code; use AI only for vision
   labels and creative matching.
5. Footage match:
   - read the source footage library (MOF for talking segments, TOF for B-roll
     slots);
   - rank candidate moments per blueprint shot with MiniLM text + CLIP visual
     similarity;
   - prefer clips that match on-screen action and grade;
   - group edits by subject/place when possible.
6. Grade every selected clip to match the reference: compute reference palette
   and brightness/contrast/saturation, apply FFmpeg color correction, and
   normalize all clips before compositing.
7. Cut to the reference rhythm and beat map. Build a timeline plan with clip
   trims, words/captions, cards, music and sound cues.
8. Render, save a `content_items` row, open it in Content. Show reference and
   output side by side for review.

**Check:** one full Recreate job from a saved video through reference upload,
blueprint, recipe, match, grade, beat cut, render and Content playback. Verify
the plan shows the matched moments and the output duration matches the target.

### Phase 7: Hardening and handover

- Tests for auth, upload, long-form split, style previews, full edits, research
  outlier math, saved flow, recreate plan and worker failure/retry.
- Live check with real media on all styles.
- Browser check of every tab with no console errors or failed requests.
- Clean up test data and temp files. No secrets in files or logs.
- Short README with setup, env vars, commands and limits.

**Check:** fresh setup from README works. Backend tests, frontend typecheck and
production build pass.

---

## 7. Details that matter

### Long-form split rules

- Use word timestamps to find speech spans and sentence boundaries.
- MOF: must have speech, speaker visibility, and no long silent gap. Target
  15-60 s per clip, hard limits 10-90 s.
- TOF: 2-8 s windows inside long scenes. Split every 3-5 s when a scene is
  longer than 8 s. If a scene has no speech, keep it; if it has speech, keep the
  best visual window.
- Store a short Gemini description and tags for each piece.
- Let the user edit or override the classification.

### Reference analysis limits

- Hard cuts only in v1. No SFX classification or ML person matte.
- Gemini vision limits the number of frames per job (default 16) to keep cost
  and time low.
- The reference video must be an uploaded file. Do not add scrapers or
  undocumented download endpoints.

### Grading

- Compute the reference palette from sampled frames (mean/std in RGB or Lab).
- Apply one FFmpeg color chain to every selected clip before the timeline
  render.
- Store the chain in the timeline plan so the result is reproducible.
- Do not grade the user's original footage permanently; grade a render copy.

### Music and beat cut

- Songs must be files the user owns or licenses. Never bundle unlicensed music.
- Detect BPM, beats and downbeats with numpy + FFmpeg.
- For TOF, cut on beats/downbeats and loop the song when the clip is longer.
- For MOF, loop the song from a downbeat and duck it under the voice with
  `sidechaincompress` + `amix` + `alimiter`.

### Security and data

- All `/api/v1/*` routes except health need Supabase auth.
- Private bucket only; short-lived signed URLs; backend proxy routes for video
  streams in the browser.
- Never expose `SUPABASE_SECRET_KEY`, database URL, Gemini key or social API
  keys in `NEXT_PUBLIC_*` variables.
- Official APIs and user-provided data only. No scraping and no fabricated
  metrics.

---

## 8. Resources needed

### Accounts and keys

| Resource | Needed for | Notes |
| --- | --- | --- |
| **Supabase project** | Auth, Postgres, pgvector, private Storage bucket | Need project URL, publishable key, secret key and DB connection string. Apply migrations in order. Create private bucket `content-engine`. |
| **Google AI Studio / Gemini API key** | Footage descriptions/tags, reference vision analysis, on-screen text reading | Already used in the old repo. Set a spend limit. Worker-only secret. |
| **YouTube Data API v3 key** | Research creator sync, search, video metrics | Google Cloud project, enable YouTube Data API v3, restrict key to that API. |
| **Social data provider (only if option B)** | Public Instagram/TikTok creator metrics | Paid vendor account and API key. Confirm terms allow this use. |
| **OpenAI/Codex account** | Building the app with Codex | Not used by the app at runtime. |
| **Google Cloud OAuth client** | Only if YouTube publish/comments are added later | Skip for v1; not needed for read-only research. |
| **Hugging Face token (optional)** | Only if using gated models such as speaker diarization | Skip if using the default faster-whisper and fastembed models. |

### Software and binaries

Install these on the API/worker host and local dev machine:

- Python 3.12, `pip`, virtualenv
- Node.js 22.19+ and npm (Next.js and HyperFrames)
- FFmpeg and ffprobe with `libass`, `zoompan`, `sidechaincompress` and `amix`
- A headless Chromium build; system libraries for Chromium
- HyperFrames CLI (`npx hyperframes`, pinned version `0.10.46`) or local binary
- Fonts: display fonts needed by the style kits plus DejaVu fonts for fallback
- For Linux servers: fontconfig and the fonts in the kit

Python packages (see `backend/pyproject.toml` in the old repo):

- API: `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`,
  `psycopg[binary,pool]`, `pyjwt[crypto]`, `httpx`, `cryptography`,
  `fastembed`
- Worker: `faster-whisper`, `scenedetect`, `opencv-python-headless`, `pillow`,
  `numpy`
- Dev: `pytest`, `httpx`

Frontend packages (see `frontend/package.json`): Next.js 16, React 19,
TypeScript, Tailwind CSS 4, `@supabase/ssr`, `@supabase/supabase-js`,
`lucide-react`, Radix/shadcn components, `sonner`, `zod`, ESLint.

Models downloaded and cached by the worker:

- Whisper `base.en` (faster-whisper)
- MiniLM `sentence-transformers/all-MiniLM-L6-v2` (fastembed)
- CLIP `Qdrant/clip-ViT-B-32-vision` (fastembed)

### User-owned assets to provide

| Asset | Where it goes | Notes |
| --- | --- | --- |
| **Style kits** (10 folders/zips) | `style-kit/` | Papercut, Skylight, Graphite, Eclipse, Lightbox, Amethyst, Cortex, HyperFrames, Gym Edits, Vlog Edits. Keep licenses. The old repo already has these copied in. |
| **7 MOF editing skills** | `skills/mof/` | Claude skill folders or zips. Confirm exact names and the count difference. |
| **2 TOF editing skills** | `skills/tof/` | Gym Edits and Vlog Edits skill folders/zips. |
| **Recreate-content skill** | `skills/recreate/` | The skill that reads a reference and writes the editing recipe. Needed for Saved -> Recreate. |
| **HyperFrames skill/reference** | `style-kit/hyperframes/` | Old repo has `STYLE.md`; copy the full skill if it has templates/assets. |
| **Reference videos** | Upload in app or `fixtures/` | Current kit has real reference clips for Eclipse, Lightbox, Amethyst, Cortex, Gym Edits and Vlog Edits. Add examples for Papercut, Skylight, Graphite and HyperFrames if available. |
| **Owned songs** | Upload in app | At least one track for Gym Edits and Vlog Edits, and one for MOF music beds. |
| **Sample footage** | Upload in app | One long-form talking video with clean speech, a B-roll folder, and a reference video. |
| **Fonts** | `style-kit/` or app font folder | Keep font licenses. |

### Environment variables

Backend (`backend/.env`):

```
ENVIRONMENT=development
CORS_ORIGINS=http://localhost:3000
DATABASE_URL=postgresql://...
SUPABASE_URL=https://<ref>.supabase.co
SUPABASE_JWT_SECRET=
SUPABASE_JWKS_URL=
SUPABASE_JWT_AUDIENCE=authenticated
SUPABASE_SECRET_KEY=
SUPABASE_STORAGE_BUCKET=content-engine
API_PUBLIC_URL=http://localhost:8000
FRONTEND_URL=http://localhost:3000
FFMPEG_BINARY=ffmpeg
FFPROBE_BINARY=ffprobe
MODELS_CACHE_DIR=
TRANSCRIPTION_ENABLED=true
WHISPER_MODEL=base.en
WHISPER_DEVICE=cpu
WHISPER_COMPUTE_TYPE=int8
EMBEDDINGS_ENABLED=true
EMBEDDING_TEXT_MODEL=sentence-transformers/all-MiniLM-L6-v2
EMBEDDING_IMAGE_MODEL=Qdrant/clip-ViT-B-32-vision
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
YOUTUBE_API_KEY=
YOUTUBE_API_BASE_URL=https://www.googleapis.com/youtube/v3
HYPERFRAMES_BINARY=
HYPERFRAMES_VERSION=0.10.46
HYPERFRAMES_BROWSER_PATH=
HYPERFRAMES_LIBRARY_PATH=
HYPERFRAMES_FONTCONFIG_FILE=
STYLE_EDIT_MAX_SECONDS=90
# Third-party social provider (only for Research option B)
SOCIAL_DATA_API_KEY=
```

Frontend (`frontend/.env.local`):

```
NEXT_PUBLIC_SUPABASE_URL=https://<ref>.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=
BACKEND_URL=http://localhost:8000
```

Limit defaults to keep: `MAX_UPLOAD_BYTES`, `MAX_VIDEO_SECONDS`,
`CLIP_MIN_SECONDS`, `CLIP_MAX_SECONDS`, `REFERENCE_MAX_*`,
`MATCH_CANDIDATES`, `MATCH_MIN_SCORE`, `RENDER_MAX_SECONDS`,
`STYLE_EDIT_MAX_SECONDS`, `RESEARCH_MAX_VIDEOS`,
`RESEARCH_WINDOW_VIDEOS`, `RESEARCH_WINDOW_DAYS`, `RESEARCH_MIN_VIDEOS`.

---

## 9. What to reuse from the current repo

| Old repo path | Use in rebuild |
| --- | --- |
| `backend/app/services/media.py` | Keep: FFmpeg/ffprobe, proxy, thumbnails, cut and audio fix, music mix. |
| `backend/app/services/transcription.py`, `embeddings.py` | Keep: word timestamps and MiniLM/CLIP embeddings. |
| `backend/app/services/cleanup.py`, `style_edit.py` | Keep: dead-space plan, word remap, music ducking. |
| `backend/app/services/styles.py`, `style_engines.py`, `style_*.py`, `style_kit.py` | Keep and trim: style registry and per-style full/preview renderers. |
| `backend/app/services/style_recipes.py` | Extend: map reference blueprint to a style recipe for Recreate. |
| `backend/app/services/references.py`, `frame_analysis.py`, `audio_analysis.py`, `gemini.py` | Keep and extend: cut/frame/palette/vision analysis and blueprint. |
| `backend/app/services/youtube.py`, `research.py` | Keep: YouTube read-only adapter and outlier math. Add manual IG/TikTok source. |
| `backend/app/services/recreation.py`, `recreation` repo/routes | Reference only: take matching/timeline ideas; rebuild for the new Recreate flow with grading and beat cuts. |
| `backend/app/worker/` queue and handlers | Keep pattern; replace handlers with new job list. |
| `backend/app/assets/styles/`, `backend/app/assets/fonts/` | Keep: posters and fallback fonts. |
| `style-kit/` | Keep all; source of truth for style templates and assets. |
| `docs/PLAN-SHORT-FORM.md`, `PHASE-*.md` | Read for lessons and limits; do not treat as current scope. |
| `backend/app/services/brand.py`, `studio.py`, `insights.py`, `google_drive.py`, `youtube_account.py` | Do not copy (cut from v1). |
| `frontend/src/components/content/style-menu.tsx` | Reference: reuse preview, song upload and full-edit UI pieces in new pages. |
| `frontend/src/app/api/...` proxy routes | Keep pattern: authenticated video stream routes. |
| `backend/tests/` style, cleanup, schema and worker tests | Reference: copy tests for kept modules and adapt. |

---

## 10. How to work with Codex

Give Codex one phase at a time. Do not ask for all tabs in one prompt.

Rules for every prompt:

1. Read this file and `docs/DECISIONS.md` first.
2. Keep secrets out of code, logs, chat and commits. Use `.env` files and
   `.env.example` templates.
3. Use real data and real renders. No fake previews, fake metrics or mock
   results in the app.
4. Keep one migration per schema change and apply migrations to the test DB.
5. Make the smallest check that covers the change: compile/typecheck, focused
   worker tests, one live render path per phase.
6. At the end of each phase, report what changed, what was checked, and what
   was not checked.
7. Do not commit or push unless the user asks.

Starter prompt for Codex:

> Read `docs/CODEX-REBUILD-PLAN.md` and `docs/DECISIONS.md`. Build Phase 1
> (foundation) only: Next.js app, FastAPI API, Postgres worker, Supabase auth
> and private storage uploads, migrations, health route and a smoke test. Do not
> build later phases yet. Follow the cut list in the plan and keep secrets in
> `.env` files.

---

## 11. Final checklist

- [ ] Decisions recorded (7 MOF skills, IG/TikTok source, repo strategy).
- [ ] Style kits and 9 editing skills + recreate-content skill copied into repo.
- [ ] Footage tab: MOF and TOF separated; long-form split works; B-roll upload
      works.
- [ ] Research tab: creator link works; sorted metrics; outliers marked.
- [ ] Saved tab: save, Recreate button, style blueprint and recipe.
- [ ] Recreate: best moments picked, every clip graded, beat cuts, result in
      Content.
- [ ] Edit tab: 7 MOF + 2 TOF skills selectable; full edits render and land in
      Content.
- [ ] Style Menu tab: real preview per style; live 4 s preview on own clip.
- [ ] Content tab: player, download, delete.
- [ ] Music: owned songs only, BPM/beats detected, voice ducking on MOF.
- [ ] Checks pass: backend tests, frontend typecheck/lint/build, one live render
      per style, browser check of all tabs.
- [ ] No secrets in repo; no scraped data; docs updated.
