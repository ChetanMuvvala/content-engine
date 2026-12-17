# Short-form plan after Phase 8

Phases 1-8 build the full pipeline: footage library, reference analysis,
recreation, research, Brand Kit, Production Studio, publishing and insights.
This plan turns it into a short-form content engine that matches the product
shown in the walkthrough (drop a long video, cut it into indexed pieces, find an
outlier, recreate its edit with your footage and Brand Kit, reply to comments).

This is a plan. A HyperFrames spike verified the renderer
(see [SPIKE-HYPERFRAMES.md](SPIKE-HYPERFRAMES.md)). Phase 9 implementation has
started; steps 1-4 of the build order are done.

## 0. Named styles and style menu (current direction)

The engine uses the style kits in `style-kit/`. The user holds the licenses for
the tools and assets. There are 10 styles.

| Style | Family | Render engine | Reference video |
| --- | --- | --- | --- |
| Papercut | Talking head | HyperFrames | No |
| Skylight | Talking head | HyperFrames | No |
| Graphite | Talking head | HyperFrames | No |
| Eclipse | Talking head | HyperFrames | Yes (`style-kit/eclipse/`) |
| Lightbox | Talking head | HyperFrames | Yes (`style-kit/lightbox/`) |
| Amethyst | Talking head | HyperFrames | Yes (`style-kit/amethyst/`) |
| Cortex | Talking head | Python (OpenCV, PIL, numpy) | Yes (`style-kit/cortex/`) |
| HyperFrames | Talking head | HyperFrames | No |
| Gym Edits | Music only, beat cuts | Python | Yes (`style-kit/gym-edits/`) |
| Vlog Edits | Music only, beat cuts | Python | Yes (`style-kit/vlog-edits/`) |

"HyperFrames" is the former "hyperframes edit". Its source is the `hyperframes`
skill in the Freebuff account. Its style reference is
[`style-kit/hyperframes/STYLE.md`](../style-kit/hyperframes/STYLE.md).

Reference videos now exist for Amethyst, Cortex, Eclipse, Lightbox, Gym and
Vlog. Papercut, Skylight, Graphite and HyperFrames have no reference video.
They build from their guides and kit stills.

Build order:

1. **Done:** Style registry and shared timeline schema. Added the style id, the
   family (`talking_head` or `tof`), the preview contract and timeline
   `schema_version 1.1` with a `style` block.
2. **Done (v1):** Style menu and the preview contract. The Content page has a
   chosen-video selector and one card per style. Each card shows the real
   reference clip when the kit has one, or says "No reference clip yet". A
   style that is not built says so. No fake previews.
3. **Done:** Talking-head core. The Footage preview dialog builds a
   deterministic plan from word timestamps (pauses over 0.35 s, filler words,
   repeated starts, leading/trailing silence), lets the user choose each cut,
   and applies only the approved cuts plus audio cleanup (noise reduction,
   high-pass filter, loudness normalization) to a new cleaned clip. The worker
   job `cleanup_footage` makes a child footage asset and ingests it, so the
   cleaned clip gets its own proxy, thumbnail, transcript and search index.
4. **Done:** Graphite, the first full style, plus a 4 s live preview of the
   chosen video connected to the style menu. The worker job
   `render_style_preview` builds a deterministic plan from word timestamps
   (white captions with one red glowing word, a hard cut to a grey graph-paper
   card with a title, one greyscale 3D object and an optional handwritten
   subtitle), renders it with the Graphite kit HyperFrames template and the
   user's clip and voice, stores the MP4, and the Content style menu polls the
   preview, then plays the real 540x960 (or 960x540 landscape) result. Other
   styles still say live preview is not built yet.
5. **Done (v1):** Remaining talking-head styles: Papercut, Skylight, Eclipse,
   Lightbox, Amethyst, Cortex and HyperFrames. Each has a real 4 s live preview
   in the style menu, rendered from `style-kit/` assets by a per-style engine
   (`style_<id>.py`) behind the shared `style_kit`/`style_engines` contract.
   Limits: no ML person matte (CSS mask or full-frame flash instead); landscape
   and square clips letterbox the vertical kit layouts except HyperFrames, which
   is responsive; Eclipse, Lightbox and Cortex use simplified card scenes.
