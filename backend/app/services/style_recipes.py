"""Pick the closest named style recipe for an analyzed reference blueprint.

Phase 10, step 1: read the measured style from an edit blueprint (pacing,
zooms, captions, on-screen text colours, sound) and map it to one of the ten
named styles. The result is deterministic and carries the measured numbers so a
later render can use them. No guessing from the reference's words or topic.
"""

from __future__ import annotations

import re
from typing import Any

from app.services import styles as styles_service

_TALKING_IDS = [
    style.id for style in styles_service.STYLES if style.family.value == "talking_head"
]
_TOF_IDS = [
    style.id for style in styles_service.STYLES if style.family.value == "tof"
]


def _number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _hex_rgb(value: str) -> tuple[int, int, int] | None:
    text = value.strip().lower()
    match = re.fullmatch(r"#?([0-9a-f]{6})", text)
    if match:
        raw = match.group(1)
        return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    match = re.fullmatch(r"#?([0-9a-f]{3})", text)
    if match:
        raw = match.group(1)
        return int(raw[0] * 2, 16), int(raw[1] * 2, 16), int(raw[2] * 2, 16)
    return None


def color_family(value: str) -> str:
    rgb = _hex_rgb(value)
    if rgb is None:
        lowered = value.strip().lower()
        if "red" in lowered:
            return "red"
        if "green" in lowered or "mint" in lowered:
            return "green"
        if "violet" in lowered or "purple" in lowered or "lavender" in lowered:
            return "violet"
        return "other"
    r, g, b = rgb
    if r > 130 and r > g * 1.5 and r > b * 1.4:
        return "red"
    if g > 95 and g > r * 1.12 and g >= b * 0.9:
        return "green"
    if b > 120 and r > 70 and b > g * 1.25:
        return "violet"
    if r > 150 and g > 110 and b < 110 and r >= g:
        return "gold"
    return "other"


def extract_features(blueprint: dict[str, Any]) -> dict[str, Any]:
    pacing = blueprint.get("pacing") or {}
    captions = blueprint.get("captions") or {}
    caption_style = captions.get("style") or {}
    audio = blueprint.get("audio_summary") or {}
    canvas = blueprint.get("canvas") or {}
    segments = blueprint.get("segments") or []

    zooms: list[float] = []
    text_colors: list[str] = []
    colors: list[str] = []
    animated_text = 0
    on_screen_count = 0
    for segment in segments:
        if not isinstance(segment, dict):
            continue
        zoom = segment.get("zoom") or {}
        start = _number(zoom.get("start_scale"), 1.0) or 1.0
        end = _number(zoom.get("end_scale"), 1.0)
        if start > 0:
            zooms.append(max(0.0, (end - start) / start))
        for text in segment.get("on_screen_text") or []:
            if not isinstance(text, dict):
                continue
            on_screen_count += 1
            if text.get("color"):
                text_colors.append(str(text["color"]))
            if text.get("highlight_color"):
                text_colors.append(str(text["highlight_color"]))
            animation = str(text.get("animation") or "none").strip().lower()
            if animation and animation != "none":
                animated_text += 1

    caption_colors: list[str] = []
    for key in ("color", "highlight_color", "active_word_color"):
        value = caption_style.get(key)
        if isinstance(value, str) and value.strip():
            caption_colors.append(value)
    for token in str(caption_style.get("summary") or "").split():
        if token.startswith("#") and len(token) in (4, 7):
            caption_colors.append(token)
    all_colors = text_colors + caption_colors
    color_families = [color_family(value) for value in all_colors]

    music_bpm = audio.get("music_bpm")
    background = bool(audio.get("background_audio_present"))
    music_present = bool(background and music_bpm is not None) or bool(
        audio.get("music_style")
    )
    has_voiceover = bool(audio.get("has_voiceover"))
    music_driven = (not has_voiceover) and (
        background or music_bpm is not None or bool(audio.get("music_style"))
    )

    caption_preset = str(caption_style.get("preset") or "").lower()
    caption_hint = " ".join(
        str(caption_style.get(key) or "")
        for key in ("preset", "font_family", "font", "family_class", "style")
    ).lower()
    caption_summary = str(captions.get("summary") or "").lower()
    caption_text = f"{caption_preset} {caption_hint} {caption_summary}"

    cpm = _number(pacing.get("cuts_per_minute"))
    median_cut = _number(pacing.get("median_cut_seconds"))
    opening_cut = _number(pacing.get("opening_cut_seconds"))
    sfx_count = int(_number(audio.get("sfx_count")))
    zoom_avg = sum(zooms) / len(zooms) if zooms else 0.0
    aspect = str(canvas.get("aspect_ratio") or "").lower()
    music_style = str(audio.get("music_style") or "").lower()

    return {
        "duration_seconds": round(_number(blueprint.get("duration_seconds")), 2),
        "aspect_ratio": aspect,
        "cuts_per_minute": round(cpm, 2),
        "median_cut_seconds": round(median_cut, 3),
        "opening_cut_seconds": round(opening_cut, 3),
        "zoom_punch": round(zoom_avg, 4),
        "caption_present": bool(captions.get("present")),
        "caption_preset": caption_preset,
        "caption_uppercase": bool(caption_style.get("uppercase")),
        "caption_hint": caption_text,
        "on_screen_count": on_screen_count,
        "animated_text_count": animated_text,
        "color_families": color_families,
        "red": color_families.count("red"),
        "green": color_families.count("green"),
        "violet": color_families.count("violet"),
        "gold": color_families.count("gold"),
        "sfx_count": sfx_count,
        "has_voiceover": has_voiceover,
        "background_audio_present": background,
        "music_present": music_present,
        "music_bpm": _number(music_bpm) if music_bpm is not None else None,
        "music_style": music_style,
        "music_driven": music_driven,
    }


