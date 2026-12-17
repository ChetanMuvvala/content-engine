# HyperFrames style reference

This folder fills the missing "hyperframes edit" style. The source is the
`hyperframes` skill in the Freebuff account.

| Field | Value |
| --- | --- |
| Style id | `hyperframes` |
| Display name | HyperFrames |
| Family | Talking head (also works with voiceover or music only) |
| Render engine | HyperFrames: HTML/CSS/GSAP rendered to MP4 with `npx hyperframes` |
| Reference video | None supplied |
| Style menu preview | 3-4 s sample rendered from the chosen video at 540x960 |

## Look

- Clean editorial motion design built around the speaker. It has no fixed
  palette or font. It takes colors, fonts, logo and watermark from the Brand
  Kit. With no Brand Kit, it uses a neutral ground and one accent from the
  footage.
- 9:16, 1080x1920, 30 fps final. 540x960 preview. The speaker stays centered.
- Captions: 2-5 words per group, active word highlighted, inside the safe area
  above the app UI and never over the speaker's face.
- Cards and overlays: one idea per card. Kinetic text, callouts, step lists,
  simple charts, quotes or product details. The face stays visible.
- Motion: punch-ins on emphasis, B-roll cuts on sentence boundaries, short
  eases, no jumps.
- Sound: voice, optional music bed ducked under the voice, and SFX on visible
  actions.

## Build rules

- Follow the HyperFrames contract: timed `clip` elements, one paused timeline
  per composition, deterministic renders, no network fetches, separate audio
  elements, bundled fonts, `assets/...` paths and no CSS filters on footage.
- Read these skill guides before the build: `references/types/vertical.md`,
  `references/captions.md`, `references/overlays.md`, `references/motion.md`,
  `references/format.md`, `references/sound.md`, `references/look.md`.
- Bundle GSAP and the OFL fonts in the repo. Do not use a CDN.
- Use the user's footage and Brand Kit. Do not copy another creator's words,
  face or brand.
- Render the CLI as a foreground child of the worker. Long jobs fail when a
  background child outlives its parent.

## Inputs

- Talking-head clip or voiceover with word timestamps.
- Optional B-roll and optional licensed music.
- Optional Brand Kit.

## Style menu card

- Copy: "Clean motion-graphics edit: your speaker plus animated captions,
  keyword cards and simple overlays in your brand colors."
- Preview clip: rendered from the chosen video when the style is built.
- Status: not built yet.