6. **Done (v1):** Gym and Vlog beat preview. The user uploads a song they own
   (presigned upload, max 60 MB); the API analyzes BPM, beat grid and downbeats
   with numpy + FFmpeg and the style menu shows filename, BPM, beats and
   duration. Gym Edits and Vlog Edits cut a 4 s preview from the chosen clip on
   that beat, with optional big word or title/place options. A full-length beat
   editor/render is not built yet.
7. **Done (v1):** Full-length style edits. The worker job `render_style_edit`
   implements the four-part short-form method inside the app: it cuts dead
   space from word timestamps (stutters, filler, pauses) with FFmpeg and audio
   repair, remaps the words onto the cleaned timeline, renders the complete
   style plan (`full=True`) across the whole clip in the chosen named style,
   and mixes an optional user song under the voice with a sidechain compressor
   for talking-head styles. Gym Edits and Vlog Edits render full length cut on
   the song's beat. Edits save to `style_edits` (migration
   `20261217000011_phase9_style_edits.sql`), are capped at 90 s, and the Content
   style menu shows the cut-dead-space toggle, optional music bed, progress,
   video player, MP4 download and recent project edits. Limits: no web B-roll
   fetching or generated animations (kit textures, type and objects are used),
   no ML person matte, and the music is a user-owned song picked by the user (no
   mood library or automatic track picker yet).
8. **Done (v1):** Reference-video style recipe (Phase 10 start). The
   deterministic `style_recipes.py` maps a measured blueprint to the closest
   named style with reasons, measured params and alternates. The API serves
   `GET /api/v1/edit-blueprints/{blueprint_id}/style-recipe`; the References
   blueprint panel shows a Named style recipe card and an Open in style menu
   link that preselects the style at `/content?style=<id>`. A full-length
   reference render that applies the measured params is not built yet.

The style menu belongs in Step 2, right after the style registry. Start it with
the real reference clips we have and the kit stills. Add live previews on the
chosen video as each style is built. Gym and Vlog need a user song, so their
preview needs that song before it can render.

## 1. What the engine does today, and what is missing

| Area | Today | Gap for short-form |
| --- | --- | --- |
| Indexing long videos | Transcript with word timestamps, PySceneDetect scenes, CLIP scene embeddings | Scenes can be 30 s or longer. There is no library of 2-8 s B-roll pieces. |
| Repurpose | Gemini suggests 15-90 s clips and extracts each as new footage | Good for talking-head clips, too long for B-roll. No 3-8 s short clip mode. |
| Reference analysis | Cut times, framing, motion, zoom values, palette, transcript, Gemini reading of on-screen text, captions, music style | Blueprint describes the reference only. It does not become an editable style recipe. Reference uses the reference's on-screen text as captions and does not apply its zoom, transitions, SFX or music. |
| Timeline and render | Replace blueprint shots with matched clips, Brand Kit (captions, logo, watermark, intro/outro, fade), FFmpeg | Zoom points are stored but not rendered. No word-by-word captions, no music bed, no SFX, no motion graphics, no cut-on-beat. Original clip audio only. |
| Script and voice | None | No short-form script writer, no voice track concept, no talking-head cleanup (pauses, fillers, retakes), no AI voiceover option. |
| Research | YouTube creators and outliers with real outlier score; Saved collection | Instagram and TikTok are not tracked. Outlier video can only become an uploaded reference, never a direct "recreate" job. |
| Comments | Sync, reply (typed text), ignore | No AI reply drafts. |

## 2. Which to build first: with a reference, or without one?

**Build the no-reference editor first. Then add the reference style layer on top.**

A reference video only describes a style: cut rhythm, caption look, text
placement, pacing, sound. To apply that style to the user's footage, the engine
still needs the things that the no-reference editor must provide first:

1. A script and a voice track (the user's talking take, an uploaded voiceover, or
   an AI voiceover). The reference's words are not the user's words.
2. A B-roll library of short pieces, so the engine can cut to something new
   every 1.5-3 seconds.
3. Word-level captions with an active-word highlight and a real style layer
   (motion text, cards, zoom, transitions, music, SFX).