def _score(features: dict[str, Any]) -> dict[str, tuple[float, list[str]]]:
    scores: dict[str, float] = {style_id: 0.0 for style_id in _TALKING_IDS + _TOF_IDS}
    reasons: dict[str, list[str]] = {style_id: [] for style_id in scores}

    def add(style_id: str, points: float, reason: str | None = None) -> None:
        scores[style_id] = scores.get(style_id, 0.0) + points
        if reason and reason not in reasons[style_id]:
            reasons[style_id].append(reason)

    cpm = features["cuts_per_minute"]
    median_cut = features["median_cut_seconds"]
    opening_cut = features["opening_cut_seconds"]
    zoom_punch = features["zoom_punch"]
    captions = features["caption_present"]
    caption_hint = features["caption_hint"]
    on_screen = features["on_screen_count"]
    animated = features["animated_text_count"]
    sfx = features["sfx_count"]
    music_style = features["music_style"]
    bpm = features["music_bpm"]

    if features["music_driven"]:
        tempo_note = f" at {round(bpm)} BPM" if bpm else ""
        add("gym-edits", 40, f"No voiceover; music-driven edit{tempo_note}.")
        add("vlog-edits", 40, f"No voiceover; music-driven edit{tempo_note}.")
        if cpm >= 40 or (0 < median_cut <= 1.2):
            add(
                "gym-edits",
                20,
                f"Fast beat cuts ({round(cpm)} cuts/min, median shot {median_cut:.2f} s).",
            )
        if opening_cut >= 1.5:
            add(
                "vlog-edits",
                12,
                f"Long opening shot ({opening_cut:.2f} s) before the drop.",
            )
        if 0 < median_cut <= 1.3 and opening_cut < 1.5:
            add("vlog-edits", 6)
        if opening_cut >= 1.0 and median_cut >= 1.0:
            add("vlog-edits", 8, "Cinematic shot length.")
        if sfx >= 2:
            add("gym-edits", 5, f"Frequent sound effects ({sfx}).")
        if any(
            word in music_style
            for word in ("phonk", "hip", "trap", "rap", "rock", "metal", "edm", "electronic", "hardstyle", "gym")
        ):
            add("gym-edits", 10, f"High-energy music style ({features['music_style']}).")
        if any(
            word in music_style
            for word in ("cinematic", "ambient", "chill", "lofi", "lo-fi", "acoustic", "indie", "pop")
        ):
            add("vlog-edits", 10, f"Laid-back music style ({features['music_style']}).")
        if not captions:
            add("vlog-edits", 6, "No burned-in captions; title-card driven.")
        if features["gold"] > 0:
            add("vlog-edits", 6, "Gold display text detected.")
        if features["aspect_ratio"] in ("16:9", "landscape"):
            add("gym-edits", 8)
            add("vlog-edits", 5)
        if zoom_punch >= 0.04:
            add("vlog-edits", 3)
        # Talking styles stay low for music-only references.
        for style_id in _TALKING_IDS:
            add(style_id, 4)
    else:
        for style_id in _TALKING_IDS:
            add(style_id, 10)
        tempo_text = f" at {round(bpm)} BPM" if bpm else ""

        # Papercut: very fast cut reel with red keywords and lots of on-screen text.
        if cpm >= 50:
            add("papercut", 30, f"Very fast cuts ({round(cpm)} cuts/min).")
        if 0 < median_cut <= 1.1:
            add("papercut", 12, f"Short median shot ({median_cut:.2f} s).")
        if 0 < opening_cut <= 1.0:
            add("papercut", 8, "Immediate opening cut.")
        if on_screen >= 3:
            add("papercut", 10, f"Dense on-screen text ({on_screen} text blocks).")
        if features["red"] > 0:
            add("papercut", 10, "Red keyword colour in the text.")
        if sfx >= 3:
            add("papercut", 5, f"Many sound effects ({sfx}).")
        if zoom_punch >= 0.05:
            add("papercut", 4)

        # Skylight: two-tier captions, moderate pace, light music.
        if captions:
            add("skylight", 18, "Burned-in captions with keyword pop.")
        if 20 <= cpm <= 42:
            add("skylight", 14, f"Measured pace fits Skylight ({round(cpm)} cuts/min).")
        if any(word in caption_hint for word in ("tier", "karaoke", "highlight", "active", "pop", "word")):
            add("skylight", 10, "Word-level caption above a second line.")
        if features["background_audio_present"]:
            add("skylight", 4, f"Background music present{tempo_text}.")
        if 1 <= on_screen <= 3:
            add("skylight", 4)

        # Graphite: white captions with one red keyword and graph-card cuts.
        if captions:
            add("graphite", 18, "Captions carry the spoken words.")
        if 22 <= cpm <= 45:
            add("graphite", 12, f"Hard-cut card rhythm ({round(cpm)} cuts/min).")
        if features["red"] > 0:
            add("graphite", 8, "One red highlight word in the captions.")
        if 1 <= sfx <= 5:
            add("graphite", 4)
        if on_screen <= 1:
            add("graphite", 4)

        # Eclipse: posters, giant type, red, black and white.
        if features["red"] > 0:
            add("eclipse", 15, "Red disc/poster colour in the frame.")
        if on_screen >= 2:
            add("eclipse", 12, f"Large poster text ({on_screen} text blocks).")
        if animated > 0:
            add("eclipse", 8, "Type lands on the spoken words.")
        if 18 <= cpm <= 50:
            add("eclipse", 10)
        if zoom_punch >= 0.03:
            add("eclipse", 4)

        # Lightbox: slower premium speaker edit with captions.
        if captions:
            add("lightbox", 18, "Two-word captions under the speaker.")
        if 10 <= cpm <= 30:
            add("lightbox", 14, f"Calm premium pace ({round(cpm)} cuts/min).")
        if opening_cut >= 1.5:
            add("lightbox", 8, "Longer opening shot on the face.")
        if zoom_punch >= 0.02:
            add("lightbox", 4)
        if on_screen <= 2:
            add("lightbox", 4)

        # Amethyst: lavender poster look with italic display type.
        if captions:
            add("amethyst", 12, "Captions match the spoken words.")
        if features["violet"] > 0:
            add("amethyst", 18, "Violet/lavender palette in the frame.")
        if any(word in caption_hint for word in ("italic", "serif", "display", "bodoni")):
            add("amethyst", 12, "Italic serif display type.")
        if 12 <= cpm <= 34:
            add("amethyst", 8)
        if features["music_present"]:
            add("amethyst", 4, f"Music bed present{tempo_text}.")

        # Cortex: mint/green neon, glitches, animated overlays.
        if features["green"] > 0:
            add("cortex", 18, "Green/mint neon colour in the frame.")
        if animated > 0:
            add("cortex", 10, "Animated/glitch text movement.")
        if 20 <= cpm <= 45:
            add("cortex", 10)
        if on_screen >= 2:
            add("cortex", 8)
        if sfx >= 2:
            add("cortex", 4)
        if captions:
            add("cortex", 4)

        # HyperFrames: clean brand-colour motion graphics, the general fallback.
        add("hyperframes", 10)
        if captions:
            add("hyperframes", 8, "Captions with an active-word highlight.")
        if 12 <= cpm <= 40:
            add("hyperframes", 8)
        if on_screen >= 1:
            add("hyperframes", 4)
        if features["music_present"]:
            add("hyperframes", 3, f"Music bed present{tempo_text}.")

    return {style_id: (score, reasons[style_id]) for style_id, score in scores.items()}


