"""Skylight style engine.

Skylight is a premium vertical podcast style from
`style-kit/skylight/skylight-skill.zip`: the speaker sits in the top half with a
two-tier caption under the chin (thin lead-in, bold keyword), and the shot cuts
away to a light paper animation with one accent colour.

The preview builds a small HyperFrames composition with the kit's runtime
(`premium.js`), fonts (DM Sans, Instrument Serif), generated paper texture and
blue reference palette. The 4 s preview shows the speaker in a tracked-style
vertical crop for about two seconds, then hard-cuts to a light paper line graph
with dark-ink captions. No network fetches or CDNs are used.
"""

from __future__ import annotations

import html
import json
import math
import shutil
import tempfile
from pathlib import Path
from typing import Any, Iterable

import numpy as np
from PIL import Image

from app.core.config import Settings
from app.services import style_kit

STYLE_ID = "skylight"

# Kit authoring space (Skylight is a vertical style by nature).
W, H = 1080, 1920
THIN, BOLD, TAIL = 62, 135, 44
BOLD_FIT_WIDTH = 930
PAPER_BOX = [110, 760, 860, 760]

# Blue reference palette from the kit (palette.py docstring / reference/style.md).
PALETTE: dict[str, str] = {
    "name": "blue",
    "bright": "#2a5cff",
    "dark": "#3f6f99",
    "pale": "#cfe0f5",
    "white": "#eceef5",
    "black": "#0d0d11",
    "ring": "#e4e5ea",
}

KIT_FOLDER = "skylight"
KIT_ZIP = "skylight-skill.zip"

# Small GSAP-compatible fallback. It only needs to drive the paused linear
# timeline that `premium.js` registers in `window.__timelines.main`.
GSAP_SHIM = """/* Minimal GSAP timeline shim for the Skylight preview (linear tween only). */
(function () {
  if (window.gsap && window.gsap.timeline) return;
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  window.gsap = {
    version: '3.14.2-shim',
    timeline: function () {
      var tween = null, duration = 0, current = 0;
      var tl = {
        to: function (target, vars, position) {
          tween = { target: target, vars: vars || {} };
          duration = Number(tween.vars.duration || 0);
          if (tween.vars.immediateRender && tween.vars.onUpdate) {
            tween.vars.onUpdate();
          }
          return tl;
        },
        seek: function (t) {
          current = clamp(Number(t) || 0, 0, duration);
          if (tween && tween.target && tween.vars) {
            if (tween.vars.t !== undefined) tween.target.t = current;
            if (typeof tween.vars.onUpdate === 'function') tween.vars.onUpdate();
          }
          return tl;
        },
        totalTime: function (t) {
          if (arguments.length === 0) return current;
          return tl.seek(t);
        },
        time: function (t) {
          if (arguments.length === 0) return current;
          return tl.seek(t);
        },
        progress: function (p) {
          if (arguments.length === 0) return duration ? current / duration : 0;
          return tl.seek(clamp(Number(p) || 0, 0, 1) * duration);
        },
        duration: function () { return duration; },
        totalDuration: function () { return duration; },
        pause: function () { return tl; },
        play: function () { return tl; },
        timeScale: function () { return tl; },
        getChildren: function () { return []; },
        kill: function () { return tl; }
      };
      return tl;
    }
  };
})();
"""


# --------------------------------------------------------------------------- plan
def _split_time(words: list[dict[str, Any]], duration: float) -> float | None:
    """Pick the hard-cut time (~2 s) snapped to a spoken word start."""
    if duration < 2.4:
        return None
    target = min(1.95, duration * 0.48)
    lower = max(0.7, target - 0.5)
    upper = min(duration - 0.8, target + 0.5)
    split = style_kit.snap_to_word(words, target, lower=lower, upper=upper)
    if split <= 0.6 or split >= duration - 0.65:
        split = round(min(1.95, duration * 0.5), 3)
    return round(split, 3)


