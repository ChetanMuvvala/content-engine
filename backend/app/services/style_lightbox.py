"""Lightbox style engine.

Uses the real Lightbox kit template from
`style-kit/lightbox/lightbox-skill.zip`: the `template/lightbox.js` runtime,
`lightbox.css`, `objects.js` (three.js stopwatch and light bulb), the kit fonts
and the vendored GSAP / three.js. The 4 s preview is a miniature Lightbox edit:

- the chosen video in real colour with two-word captions under the chin;
- a white circle wipe into a light grey spotlight scene with one 3D object that
  acts on the key word, an italic line, a bold line and one red label;
- a blur return to the speaker with the remaining captions.

The plan is deterministic from transcript word timestamps.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from app.core.config import Settings
from app.services import style_kit

STYLE_ID = "lightbox"
KIT_FOLDER = "lightbox"
KIT_ZIP = "lightbox-skill.zip"

TRAILING_PUNCT = re.compile(r"[.,?!;:]+$")

STOPWATCH_WORDS = {
    "time",
    "minute",
    "minutes",
    "hour",
    "hours",
    "second",
    "seconds",
    "clock",
    "fast",
    "quick",
    "slow",
    "wait",
    "speed",
    "timer",
}

ACCENT = "#f0352b"
COMP_WIDTH = 1080
COMP_HEIGHT = 1920

_SCENES_JS = """/* Generated Lightbox preview edit. Every frame is a pure function of t through
   the kit runtime (`lightbox.js`) and the kit 3D objects (`objects.js`). */
import { text, label, scene, faceReturn, captions, grid, cue, prog, eIO, start } from './lightbox.js';
import { obj, stopwatch, bulb } from './objects.js';
import { PLAN } from './plan.js';

