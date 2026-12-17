"""Eclipse style engine.

Eclipse builds moving posters in black, white and red around the speaker. The
render uses the real Eclipse kit template (`eclipse/template/comp`) and art
from `style-kit/eclipse/eclipse-skill.zip`: the kit's `eclipse.js` runtime, CSS,
font and GSAP are copied to a temp composition, the plan is written to
`assets/plan.js`, and the chosen clip is wired into the kit's `#faceBase` and
`#faceCut` face layers.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable

from app.core.config import Settings
from app.services import style_kit

STYLE_ID = "eclipse"
RED = "#d30d0f"
FACE_MASK = (
    "radial-gradient(ellipse 27% 34% at 50% 44%, #000 54%, "
    "rgba(0,0,0,0) 73%)"
)
KIT_ART = (
    "bulb.webp",
    "helmet.webp",
    "tv.webp",
    "reel.webp",
    "cine.webp",
    "saturn.webp",
    "magnet.webp",
    "hourglass.webp",
    "hand.webp",
    "eye0.webp",
    "bino.webp",
    "buzz.webp",
)

# Scene kinds for the preview, from first to last.
_LAYOUTS = {
    1: ("face",),
    2: ("face", "poster_end"),
    3: ("poster", "face", "poster_end"),
}


def _hash(text: str) -> int:
    return sum((index + 1) * ord(char) for index, char in enumerate(text))


def _art_for(words: list[dict[str, Any]], used: set[str]) -> str:
    seed = words[0]["token"] if words else "eclipse"
    start = _hash(seed) % len(KIT_ART)
    for offset in range(len(KIT_ART)):
        candidate = KIT_ART[(start + offset) % len(KIT_ART)]
        if candidate not in used:
            return candidate
    return KIT_ART[start]


def _words_in(
    words: list[dict[str, Any]], on: float, off: float
) -> list[dict[str, Any]]:
    return [
        word
        for word in words
        if on - 1e-6 <= word["start"] < off - 1e-6
    ]


def _scene_times(
    words: list[dict[str, Any]], duration: float, count: int
) -> list[tuple[float, float]]:
    if count <= 1:
        return [(0.0, round(duration, 3))]
    cuts: list[float] = []
    previous = 0.0
    for index in range(1, count):
        target = duration * index / count
        lower = previous + 0.55
        upper = min(duration - 0.55, max(lower, target + 0.4))
        cut = style_kit.snap_to_word(
            words, target, lower=min(lower, duration - 0.55), upper=upper
        )
        if cut < previous + 0.45:
            cut = min(max(target, previous + 0.45), duration - 0.55)
        if cut > duration - 0.5:
            cut = duration - 0.5
        cuts.append(round(cut, 3))
        previous = cuts[-1]
    bounds = [0.0, *cuts, round(duration, 3)]
    scenes: list[tuple[float, float]] = []
    for on, off in zip(bounds, bounds[1:]):
        if off - on > 0.05:
            scenes.append((on, off))
    if len(scenes) != count:
        # Fall back to equal spans if word snapping collapsed a scene.
        step = duration / count
        scenes = [
            (round(step * i, 3), round(step * (i + 1), 3)) for i in range(count)
        ]
    return scenes


def _fit_size(words: list[dict[str, Any]], size: int, *, max_width: int, offset: int) -> int:
    if not words:
        return size
    letters = sum(max(1, len(word["text"])) for word in words)
    approx = letters * size * 0.56 + max(0, len(words) - 1) * size * 0.24
    available = max(300, max_width - offset)
    if approx <= available:
        return size
    return max(64, int(size * available / approx))


def _timed_words(
    items: list[dict[str, Any]],
    *,
    on: float,
    off: float,
    reused: bool,
) -> list[list[Any]]:
    result: list[list[Any]] = []
    for index, word in enumerate(items):
        if reused:
            at = round(min(off - 0.05, on + 0.12 + index * 0.16), 3)
        else:
            at = round(min(max(word["start"], on), max(on, off - 0.05)), 3)
        result.append([word["text"], at])
    return result


def _type_block(
    scene_words: list[dict[str, Any]],
    fallback_words: list[dict[str, Any]],
    *,
    on: float,
    off: float,
    world: str,
    x: int,
    y: int,
) -> list[dict[str, Any]]:
    reused = False
    items = list(scene_words)
    if not items:
        items = list(fallback_words[-4:])
        reused = True
    if not items:
        return []
    accent_index = style_kit.pick_keyword(items)
    accent = items[accent_index]
    others = [item for index, item in enumerate(items) if index != accent_index]
    shadow = world == "dark"
    base_color = "#f2f2f2" if world == "dark" else "#0a0909"

    lines: list[dict[str, Any]] = []
    top = 0
    if others:
        small = others[:2]
        small_size = _fit_size(small, 84, max_width=960, offset=x + 46)
        lines.append(
            {
                "size": small_size,
                "x": 46,
                "y": top,
                "words": _timed_words(small, on=on, off=off, reused=reused),
            }
        )
        top += 84
        if len(others) > 2:
            extra = others[2:5]
            extra_size = _fit_size(extra, 84, max_width=960, offset=x + 46)
            lines.append(
                {
                    "size": extra_size,
                    "x": 46,
                    "y": top,
                    "words": _timed_words(extra, on=on, off=off, reused=reused),
                }
            )
            top += 84
    big = [accent]
    big_size = _fit_size(big, 150, max_width=960, offset=x)
    lines.append(
        {
            "size": big_size,
            "x": 0,
            "y": top + 8,
            "weight": 500,
            "ls": -0.066,
            "color": RED,
            "words": _timed_words(big, on=on, off=off, reused=reused),
        }
    )
    block: dict[str, Any] = {
        "x": x,
        "y": y,
        "d": 1.02,
        "on": round(on, 3),
        "off": round(off, 3),
        "color": base_color,
        "lines": lines,
    }
    if shadow:
        block["shadow"] = True
    return [block]


def _micro_label(text: str, x: int, y: int, *, style: str = "caps", size: int = 14) -> dict[str, Any]:
    return {
        "k": "micro",
        "style": style,
        "text": text,
        "x": x,
        "y": y,
        "d": 0,
        "z": 4,
        "size": size,
    }


def _roundel(index: int) -> dict[str, Any]:
    return {
        "k": "roundel",
        "x": 890,
        "y": 118,
        "r": 40,
        "mid": str(index + 1),
        "text": "one idea per line  ·  ",
        "d": 0,
        "z": 4,
    }


def _poster_scene(
    *,
    scene_id: str,
    index: int,
    on: float,
    off: float,
    art: str,
    ending: bool,
    type_blocks: list[dict[str, Any]],
    first: bool,
) -> dict[str, Any]:
    layers: list[dict[str, Any]] = [
        _micro_label("ECLIPSE PREVIEW", 78, 112),
        _roundel(index),
        {"k": "disc", "x": 500, "y": 800, "r": 340, "d": 0.82, "z": 8},
        {
            "k": "dots",
            "x": 560,
            "y": 1020,
            "r": 430,
            "d": 0.7,
            "z": 7,
            "spin": 9,
            "n": 64,
        },
        {"k": "img", "src": art, "x": 600, "y": 930, "w": 620, "d": 1, "z": 10},
        {
            "k": "barcode",
            "x": 610,
            "y": 1666,
            "w": 420,
            "h": 62,
            "text": "eclipse",
            "d": 0.9,
            "z": 9,
        },
    ]
    scene: dict[str, Any] = {
        "id": scene_id,
        "t0": round(on, 3),
        "t1": round(off, 3),
        "world": "light",
        "cam": {"vz": 0.02},
        "layers": layers,
        "type": type_blocks,
    }
    if not first:
        scene["in"] = {"dir": "up", "amt": 420, "dur": 0.45}
    if ending and off - on >= 1.0:
        eclipse_start = round(off - 0.62, 3)
        eclipse_full = round(off - 0.14, 3)
        if eclipse_full > eclipse_start + 0.1 and eclipse_start > on + 0.15:
            layers.append(
                {
                    "k": "eclipse",
                    "x": 540,
                    "y": 760,
                    "r": 300,
                    "a": eclipse_start,
                    "b": eclipse_full,
                    "fromX": 900,
                    "fromY": -520,
                    "d": 0.8,
                    "z": 30,
                }
            )
            scene["groundKf"] = [
                [eclipse_start, 0],
                [eclipse_full, 1, "io3"],
            ]
    else:
        scene["out"] = {"dir": "right", "amt": 290, "dur": 0.3}
    return scene


def _face_scene(
    *,
    index: int,
    on: float,
    off: float,
    art: str,
    type_blocks: list[dict[str, Any]],
    first: bool,
    last: bool,
) -> dict[str, Any]:
    layers: list[dict[str, Any]] = [
        _micro_label("ECLIPSE PREVIEW", 78, 112),
        _roundel(index),
        {"k": "disc", "x": 540, "y": 800, "r": 350, "d": 0.8, "z": 8},
        {
            "k": "dots",
            "x": 540,
            "y": 800,
            "r": 460,
            "d": 0.7,
            "z": 7,
            "spin": 18,
            "n": 70,
        },
        {
            "k": "img",
            "src": art,
            "x": 880,
            "y": 1500,
            "w": 400,
            "d": 1,
            "z": 10,
            "bright": 0.86,
            "shadow": False,
        },
    ]
    scene: dict[str, Any] = {
        "id": "face",
        "t0": round(on, 3),
        "t1": round(off, 3),
        "world": "dark",
        "face": {"base": 0},
        "cam": {"vz": 0.02},
        "layers": layers,
        "type": type_blocks,
    }
    if not first:
        scene["in"] = {"dir": "right", "amt": 220, "dur": 0.5}
    if not last:
        scene["out"] = {"dir": "up", "amt": 520, "dur": 0.3}
    return scene


def build_plan(
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
    full: bool = False,
) -> dict[str, Any]:
    """Build the deterministic Eclipse plan for a clip of ``duration`` seconds."""
    if duration <= 0.2:
        raise style_kit.StylePlanError("The video is too short for an Eclipse preview.")
    cleaned = style_kit.clean_words(words, clip_start=clip_start, duration=duration)
    if not cleaned:
        raise style_kit.StylePlanError(
            "This clip has no transcript words in the preview range. "
            "Wait for transcription to finish, then try again."
        )

    if full and duration > 4.0:
        count = max(3, int(round(duration / 2.2)))
    else:
        count = 1 if duration < 1.8 else 2 if duration < 3.2 else 3
    times = _scene_times(cleaned, duration, count)
    if full and len(times) > 3:
        if len(times) % 2 == 1:
            pattern = ["poster" if index % 2 == 0 else "face" for index in range(len(times))]
        else:
            pattern = ["face" if index % 2 == 0 else "poster" for index in range(len(times))]
        pattern[-1] = "poster_end"
        kinds = tuple(pattern)
    else:
        kinds = _LAYOUTS.get(len(times), _LAYOUTS[3])
    used_art: set[str] = set()
    fallback: list[dict[str, Any]] = []
    scenes: list[dict[str, Any]] = []
    for index, (kind, (on, off)) in enumerate(zip(kinds, times)):
        scene_words = _words_in(cleaned, on, off)
        pool = scene_words or fallback
        art = _art_for(pool or cleaned[:1], used_art)
        used_art.add(art)
        first = index == 0
        last = index == len(times) - 1
        if kind == "poster" or kind == "poster_end":
            blocks = _type_block(
                scene_words,
                fallback,
                on=on,
                off=off,
                world="light",
                x=104,
                y=1190,
            )
            scenes.append(
                _poster_scene(
                    scene_id=f"poster{index + 1}",
                    index=index,
                    on=on,
                    off=off,
                    art=art,
                    ending=kind == "poster_end",
                    type_blocks=blocks,
                    first=first,
                )
            )
        else:
            blocks = _type_block(
                scene_words,
                fallback,
                on=on,
                off=off,
                world="dark",
                x=130,
                y=1215,
            )
            scenes.append(
                _face_scene(
                    index=index,
                    on=on,
                    off=off,
                    art=art,
                    type_blocks=blocks,
                    first=first,
                    last=last,
                )
            )
        if scene_words:
            fallback = scene_words

    return {
        "dur": round(duration, 3),
        "vo": 0.0,
        "red": RED,
        "name": "Eclipse",
        "cutSound": round(max(0.0, duration - 0.2), 3),
        "cues": [],
        "faceMask": FACE_MASK,
        "scenes": scenes,
    }


def _write_composition(
    settings: Settings,
    source: Path,
    comp: Path,
    plan: dict[str, Any],
    *,
    width: int,
    height: int,
    start_seconds: float,
    duration: float,
) -> None:
    """Copy the Eclipse template, art and face clip and write the plan."""
    style_kit.extract_kit_folder(
        settings,
        "eclipse",
        "eclipse-skill.zip",
        "eclipse/template/comp",
        comp,
    )
    art_dir = comp / "assets" / "img"
    style_kit.extract_kit_zip(
        settings, "eclipse", "eclipse-skill.zip", "eclipse/art", art_dir
    )
    # The face layer shows the chosen clip. 1080x1920 keeps the kit's
    # off-screen 1500x1920 box sharp; CSS object-fit crops it without squash.
    style_kit.prepare_talk_video(
        source,
        comp / "assets" / "talk.mp4",
        start_seconds=start_seconds,
        duration=duration,
        width=1080,
        height=1920,
        ffmpeg_binary=settings.ffmpeg_binary,
        error_prefix="Eclipse",
    )
    style_kit.write_plan_js(comp, plan)

    index = comp / "index.html"
    html = index.read_text(encoding="utf-8")
    dur_text = f"{float(plan['dur']):.3f}"
    html = html.replace(
        'data-duration="19.0"', f'data-duration="{dur_text}"', 1
    )
    video_base = (
        f'<video id="fb0" class="clip" src="assets/talk.mp4" '
        f'data-start="0" data-duration="{dur_text}" data-track-index="2" '
        f"muted playsinline></video>"
    )
    video_cut = (
        f'<video id="fc0" class="clip" src="assets/talk.mp4" '
        f'data-start="0" data-duration="{dur_text}" data-track-index="6" '
        f"muted playsinline></video>"
    )
    html = html.replace(
        '<div id="faceBase"></div>', f'<div id="faceBase">{video_base}</div>', 1
    )
    html = html.replace(
        '<div id="faceCut"></div>', f'<div id="faceCut">{video_cut}</div>', 1
    )
    index.write_text(html, encoding="utf-8")

    css_path = comp / "assets" / "eclipse.css"
    css_path.write_text(
        css_path.read_text(encoding="utf-8")
        + "\n#faceBase video, #faceCut video { object-fit: cover; }\n",
        encoding="utf-8",
    )


def _scale_video(
    rendered: Path,
    output: Path,
    *,
    width: int,
    height: int,
    ffmpeg_binary: str,
) -> None:
    """Fit the 1080x1920 kit render into the requested preview canvas."""
    video_filter = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease:"
        f"flags=lanczos,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        "setsar=1,format=yuv420p"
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
            "Could not resize the Eclipse preview: "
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
    """Render a real Eclipse clip with the kit template and HyperFrames."""
    plan = build_plan(words, duration, clip_start=start_seconds, full=full)

    def report(value: int) -> None:
        if progress_callback is not None:
            progress_callback(value)

    with tempfile.TemporaryDirectory(prefix="ce_eclipse_") as tmp:
        tmpdir = Path(tmp)
        comp = tmpdir / "comp"
        _write_composition(
            settings,
            source,
            comp,
            plan,
            width=1080,
            height=1920,
            start_seconds=start_seconds,
            duration=duration,
        )
        report(25)
        rendered = tmpdir / "rendered.mp4"
        style_kit.run_hyperframes_render(
            comp, rendered, settings, error_prefix="Eclipse"
        )
        report(80)
        scaled = tmpdir / "scaled.mp4"
        _scale_video(
            rendered,
            scaled,
            width=width,
            height=height,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        report(88)
        final = tmpdir / "eclipse.mp4"
        style_kit.mux_audio(
            scaled,
            source,
            final,
            start_seconds=start_seconds,
            duration=duration,
            has_audio=has_audio,
            ffmpeg_binary=settings.ffmpeg_binary,
            error_prefix="Eclipse",
        )
        report(95)
        return style_kit.probe_and_store(final, output, plan, settings)