def _group_words(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group spoken words into caption pages of up to four words."""
    groups: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for word in words:
        if current and (
            len(current) >= 4 or word["start"] - current[0]["start"] > 1.35
        ):
            groups.append(current)
            current = []
        current.append(word)
    if current:
        groups.append(current)
    return groups


def _stable_seed(*parts: Any) -> int:
    total = 0
    for part in parts:
        for index, char in enumerate(str(part)):
            total += ord(char) * (index + 3)
    return total % 99991 + 3


def _display(word: dict[str, Any]) -> str:
    return str(word["text"]).strip().lower()


def _timed(word: dict[str, Any], *, page_on: float, page_off: float) -> float:
    return round(
        min(max(float(word["start"]), page_on), max(page_on, page_off - 0.04)), 3
    )


def _pages_for_words(
    words: list[dict[str, Any]],
    scene_on: float,
    scene_off: float,
    *,
    pos: str,
    dark: bool,
    duration: float,
) -> list[dict[str, Any]]:
    groups = _group_words(words)
    pages: list[dict[str, Any]] = []
    for index, group in enumerate(groups):
        first_start = float(group[0]["start"])
        last_end = float(group[-1]["end"])
        page_on = max(scene_on, round(first_start - 0.04, 3))
        if index + 1 < len(groups):
            next_on = max(scene_on, round(float(groups[index + 1][0]["start"]) - 0.04, 3))
            page_off = min(scene_off, max(page_on + 0.15, next_on))
        else:
            page_off = min(scene_off, round(max(last_end + 0.6, page_on + 0.3), 3))
        if page_off <= page_on + 0.05:
            page_off = min(scene_off, round(page_on + 0.15, 3))
        if page_off <= page_on:
            continue

        keyword_index = style_kit.pick_keyword(group)
        keyword_token = group[keyword_index]["token"]
        if len(group) >= 3 and keyword_index + 1 < len(group):
            bold_start, bold_end = keyword_index, keyword_index + 2
        elif (
            len(group) >= 3
            and keyword_index == len(group) - 1
            and len(keyword_token) <= 6
        ):
            bold_start, bold_end = keyword_index - 1, keyword_index + 1
        else:
            bold_start, bold_end = keyword_index, keyword_index + 1

        thin_words = group[:bold_start]
        bold_words = group[bold_start:bold_end]
        tail_words = group[bold_end:]

        thin = [
            {"w": _display(word), "t": _timed(word, page_on=page_on, page_off=page_off)}
            for word in thin_words[:3]
        ]
        bold: list[dict[str, Any]] = []
        for group_index in range(bold_start, min(bold_end, bold_start + 2)):
            word = group[group_index]
            bold.append(
                {
                    "w": _display(word),
                    "t": _timed(word, page_on=page_on, page_off=page_off),
                    "fx": "glitch" if group_index == keyword_index else "bigblur",
                }
            )
        tail = [
            {"w": _display(word), "t": _timed(word, page_on=page_on, page_off=page_off)}
            for word in tail_words[:3]
        ]
        if not bold:
            continue
        pages.append(
            {
                "s": round(page_on, 3),
                "e": round(page_off, 3),
                "pos": pos,
                "ink": "dark" if dark else "light",
                "keyword": _display(group[keyword_index]),
                "thin": thin,
                "bold": bold,
                "tail": tail,
            }
        )
    return pages


def _graph_points(words: list[dict[str, Any]]) -> list[list[float]]:
    """Deterministic five-point rising line for the light paper graph."""
    energy = 0.0
    for word in words:
        token = word["token"]
        energy += min(1.0, len(token) / 8.0)
        if "$" in word["text"] or token in {
            "money",
            "cash",
            "dollar",
            "dollars",
            "free",
            "price",
            "profit",
            "income",
            "views",
            "viral",
            "views",
        }:
            energy += 0.4
    span = min(0.55, 0.25 + 0.08 * energy)
    base = 0.18
    fractions = [0.0, 0.28, 0.52, 0.72, 1.0]
    return [
        [fraction, round(base + span * fraction, 3)] for fraction in fractions
    ]


def _full_scene_windows(
    words: list[dict[str, Any]], duration: float
) -> list[tuple[str, float, float]]:
    """Alternate aroll and line scenes about every 2 s, snapped to words."""
    windows: list[tuple[str, float, float]] = []
    cursor = 0.0
    index = 0
    while duration - cursor > 0.6:
        remaining = duration - cursor
        kind = "aroll" if index % 2 == 0 else "line"
        if remaining <= 2.4:
            end = duration
        else:
            target = cursor + 2.0
            lower = min(cursor + 1.1, duration - 0.5)
            upper = min(duration - 0.4, cursor + 2.8)
            end = style_kit.snap_to_word(words, target, lower=lower, upper=upper)
            end = round(min(max(end, cursor + 0.8), duration), 3)
        if end - cursor >= 0.4:
            windows.append((kind, round(cursor, 3), round(end, 3)))
        cursor = end
        index += 1
    if not windows:
        windows.append(("aroll", 0.0, round(duration, 3)))
    return windows


def build_plan(
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
    full: bool = False,
) -> dict[str, Any]:
    """Build the deterministic Skylight preview plan from word timestamps."""
    try:
        dur = float(duration)
    except (TypeError, ValueError) as exc:
        raise style_kit.StylePlanError("The preview duration is invalid.") from exc
    if dur <= 0.2:
        raise style_kit.StylePlanError("The video is too short for a Skylight preview.")
    dur = round(dur, 3)
    cleaned = style_kit.clean_words(words, clip_start=clip_start, duration=dur)
    if not cleaned:
        raise style_kit.StylePlanError(
            "This clip has no transcript words in the preview range. "
            "Wait for transcription to finish, then try again."
        )

    scenes: list[dict[str, Any]] = []
    if full and dur > 4.0:
        for kind, start, end in _full_scene_windows(cleaned, dur):
            scenes.append(
                {
                    "type": kind,
                    "s": start,
                    "e": end,
                    "in": "focus" if kind == "aroll" else "pan",
                }
            )
    else:
        split = _split_time(cleaned, dur)
        if split is None:
            scenes.append({"type": "aroll", "s": 0.0, "e": dur, "in": "focus"})
        else:
            scenes.append({"type": "aroll", "s": 0.0, "e": split, "in": "focus"})
            scenes.append({"type": "line", "s": split, "e": dur, "in": "pan"})

    captions: list[dict[str, Any]] = []
    for scene in scenes:
        bucket = [
            word for word in cleaned if scene["s"] <= word["start"] < scene["e"]
        ]
        if scene["type"] == "aroll":
            captions.extend(
                _pages_for_words(
                    bucket,
                    scene["s"],
                    scene["e"],
                    pos="aroll",
                    dark=False,
                    duration=dur,
                )
            )
        else:
            captions.extend(
                _pages_for_words(
                    bucket,
                    scene["s"],
                    scene["e"],
                    pos="top",
                    dark=True,
                    duration=dur,
                )
            )
    if not captions:
        raise style_kit.StylePlanError(
            "The clip has no words to show in a Skylight edit."
        )

    for scene in scenes:
        if scene["type"] != "line":
            continue
        paper_words = [
            word for word in cleaned if scene["s"] <= word["start"] < scene["e"]
        ]
        scene.update(
            {
                "box": list(PAPER_BOX),
                "pts": _graph_points(paper_words or cleaned[-4:]),
                "draw_start": round(min(scene["e"] - 0.3, scene["s"] + 0.4), 3),
                "draw_dur": round(max(0.6, min(1.4, scene["e"] - scene["s"] - 0.7)), 3),
            }
        )

    return {
        "style": STYLE_ID,
        "dur": dur,
        "title": "Skylight edit" if full else "Skylight preview",
        "palette": dict(PALETTE),
        "scenes": scenes,
        "captions": captions,
    }


# --------------------------------------------------------------------------- assets
def _copy_kit_assets(settings: Settings, comp: Path) -> None:
    fonts = comp / "assets" / "fonts"
    style_kit.extract_kit_zip(
        settings, KIT_FOLDER, KIT_ZIP, "skylight/assets/fonts", fonts
    )
    with tempfile.TemporaryDirectory(prefix="ce_skylight_scripts_") as tmp:
        scripts = style_kit.extract_kit_zip(
            settings, KIT_FOLDER, KIT_ZIP, "skylight/scripts", Path(tmp)
        )
        premium = scripts / "premium.js"
        if not premium.is_file():
            raise style_kit.StyleRenderError(
                "The Skylight kit has no premium.js runtime."
            )
        target = comp / "assets" / "premium.js"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(premium, target)


def _write_gsap(settings: Settings, comp: Path) -> None:
    """Bundle a local GSAP copy from the licensed kits; fall back to a shim."""
    vendor = comp / "assets" / "vendor"
    vendor.mkdir(parents=True, exist_ok=True)
    candidates = [
        ("graphite", "graphite-skill.zip", "graphite/template/comp/assets/vendor"),
        ("eclipse", "eclipse-skill.zip", "eclipse/template/comp/assets/vendor"),
        ("amethyst", "amethyst-skill.zip", "amethyst/template/comp/assets/vendor"),
        ("lightbox", "lightbox-skill.zip", "lightbox/assets/vendor"),
    ]
    for folder, zip_name, prefix in candidates:
        try:
            with tempfile.TemporaryDirectory(prefix="ce_skylight_gsap_") as tmp:
                style_kit.extract_kit_zip(settings, folder, zip_name, prefix, Path(tmp))
                source = Path(tmp) / "gsap.min.js"
                if source.is_file() and source.stat().st_size > 1000:
                    shutil.copyfile(source, vendor / "gsap.min.js")
                    return
        except Exception:  # noqa: BLE001 - try the next licensed kit
            continue
    style_kit.write_text(vendor / "gsap.min.js", GSAP_SHIM)


def _fbm(
    width: int,
    height: int,
    octaves: int = 6,
    base: int = 4,
    seed: int = 1,
    persist: float = 0.55,
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    out = np.zeros((height, width), np.float32)
    amplitude, total = 1.0, 0.0
    for octave in range(octaves):
        gw = base * 2**octave + 1
        gh = int((base * 2**octave) * height / width) + 2
        grid = rng.random((gh, gw)).astype(np.float32)
        image = Image.fromarray((grid * 255).astype(np.uint8)).resize(
            (width, height), Image.BICUBIC
        )
        out += amplitude * (np.asarray(image, np.float32) / 255.0)
        total += amplitude
        amplitude *= persist
    return out / total


def _paper_texture(path: Path) -> None:
    """Generate the light paper texture from the kit's gen_assets.py (half res)."""
    width, height = 540, 960
    rng = np.random.default_rng(5)
    fibres = _fbm(width, height, 7, 40, seed=6, persist=0.62)
    streak = (
        np.asarray(
            Image.fromarray(
                (rng.random((height // 6, width // 2)) * 255).astype(np.uint8)
            ).resize((width, height), Image.BICUBIC),
            np.float32,
        )
        / 255.0
    )
    grain = rng.normal(0, 1, (height, width)).astype(np.float32)
    value = 246 + 8 * (fibres - 0.5) - 5 * (streak - 0.5) + 2.5 * grain
    array = np.clip(value, 0, 255).astype(np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(array).convert("RGB").save(path)


# --------------------------------------------------------------------------- html
_CSS_TEMPLATE = """@font-face { font-family: 'PCSans'; src: url('assets/fonts/DMSans-Variable.woff2') format('woff2'); font-weight: 100 1000; font-display: block; }
@font-face { font-family: 'PCSerif'; src: url('assets/fonts/InstrumentSerif-Regular.woff2') format('woff2'); font-weight: 400; font-display: block; }
* { margin: 0; padding: 0; box-sizing: border-box; }
html, body { width: __CW__px; height: __CH__px; overflow: hidden; background: #000; }
#root { position: relative; width: __CW__px; height: __CH__px; overflow: hidden; background: __BLACK__; font-family: 'PCSans', sans-serif; }
#stage { position: absolute; width: __AW__px; height: __AH__px; overflow: hidden; transform-origin: 0 0; }
.scene { position: absolute; inset: 0; overflow: hidden; transform-origin: 50% 40%; }
.fill { position: absolute; left: 0; top: 0; width: __AW__px; height: __AH__px; object-fit: cover; }
.tex { mix-blend-mode: multiply; pointer-events: none; }
.lowgrad { position: absolute; left: 0; right: 0; bottom: 0; height: 56%;
  background: linear-gradient(180deg, __BLACK__00 0%, __BLACK__a6 42%, __BLACK__f0 100%); }
.cap { position: absolute; z-index: 200; line-height: 1.02; }
.cap .tt { font-weight: 340; letter-spacing: -0.025em; white-space: nowrap; }
.cap .tb { font-family: 'PCSans'; font-weight: 700; letter-spacing: -0.035em; white-space: nowrap; line-height: 1.0;
  padding: 0.02em 0.04em 0.12em; margin: -0.02em -0.04em -0.12em; }
.cap.lit .tt { text-shadow: 0 2px 14px rgba(0,0,0,0.55); }
.cap.lit .tb { filter: drop-shadow(0 0 22px __PALE__55) drop-shadow(0 3px 10px rgba(0,0,0,0.45)); }
.cap .w { display: inline-block; }
.cap .tb.grad .w:not(.lt), .cap .tb.grad .w.lt i { background-image: linear-gradient(180deg, #ffffff 32%, __PALE__ 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent; }
.cap > div { width: max-content; }
.cap.ctr > div { margin-left: auto; margin-right: auto; }
.cap.rgt > div { margin-left: auto; }
.cap .w i { font-style: normal; display: inline-block; }
.svgo { position: absolute; left: 0; top: 0; width: __AW__px; height: __AH__px; pointer-events: none; }
"""
# Named .ldot circle uses presentation attributes; grid lines come from the kit's sc_line layout.

POS_SPECS: dict[str, dict[str, Any]] = {
    "aroll": {"left": 76, "top": 0.612, "maxw": 930},
    "top": {"center": True, "top": 0.115, "maxw": 960},
}


def _scene_html(
    scene: dict[str, Any],
    plan: dict[str, Any],
    *,
    z_index: int,
) -> str:
    palette = plan["palette"]
    on = float(scene["s"])
    off = float(scene["e"])
    if scene["type"] == "aroll":
        video = (
            f'<video id="v{z_index}" class="clip fill" src="assets/aroll.mp4" '
            f'data-start="{on:.3f}" data-duration="{off - on:.3f}" '
            f'data-media-start="{on:.3f}" data-track-index="{z_index}" muted '
            "playsinline></video>"
        )
        inner = video + '<div class="lowgrad"></div>'
        return (
            f'<div class="scene" data-on="{on:.3f}" data-off="{off:.3f}" '
            f'data-outat="{off:.3f}" data-fx="scene" data-tin="{scene.get("in", "focus")}" '
            f'data-tout="cut" style="z-index:{z_index}">{inner}</div>'
        )
    if scene["type"] == "line":
        x0, y0, box_w, box_h = [float(value) for value in scene["box"]]
        points = [
            (x0 + float(u) * box_w, y0 + (1.0 - float(v)) * box_h)
            for u, v in scene["pts"]
        ]
        path = "M" + " ".join(f"{x:.0f},{y:.0f}" for x, y in points[:1])
        length = 0.0
        for (xa, ya), (xb, yb) in zip(points[:-1], points[1:]):
            mid_x = (xa + xb) / 2
            path += (
                f" C{mid_x:.0f},{ya:.0f} {mid_x:.0f},{yb:.0f} {xb:.0f},{yb:.0f}"
            )
            length += math.hypot(xb - xa, yb - ya)
        dash_len = int(length * 1.25) + 20
        grid = "".join(
            f'<line x1="{x0:.0f}" x2="{x0 + box_w:.0f}" y1="{y0 + k * box_h / 4:.0f}" '
            f'y2="{y0 + k * box_h / 4:.0f}" stroke="#d9dce4" stroke-width="2"/>'
            for k in range(5)
        )
        paper = (
            f'<div class="fill" style="background:{palette["white"]}"></div>'
            f'<img class="fill tex" src="assets/tex/paper.png" style="opacity:0.55">'
        )
        drawing = (
            f'<svg class="svgo" data-on="{on:.3f}" data-off="{off:.3f}" data-fx="line" '
            f'data-t="{float(scene["draw_start"]):.3f}" data-dur="{float(scene["draw_dur"]):.3f}" '
            f'viewBox="0 0 {W} {H}">{grid}'
            f'<path class="st" data-len="{dash_len}" d="{path}" fill="none" '
            f'stroke="{palette["bright"]}" stroke-width="9" stroke-linecap="round"/>'
            f'<circle class="ldot" r="17" fill="{palette["bright"]}" stroke="#fff" stroke-width="6"/>'
            "</svg>"
        )
        return (
            f'<div class="scene" data-on="{on:.3f}" data-off="{off:.3f}" '
            f'data-outat="{off:.3f}" data-fx="scene" data-tin="{scene.get("in", "pan")}" '
            f'data-tout="cut" data-drift="0.035,0,0" style="z-index:{z_index}">'
            f"{paper}{drawing}</div>"
        )
    raise style_kit.StyleRenderError(f"Unknown Skylight scene type: {scene['type']}")


def _word_span(
    entry: dict[str, Any],
    *,
    bold: bool,
    dur: float,
    seed_base: str,
    index: int,
) -> str:
    text = str(entry["w"])
    escaped = html.escape(text, quote=True)
    at = float(entry["t"])
    effect = entry.get("fx") or ("bigblur" if bold else "blur")
    if effect == "glitch":
        seed = _stable_seed(seed_base, text, index)
        letters = "".join(f"<i>{html.escape(char)}</i>" for char in text)
        return (
            f'<span class="w lt" data-on="0" data-off="{dur:.3f}" data-fx="word" '
            f'data-t="{at:.3f}" data-wfx="glitch" data-seed="{seed}">{letters}</span>'
        )
    return (
        f'<span class="w" data-on="0" data-off="{dur:.3f}" data-fx="word" '
        f'data-t="{at:.3f}" data-wfx="{effect}">{escaped}</span>'
    )


def _caption_html(
    page: dict[str, Any], *, dur: float, scale: float, index: int
) -> str:
    spec = POS_SPECS.get(page.get("pos", "aroll"), POS_SPECS["aroll"])
    dark = page.get("ink") == "dark"
    if spec.get("center"):
        position = (
            f"left:0;right:0;top:{int(H * spec['top'])}px;text-align:center"
        )
        alignment = " ctr"
    else:
        position = (
            f"left:{spec['left']}px;top:{int(H * spec['top'])}px;text-align:left"
        )
        alignment = ""
    thin_ink = "#3a3d46" if dark else "#ffffff"
    bold_ink = "#16181e" if dark else "#ffffff"
    bold_class = "tb" if dark else "tb grad"
    parts: list[str] = []
    seed_base = f"page{index}"

    if page.get("thin"):
        spans = " ".join(
            _word_span(entry, bold=False, dur=dur, seed_base=seed_base, index=offset)
            for offset, entry in enumerate(page["thin"])
        )
        parts.append(
            f'<div class="tt" style="font-size:{THIN}px;color:{thin_ink}">{spans}</div>'
        )
    if page.get("bold"):
        spans = " ".join(
            _word_span(entry, bold=True, dur=dur, seed_base=seed_base, index=offset)
            for offset, entry in enumerate(page["bold"])
        )
        fit = max(60, int(round(spec["maxw"] * scale)))
        parts.append(
            f'<div class="{bold_class}" data-fit="{fit}" '
            f'style="font-size:{BOLD}px;color:{bold_ink}">{spans}</div>'
        )
    if page.get("tail"):
        spans = " ".join(
            _word_span(entry, bold=False, dur=dur, seed_base=seed_base, index=offset)
            for offset, entry in enumerate(page["tail"])
        )
        parts.append(
            f'<div class="tt" style="font-size:{TAIL}px;color:{thin_ink}">{spans}</div>'
        )
    classes = "cap" + ("" if dark else " lit") + alignment
    return (
        f'<div class="{classes}" data-on="{float(page["s"]):.3f}" '
        f'data-off="{float(page["e"]):.3f}" data-fx="fade" data-dur="0.01" '
        f'style="{position}">{"".join(parts)}</div>'
    )


def _build_index_html(plan: dict[str, Any], *, width: int, height: int) -> str:
    palette = plan["palette"]
    scale = min(width / W, height / H)
    offset_x = (width - W * scale) / 2
    offset_y = (height - H * scale) / 2
    scene_elements = [
        _scene_html(scene, plan, z_index=10 + index + 1)
        for index, scene in enumerate(plan["scenes"])
    ]
    caption_elements = [
        _caption_html(page, dur=float(plan["dur"]), scale=scale, index=index)
        for index, page in enumerate(plan["captions"])
    ]
    body = "\n".join(scene_elements + caption_elements)
    css = (
        _CSS_TEMPLATE.replace("__CW__", str(width))
        .replace("__CH__", str(height))
        .replace("__AW__", str(W))
        .replace("__AH__", str(H))
        .replace("__BLACK__", palette["black"])
        .replace("__PALE__", palette["pale"])
    )
    dur = float(plan["dur"])
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width={width}, height={height}" />
<title>Skylight</title>
<style>
{css}
</style>
</head>
<body>
<svg width="0" height="0" style="position:absolute">
<filter id="hbf" x="-20%" y="0" width="140%" height="100%"><feGaussianBlur stdDeviation="0 0"/></filter>
<filter id="vbf" x="0" y="-20%" width="100%" height="140%"><feGaussianBlur stdDeviation="0 0"/></filter>
</svg>
<div id="root" data-composition-id="main" data-start="0" data-duration="{dur:.3f}" data-width="{width}" data-height="{height}">
<div id="stage" style="left:{offset_x:.2f}px;top:{offset_y:.2f}px;transform:scale({scale:.6f});">
{body}
</div>
</div>
<script src="assets/vendor/gsap.min.js"></script>
<script src="assets/premium.js"></script>
</body>
</html>
"""


# --------------------------------------------------------------------------- render
def _compose(
    comp: Path,
    plan: dict[str, Any],
    *,
    settings: Settings,
    source: Path,
    start_seconds: float,
    duration: float,
    width: int,
    height: int,
) -> None:
    comp.mkdir(parents=True, exist_ok=True)
    _copy_kit_assets(settings, comp)
    _write_gsap(settings, comp)
    _paper_texture(comp / "assets" / "tex" / "paper.png")
    style_kit.prepare_talk_video(
        source,
        comp / "assets" / "aroll.mp4",
        start_seconds=start_seconds,
        duration=duration,
        width=width,
        height=height,
        ffmpeg_binary=settings.ffmpeg_binary,
        error_prefix="Skylight",
    )
    index = _build_index_html(plan, width=width, height=height)
    style_kit.write_text(comp / "index.html", index)
    style_kit.write_text(
        comp / "package.json",
        json.dumps({"name": "skylight-preview", "private": True, "type": "module"}),
    )
    style_kit.write_text(
        comp / "hyperframes.json",
        json.dumps(
            {
                "$schema": "https://hyperframes.heygen.com/schema/hyperframes.json",
                "paths": {
                    "blocks": "compositions",
                    "components": "compositions/components",
                    "assets": "assets",
                },
                "media": {"autoProxy": True},
            }
        ),
    )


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
    """Render a real Skylight preview clip with the kit runtime."""
    plan = build_plan(words, duration, clip_start=start_seconds, full=full)

    def compose(comp: Path, render_plan: dict[str, Any]) -> None:
        try:
            _compose(
                comp,
                render_plan,
                settings=settings,
                source=source,
                start_seconds=start_seconds,
                duration=duration,
                width=width,
                height=height,
            )
        except style_kit.StyleRenderError:
            raise
        except Exception as exc:  # noqa: BLE001 - convert to a render error
            raise style_kit.StyleRenderError(
                f"Could not build the Skylight composition: {exc}"
            ) from exc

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
        progress_callback=progress_callback,
        error_prefix="Skylight",
    )