4. Talking-head cleanup: remove pauses, fillers and retakes.

Once these exist, "recreate a reference" is much smaller: read the measured
style from the reference, pick the closest style recipe, and set its numbers
(cut length, text style, zoom amount, beat) from the blueprint.

The no-reference editor also gives usable output immediately and fixes the
current 30 s clip problem. The reference flow is the long-term differentiator,
but it is the second step, not the first.

The walkthrough flow is preserved:

```
Long video  ->  short B-roll library
Outlier     ->  Save  ->  Recreate (style mode)  ->  Brand Kit  ->  Preview / Render
Own footage ->  Auto edit (no reference)  ->  Brand Kit  ->  Preview / Render
Comments    ->  Draft reply  ->  Edit  ->  Send
```

## 3. Phase 9 - Short-form core (no reference)

Goal: choose one idea or take, get a finished 9:16 short with word-level
captions, B-roll cuts, Brand Kit and optional music.

### 9.1 Short B-roll library

- Add a B-roll split step for every long-form asset. Input pieces:
  - existing `footage_scenes` cuts;
  - word-timestamped transcript sentence boundaries;
  - fixed 3-8 s windows inside long scenes (2-8 s target, 3-8 s default range).
- Each piece is stored in a new `broll_segments` table: asset id, in/out
  seconds, text (words spoken in that window, if any), short visual
  description, CLIP visual embedding, sentence embedding, and quality flags
  (faces, blur, burnt-in text, motion).
- Embeddings reuse the existing `scene_embeddings` model for visuals and MiniLM
  for text. No new model is needed. Limit work per asset (for example 1 frame
  per second sampled, capped pieces) so CPU indexing stays fast.
- Repurpose page gets a **B-roll (3-8 s)** mode beside **Clip ideas (15-90 s)**.
  New settings: `BROLL_MIN_SECONDS=2`, `BROLL_MAX_SECONDS=8`,
  `BROLL_MAX_PIECES`.

### 9.2 Script and voice track

- **Script writer**: Gemini turns a chosen transcript idea (or a saved content
  idea) into a short script with timed beats: hook, 3-5 beats, close. Target
  20-45 s. Facts stay grounded in the source transcript. The user can edit every
  line before building.
- **Voice options**, in this order:
  1. **Talking-head take**: find the best take in the user's footage from the
     transcript (complete sentences, no long pauses).
  2. **Uploaded voiceover**: user records or uploads a WAV/MP3.
  3. **AI voiceover** (optional, needs a check): Gemini TTS through the existing
     Gemini key, if the account has quota and the voice terms allow it. It is
     off by default.
- New voiceover files use the existing storage and transcription pipeline, so
  they get word timestamps for captions.

### 9.3 Word-level captions and talking-head cleanup

- Build captions from the user's voice track words, not from the reference
  text. Group into 1-4 words per line. Highlight the active word as it is
  spoken (karaoke/word-by-word), not the first word of a segment.
- Bundle a few OFL-licensed display fonts (for example Inter, Montserrat, Anton)
  for caption presets. Phase 7 only ships DejaVu fonts, which look plain for
  short-form. Keep the font license files in the repo.
- Talking-head cleanup: detect pauses over about 0.35 s, filler words
  ("um", "uh", "like" when not needed) and repeated starts from word timestamps
  and the transcript. Show the proposed cuts in the Studio; apply only what the
  user keeps.

### 9.4 Auto Edit engine

- One new worker job `auto_edit` builds the timeline from the script/voice:
  - cuts the voice track at sentence boundaries and cleanup points;
  - places a B-roll piece every 1.5-3 s where the script names something
    picturable, matched with MiniLM + CLIP against the B-roll library;
  - adds punch-in zooms (for example 1.0 -> 1.08) every 2-4 s or on beats;
  - uses a cut rhythm (target average 1.5-2.5 s per shot);
  - applies the Brand Kit and caption preset;
  - optional: user-supplied music with beat markers and volume ducking under
    the voice.
- Timeline document moves to `schema_version 1.1` (backward compatible): clip
  zoom rendered, word-level caption words, transitions (`cut`, `fade`, zoom
  punch, whip), SFX cues, music track. Schema 1.0 timelines stay valid.