def build_style_recipe(blueprint: dict[str, Any]) -> dict[str, Any]:
    """Return the closest named style recipe for a BlueprintDocument dict."""
    features = extract_features(blueprint)
    scored = _score(features)
    order = {style_id: index for index, style_id in enumerate(_TALKING_IDS + _TOF_IDS)}
    ranked = sorted(
        scored.items(), key=lambda item: (-item[1][0], order.get(item[0], 99))
    )
    winner_id, (top_score, win_reasons) = ranked[0]
    second_id, (second_score, _second_reasons) = ranked[1]

    meaningful = (
        features["music_driven"]
        or features["caption_present"]
        or features["on_screen_count"] > 0
        or features["music_present"]
        or features["cuts_per_minute"] > 0
        or features["sfx_count"] > 0
        or features["red"] + features["green"] + features["violet"] + features["gold"] > 0
    )
    if not meaningful or top_score <= 10.5 and winner_id == "hyperframes":
        winner_id = "hyperframes"
        top_score, win_reasons = scored["hyperframes"]
        confidence = 0.2
        reasons = [
            "Not enough measured style signals in this blueprint; the neutral motion-graphics style is the safest match."
        ]
    else:
        margin = top_score - second_score
        confidence = round(
            min(0.95, max(0.25, top_score / (top_score + max(second_score, 1e-6)) + min(top_score, 90) / 90 * 0.2)),
            2,
        )
        reasons = list(win_reasons[:6])
        if features["music_driven"]:
            reasons.insert(0, "Music-driven reference: " + (win_reasons[0] if win_reasons else "no voiceover detected."))
        if margin < 5:
            reasons.append("Close match; another named style may also fit.")
        if not reasons:
            reasons = ["Closest match from the measured blueprint."]
        # Put a simple pacing fact in front when available.
        if features["cuts_per_minute"] > 0:
            reasons.append(
                f"Measured {round(features['cuts_per_minute'])} cuts/min with a median shot of {features['median_cut_seconds']:.2f} s."
            )
        seen_cores: set[str] = set()
        deduped: list[str] = []
        for reason in reasons:
            core = reason.split(": ", 1)[-1].strip().lower()
            if core in seen_cores:
                continue
            seen_cores.add(core)
            deduped.append(reason)
        reasons = deduped

    style = styles_service.get_style(winner_id)
    alternates = [
        {
            "style_id": style_id,
            "style_name": styles_service.get_style(style_id).name,
            "score": round(score, 1),
        }
        for style_id, (score, _r) in ranked[1:4]
    ]
    params = {
        "cut_every_seconds": round(features["median_cut_seconds"], 2),
        "cuts_per_minute": round(features["cuts_per_minute"], 1),
        "opening_shot_seconds": round(features["opening_cut_seconds"], 2),
        "zoom_punch": round(features["zoom_punch"], 3),
        "captions": {
            "present": features["caption_present"],
            "preset": features["caption_preset"],
            "uppercase": features["caption_uppercase"],
        },
        "music": {
            "present": features["music_present"],
            "bpm": features["music_bpm"],
            "style": features["music_style"] or None,
        },
        "aspect_ratio": features["aspect_ratio"],
        "duration_seconds": features["duration_seconds"],
    }
    return {
        "style_id": style.id,
        "style_name": style.name,
        "family": style.family.value,
        "engine": style.engine.value,
        "confidence": confidence,
        "reasons": reasons,
        "params": params,
        "alternates": alternates,
    }
