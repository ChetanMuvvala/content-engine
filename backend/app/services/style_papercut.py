"""Papercut style engine.

Papercut is a loud podcast/talking-head edit: the talk sits in a 16:9 band on a
black 9:16 reel, then hard-cuts to off-white graph-paper and black grid cards.
Words land one at a time on the spoken word, every card has one red keyword,
and the kit runtime (``papercut.js``) drives the bar/flicker reveals and impact
shakes.

The preview reuses the real kit runtime, fonts, colors and textures from
``style-kit/papercut/Papercut.zip``. The kit fetches archive pictures from the
web for full edits; a 4 s preview does not use the network, so cards are drawn
with the kit's own paper/grid textures and type instead.
"""

from __future__ import annotations

import html
import json
import math
import subprocess
import zipfile
from pathlib import Path
from typing import Any, Iterable

from app.core.config import Settings
from app.services import style_kit

STYLE_ID = "papercut"
RED = "#D22836"
DESIGN_W = 1920
DESIGN_H = 1080

KIT_FOLDER = "papercut"
KIT_ZIP = "Papercut.zip"
KIT_PREFIX = "papercut/skill/papercut"
RUNTIME_MEMBER = f"{KIT_PREFIX}/scripts/papercut.js"
FONT_COND_MEMBER = f"{KIT_PREFIX}/assets/fonts/BarlowCondensed-600.woff2"
FONT_HAND_MEMBER = f"{KIT_PREFIX}/assets/fonts/PatrickHand.woff2"
GSAP_ZIP = "graphite/graphite-skill.zip"
GSAP_MEMBER = "graphite/template/comp/assets/vendor/gsap.min.js"

FONT_COND = "PCH"
FONT_HAND = "PCHand"