### 9.5 Renderer upgrade and UI

- **Renderer**: FFmpeg builds the base video timeline and mixes the audio
  (voice, music, SFX). HyperFrames renders the final MP4 in one pass: muted base
  video, mixed audio, and HTML/CSS/GSAP word-level captions and motion cards.
  The spike proved this path (6 s 1080x1920 at 30 fps in 10.4 s); see
  [SPIKE-HYPERFRAMES.md](SPIKE-HYPERFRAMES.md). The transparent WebM overlay
  path also works and stays as a fallback. Final 1080x1920 at 30 fps, preview
  540x960 (authored at 540x960 or downscaled from a draft render).
- **UI**: The Content page shows the style menu for the chosen video. Each
  card shows a real style sample and a short live preview when available. Pick a
  style -> source or idea -> editable script -> voice -> Brand Kit -> Build ->
  preview in Studio. Phase 10 adds the **Reference style** option: pick an
  analyzed reference or saved template.
- Studio shows one timeline strip (voice clips, B-roll slots, captions, music
  and beat markers). Click a shot to swap B-roll or trim it. Preview before
  final render.

## 4. Phase 10 - Reference style editing

Goal: take an outlier or saved reference and recreate its editing style with
your footage, as in the walkthrough: Save -> Recreate -> preview -> final.

### 10.1 Style profile from a reference

Extend the Phase 4 blueprint with a measured style section:

- cut rhythm (average, median, shortest shot) and whether cuts land on beats;
- zoom moves and punch-ins, transitions actually used;
- caption style: words per line, highlight behaviour, casing, font size and
  position, timing against speech;
- text/card animation, colour grade (brightness, contrast, warmth, palette);
- sound: BPM/beat grid, SFX count and timing, music presence.

Gemini vision labels the style family and describes text/cards; code keeps all
timing and measurements deterministic.

### 10.2 Style recipes

References map to the named styles in `style-kit/` (or a blend of them). Each
style is a parameterised set of templates and FFmpeg settings, so output is
predictable and safe. For a reference, Phase 10 reads the measured style from
the blueprint, picks the closest named style, and sets its numbers from the
blueprint: cut length, caption style, zoom, grade, beat and SFX timing.

Current state (Step 7 v1): `style_recipes.py` does the deterministic mapping,
the API returns the recipe with measured numbers, and the blueprint panel links
to the preselected style in the Content menu. Full-length style edits can now
render the whole clip in any of the 10 named styles; applying the measured
recipe numbers (cut length, zoom, grade, beat/SFX timing) to that full render is
still open.

The user holds the licenses for the style kits. Port their mechanics and assets
into the backend; do not install the skills into Claude Code or `~/.gym-edits`.
Cutout-based styles need a segmentation model and CPU time, so they use a
cached model in the worker and a short preview before a full render.

### 10.3 Recreate flow and review

- Saved outlier or blueprint -> **Recreate** -> choose script source (saved
  content idea, new script from the outlier's hook structure, or your own
  recording) -> recipe (auto-picked from the blueprint, can be changed) ->
  match B-roll -> Studio preview -> final render.
- YouTube outliers stay link-only for analysis, because YouTube does not give
  video downloads through its API. A blueprint needs an uploaded file or Drive
  file. The Recreate button uses the blueprint when it exists and otherwise
  asks for the reference file.
- Review without a full render: preview in low resolution, click a moment to
  leave a text note ("change this clip", "caption here is too long"), rebuild
  only the changed parts. Circle-on-video annotation is a later extra.

## 5. Phase 11 - Research and community parity

- **Instagram and TikTok tracking**: official APIs do not allow general
  third-party tracking. Instagram Graph API and TikTok Display API only expose
  accounts the user owns and authorizes. Plan: add manual tracking for
  Instagram and TikTok links (add account/video URL, enter views, likes and
  comments, compute the same outlier score and labels). YouTube stays automatic.
  No scraping. Automatic Instagram/TikTok tracking needs the user's own
  business accounts connected through their official APIs, as a separate item.
- **Studio reply drafts**: Gemini drafts 2-3 reply options from the comment and
  the content's context; the user edits and sends through the connected
  YouTube account. Copy for other platforms.
