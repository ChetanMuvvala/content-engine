"""Shared helpers for named style engines built from the style kits.

Every style engine module (`style_<id>.py`) exposes:

- ``STYLE_ID``
- ``build_plan(words, duration, *, clip_start=0.0) -> dict``
- ``render_clip(source, output, *, words, duration, start_seconds, width,
  height, has_audio, settings, progress_callback=None, **kwargs) -> dict``

The render result reports ``plan``, ``duration_seconds``, ``width``,
``height``, ``size_bytes`` and ``has_audio``. Plans must be deterministic:
the same words and timing give the same plan.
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
from typing import Any, Callable, Iterable

from app.core.config import Settings
from app.services import media, styles as styles_service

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


class StylePlanError(ValueError):
    """Raised when a style plan cannot be built from the input words."""


class StyleRenderError(RuntimeError):
    """Raised when a style kit or renderer cannot render the clip."""


def preview_canvas(width: int | None, height: int | None) -> tuple[int, int]:
    """Return the preview canvas: 9:16 is 540x960 and 16:9 is 960x540."""
    if not width or not height:
        return (540, 960)
    if height > width:
        return (540, 960)
    if width > height:
        return (960, 540)
    return (540, 540)


def token(value: str) -> str:
    return re.sub(r"[^a-z0-9$']+", "", value.lower())


def clean_words(
    words: Iterable[dict[str, Any]], *, clip_start: float, duration: float
) -> list[dict[str, Any]]:
    """Return non-empty words inside the clip range with clip-relative times."""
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
        word_token = token(raw)
        if not word_token:
            continue
        cleaned.append(
            {
                "text": raw,
                "token": word_token,
                "start": round(min(rel_start, duration), 3),
                "end": round(min(rel_end, duration), 3),
            }
        )
    cleaned.sort(key=lambda word: (word["start"], word["end"]))
    return cleaned


def snap_to_word(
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


def pick_keyword(
    words: list[dict[str, Any]], *, exclude: set[str] | None = None
) -> int:
    """Pick the most meaningful word index: long, non-stopword, money words."""
    exclude = exclude or set()
    best_index = 0
    best_score = -1
    for index, word in enumerate(words):
        word_token = word["token"]
        score = len(word_token)
        if word_token not in STOPWORDS and len(word_token) >= 3:
            score += 3
        if "$" in word["text"] or word_token in {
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
        }:
            score += 2
        if word_token in exclude:
            score -= 5
        if score >= best_score:
            best_score = score
            best_index = index
    return best_index


def kit_root(settings: Settings) -> Path:
    return styles_service.resolve_style_kit_dir(settings.style_kit_dir)


def extract_kit_zip(
    settings: Settings,
    kit_folder: str,
    zip_name: str,
    zip_prefix: str,
    destination: Path,
) -> Path:
    """Extract the files under ``zip_prefix`` from a kit zip into destination."""
    zip_path = kit_root(settings) / kit_folder / zip_name
    if not zip_path.is_file():
        raise StyleRenderError(
            f"The style kit zip is missing from style-kit/{kit_folder}/."
        )
    destination.mkdir(parents=True, exist_ok=True)
    prefix = zip_prefix if zip_prefix.endswith("/") or not zip_prefix else f"{zip_prefix}/"
    found = False
    with zipfile.ZipFile(zip_path) as archive:
        for name in archive.namelist():
            if not name.startswith(prefix) or name.endswith("/"):
                continue
            relative = name[len(prefix) :]
            if not relative or relative.startswith("/") or ".." in Path(relative).parts:
                continue
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, target.open("wb") as handle:
                shutil.copyfileobj(source, handle)
            found = True
    if not found:
        raise StyleRenderError(
            f"The style kit {zip_name} has no files under {prefix}."
        )
    return destination


def extract_kit_folder(
    settings: Settings,
    kit_folder: str,
    zip_name: str,
    zip_prefix: str,
    destination: Path,
) -> Path:
    """Copy a repo template folder when present, otherwise extract its zip."""
    folder = kit_root(settings) / kit_folder / zip_prefix
    if folder.is_dir() and any(folder.iterdir()):
        if destination.exists():
            shutil.rmtree(destination)
        shutil.copytree(folder, destination)
        return destination
    return extract_kit_zip(
        settings, kit_folder, zip_name, zip_prefix, destination
    )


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
            raise StyleRenderError(
                f"HyperFrames binary not found: {settings.hyperframes_binary}."
            )
        return [str(binary)]
    npx = shutil.which("npx")
    if not npx:
        raise StyleRenderError(
            "HyperFrames needs Node.js and npx. Install Node.js 18 or newer on the worker host."
        )
    return [npx, "--yes", f"hyperframes@{settings.hyperframes_version}"]


def renderer_available(settings: Settings) -> bool:
    """True when the HyperFrames CLI and a Chromium browser path are present."""
    try:
        resolve_render_command(settings)
    except StyleRenderError:
        return False
    browser = _resolve_browser_path(settings)
    return bool(browser and browser.exists())


def renderer_env(settings: Settings) -> dict[str, str]:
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


def prepare_talk_video(
    source: Path,
    output: Path,
    *,
    start_seconds: float,
    duration: float,
    width: int,
    height: int,
    ffmpeg_binary: str,
    error_prefix: str = "style",
) -> None:
    """Cut the first ``duration`` seconds of the source into a muted base clip."""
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
        raise StyleRenderError(
            f"Could not prepare the {error_prefix} base clip: "
            f"{(result.stderr or '').strip()[-240:]}"
        )


def run_hyperframes_render(
    comp: Path,
    output: Path,
    settings: Settings,
    *,
    timeout: int = 420,
    error_prefix: str = "HyperFrames",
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
    try:
        result = subprocess.run(
            command,
            cwd=str(comp),
            env=renderer_env(settings),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise StyleRenderError(
            "HyperFrames is not installed on the worker host."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise StyleRenderError(f"The {error_prefix} preview render timed out.") from exc
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        detail = (result.stderr or result.stdout or "").strip()[-400:]
        raise StyleRenderError(
            f"HyperFrames could not render the {error_prefix} preview: {detail}"
        )


def mux_audio(
    rendered: Path,
    source: Path,
    output: Path,
    *,
    start_seconds: float,
    duration: float,
    has_audio: bool,
    ffmpeg_binary: str,
    error_prefix: str = "style",
    audio_source: Path | None = None,
) -> None:
    """Mux the rendered video with the source clip audio or custom audio."""
    if not has_audio and audio_source is None:
        shutil.copyfile(rendered, output)
        return
    audio_input = audio_source or source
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
            str(audio_input),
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
        raise StyleRenderError(
            f"Could not add the audio to the {error_prefix} preview: "
            f"{(result.stderr or '').strip()[-240:]}"
        )


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_plan_js(comp: Path, plan: dict[str, Any], relative: str = "assets/plan.js") -> None:
    write_text(
        comp / relative,
        "export const PLAN = " + json.dumps(plan, ensure_ascii=False) + ";\n",
    )


def probe_and_store(
    final: Path,
    output: Path,
    plan: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    try:
        probe = media.probe_video(final, ffprobe_binary=settings.ffprobe_binary)
    except media.MediaError as exc:
        raise StyleRenderError(str(exc)) from exc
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


def run_hf_caption_clip(
    *,
    style_id: str,
    source: Path,
    output: Path,
    plan: dict[str, Any],
    compose: Callable[[Path, dict[str, Any]], None],
    settings: Settings,
    start_seconds: float,
    duration: float,
    has_audio: bool,
    progress_callback: Callable[[int], None] | None = None,
    error_prefix: str = "style",
    audio_source: Path | None = None,
) -> dict[str, Any]:
    """Render a HyperFrames composition built by ``compose(comp, plan)``.

    A private temp folder is used for the composition so concurrent previews do
    not share files. Progress is reported as 10, 25, 85, 95 before the final
    probe.
    """

    def report(value: int) -> None:
        if progress_callback is not None:
            progress_callback(value)

    with tempfile.TemporaryDirectory(prefix=f"ce_{style_id}_") as tmp:
        tmpdir = Path(tmp)
        comp = tmpdir / "comp"
        comp.mkdir(parents=True, exist_ok=True)
        compose(comp, plan)
        report(25)
        rendered = tmpdir / "rendered.mp4"
        run_hyperframes_render(
            comp, rendered, settings, error_prefix=error_prefix
        )
        report(85)
        final = tmpdir / f"{style_id}.mp4"
        mux_audio(
            rendered,
            source,
            final,
            start_seconds=start_seconds,
            duration=duration,
            has_audio=has_audio,
            ffmpeg_binary=settings.ffmpeg_binary,
            error_prefix=error_prefix,
            audio_source=audio_source,
        )
        report(95)
        return probe_and_store(final, output, plan, settings)