# Paper card slots: (align, x, y, size). "right" means the right edge sits at x.
_PAPER_SLOTS: tuple[tuple[str, int, int, int], ...] = (
    ("left", 220, 330, 220),
    ("right", 1700, 560, 190),
    ("left", 300, 790, 170),
)
_PAPER_SINGLE_SLOT: tuple[str, int, int, int] = ("center", DESIGN_W // 2, 505, 320)
_GRID_YS: dict[int, tuple[int, ...]] = {
    1: (540,),
    2: (380, 690),
    3: (265, 540, 815),
}


def _pop_kf(s0: float = 0.55, rot: float = 0.0) -> list[list[float]]:
    return [
        [0, 0, 0, s0, rot, 0],
        [0.067, 0, 0, 1.12, rot, 1],
        [0.133, 0, 0, 0.97, rot, 1],
        [0.2, 0, 0, 1, rot, 1],
    ]


def _word_size(text: str, base: int, *, condensed: bool = False) -> int:
    length = len(text)
    if condensed:
        if length <= 8:
            return base
        if length <= 12:
            return int(base * 0.78)
        if length <= 16:
            return int(base * 0.62)
        return int(base * 0.5)
    if length <= 6:
        return base
    if length <= 9:
        return int(base * 0.82)
    if length <= 12:
        return int(base * 0.68)
    return int(base * 0.56)


def _shot_sequence(duration: float, *, full: bool = False) -> list[str]:
    if full and duration > 4.0:
        count = max(4, int(math.ceil(duration / 2.0)))
        pattern = ("talk", "paper", "talk", "grid")
        return [pattern[index % len(pattern)] for index in range(count)]
    if duration >= 3.0:
        return ["talk", "paper", "talk", "grid"]
    if duration >= 2.0:
        return ["talk", "paper", "grid"]
    if duration >= 1.0:
        return ["talk", "grid"]
    return ["grid"]


def _cuts(
    kinds: list[str], words: list[dict[str, Any]], duration: float
) -> list[float]:
    count = len(kinds)
    if count == 1:
        return [0.0, round(duration, 3)]
    cuts: list[float] = [0.0]
    min_shot = min(0.5, duration / (count * 2.0))
    for index in range(1, count):
        target = round(duration * index / count, 3)
        lower = max(cuts[-1] + min_shot, target - 0.3)
        upper = min(duration - min_shot * 0.6, target + 0.3)
        if upper > lower:
            snapped = style_kit.snap_to_word(words, target, lower=lower, upper=upper)
            if snapped - cuts[-1] >= min_shot and duration - snapped >= min_shot * 0.5:
                target = snapped
        if target <= cuts[-1] + 0.2:
            target = round(cuts[-1] + max(0.3, (duration - cuts[-1]) / max(1, count - index)), 3)
        cuts.append(round(min(target, duration - 0.2), 3))
    cuts.append(round(duration, 3))
    # Ensure strictly increasing times.
    for index in range(1, len(cuts)):
        if cuts[index] <= cuts[index - 1] + 0.05:
            cuts[index] = round(min(duration, cuts[index - 1] + 0.25), 3)
    cuts[-1] = round(duration, 3)

    # Let a card pick up one more spoken word when the next word lands soon
    # after its cut, so the paper/grid cards are never nearly empty.
    starts = [word["start"] for word in words]
    for index in range(count - 2, -1, -1):
        if kinds[index] not in ("paper", "grid"):
            continue
        on, off = cuts[index], cuts[index + 1]
        in_window = [start for start in starts if on <= start < off]
        if len(in_window) >= 2:
            continue
        later = [start for start in starts if off + 0.04 < start <= off + 0.45]
        if not later:
            continue
        new_off = round(min(later), 3)
        if cuts[index + 2] - new_off < 0.5:
            continue
        cuts[index + 1] = new_off
    return cuts


def _chunk_times(
    chunk: list[dict[str, Any]],
    on: float,
    off: float,
    *,
    reused: bool,
) -> list[float]:
    times: list[float] = []
    for index, word in enumerate(chunk):
        if reused:
            at = on + 0.08 + index * 0.16
        else:
            at = word["start"]
        at = max(on + 0.04, min(float(at), off - 0.12))
        if times and at < times[-1] + 0.03:
            at = times[-1] + 0.03
        at = min(at, off - 0.04)
        times.append(round(at, 3))
    return times


def _paper_word(
    word: dict[str, Any], *, at: float, to: float, slot: tuple[str, int, int, int], role: str
) -> dict[str, Any]:
    align, x, y, base = slot
    text = word["text"]
    keyword = role == "keyword"
    rotate = 0
    if not keyword and align == "left":
        rotate = -3
    elif not keyword and align == "right":
        rotate = 3
    return {
        "text": text,
        "at": round(at, 3),
        "to": round(to, 3),
        "role": role,
        "x": x,
        "y": y,
        "size": _word_size(text, base),
        "font": FONT_HAND,
        "weight": 400,
        "align": align,
        "fx": "bardark",
        "color": RED if keyword else "#0b0b0b",
        "kf": _pop_kf(0.6, rotate),
        "rotate": rotate,
    }


def _grid_word(
    word: dict[str, Any], *, at: float, to: float, y: int, role: str
) -> dict[str, Any]:
    text = word["text"]
    keyword = role == "keyword"
    return {
        "text": text,
        "at": round(at, 3),
        "to": round(to, 3),
        "role": role,
        "x": DESIGN_W // 2,
        "y": y,
        "size": _word_size(text, 250, condensed=True),
        "font": FONT_COND,
        "weight": 600,
        "align": "center",
        "fx": "flick",
        "color": RED if keyword else "#ffffff",
        "kf": _pop_kf(0.45, 0),
        "rotate": 0,
    }


def _talk_word(word: dict[str, Any], *, at: float, to: float) -> dict[str, Any]:
    text = word["text"]
    if "$" in text or word["token"] in {"money", "free", "cash", "dollars", "views"}:
        color = RED
    else:
        color = "#ffffff"
    return {
        "text": text,
        "at": round(at, 3),
        "to": round(to, 3),
        "role": "word",
        "x": 150,
        "y": 450,
        "size": _word_size(text, 170, condensed=True),
        "font": FONT_COND,
        "weight": 600,
        "align": "left",
        "fx": None,
        "color": color,
        "kf": _pop_kf(0.85, 0),
        "rotate": 0,
    }


def _enforce_times(entries: list[dict[str, Any]], on: float, off: float) -> None:
    """Keep times strictly inside the shot and in order."""
    last = on + 0.02
    for entry in entries:
        at = max(on + 0.02, min(float(entry["at"]), off - 0.06))
        if at <= last:
            at = min(off - 0.05, last + 0.02)
        entry["at"] = round(at, 3)
        if float(entry["to"]) <= entry["at"]:
            entry["to"] = round(max(entry["at"] + 0.05, min(off, entry["at"] + 0.4)), 3)
        entry["to"] = round(min(float(entry["to"]), off), 3)
        if entry["to"] <= entry["at"]:
            entry["to"] = round(min(off, entry["at"] + 0.02), 3)
        last = entry["at"]


def build_plan(
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
    full: bool = False,
) -> dict[str, Any]:
    """Build a deterministic 4 s Papercut plan from clip word timestamps."""
    if duration <= 0.2:
        raise style_kit.StylePlanError("The video is too short for a Papercut preview.")
    cleaned = style_kit.clean_words(words, clip_start=clip_start, duration=duration)
    if not cleaned:
        raise style_kit.StylePlanError(
            "This clip has no transcript words in the preview range. "
            "Wait for transcription to finish, then try again."
        )

    kinds = _shot_sequence(duration, full=full)
    cuts = _cuts(kinds, cleaned, duration)
    shots: list[dict[str, Any]] = []
    impacts: list[list[float]] = []
    talk_count = 0
    previous_words: list[dict[str, Any]] = []

    for index, kind in enumerate(kinds):
        on = cuts[index]
        off = cuts[index + 1]
        if off <= on + 0.05:
            continue
        window = [word for word in cleaned if on <= word["start"] < off]
        shot: dict[str, Any] = {"kind": kind, "on": round(on, 3), "off": round(off, 3)}
        if kind == "talk":
            talk_count += 1
            shot["framing"] = "wide" if talk_count == 1 else "close"
            entries: list[dict[str, Any]] = []
            for word_index, word in enumerate(window):
                at = max(word["start"], on)
                if word_index + 1 < len(window):
                    to = window[word_index + 1]["start"]
                else:
                    to = off
                entries.append(
                    _talk_word(
                        word,
                        at=round(at, 3),
                        to=round(min(max(to, at + 0.05), off), 3),
                    )
                )
            _enforce_times(entries, on, off)
            if window:
                previous_words = window[-3:]
            shot["words"] = entries
            shot["keyword"] = None
        else:
            reused = False
            chunk = window[:3]
            if not chunk:
                reused = True
                chunk = cleaned[:3] if not cleaned[:1] else (previous_words or cleaned[:3])
                chunk = chunk[-3:]
            times = _chunk_times(chunk, on, off, reused=reused)
            keyword_index = style_kit.pick_keyword(chunk) if chunk else 0
            entries = []
            if kind == "paper":
                for word_index, word in enumerate(chunk):
                    at = times[word_index]
                    to = times[word_index + 1] if word_index + 1 < len(times) else off
                    if len(chunk) == 1:
                        slot = _PAPER_SINGLE_SLOT
                    else:
                        slot = _PAPER_SLOTS[min(word_index, len(_PAPER_SLOTS) - 1)]
                    entries.append(
                        _paper_word(
                            word,
                            at=at,
                            to=to,
                            slot=slot,
                            role="keyword" if word_index == keyword_index else "word",
                        )
                    )
            else:
                ys = _GRID_YS.get(len(chunk), (540,))
                for word_index, word in enumerate(chunk):
                    at = times[word_index]
                    to = times[word_index + 1] if word_index + 1 < len(times) else off
                    y = ys[min(word_index, len(ys) - 1)]
                    entries.append(
                        _grid_word(
                            word,
                            at=at,
                            to=to,
                            y=y,
                            role="keyword" if word_index == keyword_index else "word",
                        )
                    )
            _enforce_times(entries, on, off)
            shot["reused"] = reused
            shot["words"] = entries
            shot["keyword"] = (
                entries[keyword_index]["text"] if entries and keyword_index < len(entries) else None
            )
            for entry in entries:
                if entry["role"] == "keyword":
                    impacts.append([entry["at"], 0.35])
        if on > 0.05:
            impacts.append([round(on, 3), 0.7])
        shots.append(shot)

    if not shots:
        raise style_kit.StylePlanError(
            "The clip has no words to show in a Papercut edit."
        )
    # Keep the plan compact and deterministic.
    impacts.sort(key=lambda item: (item[0], item[1]))
    deduped: list[list[float]] = []
    for item in impacts:
        if not deduped or abs(deduped[-1][0] - item[0]) > 0.04:
            deduped.append([round(item[0], 3), round(item[1], 3)])
    return {
        "style": STYLE_ID,
        "dur": round(duration, 3),
        "red": RED,
        "shots": shots,
        "impacts": deduped,
    }


# ---------------------------------------------------------------------------
# Rendering


def _extract_member(
    settings: Settings, zip_rel: str, member: str, target: Path
) -> None:
    zip_path = style_kit.kit_root(settings) / zip_rel
    if not zip_path.is_file():
        raise style_kit.StyleRenderError(
            f"The style kit zip is missing from style-kit/{zip_rel.split('/')[0]}/."
        )
    try:
        with zipfile.ZipFile(zip_path) as archive:
            data = archive.read(member)
    except KeyError as exc:
        raise style_kit.StyleRenderError(
            f"The Papercut style kit is missing {member}."
        ) from exc
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def _generate_textures(img_dir: Path) -> None:
    """Draw the kit's paper, black grid and dust textures (no network)."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    img_dir.mkdir(parents=True, exist_ok=True)
    width, height = DESIGN_W, DESIGN_H
    paper_value = 239
    grid = 77 * width / 1080
    dot = 5.5 * width / 1080
    rng = np.random.default_rng(7)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)

    # Off-white graph paper.
    img = np.full((height, width), paper_value, np.float32)
    noise = rng.normal(0, 1, (height // 60 + 2, width // 60 + 2)).astype(np.float32)
    noise = np.array(
        Image.fromarray(noise).resize((width, height), Image.BICUBIC)
    )
    img += noise * 2.2
    u = (xx + yy) / np.sqrt(2)
    v = (xx - yy) / np.sqrt(2)
    du = (u % dot) - dot / 2
    dv = (v % dot) - dot / 2
    dist = np.sqrt(du**2 + dv**2)
    img -= np.clip(1.7 - dist, 0, 1) * 13
    for axis in (xx, yy):
        line = np.clip(1.5 - np.abs((axis + 30) % grid - 0.75), 0, 1)
        img -= line * 13
    img += rng.normal(0, 2.0, (height, width))
    paper = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).convert("RGB")
    red_ch, green_ch, blue_ch = paper.split()
    blue_ch = blue_ch.point(lambda value: min(255, value + 1))
    paper = Image.merge("RGB", (red_ch, green_ch, blue_ch))
    paper.save(img_dir / "paper.png")

    # Black grid card and flat black card.
    grid_img = np.full((height, width), 3.0, np.float32)
    cell = 61.6 * width / 1080
    for axis in (xx, yy):
        grid_img += np.clip(1.4 - np.abs((axis + 20) % cell - 0.7), 0, 1) * 9
    clusters = np.zeros((height // 8, width // 8), np.float32)
    for _ in range(60):
        cy = int(rng.integers(0, height // 8))
        cx = int(rng.integers(0, width // 8))
        ch = int(rng.integers(2, 7))
        cw = int(rng.integers(3, 12))
        clusters[cy : cy + ch, cx : cx + cw] = rng.uniform(2, 6) * (
            rng.random((min(ch, height // 8 - cy), min(cw, width // 8 - cx))) > 0.45
        )
    clusters = np.array(
        Image.fromarray(clusters).resize((width, height), Image.NEAREST)
    )
    grid_img += clusters + rng.normal(0, 1.2, (height, width))
    vignette = 1 - 0.35 * (
        ((xx - width / 2) / (width / 2)) ** 2 + ((yy - height / 2) / (height / 2)) ** 2
    )
    grid_img *= vignette
    Image.fromarray(np.clip(grid_img, 0, 255).astype(np.uint8)).convert("RGB").save(
        img_dir / "blackgrid.png"
    )
    flat = (
        np.full((height, width), 9.0, np.float32)
        + clusters * 0.8
        + rng.normal(0, 1.4, (height, width))
    )
    Image.fromarray(np.clip(flat * vignette, 0, 255).astype(np.uint8)).convert(
        "RGB"
    ).save(img_dir / "blackflat.png")

    # Dust layers for the paper cards.
    for index in range(4):
        dust = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(dust)
        dust_rng = np.random.default_rng(100 + index)
        for _ in range(14):
            cx = dust_rng.uniform(0, width)
            cy = dust_rng.uniform(0, height)
            size = dust_rng.uniform(2, 7)
            alpha = int(dust_rng.uniform(60, 150))
            draw.ellipse(
                [cx - size, cy - size * dust_rng.uniform(0.6, 1.4), cx + size, cy + size],
                fill=(60, 60, 60, alpha),
            )
        for _ in range(3):
            cx = dust_rng.uniform(0, width)
            cy = dust_rng.uniform(0, height)
            length = dust_rng.uniform(30, 120)
            angle = dust_rng.uniform(0, np.pi)
            draw.line(
                [cx, cy, cx + length * np.cos(angle), cy + length * np.sin(angle)],
                fill=(80, 80, 80, int(dust_rng.uniform(40, 90))),
                width=2,
            )
        dust = dust.filter(ImageFilter.GaussianBlur(1.1))
        dust.save(img_dir / f"dust{index}.png")


def _prepare_band_video(
    source: Path,
    output: Path,
    *,
    start_seconds: float,
    duration: float,
    fraction: float,
    ffmpeg_binary: str,
) -> None:
    """Cut the clip into a 16:9 papercut band (wide 87% / close 69% crop)."""
    base = "min(iw\\,ih*16/9)"
    crop_w = f"trunc({base}*{fraction}/2)*2"
    crop_h = f"trunc({base}*9/16*{fraction}/2)*2"
    video_filter = (
        f"crop=w='{crop_w}':h='{crop_h}':x=0:y='(ih-{crop_h})/2',"
        "scale=1920:1080:flags=lanczos,"
        "eq=contrast=1.04:saturation=1.06,"
        "colorbalance=rs=0.02:bs=-0.02,"
        "fps=30,setsar=1,format=yuv420p"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            ffmpeg_binary,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(0.0, start_seconds):.3f}",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(source),
            "-an",
            "-filter:v",
            video_filter,
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-preset",
            "veryfast",
            "-g",
            "15",
            "-pix_fmt",
            "yuv420p",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        raise style_kit.StyleRenderError(
            "Could not prepare the Papercut talk band: "
            f"{(result.stderr or '').strip()[-240:]}"
        )


def _word_html(
    entry: dict[str, Any], *, prefix: str, index: int
) -> str:
    fx = entry.get("fx") or ""
    is_glyph_fx = fx in ("flick", "bar", "bardark", "grey")
    classes = "w g" if is_glyph_fx else "w"
    align = entry["align"]
    styles = [
        f"font-family:'{entry['font']}'",
        f"font-size:{entry['size']}px",
        f"font-weight:{entry['weight']}",
        "letter-spacing:-0.03em",
        f"z-index:{30 + index}",
    ]
    if align == "center":
        styles += [f"left:{entry['x']}px", f"top:{entry['y']}px"]
    elif align == "right":
        styles += [f"right:{DESIGN_W - int(entry['x'])}px", f"top:{entry['y']}px"]
    else:
        styles += [f"left:{entry['x']}px", f"top:{entry['y']}px"]
    if not is_glyph_fx:
        styles.append(f"color:{entry.get('color') or '#ffffff'}")
    attributes = (
        f'data-on="{entry["at"]:.3f}" data-off="{entry["to"]:.3f}" '
        f'data-fx="{fx}"'
    )
    if entry.get("color") and is_glyph_fx:
        attributes += f' data-c="{entry["color"]}"'
    if align == "center":
        attributes += ' data-base="translate(-50%,-50%)"'
    kf = entry.get("kf")
    if kf:
        attributes += f" data-kf='{json.dumps(kf)}'"
        if align in ("center", "left", "right"):
            attributes += ' data-ease="out"'
    bar = ""
    if fx in ("flick", "bar"):
        bar = '<span class="bar"></span>'
    elif fx == "bardark":
        bar = '<span class="bar dark"></span>'
    return (
        f'<div id="{prefix}{index}" class="{classes}" {attributes} '
        f'style="{";".join(styles)}">{html.escape(str(entry["text"]))}{bar}</div>'
    )


def _build_html(plan: dict[str, Any], *, width: int, height: int) -> str:
    duration = float(plan["dur"])
    scale = width / DESIGN_W
    band_h = max(2, round(DESIGN_H * scale))
    top = max(0, (height - band_h) // 2)
    elements: list[str] = []
    word_index = 0

    for shot_index, shot in enumerate(plan["shots"]):
        on = float(shot["on"])
        off = float(shot["off"])
        if shot["kind"] == "talk":
            framing = shot.get("framing", "wide")
            elements.append(
                f'<video id="talk{shot_index}" class="clip talk" '
                f'src="assets/talk_{framing}.mp4" '
                f'data-start="{on:.3f}" data-duration="{off - on:.3f}" '
                f'data-media-start="{on:.3f}" data-track-index="1" '
                "muted playsinline></video>"
            )
        else:
            background = "paper.png" if shot["kind"] == "paper" else "blackgrid.png"
            dust = ""
            if shot["kind"] == "paper":
                dust = "".join(
                    f'<img class="full" src="assets/img/dust{k}.png" '
                    f'data-on="{on:.3f}" data-off="{off:.3f}" data-fx="dust" '
                    f'data-k="{k}">'
                    for k in range(4)
                )
            elements.append(
                f'<div id="card{shot_index}" class="card" data-on="{on:.3f}" '
                f'data-off="{off:.3f}" data-fx="push">'
                f'<img class="full" src="assets/img/{background}">{dust}</div>'
            )
            for entry in shot.get("words", []):
                elements.append(
                    _word_html(entry, prefix="w", index=word_index)
                )
                word_index += 1
        if shot["kind"] == "talk":
            for entry in shot.get("words", []):
                elements.append(
                    _word_html(entry, prefix="w", index=word_index)
                )
                word_index += 1

    impacts = json.dumps(plan.get("impacts", []))
    css = f"""
@font-face {{ font-family: '{FONT_COND}'; src: url('assets/fonts/BarlowCondensed-600.woff2') format('woff2'); font-weight: 600; }}
@font-face {{ font-family: '{FONT_HAND}'; src: url('assets/fonts/PatrickHand.woff2') format('woff2'); font-weight: 400; }}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
html, body {{ width: {width}px; height: {height}px; overflow: hidden; background: #000; }}
#root {{ position: relative; width: {width}px; height: {height}px; overflow: hidden; background: #000; }}
#bandframe {{ position: absolute; left: 0; top: {top}px; width: {width}px; height: {band_h}px; overflow: hidden; background: #000; }}
#bandinner {{ position: absolute; left: 0; top: 0; width: {DESIGN_W}px; height: {DESIGN_H}px; transform: scale({scale:.6f}); transform-origin: 0 0; }}
#stage {{ position: absolute; inset: 0; transform-origin: 50% 50%; }}
.talk {{ position: absolute; left: 0; top: 0; width: {DESIGN_W}px; height: {DESIGN_H}px; object-fit: cover; z-index: 1; }}
.card {{ position: absolute; inset: 0; z-index: 5; overflow: hidden; }}
.full {{ position: absolute; left: 0; top: 0; width: {DESIGN_W}px; height: {DESIGN_H}px; }}
.w {{ position: absolute; white-space: nowrap; line-height: 1; }}
.w.g {{ color: transparent; -webkit-background-clip: text; background-clip: text; background-image: linear-gradient(90deg,#fff,#fff);
       padding: 0.06em 0.04em 0.14em 0.02em; margin: -0.06em -0.04em -0.14em -0.02em; }}
.bar {{ position: absolute; left: 0.02em; right: 0.02em; top: 0.22em; bottom: 0.2em; background: #fff; box-shadow: 0 0 14px rgba(255,255,255,0.7); }}
.bar.dark {{ background: #0b0b0b; box-shadow: none; }}
#stage > .w {{ filter: drop-shadow(0 1px 2px rgba(0,0,0,0.45)) drop-shadow(0 4px 20px rgba(0,0,0,0.5)); }}
#fx {{ position: absolute; left: 0; top: 0; width: {DESIGN_W}px; height: {DESIGN_H}px; z-index: 60; pointer-events: none; }}
"""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width={width}, height={height}" />
<title>Papercut</title>
<style>{css}</style>
</head>
<body>
<div id="root" data-composition-id="main" data-start="0" data-duration="{duration:.3f}" data-width="{width}" data-height="{height}">
<div id="bandframe"><div id="bandinner"><div id="stage">
{chr(10).join(elements)}
</div><canvas id="fx" width="{DESIGN_W}" height="{DESIGN_H}"></canvas></div></div>
</div>
<script>window.PC_ENV = []; window.PC_TALK0 = 0; window.PC_IMPACTS = {impacts};</script>
<script src="assets/vendor/gsap.min.js"></script>
<script src="assets/papercut.js"></script>
</body>
</html>
"""


def _compose_comp(
    comp: Path,
    plan: dict[str, Any],
    *,
    source: Path,
    settings: Settings,
    start_seconds: float,
    duration: float,
    width: int,
    height: int,
) -> None:
    assets = comp / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    _extract_member(settings, f"{KIT_FOLDER}/{KIT_ZIP}", RUNTIME_MEMBER, assets / "papercut.js")
    _extract_member(settings, f"{KIT_FOLDER}/{KIT_ZIP}", FONT_COND_MEMBER, assets / "fonts" / "BarlowCondensed-600.woff2")
    _extract_member(settings, f"{KIT_FOLDER}/{KIT_ZIP}", FONT_HAND_MEMBER, assets / "fonts" / "PatrickHand.woff2")
    _extract_member(settings, GSAP_ZIP, GSAP_MEMBER, assets / "vendor" / "gsap.min.js")

    _generate_textures(assets / "img")
    _prepare_band_video(
        source,
        assets / "talk_wide.mp4",
        start_seconds=start_seconds,
        duration=duration,
        fraction=0.87,
        ffmpeg_binary=settings.ffmpeg_binary,
    )
    _prepare_band_video(
        source,
        assets / "talk_close.mp4",
        start_seconds=start_seconds,
        duration=duration,
        fraction=0.69,
        ffmpeg_binary=settings.ffmpeg_binary,
    )

    style_kit.write_text(comp / "index.html", _build_html(plan, width=width, height=height))
    style_kit.write_text(
        comp / "package.json",
        json.dumps({"name": "papercut-preview", "private": True}, indent=1),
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
                "authoringSkill": "general-video",
            },
            indent=1,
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
    plan = build_plan(words, duration, clip_start=start_seconds, full=full)

    def compose(comp: Path, render_plan: dict[str, Any]) -> None:
        _compose_comp(
            comp,
            render_plan,
            source=source,
            settings=settings,
            start_seconds=start_seconds,
            duration=duration,
            width=width,
            height=height,
        )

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
        error_prefix="Papercut",
    )