export function edit() {
  const scenes = PLAN.scenes || (PLAN.scene ? [PLAN.scene] : []);
  for (const S of scenes) {
    const g = scene({
      s: S.s,
      e: S.e,
      inn: S.inn,
      out: S.out,
      ground: S.ground,
      gopt: { shadow: S.shadow }
    });
    grid(g, { cy: 960, r: 560, t: S.s + 0.1 });
    if (S.italic) {
      text(g, S.italic.text, { cls: 'it', y: 336, size: S.italic.size, t: S.italic.t });
    }
    if (S.bold) {
      text(g, S.bold.text, { cls: 'bd', y: 494, size: S.bold.size, t: S.bold.t });
    }
    const inAt = S.s + 0.05;
    const onAt = S.onAt;
    if (S.object === 'stopwatch') {
      obj(g, {
        x: 540, y: 1010, size: 760, t: S.s + 0.15, s: S.s, e: S.e,
        build: stopwatch({
          inAt,
          press: onAt,
          hand: (t) => 120 * eIO(prog(t, onAt + 0.05, 0.9)),
          wedge: (t) => ({ red: 120 * eIO(prog(t, onAt + 0.05, 0.9)) })
        })
      });
      cue(onAt, 'click', 3);
      for (let i = 0; i < 6; i++) cue(onAt + 0.12 + i * 0.12, 'tick', -3);
    } else {
      obj(g, {
        x: 540, y: 1010, size: 800, t: S.s + 0.15, s: S.s, e: S.e,
        build: bulb({ inAt, onAt })
      });
      cue(onAt, 'click', 3);
    }
    if (S.label) {
      label(g, S.label.text, { y: 1510, size: S.label.size, t: S.label.t });
    }
    faceReturn(S.e);
  }
  captions(PLAN.caps, PLAN.hidden || []);
  start();
}
"""


def _strip_punct(text: str) -> str:
    return TRAILING_PUNCT.sub("", text).strip() or text.strip()


def _fit_size(text: str, base: int, max_width: int = 900, factor: float = 0.62) -> int:
    length = max(1, len(text))
    return int(max(56, min(base, max_width / (length * factor))))


def _tokens(words: Iterable[dict[str, Any]]) -> set[str]:
    return {word["token"] for word in words if word.get("token")}


def _scene_object(words: list[dict[str, Any]]) -> str:
    if _tokens(words) & STOPWATCH_WORDS:
        return "stopwatch"
    return "bulb"


def _build_captions(words: list[dict[str, Any]], duration: float) -> list[dict[str, Any]]:
    """Two words per caption, punctuation breaks, like the kit build script."""
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for word in words:
        current.append(word)
        if len(current) == 2 or re.search(r"[.,?!;:]$", word["text"]):
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)

    caps: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks):
        first = chunk[0]["start"]
        last = chunk[-1]["end"]
        next_start = chunks[index + 1][0]["start"] if index + 1 < len(chunks) else None
        if next_start is not None and next_start - last < 0.7:
            end = next_start
        else:
            end = min(last + 0.35, next_start if next_start is not None else duration)
        start = round(max(0.0, min(first, duration - 0.05)), 3)
        end = round(min(duration, max(start + 0.05, end)), 3)
        if end <= start:
            continue
        label_text = " ".join(_strip_punct(word["text"]) for word in chunk)
        caps.append(
            {
                "s": start,
                "e": end,
                "last": round(last, 3),
                "w": label_text,
            }
        )
    return caps


def _build_scene(
    words: list[dict[str, Any]],
    duration: float,
    *,
    start: float | None = None,
    end: float | None = None,
) -> dict[str, Any] | None:
    """Pick one short lit scene between the two face beats."""
    if start is None or end is None:
        if duration < 2.6 or len(words) < 4:
            return None

        desired_s = min(max(duration * 0.34, 1.0), 1.5)
        lower_s = 0.7
        upper_s = max(lower_s, min(duration - 1.35, desired_s + 0.45))
        start = style_kit.snap_to_word(
            words, desired_s, lower=lower_s, upper=upper_s
        )

        desired_e = min(duration - 0.75, max(start + 1.3, duration * 0.8))
        lower_e = min(duration - 0.55, start + 0.9)
        upper_e = max(lower_e, duration - 0.55)
        end = style_kit.snap_to_word(words, desired_e, lower=lower_e, upper=upper_e)
        end = round(min(max(end, start + 0.9), duration - 0.35), 3)
        if end - start < 1.05:
            # Sparse speech: keep a real scene length instead of a flash shot.
            end = round(min(duration - 0.55, max(start + 1.3, desired_e)), 3)
        if end - start < 1.0 or start >= end - 0.5:
            return None
    else:
        start = round(float(start), 3)
        end = round(float(end), 3)

    scene_words = [word for word in words if start <= word["start"] < end]
    if len(scene_words) < 2:
        return None

    keyword_index = style_kit.pick_keyword(scene_words)
    keyword = scene_words[keyword_index]
    label_text = _strip_punct(keyword["text"])

    others = [word for index, word in enumerate(scene_words) if index != keyword_index]
    if len(others) >= 4:
        italic_words, bold_words = others[:2], others[2:4]
    elif len(others) == 3:
        italic_words, bold_words = others[:1], others[1:3]
    elif len(others) == 2:
        italic_words, bold_words = others[:1], others[1:2]
    elif len(others) == 1:
        italic_words, bold_words = others[:1], []
    else:
        italic_words, bold_words = [], []

    object_name = _scene_object(scene_words)
    on_at = min(max(keyword["start"], start + 0.15), end - 0.25)
    on_at = round(max(start + 0.15, on_at), 3)

    italic: dict[str, Any] | None = None
    if italic_words:
        text_value = " ".join(_strip_punct(word["text"]) for word in italic_words)
        italic_at = min(max(italic_words[0]["start"], start + 0.08), end - 0.2)
        italic = {
            "text": text_value,
            "t": round(italic_at, 3),
            "size": _fit_size(text_value, 104, max_width=900, factor=0.5),
        }

    bold: dict[str, Any] | None = None
    if bold_words:
        text_value = " ".join(_strip_punct(word["text"]) for word in bold_words)
        bold_at = min(max(bold_words[0]["start"], start + 0.12), end - 0.15)
        bold = {
            "text": text_value,
            "t": round(bold_at, 3),
            "size": _fit_size(text_value, 148),
        }

    label_at = min(max(keyword["start"], start + 0.18), end - 0.15)
    label = {
        "text": label_text,
        "t": round(label_at, 3),
        "size": _fit_size(label_text, 114, max_width=880, factor=0.6),
    }

    return {
        "s": round(start, 3),
        "e": round(end, 3),
        "inn": "circle",
        "out": "blur",
        "ground": "spot",
        "shadow": "window",
        "object": object_name,
        "onAt": on_at,
        "keyword": label_text,
        "italic": italic,
        "bold": bold,
        "label": label,
    }


def _full_scene_windows(
    words: list[dict[str, Any]], duration: float
) -> list[tuple[float, float]]:
    """Place a lit scene every ~5 s, with face time before and between them."""
    windows: list[tuple[float, float]] = []
    cursor = round(min(0.6, max(0.25, duration * 0.08)), 3)
    while cursor <= duration - 1.8:
        start = style_kit.snap_to_word(
            words,
            cursor,
            lower=max(0.05, cursor - 0.35),
            upper=min(duration - 1.2, cursor + 0.5),
        )
        start = round(min(max(start, 0.05), duration - 1.2), 3)
        target_end = min(duration - 0.35, start + 2.6)
        end = style_kit.snap_to_word(
            words,
            target_end,
            lower=min(duration - 0.4, start + 1.4),
            upper=min(duration - 0.25, target_end + 0.6),
        )
        end = round(min(max(end, start + 1.2), duration - 0.25), 3)
        scene_words = [word for word in words if start <= word["start"] < end]
        if len(scene_words) < 2:
            later = [word for word in words if word["start"] >= end]
            if later:
                need = min(len(later), 2 - len(scene_words))
                end = round(
                    min(duration - 0.15, float(later[need - 1]["end"]) + 0.15), 3
                )
                scene_words = [
                    word for word in words if start <= word["start"] < end
                ]
        if len(scene_words) >= 2 and end - start >= 1.0:
            windows.append((start, end))
            cursor = round(end + 2.3, 3)
        else:
            cursor = round(cursor + 3.0, 3)
    return windows


def build_plan(
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
    full: bool = False,
) -> dict[str, Any]:
    """Build the deterministic Lightbox plan for a clip of `duration` seconds."""
    if duration <= 0.2:
        raise style_kit.StylePlanError("The video is too short for a Lightbox preview.")
    cleaned = style_kit.clean_words(words, clip_start=clip_start, duration=duration)
    if not cleaned:
        raise style_kit.StylePlanError(
            "This clip has no transcript words in the preview range. "
            "Wait for transcription to finish, then try again."
        )

    caps = _build_captions(cleaned, duration)
    if not caps:
        raise style_kit.StylePlanError(
            "The clip has no words to show in a Lightbox edit."
        )
    scenes: list[dict[str, Any]] = []
    if full and duration > 5.0:
        for start, end in _full_scene_windows(cleaned, duration):
            built = _build_scene(cleaned, duration, start=start, end=end)
            if built is not None:
                scenes.append(built)
    else:
        single = _build_scene(cleaned, duration)
        if single is not None:
            scenes.append(single)
    scene = scenes[0] if scenes else None
    hidden = [[item["s"], item["e"]] for item in scenes]
    if scenes:
        # Captions that would start under a full-screen scene are not shown.
        caps = [
            cap
            for cap in caps
            if not any(
                item["s"] - 0.02 <= cap["s"] < item["e"] - 0.02
                for item in scenes
            )
        ]

    return {
        "style": STYLE_ID,
        "dur": round(duration, 3),
        "acc": ACCENT,
        "caps": caps,
        "hidden": hidden,
        "scene": scene,
        "scenes": scenes,
        "keyword": scene["keyword"] if scene else None,
    }


def _scale_box(width: int, height: int) -> tuple[float, float, float]:
    """Fit the 1080x1920 composition inside the requested canvas."""
    canvas_w = max(2, int(width))
    canvas_h = max(2, int(height))
    scale = min(canvas_w / COMP_WIDTH, canvas_h / COMP_HEIGHT)
    offset_x = (canvas_w - COMP_WIDTH * scale) / 2
    offset_y = (canvas_h - COMP_HEIGHT * scale) / 2
    return scale, offset_x, offset_y


def _write_composition(
    comp: Path,
    plan: dict[str, Any],
    *,
    width: int,
    height: int,
) -> None:
    duration = f"{float(plan['dur']):.3f}"
    scale, offset_x, offset_y = _scale_box(width, height)
    style_kit.write_text(
        comp / "plan.js",
        "export const PLAN = " + _json(plan) + ";\n",
    )
    style_kit.write_text(comp / "scenes.js", _SCENES_JS)
    style_kit.write_text(
        comp / "edit.css",
        "\n".join(
            [
                f":root {{ --acc: {plan.get('acc', ACCENT)}; }}",
                "#frame { position: relative; overflow: hidden; background: #0c0c0c;"
                " font-family: 'Inter', sans-serif; }",
                "#root { position: absolute; left: 0; top: 0; width: 1080px;"
                " height: 1920px; overflow: hidden; transform-origin: 0 0; }",
                "",
            ]
        ),
    )
    style_kit.write_text(
        comp / "package.json",
        '{"name":"lightbox-preview","private":true,"type":"module"}\n',
    )
    style_kit.write_text(
        comp / "hyperframes.json",
        _json(
            {
                "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
                "paths": {
                    "blocks": "compositions",
                    "components": "compositions/components",
                    "assets": "assets",
                },
                "media": {"autoProxy": True},
                "authoringSkill": "general-video",
            },
            indent=1,
        )
        + "\n",
    )
    cap_list = _json(plan.get("caps", []))
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width={int(width)}, height={int(height)}"><title>Lightbox</title>
<script src="assets/vendor/gsap.min.js"></script>
<script type="importmap">{{ "imports": {{ "three": "./assets/vendor/three.module.js", "three/addons/": "./assets/vendor/jsm/" }} }}</script>
<link rel="stylesheet" href="lightbox.css"><link rel="stylesheet" href="edit.css"></head>
<body><div id="frame" data-composition-id="main" data-start="0" data-duration="{duration}" data-width="{int(width)}" data-height="{int(height)}" style="width:{int(width)}px;height:{int(height)}px">
<div id="root" data-duration="{duration}" style="transform: translate({offset_x:.4f}px,{offset_y:.4f}px) scale({scale:.6f})">
<div id="arollwrap" class="layer" style="z-index:1"><video id="aroll" class="clip" src="assets/aroll.mp4" data-start="0" data-duration="{duration}" data-track-index="1" muted playsinline></video></div>
<div id="dim" class="layer" style="z-index:2;background:linear-gradient(180deg,rgba(6,6,8,.92) 0%,rgba(6,6,8,.8) 45%,rgba(6,6,8,.5) 75%);opacity:0"></div>
<div id="behind" class="layer" style="z-index:3"></div>
<div id="fgwrap" class="layer" style="z-index:4"></div>
<div id="shots" class="layer" style="z-index:5"></div>
<div id="caps" class="layer" style="z-index:16"></div><div id="cards" class="layer" style="z-index:15"></div>
</div>
</div>
<script type="module">
import {{ SPR }} from './lightbox.js'; import {{ edit }} from './scenes.js';
window.__timelines = window.__timelines || {{}};
window.__LIGHTBOX_PLAN__ = {{ caps: {cap_list} }};
Promise.all(['800 100px InterTight','650 60px InterTight','900 400px Inter','italic 90px ISerif','400 90px Playfair'].map((f) => document.fonts.load(f, 'Ag'))).then(() => edit());
</script></body></html>"""
    style_kit.write_text(comp / "index.html", html)