- Optional: scheduled sync jobs for comments and performance.

## 6. Resources: what to use and what to skip

| Resource | Verdict | Why |
| --- | --- | --- |
| **HyperFrames** (HeyGen) | **Use (spike passed)** | Apache-2.0. Renders HTML/CSS to MP4 with headless Chrome + FFmpeg. Tested on this VM: 6 s 1080x1920 at 30 fps rendered in 10.4 s. Needs Node 22.19+, FFmpeg on PATH and a Chromium build. Setup and limits: [SPIKE-HYPERFRAMES.md](SPIKE-HYPERFRAMES.md). |
| **Final Phase Lite** | **UX reference only** | MIT, local Claude Code tool that reads local session logs and talks to a local agent. Not a server component. Copy the idea (preview without render, notes per moment), not the tool. |
| **whisperX** | **Later, maybe** | Better word alignment and speaker diarization. Current faster-whisper already stores word timestamps; only add this if caption timing or multi-speaker clips need it. Diarization model has its own terms and a Hugging Face token. |
| **ClearerVoice-Studio** | **Later, maybe** | Speech cleanup and separation for noisy footage. Repo is Apache-2.0, but some bundled model weights have other terms (for example NISQA is non-commercial). Review before shipping any model. Not needed for the first short-form release. |
| **openfilm** | **Skip** | MIT web-shot video editor with a CLI. No documented HTTP API; overlaps with HyperFrames. |
| **DaVinci Resolve skill** | **Skip** | Desktop app on the user's computer. Cannot run on the server. |
| **Papercut, Skylight, Graphite, Eclipse, Lightbox, Amethyst, Cortex, Vlog Edits, Gym Edits, HyperFrames skill** | **Use (style kits)** | The user holds the licenses. Port the mechanics and assets into the backend. Do not install the skills into Claude Code or `~/.gym-edits`. The account `hyperframes` skill is the HyperFrames style reference in `style-kit/hyperframes/STYLE.md`. |
| **Higgsfield** | **Skip** | Paid credits and external AI clips. Not needed. |
| Existing stack | **Reuse** | Gemini, FFmpeg, faster-whisper, OpenCV, PySceneDetect, fastembed (MiniLM + CLIP), Supabase Storage/Postgres, Postgres queue. |

## 7. What is needed from the user

- Optional reference videos for Papercut, Skylight, Graphite and HyperFrames.
  The other styles already have one. The guides and kit stills are enough to
  start the build.
- Music files the user owns or has a licence for. The app never picks or bundles
  unlicensed music. Gym and Vlog need a song before a preview or final render.
- Final Brand Kit assets: fonts or approval to bundle OFL display fonts, logo,
  watermark, intro/outro.
- Decision on AI voiceover: allowed or voice only (default: real voice first).

## 8. Order of work

1. ~~Spike: run HyperFrames on this VM with one captions template.~~ Done:
   see [SPIKE-HYPERFRAMES.md](SPIKE-HYPERFRAMES.md).
2. Phase 9a: style registry + timeline schema -> style menu v1 + preview
   contract -> talking-head cleanup and audio fix.
3. Phase 9b: Graphite full style + live preview in the style menu -> remaining
   talking-head styles (Papercut, Skylight, Eclipse, Lightbox, Amethyst,
   Cortex, HyperFrames). Each adds its preview to the menu. **Done (v1 previews).**
4. Phase 9c: B-roll library -> script/voice track -> word-level captions ->
   auto edit -> Gym and Vlog beat editor against the sample MP4s -> Studio UI ->
   live + browser check and docs. **Gym/Vlog song upload + beat detection + 4 s
   previews and full-length style edits done (v1); B-roll library, script/voice
   track and full beat editor open.**
5. Phase 10: reference style profile -> recreate with any named style ->
   review notes -> live + browser check and docs. **Style recipe + menu
   preselection done (v1); full-length recreate render open.**
6. Phase 11: Instagram/TikTok manual tracking -> AI reply drafts.

Each step keeps the Phase 1-8 rules: no fake data, official APIs only, no
secrets in files or chat, checks and cleanup after each phase.
