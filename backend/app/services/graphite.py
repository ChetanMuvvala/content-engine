"""Graphite style engine.

Graphite is the first full talking-head style. It uses the real Graphite kit
template (HyperFrames page, three.js 3D objects, GSAP captions and fonts) from
`style-kit/graphite/graphite-skill.zip`.

The plan is deterministic from transcript word timestamps: talk shots carry
white captions with one red glowing accent word, and hard cuts lead to pale grey
graph-paper cards with a title, one greyscale 3D object and an optional
handwritten subtitle.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterable

from app.core.config import Settings
from app.services import media
from app.services import styles as styles_service

PREVIEW_SECONDS = styles_service.PREVIEW_SECONDS
PREVIEW_MAX_EDGE = styles_service.PREVIEW_MAX_EDGE

STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "but",
    "by",
    "for",
    "from",
    "i",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "so",
    "that",
    "the",
    "this",
    "to",
    "we",
    "with",
    "you",
    "your",
}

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
}

VIEW_WORDS = {
    "view",
    "views",
    "watch",
    "watched",
    "follow",
    "followers",
    "subscribers",
    "phone",
    "viral",
    "reach",
    "reached",
    "audience",
}

CLOCK_WORDS = {
    "clock",
    "sleep",
    "wake",
    "time",
    "hour",
    "hours",
    "minute",
    "minutes",
    "morning",
    "night",
    "alarm",
}

CALENDAR_WORDS = {
    "day",
    "days",
    "week",
    "weeks",
    "month",
    "months",
    "year",
    "years",
    "calendar",
    "date",
    "today",
    "tomorrow",
}

TOOLS_WORDS = {
    "build",
    "built",
    "tool",
    "tools",
    "app",
    "apps",
    "skill",
    "skills",
    "ai",
    "code",
    "create",
    "system",
    "software",
}

EYES_WORDS = {"eye", "eyes", "see", "look", "looks", "vision", "blink", "dream"}

DEFAULT_LABELS = {
    "tag": ["$$$", "PRICE"],
    "free": ["FREE", "NEW SKILL"],
}


class GraphitePlanError(ValueError):
    """Raised when a Graphite plan cannot be built from the input words."""


class GraphiteRenderError(RuntimeError):
    """Raised when HyperFrames or FFmpeg cannot render the Graphite clip."""


def _token(value: str) -> str:
    return re.sub(r"[^a-z0-9$']+", "", value.lower())


def preview_canvas(width: int | None, height: int | None) -> tuple[int, int]:
    """Return the preview canvas: 9:16 is 540x960 and 16:9 is 960x540."""
    if not width or not height:
        return (540, 960)
    if height > width:
        return (540, 960)
    if width > height:
        return (960, 540)
    return (540, 540)


def _clean_words(
    words: Iterable[dict[str, Any]], *, clip_start: float, duration: float
) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    clip_end = clip_start + duration
    for item in words:
        if not isinstance(item, dict):
            continue
        raw = str(item.get("word") or "").strip()
        if not raw:
            continue
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError):
            continue
        if end < start:
            continue
        if start >= clip_end or end <= clip_start:
            continue
        rel_start = max(0.0, start - clip_start)
        rel_end = max(rel_start, end - clip_start)
        token = _token(raw)
        if not token:
            continue
        cleaned.append(
            {
                "text": raw,
                "token": token,
                "start": round(min(rel_start, duration), 3),
                "end": round(min(rel_end, duration), 3),
            }
        )
    cleaned.sort(key=lambda word: (word["start"], word["end"]))
    return cleaned


def _accent_style(word: dict[str, Any]) -> str:
    raw = word["text"]
    token = word["token"]
    if "$" in raw or token in MONEY_WORDS:
        return "R"
    return "r"


def _pick_accent_index(words: list[dict[str, Any]]) -> int:
    best_index = 0
    best_score = -1
    for index, word in enumerate(words):
        token = word["token"]
        score = len(token)
        if token not in STOPWORDS and len(token) >= 3:
            score += 3
        if _accent_style(word) == "R":
            score += 2
        if score >= best_score:
            best_score = score
            best_index = index
    return best_index


def _pick_object(tokens: Iterable[str]) -> str:
    values = {token for token in tokens if token}
    if "free" in values:
        return "free"
    if values & (MONEY_WORDS - {"free"}):
        return "tag"
    if values & VIEW_WORDS:
        return "phone"
    if values & CLOCK_WORDS:
        return "clock"
    if values & CALENDAR_WORDS:
        return "calendar"
    if values & TOOLS_WORDS:
        return "tiles"
    if values & EYES_WORDS:
        return "eyes"
    return "card"


def _snap_to_word(
    words: list[dict[str, Any]], target: float, *, lower: float, upper: float
) -> float:
    candidates = [
        word["start"]
        for word in words
        if lower <= word["start"] <= upper and word["start"] <= target + 0.5
    ]
    if not candidates:
        return round(min(max(target, lower), upper), 3)
    return round(min(candidates, key=lambda value: (abs(value - target), value)), 3)


def _shots(words: list[dict[str, Any]], duration: float) -> list[tuple[str, float, float]]:
    if duration <= 0.1:
        return []
    if duration <= 4.5:
        if duration < 1.5:
            return [("talk", 0.0, round(duration, 3))]
        desired = min(2.0, max(1.2, duration * 0.45))
        lower = max(0.7, desired - 0.45)
        upper = min(duration - 0.8, desired + 0.45)
        split = _snap_to_word(words, desired, lower=lower, upper=upper)
        if split >= duration - 0.7:
            split = round(duration - 0.8, 3)
        if split < 0.6:
            split = 0.6
        return [
            ("talk", 0.0, split),
            ("card", split, round(duration, 3)),
        ]

    shots: list[tuple[str, float, float]] = []
    cursor = 0.0
    kind = "talk"
    while cursor < duration - 0.05:
        target = min(duration, cursor + 2.0)
        if duration - target < 0.5:
            end = duration
        elif kind == "talk":
            end = _snap_to_word(
                words,
                target,
                lower=min(duration - 0.4, cursor + 1.0),
                upper=min(duration - 0.4, cursor + 2.6),
            )
        else:
            end = _snap_to_word(
                words,
                target,
                lower=min(duration - 0.4, cursor + 1.1),
                upper=min(duration - 0.4, cursor + 2.7),
            )
        end = round(min(max(end, cursor + 0.4), duration), 3)
        if end <= cursor + 0.02:
            break
        shots.append((kind, round(cursor, 3), end))
        cursor = end
        kind = "card" if kind == "talk" else "talk"
    return shots


def _caption_groups(
    words: list[dict[str, Any]], on: float, off: float
) -> list[dict[str, Any]]:
    shot_words = [word for word in words if on <= word["start"] < off]
    if not shot_words:
        return []
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    group_start = shot_words[0]["start"]
    for word in shot_words:
        if current and (
            len(current) >= 4 or word["start"] - group_start > 1.35
        ):
            chunks.append(current)
            current = []
            group_start = word["start"]
        if not current:
            group_start = word["start"]
        current.append(word)
    if current:
        chunks.append(current)

    dx_pattern = [-0.25, 0.4, 0.15, -0.15, 0.3]
    result: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks):
        first = chunk[0]["start"]
        next_start = (
            chunks[index + 1][0]["start"]
            if index + 1 < len(chunks)
            else off
        )
        group_on = round(max(on, first), 3)
        group_off = round(min(off, max(group_on + 0.15, next_start)), 3)
        if group_off <= group_on:
            continue
        accent_index = _pick_accent_index(chunk)
        lines: list[list[list[Any]]] = []
        for line_index, start_index in enumerate(range(0, len(chunk), 2)):
            line: list[list[Any]] = []
            for word_index in range(start_index, min(start_index + 2, len(chunk))):
                word = chunk[word_index]
                word_time = round(min(max(word["start"], group_on), group_off - 0.05), 3)
                entry: list[Any] = [word["text"], word_time]
                if word_index == accent_index:
                    entry.append(_accent_style(word))
                line.append(entry)
            lines.append(line)
        dx = [
            dx_pattern[(index + line_index) % len(dx_pattern)]
            for line_index in range(len(lines))
        ]
        result.append(
            {
                "on": group_on,
                "off": group_off,
                "lines": lines,
                "dx": dx,
            }
        )
    return result


def _card_entry(
    words: list[dict[str, Any]],
    on: float,
    off: float,
    fallback_words: list[dict[str, Any]],
) -> dict[str, Any] | None:
    card_words = [word for word in words if on - 0.02 <= word["start"] < off]
    reused = False
    if not card_words:
        card_words = fallback_words[-4:]
        reused = True
    if not card_words:
        return None

    title_words = card_words[:3]
    sub_words = card_words[3:6]

    def timed(items: list[dict[str, Any]]) -> list[list[Any]]:
        result: list[list[Any]] = []
        for index, word in enumerate(items):
            if reused:
                at = round(min(off - 0.05, on + index * 0.18), 3)
            else:
                at = round(min(max(word["start"], on), off - 0.05), 3)
            result.append([word["text"], at])
        return result

    object_tokens = [word["token"] for word in card_words]
    if not reused:
        object_tokens.extend(word["token"] for word in fallback_words[-4:])
    card: dict[str, Any] = {
        "on": round(on, 3),
        "off": round(off, 3),
        "obj": _pick_object(object_tokens),
        "title": timed(title_words),
    }
    if sub_words:
        card["sub"] = timed(sub_words)
        card["subStyle"] = "hand"
    return card


def build_graphite_plan(
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
) -> dict[str, Any]:
    """Build the deterministic Graphite plan for a clip of `duration` seconds."""
    if duration <= 0.2:
        raise GraphitePlanError("The video is too short for a Graphite preview.")
    cleaned = _clean_words(words, clip_start=clip_start, duration=duration)
    if not cleaned:
        raise GraphitePlanError(
            "This clip has no transcript words in the preview range. "
            "Wait for transcription to finish, then try again."
        )

    shots = _shots(cleaned, duration)
    cards: list[dict[str, Any]] = []
    caps: list[dict[str, Any]] = []
    previous_talk_words: list[dict[str, Any]] = []
    for kind, on, off in shots:
        if kind == "talk":
            shot_words = [word for word in cleaned if on <= word["start"] < off]
            previous_talk_words = shot_words or previous_talk_words
            caps.extend(_caption_groups(cleaned, on, off))
        else:
            card = _card_entry(cleaned, on, off, previous_talk_words)
            if card is not None:
                cards.append(card)
    if not cards and not caps:
        raise GraphitePlanError("The clip has no words to show in a Graphite edit.")

    return {
        "dur": round(duration, 3),
        "drops": [],
        "clockRing": 1.2,
        "labels": DEFAULT_LABELS,
        "cards": cards,
        "caps": caps,
    }


def _resolve_browser_path(settings: Settings) -> Path | None:
    candidates = [
        settings.hyperframes_browser_path,
        os.environ.get("HYPERFRAMES_BROWSER_PATH"),
        "/tmp/chromium",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return Path(candidate)
    return None


def _resolve_library_path(settings: Settings) -> str | None:
    candidates = [
        settings.hyperframes_library_path,
        os.environ.get("LD_LIBRARY_PATH"),
        "/tmp/hf-chrome/libs/lib",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    return None


def _resolve_fontconfig(settings: Settings) -> Path | None:
    candidates = [
        settings.hyperframes_fontconfig_file,
        os.environ.get("FONTCONFIG_FILE"),
        "/tmp/fonts/fonts.conf",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return Path(candidate)
    return None


def resolve_render_command(settings: Settings) -> list[str]:
    if settings.hyperframes_binary:
        binary = Path(settings.hyperframes_binary)
        if not binary.exists():
            raise GraphiteRenderError(
                f"HyperFrames binary not found: {settings.hyperframes_binary}."
            )
        return [str(binary)]
    npx = shutil.which("npx")
    if not npx:
        raise GraphiteRenderError(
            "HyperFrames needs Node.js and npx. Install Node.js 18 or newer on the worker host."
        )
    return [npx, "--yes", f"hyperframes@{settings.hyperframes_version}"]


def renderer_available(settings: Settings) -> bool:
    """True when the HyperFrames CLI and a Chromium browser path are present."""
    try:
        resolve_render_command(settings)
    except GraphiteRenderError:
        return False
    browser = _resolve_browser_path(settings)
    return bool(browser and browser.exists())


def _renderer_env(settings: Settings) -> dict[str, str]:
    env = dict(os.environ)
    ffmpeg = Path(settings.ffmpeg_binary)
    ffmpeg_dir = str(ffmpeg.parent) if ffmpeg.parent != Path(".") else ""
    path_parts = [part for part in [ffmpeg_dir, env.get("PATH", "")] if part]
    env["PATH"] = os.pathsep.join(path_parts)
    browser = _resolve_browser_path(settings)
    if browser is not None:
        env["HYPERFRAMES_BROWSER_PATH"] = str(browser)
    library = _resolve_library_path(settings)
    if library:
        env["LD_LIBRARY_PATH"] = library
    fontconfig = _resolve_fontconfig(settings)
    if fontconfig is not None:
        env["FONTCONFIG_FILE"] = str(fontconfig)
    return env


def extract_graphite_template(
    settings: Settings, destination: Path
) -> Path:
    """Copy the Graphite kit HyperFrames page into a temp project folder."""
    kit_root = styles_service.resolve_style_kit_dir(settings.style_kit_dir)
    zip_path = kit_root / "graphite" / "graphite-skill.zip"
    folder = kit_root / "graphite" / "template" / "comp"
    comp = destination / "comp"
    if folder.is_dir():
        shutil.copytree(folder, comp)
        return comp
    if not zip_path.is_file():
        raise GraphiteRenderError(
            "The Graphite style kit zip is missing from style-kit/graphite/."
        )
    prefix = "graphite/template/comp/"
    with zipfile.ZipFile(zip_path) as archive:
        members = [
            name for name in archive.namelist() if name.startswith(prefix)
        ]
        if not members:
            raise GraphiteRenderError(
                "The Graphite style kit has no HyperFrames template."
            )
        for name in members:
            if name.endswith("/"):
                continue
            relative = name[len(prefix) :]
            if not relative or relative.startswith("/") or ".." in Path(relative).parts:
                continue
            target = comp / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, target.open("wb") as handle:
                shutil.copyfileobj(source, handle)
    return comp


def _prepare_talk_video(
    source: Path,
    output: Path,
    *,
    start_seconds: float,
    duration: float,
    width: int,
    height: int,
    ffmpeg_binary: str,
) -> None:
    if height > width:
        video_filter = (
            f"crop='min(iw,ih*9/16)':ih:"
            f"'max(0,min(iw-min(iw,ih*9/16),iw*0.5-min(iw,ih*9/16)/2))':0,"
            f"scale={width}:{height}:flags=lanczos,setsar=1,format=yuv420p"
        )
    else:
        video_filter = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase:"
            f"flags=lanczos,crop={width}:{height},setsar=1,format=yuv420p"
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
            "-r",
            "30",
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
        raise GraphiteRenderError(
            f"Could not prepare the Graphite base clip: {(result.stderr or '').strip()[-240:]}"
        )


def _write_composition(
    comp: Path, plan: dict[str, Any], *, width: int, height: int
) -> None:
    (comp / "assets" / "plan.js").write_text(
        "export const PLAN = " + json.dumps(plan, ensure_ascii=False, indent=2) + ";\n",
        encoding="utf-8",
    )
    index = comp / "index.html"
    html = index.read_text(encoding="utf-8")
    duration = f"{float(plan['dur']):.3f}"
    html = re.sub(
        r'(data-composition-id="main"[^>]*data-duration=")[^"]+',
        rf"\g<1>{duration}",
        html,
        count=1,
    )
    html = html.replace(
        'data-width="1080" data-height="1920"',
        f'data-width="{width}" data-height="{height}"',
        1,
    )
    html = html.replace(
        "width=1080, height=1920",
        f"width={width}, height={height}",
        1,
    )
    html = re.sub(
        r'(id="talk"[^>]*data-duration=")[^"]+',
        rf"\g<1>{duration}",
        html,
        count=1,
    )
    wrap_css = (
        "\n.tl, .sub { left: 4% !important; right: 4% !important; "
        "white-space: normal !important; overflow-wrap: break-word; }\n"
    )
    html = html.replace("</style>", wrap_css + "</style>", 1)
    index.write_text(html, encoding="utf-8")


def _run_hyperframes_render(
    comp: Path, output: Path, settings: Settings
) -> None:
    command = [
        *resolve_render_command(settings),
        "render",
        "-o",
        str(output),
        "-q",
        "draft",
        "--fps",
        "30",
    ]
    env = _renderer_env(settings)
    timeout = 420
    try:
        result = subprocess.run(
            command,
            cwd=str(comp),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise GraphiteRenderError(
            "HyperFrames is not installed on the worker host."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise GraphiteRenderError("The Graphite preview render timed out.") from exc
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        detail = (result.stderr or result.stdout or "").strip()[-400:]
        raise GraphiteRenderError(
            f"HyperFrames could not render the Graphite preview: {detail}"
        )


def _mux_voice(
    rendered: Path,
    source: Path,
    output: Path,
    *,
    start_seconds: float,
    duration: float,
    has_audio: bool,
    ffmpeg_binary: str,
) -> None:
    if not has_audio:
        shutil.copyfile(rendered, output)
        return
    result = subprocess.run(
        [
            ffmpeg_binary,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(rendered),
            "-ss",
            f"{max(0.0, start_seconds):.3f}",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(source),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0?",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-t",
            f"{duration:.3f}",
            "-movflags",
            "+faststart",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        raise GraphiteRenderError(
            f"Could not add the voice track to the Graphite preview: "
            f"{(result.stderr or '').strip()[-240:]}"
        )


def render_graphite_clip(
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
) -> dict[str, Any]:
    """Render a real Graphite clip with HyperFrames and return its facts.

    The same function renders the 4 s style menu preview and longer Graphite
    edits. `progress_callback(percent)` is optional.
    """
    plan = build_graphite_plan(
        words, duration, clip_start=start_seconds
    )

    def report(value: int) -> None:
        if progress_callback is not None:
            progress_callback(value)

    with tempfile.TemporaryDirectory(prefix="ce_graphite_") as tmp:
        tmpdir = Path(tmp)
        comp = extract_graphite_template(settings, tmpdir)
        report(10)
        talk = comp / "assets" / "talk_v.mp4"
        _prepare_talk_video(
            source,
            talk,
            start_seconds=start_seconds,
            duration=duration,
            width=width,
            height=height,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        report(25)
        _write_composition(comp, plan, width=width, height=height)
        rendered = tmpdir / "rendered.mp4"
        _run_hyperframes_render(comp, rendered, settings)
        report(85)
        final = tmpdir / "graphite.mp4"
        _mux_voice(
            rendered,
            source,
            final,
            start_seconds=start_seconds,
            duration=duration,
            has_audio=has_audio,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        report(95)
        try:
            probe = media.probe_video(final, ffprobe_binary=settings.ffprobe_binary)
        except media.MediaError as exc:
            raise GraphiteRenderError(str(exc)) from exc
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(final, output)
    return {
        "plan": plan,
        "duration_seconds": float(probe["duration_seconds"]),
        "width": int(probe["width"]),
        "height": int(probe["height"]),
        "size_bytes": int(output.stat().st_size),
        "has_audio": bool(probe.get("has_audio")),
    }
