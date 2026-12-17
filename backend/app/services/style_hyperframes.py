"""HyperFrames talking-head style engine.

This style follows ``style-kit/hyperframes/STYLE.md``: a clean editorial
motion-graphics edit built around the speaker. The template is bundled in the
repo (``backend/app/assets/styles/hyperframes/template/comp``) with GSAP and
the OFL Inter Tight font. Captions animate word by word with the active word in
the accent colour, and a kinetic keyword card slides in on the beat while the
speaker stays visible. With no Brand Kit the theme uses a neutral charcoal
ground, off-white ink and one accent.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Iterable

from app.core.config import Settings
from app.services import style_kit, styles as styles_service

STYLE_ID = "hyperframes"

THEME = {
    "bg": "#0e1013",
    "ink": "#f5f1e8",
    "accent": "#d7ff3f",
    "panel": "rgba(10, 12, 15, 0.84)",
    "muted": "rgba(245, 241, 232, 0.72)",
}


def _template_comp() -> Path:
    return (
        styles_service.styles_assets_dir()
        / "hyperframes"
        / "template"
        / "comp"
    )


def _group_words(
    words: list[dict[str, Any]], duration: float
) -> list[dict[str, Any]]:
    """Group words into 2-4 word caption groups and draw the active word."""
    if not words:
        return []
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    group_start = words[0]["start"]
    for word in words:
        if current and (
            len(current) >= 4
            or word["start"] - current[-1]["end"] > 0.6
            or word["start"] - group_start > 1.45
        ):
            chunks.append(current)
            current = []
        if not current:
            group_start = word["start"]
        current.append(word)
    if current:
        chunks.append(current)

    groups: list[dict[str, Any]] = []
    for index, chunk in enumerate(chunks):
        first = chunk[0]["start"]
        next_start = (
            chunks[index + 1][0]["start"]
            if index + 1 < len(chunks)
            else duration
        )
        on = round(min(max(first, 0.0), max(0.0, duration - 0.12)), 3)
        off = round(min(duration, max(on + 0.16, next_start)), 3)
        if off <= on:
            continue
        keyword_index = style_kit.pick_keyword(chunk)
        lines: list[list[list[Any]]] = []
        for start_index in range(0, len(chunk), 2):
            line: list[list[Any]] = []
            for word_index in range(start_index, min(start_index + 2, len(chunk))):
                word = chunk[word_index]
                at = round(
                    min(max(word["start"], on), max(on, off - 0.05)), 3
                )
                entry: list[Any] = [word["text"], at]
                if word_index == keyword_index:
                    entry.append(True)
                line.append(entry)
            lines.append(line)
        groups.append({"on": on, "off": off, "lines": lines})
    return groups


def _pick_card_words(words: list[dict[str, Any]], split: float) -> list[dict[str, Any]]:
    card_words = [word for word in words if word["start"] >= split - 0.02]
    if not card_words:
        card_words = words[-4:]
    return card_words


def _card_for(
    card_words: list[dict[str, Any]], *, on: float, off: float, kicker: str
) -> dict[str, Any] | None:
    headline_words = card_words[:2]
    if not headline_words or off <= on:
        return None
    key_index = style_kit.pick_keyword(headline_words)
    headline: list[list[Any]] = []
    for word_index, word in enumerate(headline_words):
        entry: list[Any] = [word["text"]]
        if word_index == key_index:
            entry.append(True)
        headline.append(entry)
    sub_words = card_words[2:4]
    sub = [[word["text"]] for word in sub_words]
    seed = len(headline_words[0]["token"]) % 4
    meter = [
        round(0.92 - seed * 0.03, 2),
        round(0.68 - seed * 0.02, 2),
        round(0.44 + seed * 0.02, 2),
    ]
    return {
        "on": round(on, 3),
        "off": round(off, 3),
        "kicker": kicker,
        "headline": headline,
        "sub": sub,
        "meter": meter,
    }


def build_plan(
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
    full: bool = False,
) -> dict[str, Any]:
    """Build the deterministic HyperFrames style plan for a clip."""
    if duration <= 0.2:
        raise style_kit.StylePlanError("The video is too short for a HyperFrames preview.")
    cleaned = style_kit.clean_words(words, clip_start=clip_start, duration=duration)
    if not cleaned:
        raise style_kit.StylePlanError(
            "This clip has no transcript words in the preview range. "
            "Wait for transcription to finish, then try again."
        )

    desired = min(2.0, max(1.2, duration * 0.45))
    lower = max(0.7, desired - 0.45)
    upper = min(duration - 0.5, desired + 0.45)
    if duration <= 1.6 or upper < lower:
        split = round(duration, 3)
        punch_on = round(duration, 3)
    else:
        split = style_kit.snap_to_word(
            cleaned, desired, lower=lower, upper=upper
        )
        split = round(min(max(split, 0.5), duration), 3)
        punch_on = split

    groups = _group_words(cleaned, duration)

    cards: list[dict[str, Any]] = []
    if full:
        kickers = ["ONE IDEA", "KEY POINT", "NEXT STEP", "REMEMBER"]
        cursor = split
        while duration - cursor >= 0.45:
            target = cursor + 2.5
            if target < duration - 0.4:
                end = style_kit.snap_to_word(
                    cleaned,
                    target,
                    lower=min(cursor + 1.5, duration - 0.3),
                    upper=min(duration, target + 0.35),
                )
                end = round(min(max(end, cursor + 0.6), duration), 3)
            else:
                end = round(duration, 3)
            pool = [
                word for word in cleaned if cursor - 0.02 <= word["start"] < end - 0.02
            ]
            if not pool:
                pool = [
                    word for word in cleaned if word["start"] < end
                ][-4:] or cleaned[-4:]
            card = _card_for(pool, on=cursor, off=end, kicker=kickers[len(cards) % len(kickers)])
            if card is not None:
                cards.append(card)
            if end <= cursor:
                break
            cursor = end
        if cards and float(cards[-1]["off"]) < duration:
            cards[-1]["off"] = round(duration, 3)
    elif duration - split >= 0.5:
        card = _card_for(
            _pick_card_words(cleaned, split), on=split, off=duration, kicker="ONE IDEA"
        )
        if card is not None:
            cards.append(card)

    return {
        "dur": round(duration, 3),
        "style": STYLE_ID,
        "theme": dict(THEME),
        "punchOn": round(punch_on, 3),
        "groups": groups,
        "cards": cards,
    }


def _write_composition(
    comp: Path, plan: dict[str, Any], *, width: int, height: int
) -> None:
    index = comp / "index.html"
    html = index.read_text(encoding="utf-8")
    duration = f"{float(plan['dur']):.3f}"
    html = html.replace("__WIDTH__", str(width))
    html = html.replace("__HEIGHT__", str(height))
    html = html.replace("__DURATION__", duration)
    index.write_text(html, encoding="utf-8")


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
    """Render a real HyperFrames style clip with muted footage and voice audio."""
    plan = build_plan(words, duration, clip_start=start_seconds, full=full)
    template = _template_comp()
    if not template.is_dir():
        raise style_kit.StyleRenderError(
            "The bundled HyperFrames style template is missing."
        )

    def report(value: int) -> None:
        if progress_callback is not None:
            progress_callback(value)

    report(10)

    def compose(comp: Path, render_plan: dict[str, Any]) -> None:
        if comp.exists():
            shutil.rmtree(comp)
        shutil.copytree(template, comp)
        style_kit.prepare_talk_video(
            source,
            comp / "assets" / "talk.mp4",
            start_seconds=start_seconds,
            duration=duration,
            width=width,
            height=height,
            ffmpeg_binary=settings.ffmpeg_binary,
            error_prefix="HyperFrames style",
        )
        style_kit.write_plan_js(comp, render_plan)
        _write_composition(comp, render_plan, width=width, height=height)

    try:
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
            error_prefix="HyperFrames style",
        )
    except style_kit.StylePlanError:
        raise
    except style_kit.StyleRenderError:
        raise
