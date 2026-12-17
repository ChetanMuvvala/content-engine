# HyperFrames spike

Status: **passed** on this VM.

HyperFrames (HeyGen, Apache-2.0) was tested with a 6-second 9:16 caption
composition. It rendered a real MP4 with animated word-level captions, a hook
card, base footage and an audio track. No HeyGen account or API key was needed.

- Test video: [docs/spikes/hyperframes/spike.mp4](spikes/hyperframes/spike.mp4)
- Frames: [docs/spikes/hyperframes/frames.png](spikes/hyperframes/frames.png)
- Source: [composition.html](spikes/hyperframes/composition.html),
  [overlay.html](spikes/hyperframes/overlay.html)

## What was tested

The test project was built in `/tmp/hf-spike` with HyperFrames CLI 0.10.46.

- 1080x1920, 6 seconds, 30 fps.
- Base video: `<video muted>` with a generated test pattern.
- Audio: `<audio>` with a generated voice-like tone.
- Three caption lines. Each word turns yellow and scales up while it is spoken.
- A hook pill slides in at the top and a progress rule fills across the clip.
- All animation runs on one paused GSAP timeline registered on
  `window.__timelines.main`.

A second composition (`overlay.html`) rendered the same captions to a
transparent WebM, which was composited over the base with FFmpeg.

## Results

| Check | Result |
| --- | --- |
| Lint | 0 errors, 0 warnings on a clean project folder. |
| Full render (`out.mp4`) | 1080x1920, 30 fps, 6.0 s, H.264 + AAC stereo 48 kHz, 2.7 MB. Rendered in 10.4 s with 2 workers at draft quality. |
| Render metadata | `hyperframes_renderer=hyperframes`, `hyperframes_version=0.10.46`. |
| Visual check | Extracted frames show the hook pill, readable captions and the yellow active word moving across the line. All caption lines fit inside the frame after the font size fix. |
| Audio check | Output is not silent. `volumedetect` on the quiet test tone gave mean -42.2 dB and max -34.9 dB. |
| Transparent overlay | `overlay.webm` rendered in 15.8 s (6.0 s, 450.6 KB, VP9). FFmpeg composited it over the base with audio into a valid 1080x1920 H.264/AAC MP4. The base footage shows through the transparent areas. |
| Preview resolution | `--resolution 540x960` is rejected. The flag accepts named presets (for 1080p, 4K, 1440p, square variants) and upscales, not custom downscales. |

## VM setup that made it work

This VM has Node v24.22.1 and FFmpeg at `/tmp/static-ffmpeg` (not on PATH).
There is no sudo access. The Playwright Chromium on the machine fails to start
because 20 shared libraries are missing. The Ubuntu apt lists are empty and the
archive did not answer.

Workaround: use the `@sparticuz/chromium` npm package. It ships a headless
Chromium (158.0.8127.0) and its needed libraries.

1. Install it in `/tmp/hf-chrome`: `npm i @sparticuz/chromium`.
2. Call `chromium.executablePath()`. It unpacks `/tmp/chromium` (211 MB) and
   `/tmp/fonts` (Open Sans). `/tmp/chromium` runs with zero missing libraries
   when the library path is set.
3. Unpack `node_modules/@sparticuz/chromium/bin/al2023.tar.br` with
   `brotliDecompressSync` + `tar -xf` into `/tmp/hf-chrome/libs`.
4. Render with these environment values:

   ```
   PATH=/tmp/static-ffmpeg:$PATH
   HYPERFRAMES_BROWSER_PATH=/tmp/chromium
   LD_LIBRARY_PATH=/tmp/hf-chrome/libs/lib
   FONTCONFIG_FILE=/tmp/fonts/fonts.conf
   ```

These `/tmp` files do not survive a VM restore or checkpoint. Phase 9 needs a
bootstrap step (a small install script for hosts without apt, or a Docker image
with Chromium installed) before the worker can render.

## Limits and notes

- **One composition per project folder.** `hyperframes lint` fails when a
  second HTML file with `data-composition-id` sits next to `index.html`. Generate
  one temp project folder per render.
- **Background shell jobs get cancelled.** A render started as a background job
  from the terminal was ended with `render_cancelled_parent_exited` after the
  command returned. Run the CLI inside the worker process and wait for it. The
  worker needs a job timeout above the render time.
- **Fonts.** `fc-list` is not installed, so HyperFrames prints a font warning.
  Text still rendered. For production, bundle the caption fonts in the project
  with `@font-face` instead of relying on system fonts.
- **GSAP is loaded locally.** Download `gsap.min.js` into the project instead of
  using a CDN, so a render never depends on the network.
- **Software GPU.** The render fell back to screenshot capture with software
  GPU because the headless shell did not support the faster path. It worked.
- **Keyframes.** A base clip with one keyframe per 6 s triggered a sparse
  keyframe warning. Encode base clips with a keyframe about every second
  (`-g 30`) for faster seeking.
- **Text fit.** Fixed 104 px words clipped a four-word line at the frame edge.
  Wrapping and 80 px words fit cleanly. The caption template must measure or
  wrap lines.
- **Audio.** HyperFrames mixed and encoded the `<audio>` element correctly.
  FFmpeg still gives more control for voice, music ducking and SFX in Phase 9.

## Decisions for Phase 9

1. FFmpeg builds the base video timeline and the audio mix (voice, music with
   ducking, SFX). HyperFrames renders the final MP4 in one pass: muted base video
   as `<video>`, the mixed audio as `<audio>`, plus HTML/CSS/GSAP captions and
   motion cards. The transparent WebM overlay path also works and stays as a
   fallback.
2. Generate one temp HyperFrames project per render, with local GSAP and fonts.
   Run `npx hyperframes render --quality draft|looks --fps 30 --workers 2`.
3. For the 540x960 preview, author a 540x960 composition (scale sizes by 0.5) or
   use one FFmpeg downscale of the draft render. Do not use `--resolution` for
   downscaling.
4. Add a worker bootstrap for Chromium and its libraries, and fail the render
   job with a clear error when the browser or FFmpeg is missing.

The original action plan is in [PLAN-SHORT-FORM.md](PLAN-SHORT-FORM.md).
