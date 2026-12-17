"""Style engine dispatcher: map a style id to its render module.

Graphite is the reference engine. Other talking-head styles live in
``style_<id>.py`` modules and implement the contract in ``style_kit``.
Modules are imported lazily so a style that is not built yet cannot break the
others.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType
from typing import Any, Iterable

from app.core.config import Settings
from app.services import graphite, style_kit

_ENGINE_MODULES: dict[str, str] = {
    "papercut": "app.services.style_papercut",
    "skylight": "app.services.style_skylight",
    "eclipse": "app.services.style_eclipse",
    "lightbox": "app.services.style_lightbox",
    "amethyst": "app.services.style_amethyst",
    "cortex": "app.services.style_cortex",
    "hyperframes": "app.services.style_hyperframes",
    "gym-edits": "app.services.style_gym_edits",
    "vlog-edits": "app.services.style_vlog_edits",
}

_MODULE_CACHE: dict[str, ModuleType] = {}


class _GraphiteAdapter:
    STYLE_ID = "graphite"

    def build_plan(
        self,
        words: Iterable[dict[str, Any]],
        duration: float,
        *,
        clip_start: float = 0.0,
        full: bool = False,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        del full
        try:
            return graphite.build_graphite_plan(words, duration, clip_start=clip_start)
        except graphite.GraphitePlanError as exc:
            raise style_kit.StylePlanError(str(exc)) from exc

    def render_clip(
        self,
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
        **_kwargs: Any,
    ) -> dict[str, Any]:
        try:
            return graphite.render_graphite_clip(
                source,
                output,
                words=words,
                duration=duration,
                start_seconds=start_seconds,
                width=width,
                height=height,
                has_audio=has_audio,
                settings=settings,
                progress_callback=progress_callback,
            )
        except graphite.GraphiteRenderError as exc:
            raise style_kit.StyleRenderError(str(exc)) from exc


_GRAPHITE = _GraphiteAdapter()


def engine_for(style_id: str) -> ModuleType | object | None:
    """Return the engine object for a style, or None when it is not built."""
    if style_id == "graphite":
        return _GRAPHITE
    module_name = _ENGINE_MODULES.get(style_id)
    if module_name is None:
        return None
    if module_name in _MODULE_CACHE:
        return _MODULE_CACHE[module_name]
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            return None
        raise
    if not (hasattr(module, "build_plan") and hasattr(module, "render_clip")):
        return None
    _MODULE_CACHE[module_name] = module
    return module


def engine_available(style_id: str) -> bool:
    try:
        return engine_for(style_id) is not None
    except Exception:  # noqa: BLE001 - a broken optional engine must not crash callers
        return False


def build_plan(
    style_id: str,
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
    full: bool = False,
    **kwargs: Any,
) -> dict[str, Any]:
    engine = engine_for(style_id)
    if engine is None:
        raise style_kit.StylePlanError(
            "This style preview engine is not implemented yet."
        )
    try:
        plan = engine.build_plan(  # type: ignore[attr-defined]
            words, duration, clip_start=clip_start, full=full, **kwargs
        )
    except style_kit.StylePlanError:
        raise
    except graphite.GraphitePlanError as exc:
        raise style_kit.StylePlanError(str(exc)) from exc
    except ValueError as exc:
        raise style_kit.StylePlanError(str(exc)) from exc
    if not isinstance(plan, dict):
        raise style_kit.StylePlanError("The style plan is invalid.")
    return plan


def render_clip(
    style_id: str,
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
    music_path: Path | None = None,
    song_meta: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    full: bool = False,
) -> dict[str, Any]:
    engine = engine_for(style_id)
    if engine is None:
        raise style_kit.StyleRenderError(
            "This style preview engine is not implemented yet."
        )
    try:
        return engine.render_clip(  # type: ignore[attr-defined]
            source,
            output,
            words=words,
            duration=duration,
            start_seconds=start_seconds,
            width=width,
            height=height,
            has_audio=has_audio,
            settings=settings,
            progress_callback=progress_callback,
            music_path=music_path,
            song_meta=song_meta,
            options=options or {},
            full=full,
        )
    except style_kit.StyleRenderError:
        raise
    except graphite.GraphiteRenderError as exc:
        raise style_kit.StyleRenderError(str(exc)) from exc


def preview_canvas(width: int | None, height: int | None) -> tuple[int, int]:
    return style_kit.preview_canvas(width, height)