def _json(value: Any, *, indent: int | None = None) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, indent=indent)


def render_clip(
    source: Path,
    output: Path,
    *,
    words: Iterable[dict[str, Any]],
    duration: float,
    start_seconds: float,
    width: int,
    height: int,
    has_audio: bool,
    settings: Settings,
    progress_callback: Any | None = None,
    full: bool = False,
    **_kwargs: Any,
) -> dict[str, Any]:
    """Render a real Lightbox preview with HyperFrames and the kit template."""
    plan = build_plan(words, duration, clip_start=start_seconds, full=full)

    def report(value: int) -> None:
        if progress_callback is not None:
            progress_callback(value)

    comp_width = max(2, int(width))
    comp_height = max(2, int(height))

    def compose(comp: Path, the_plan: dict[str, Any]) -> None:
        style_kit.extract_kit_zip(
            settings, KIT_FOLDER, KIT_ZIP, "lightbox/template", comp
        )
        starter = comp / "scenes.starter.js"
        if starter.exists():
            starter.unlink()
        style_kit.extract_kit_zip(
            settings, KIT_FOLDER, KIT_ZIP, "lightbox/assets/fonts", comp / "fonts"
        )
        style_kit.extract_kit_zip(
            settings,
            KIT_FOLDER,
            KIT_ZIP,
            "lightbox/assets/vendor",
            comp / "assets" / "vendor",
        )
        style_kit.prepare_talk_video(
            source,
            comp / "assets" / "aroll.mp4",
            start_seconds=start_seconds,
            duration=duration,
            width=COMP_WIDTH,
            height=COMP_HEIGHT,
            ffmpeg_binary=settings.ffmpeg_binary,
            error_prefix="Lightbox",
        )
        _write_composition(
            comp, the_plan, width=comp_width, height=comp_height
        )

    report(10)
    return style_kit.run_hf_caption_clip(
        style_id=STYLE_ID,
        source=source,
        output=output,
        plan=plan,
        compose=compose,
        settings=settings,
        start_seconds=start_seconds,
        duration=duration,
        has_audio=has_audio,
        progress_callback=report,
        error_prefix="Lightbox",
    )
