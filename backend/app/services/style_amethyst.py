"""Amethyst style engine.

Amethyst is a faceless talking-head style: every line becomes a lavender
motion poster with a dashed grid, one huge italic violet display word and one
glossy violet glass object. This engine uses the real Amethyst kit template
(`amethyst/template/comp`), runtime (`amethyst.js`), fonts, GSAP and glass art
from `style-kit/amethyst/amethyst-skill.zip`. The kit poster is authored at
1080x1920 and is scaled to the requested preview canvas.

The plan is deterministic from transcript word timestamps: one poster per
phrase, one display keyword per poster, glass objects picked from word tokens,
and every word timed to its spoken start.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable

from app.core.config import Settings
from app.services import style_kit

STYLE_ID = "amethyst"

_KIT_FOLDER = "amethyst"
_ZIP_NAME = "amethyst-skill.zip"
_TEMPLATE_PREFIX = "amethyst/template/comp"
_ART_PREFIX = "amethyst/art"
_FULL_WIDTH = 1080
_FULL_HEIGHT = 1920

MONEY_WORDS = {
    "money",
    "cash",
    "dollar",
    "dollars",
    "price",
    "paid",
    "pay",
    "cheap",
    "cost",
    "costs",
    "profit",
    "income",
    "revenue",
    "subscription",
    "free",
    "salary",
    "budget",
}

CARD_WORDS = {"card", "credit", "payment", "bank", "wallet"}
ROYAL_WORDS = {"king", "queen", "boss", "leader", "win", "winner", "top", "royal", "crown", "rule", "best"}
PREMIUM_WORDS = {"premium", "luxury", "quality", "value", "rich", "expensive", "glow", "shine"}
IDEA_WORDS = {"idea", "ideas", "mind", "brain", "secret", "clear", "vision", "power", "energy", "future"}
PLAY_WORDS = {"play", "video", "videos", "watch", "watched", "views", "content", "channel", "youtube", "film", "reel"}
LINK_WORDS = {"link", "links", "connect", "connection", "url", "website"}
CURSOR_WORDS = {"click", "cursor", "tap", "press", "choose"}
TIME_WORDS = {"time", "timeline", "hour", "hours", "minute", "minutes", "day", "days", "week", "month", "year", "speed", "fast", "slow"}
PEOPLE_WORDS = {"people", "everyone", "team", "customers", "audience", "followers", "subscribers", "community"}

# Assets shipped in amethyst/art (glass objects, people silhouettes).
_FALLBACK_OBJECTS = (
    "gem",
    "crystal",
    "crown",
    "play",
    "queen",
    "card",
    "link",
    "timeline",
    "rook_black",
    "cursor",
)
_TURNAROUNDS = {"gem": 48, "zero": 48}
_GRIDS = (
    {"y": [430, 1010]},
    {"y": [300, 900]},
    {"y": [360, 980]},
)
_CAMS = (
    {"vy": -12},
    {"vz": 0.022},
    {"vx": 18, "vz": 0.016},
)
_PETALS = (
    (1100, 260, 360, 4, 2),
    (-40, 1700, 420, 6, 5),
    (1040, 1500, 380, 5, 8),
)
_BLOCK_Y = (470, 400, 330)


def _clean_text(value: str) -> str:
    return re.sub(r"[.,?!;:]+$", "", value.strip()).strip()


def _display_text(word: dict[str, Any]) -> str:
    text = re.sub(r"^[^\w$]+|[^\w$]+$", "", word["text"].strip())
    text = text.replace("_", " ").strip()
    return (text or word["token"]).upper()


def _display_size(display: str) -> int:
    """Fit one giant display word in the 1080-wide poster."""
    size = int(900 / max(1, len(display) * 0.52))
    return max(120, min(240, size))


def _small_size(entries: list[list[Any]]) -> int:
    chars = sum(len(str(entry[0])) + 1 for entry in entries)
    size = int(900 / max(1, chars * 0.55))
    return max(30, min(48, size))


def _pick_object(tokens: Iterable[str], *, avoid: str | None = None) -> str:
    """Pick one real Amethyst glass object from the words in a poster."""
    values = {value for value in tokens if value}
    if values & MONEY_WORDS:
        choices = ("zero", "card")
    elif values & CARD_WORDS:
        choices = ("card", "zero")
    elif "queen" in values or "king" in values or values & ROYAL_WORDS:
        choices = ("queen", "crown") if "queen" in values else ("crown", "rook_black")
    elif values & PREMIUM_WORDS:
        choices = ("gem", "crystal")
    elif values & IDEA_WORDS:
        choices = ("crystal", "gem")
    elif values & PLAY_WORDS:
        choices = ("play", "cursor")
    elif values & CURSOR_WORDS:
        choices = ("cursor", "link")
    elif values & LINK_WORDS:
        choices = ("link", "cursor")
    elif values & TIME_WORDS:
        choices = ("timeline", "card")
    elif values & PEOPLE_WORDS:
        choices = ("queen", "crown")
    else:
        choices = _FALLBACK_OBJECTS
    for choice in choices:
        if choice != avoid:
            return choice
    return choices[0]


def _scene_count(duration: float, *, full: bool = False) -> int:
    if full and duration > 3.6:
        return max(3, int(round(duration / 2.4)))
    if duration >= 3.6:
        return 3
    if duration >= 1.4:
        return 2
    return 1


def _scene_bounds(
    words: list[dict[str, Any]], duration: float, *, full: bool = False
) -> list[float]:
    count = _scene_count(duration, full=full)
    bounds = [0.0]
    segment = duration / count
    for index in range(1, count):
        target = duration * index / count
        lower = bounds[-1] + max(0.3, segment * 0.45)
        upper = min(duration - 0.3, target + 0.35)
        if lower <= upper:
            split = style_kit.snap_to_word(words, target, lower=lower, upper=upper)
        else:
            split = target
        split = round(min(max(split, bounds[-1] + 0.25), duration - 0.25), 3)
        if split <= bounds[-1] + 0.05:
            split = round(min(duration - 0.05, bounds[-1] + segment), 3)
        bounds.append(split)
    bounds.append(round(duration, 3))
    return bounds


def _timed(text: str, at: float) -> list[Any]:
    return [text, round(at, 3)]


def _glass_layer(name: str, onset: float) -> dict[str, Any]:
    layer: dict[str, Any] = {
        "k": "img",
        "x": 540,
        "y": 1280,
        "w": 860,
        "z": 14,
        "rot": 0,
        "float": [12, 1.4, 540],
        "enter": {
            "t": round(onset, 3),
            "y": 900,
            "r": -12 if name in _TURNAROUNDS else 0,
            "dur": 0.7,
            "ease": "out5",
            "k": 0.9,
            "blur": 26,
        },
        "so": 0.16,
    }
    if name in _TURNAROUNDS:
        layer["seq"] = f"turn/{name}"
        layer["n"] = _TURNAROUNDS[name]
    else:
        layer["src"] = f"{name}.webp"
    return layer


def build_plan(
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
    full: bool = False,
) -> dict[str, Any]:
    """Build the deterministic Amethyst poster plan for a clip."""
    duration = float(duration)
    if duration <= 0.2:
        raise style_kit.StylePlanError("The video is too short for an Amethyst preview.")
    cleaned = style_kit.clean_words(words, clip_start=clip_start, duration=duration)
    if not cleaned:
        raise style_kit.StylePlanError(
            "This clip has no transcript words in the preview range. "
            "Wait for transcription to finish, then try again."
        )

    bounds = _scene_bounds(cleaned, duration, full=full)
    scenes: list[dict[str, Any]] = []
    used_tokens: set[str] = set()
    previous_object: str | None = None

    for index in range(len(bounds) - 1):
        t0 = round(bounds[index], 3)
        t1 = round(bounds[index + 1], 3)
        scene_words = [word for word in cleaned if t0 <= word["start"] < t1]
        pool = scene_words or [w for w in cleaned if w["start"] < t1] or cleaned[:1]
        keyword_index = (
            style_kit.pick_keyword(pool, exclude=used_tokens) if len(pool) > 1 else 0
        )
        keyword_word = pool[keyword_index]
        display = _display_text(keyword_word)
        used_tokens.add(keyword_word["token"])

        # Leave time for the display word to wipe in character by character.
        latest_start = max(t0, t1 - 0.12 - 0.03 * max(0, len(display) - 1))
        display_at = round(min(max(keyword_word["start"], t0), latest_start), 3)
        if display_at < t0:
            display_at = t0

        small_entries: list[list[Any]] = []
        for word in scene_words:
            if word is keyword_word:
                continue
            text = _clean_text(word["text"])
            if not text:
                continue
            at = round(min(max(word["start"], t0), max(t0, t1 - 0.05)), 3)
            small_entries.append(_timed(text, at))
            if len(small_entries) >= 5:
                break

        lines: list[dict[str, Any]] = []
        if small_entries:
            lines.append(
                {
                    "k": "sans",
                    "y": 0,
                    "size": _small_size(small_entries),
                    "x": 0,
                    "words": small_entries,
                    "weight": 500,
                }
            )
        lines.append(
            {
                "k": "serif",
                "fill": "grad",
                "y": 72 if small_entries else 0,
                "size": _display_size(display),
                "x": 0,
                "words": [[display, display_at]],
            }
        )

        tokens = [word["token"] for word in (scene_words or pool)]
        object_name = _pick_object(tokens, avoid=previous_object)
        previous_object = object_name

        layers: list[dict[str, Any]] = [
            {"k": "glow", "x": 540, "y": 1280, "r": 640, "z": 4, "d": 0.9},
            _glass_layer(object_name, t0),
        ]
        glint_at = round(min(t1 - 0.12, t0 + 0.85), 3)
        if glint_at > t0 + 0.1:
            layers.append(
                {
                    "k": "glint",
                    "x": 700 if index % 2 == 0 else 380,
                    "y": 1230,
                    "t": glint_at,
                    "r": 90,
                    "z": 22,
                }
            )
        petal_x, petal_y, petal_r, petal_arms, petal_seed = _PETALS[index % len(_PETALS)]
        layers.append(
            {
                "k": "petal",
                "x": petal_x,
                "y": petal_y,
                "r": petal_r,
                "arms": petal_arms,
                "a0": 20,
                "blur": 16,
                "spin": 5,
                "d": 1.3,
                "z": 30,
                "seed": petal_seed,
            }
        )

        scenes.append(
            {
                "id": f"poster{index + 1}",
                "t0": t0,
                "t1": t1,
                "world": "lilac",
                "grid": _GRIDS[index % len(_GRIDS)],
                "cam": _CAMS[index % len(_CAMS)],
                "in": (
                    {"z": 1.2, "dur": 0.7, "white": 0.32}
                    if index == 0
                    else {"z": 1.14, "dur": 0.6, "white": 0.3}
                ),
                "layers": layers,
                "type": [
                    {
                        "x": 540,
                        "y": _BLOCK_Y[index % len(_BLOCK_Y)],
                        "align": "center",
                        "z": 60,
                        "d": 1,
                        "lines": lines,
                    }
                ],
                "object": object_name,
                "display": display,
            }
        )

    # Keep the runtime plan to the fields the kit template reads.
    plan: dict[str, Any] = {
        "dur": round(duration, 3),
        "vo": 0.0,
        "name": "Amethyst preview",
        "scenes": scenes,
    }
    if duration > 1.0:
        plan["endWhite"] = round(max(0.3, duration - 0.35), 3)
    json.dumps(plan)
    return plan


def _compose(settings: Settings, comp: Path, plan: dict[str, Any]) -> None:
    if comp.exists():
        shutil.rmtree(comp)
    style_kit.extract_kit_folder(
        settings, _KIT_FOLDER, _ZIP_NAME, _TEMPLATE_PREFIX, comp
    )
    style_kit.extract_kit_zip(
        settings, _KIT_FOLDER, _ZIP_NAME, _ART_PREFIX, comp / "assets" / "img"
    )
    style_kit.write_plan_js(comp, plan)
    index = comp / "index.html"
    html = index.read_text(encoding="utf-8")
    duration = f"{float(plan['dur']):.3f}"
    html = re.sub(
        r'(data-composition-id="main"[^>]*data-duration=")[^"]+',
        rf"\g<1>{duration}",
        html,
        count=1,
    )
    index.write_text(html, encoding="utf-8")


def _scale_video(
    rendered: Path,
    output: Path,
    *,
    width: int,
    height: int,
    ffmpeg_binary: str,
) -> None:
    video_filter = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase:"
        f"flags=lanczos,crop={width}:{height},setsar=1,format=yuv420p"
    )
    result = subprocess.run(
        [
            ffmpeg_binary,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(rendered),
            "-an",
            "-filter:v",
            video_filter,
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        raise style_kit.StyleRenderError(
            "Could not scale the Amethyst preview: "
            f"{(result.stderr or '').strip()[-240:]}"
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
    """Render a real Amethyst preview clip and return its facts."""
    plan = build_plan(words, duration, clip_start=start_seconds, full=full)

    def report(value: int) -> None:
        if progress_callback is not None:
            progress_callback(value)

    with tempfile.TemporaryDirectory(prefix="ce_amethyst_") as tmp:
        tmpdir = Path(tmp)
        comp = tmpdir / "comp"
        report(10)
        try:
            _compose(settings, comp, plan)
        except OSError as exc:
            raise style_kit.StyleRenderError(
                f"Could not prepare the Amethyst template: {exc}"
            ) from exc
        report(25)
        rendered = tmpdir / "rendered.mp4"
        style_kit.run_hyperframes_render(
            comp, rendered, settings, error_prefix="Amethyst"
        )
        report(85)
        scaled = tmpdir / "scaled.mp4"
        _scale_video(
            rendered,
            scaled,
            width=width,
            height=height,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        final = tmpdir / "amethyst.mp4"
        style_kit.mux_audio(
            scaled,
            source,
            final,
            start_seconds=start_seconds,
            duration=duration,
            has_audio=has_audio,
            ffmpeg_binary=settings.ffmpeg_binary,
            error_prefix="Amethyst",
        )
        report(95)
        return style_kit.probe_and_store(final, output, plan, settings)
