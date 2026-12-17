"""Vlog Edits music-only beat style engine.

Ports the Vlog Edits kit mechanics into the backend for a 4 s preview built
from the chosen footage and a song the user owns. The kit's look: warm film
grade, typed two-line title with a camcorder REC overlay, a tall gold serif
place name on the drop (wiped off left to right), beat cuts, picture windows,
motion wipes and bright white flashes (no person matte is used in the preview,
so flashes are full-frame exposure flashes, not silhouette cut-outs).
"""

from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.core.config import Settings
from app.services import audio_beats, media, style_kit

STYLE_ID = "vlog-edits"
FPS = 30
DEFAULT_TITLE = "ONE DAY|TWO WHEELS"
DEFAULT_PLACE = "LISBON"
GOLD = (8, 184, 246)  # BGR of #f6b808
WHITE = (255, 252, 250)
RED = (40, 30, 225)  # REC dot
GRADE_DEFAULTS = {
    "warm": 1.0,
    "sat": 1.28,
    "exposure": 1.0,
    "contrast": 1.0,
    "vignette": 0.075,
}


class _Fonts:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._cache: dict[tuple[str, int, int | None], ImageFont.FreeTypeFont] = {}

    def get(self, name: str, px: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
        key = (name, px, weight)
        if key in self._cache:
            return self._cache[key]
        path = self.directory / name
        try:
            font = ImageFont.truetype(str(path), px)
            if weight is not None:
                try:
                    font.set_variation_by_axes([weight])
                except Exception:  # noqa: BLE001 - static font or unsupported axis
                    pass
        except Exception:  # noqa: BLE001 - fallback keeps the render alive
            for fallback in (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            ):
                if Path(fallback).is_file():
                    font = ImageFont.truetype(fallback, px)
                    break
            else:
                font = ImageFont.load_default()
        self._cache[key] = font
        return font


def _text_mask(
    text: str, fonts: _Fonts, name: str, px: int, weight: int | None = None, tracking: float = 0.0
) -> tuple[np.ndarray, list[float]]:
    """White-on-black glyph mask and the x where every character ends."""
    font = fonts.get(name, px, weight)
    total = sum(font.getlength(ch) for ch in text) + abs(tracking) * px * len(text) + px * 2
    img = Image.new("L", (max(int(total), 10), int(px * 1.8)), 0)
    draw = ImageDraw.Draw(img)
    x = px * 0.5
    ends: list[float] = []
    for ch in text:
        draw.text((x, px * 0.15), ch, 255, font=font)
        x += font.getlength(ch) + tracking * px
        ends.append(x)
    bbox = img.getbbox() or (0, 0, 1, 1)
    mask = np.array(img.crop(bbox))
    return mask, [max(0.0, end - bbox[0]) for end in ends]


def _paint(im: np.ndarray, x: int, y: int, mask: np.ndarray, color: tuple[int, int, int], opacity: float = 1.0) -> None:
    """Alpha-paint a colour through a uint8 mask or float alpha at x, y."""
    h, w = mask.shape[:2]
    H, W = im.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(W, x + w), min(H, y + h)
    if x1 <= x0 or y1 <= y0:
        return
    m = mask[y0 - y : y1 - y, x0 - x : x1 - x]
    alpha = (m.astype(np.float32) / 255 if m.dtype == np.uint8 else m.astype(np.float32)) * opacity
    view = im[y0:y1, x0:x1].astype(np.float32)
    view += (np.array(color, np.float32)[None, None] - view) * alpha[..., None]
    im[y0:y1, x0:x1] = view.astype(np.uint8)


def _build_lut(warm: float, exposure: float, contrast: float) -> np.ndarray:
    x = np.array([0, 24, 58, 115, 175, 223, 255], np.float32)
    curves = [
        [21, 39, 81, 138, 186, 219, 247],
        [9, 22, 55, 115, 176, 224, 248],
        [8, 14, 43, 109, 177, 229, 255],
    ]
    idx = np.clip(np.arange(256, dtype=np.float32) * exposure, 0, 255)
    idx = np.clip(128 + (idx - 128) * contrast, 0, 255)
    chans = [
        np.interp(idx, x, (1 - warm) * x + warm * np.array(curve, np.float32))
        for curve in curves
    ]
    return (
        np.clip(np.stack(chans, -1), 0, 255).astype(np.uint8).reshape(256, 1, 3)
    )


def _source_meta(source: Path, settings: Settings) -> dict[str, Any]:
    try:
        return media.probe_video(source, ffprobe_binary=settings.ffprobe_binary)
    except media.MediaError as exc:
        raise style_kit.StyleRenderError(str(exc)) from exc


def _pick_song_start(meta: dict[str, Any], duration: float) -> float:
    beats = [float(b) for b in (meta.get("beats") or [])]
    downbeats = [float(b) for b in (meta.get("downbeats") or [])]
    song_duration = float(meta.get("duration_seconds") or 0.0)
    if not beats:
        raise style_kit.StyleRenderError(
            "The song has no beat grid. Use a song with a steady rhythm."
        )
    limit = song_duration - duration - 0.05 if song_duration > 0 else float("inf")
    for pool in (downbeats, beats):
        candidates = [b for b in pool if b <= max(0.2, limit)]
        if candidates:
            return round(candidates[0], 3)
    return round(max(0.0, beats[0]), 3)


def _split_title(raw: str | None) -> list[str]:
    text = (raw or DEFAULT_TITLE).strip().upper()
    lines = [part.strip() for part in text.split("|") if part.strip()][:2]
    if not lines:
        lines = [DEFAULT_TITLE.split("|")[0], DEFAULT_TITLE.split("|")[1]]
    return [line[:28] for line in lines]


def _build_timing(
    duration: float, bpm: float, beats: list[float]
) -> tuple[list[float], float, float]:
    period = 60.0 / max(60.0, bpm)
    # Shot length in beats nearest to a 0.55 s story cut.
    mult = min((0.5, 1.0, 2.0, 3.0), key=lambda k: abs(k * period - 0.55))
    step = mult * period
    # The place name lands on the drop, a little before the middle of the preview.
    drop_target = min(max(1.15, duration * 0.40), max(0.4, duration - 0.35))
    grid = [0.0] + sorted(round(b, 3) for b in beats if 0.05 < b < duration - 0.05)
    drop = min(grid, key=lambda t: (abs(t - drop_target), t))
    if drop > duration - 0.35:
        drop = max(grid[0], round(max(0.4, duration * 0.35), 3))
    place_length = max(period, round(0.95 / period) * period)
    place_end = min(duration, drop + place_length)
    cuts: list[float] = []
    t = drop - step
    while t > 0.27:
        cuts.append(round(t, 3))
        t -= step
    cuts = [0.0] + sorted(cuts[1:] if cuts and abs(cuts[0]) < 1e-6 else cuts)
    cuts.append(round(drop, 3))
    if place_end > drop + 0.12 and place_end < duration - 0.18:
        cuts.append(round(place_end, 3))
    pattern = [1, 2, 1, 1, 2, 1, 2] if step < 0.5 else [1, 1, 2, 1, 1, 1, 2, 1]
    t = cuts[-1]
    index = 0
    while True:
        t += pattern[index % len(pattern)] * step
        index += 1
        if t > duration - 0.22:
            break
        cuts.append(round(t, 3))
    cuts = sorted({round(min(max(c, 0.0), duration), 3) for c in cuts})
    cuts = [c for c in cuts if c == 0.0 or c > 0.15]
    return cuts, round(drop, 3), round(place_end, 3)


def _plan_core(
    *,
    duration: float,
    width: int,
    height: int,
    song_meta: dict[str, Any] | None,
    options: dict[str, Any] | None,
    source_duration: float,
) -> dict[str, Any]:
    options = options or {}
    title_lines = _split_title(str(options.get("title") or DEFAULT_TITLE))
    place = str(options.get("place") or DEFAULT_PLACE).strip().upper()[:20] or DEFAULT_PLACE
    bpm = float((song_meta or {}).get("bpm") or 120.0)
    song_duration = float((song_meta or {}).get("duration_seconds") or 0.0)
    beats_abs = [float(b) for b in ((song_meta or {}).get("beats") or [])]
    if not beats_abs:
        # Lenient fallback for plan previews created before the song is analyzed.
        beats_abs = [round(i * 60.0 / bpm, 3) for i in range(int(max(duration, song_duration, 3.0) * bpm / 60.0) + 2)]
    song_start = (
        _pick_song_start(song_meta or {}, duration)
        if (song_meta or {}).get("beats")
        else 0.0
    )
    rel_beats = [round(b - song_start, 3) for b in beats_abs if song_start - 1e-6 <= b <= song_start + duration + 1e-6]
    cuts, drop, place_end = _build_timing(duration, bpm, rel_beats)

    n_shots = max(1, len(cuts))
    usable = max(0.0, source_duration - 0.15)
    shots: list[dict[str, Any]] = []
    for index, at in enumerate(cuts):
        shot_end = cuts[index + 1] if index + 1 < len(cuts) else duration
        shot_len = max(0.12, shot_end - at)
        max_start = max(0.0, source_duration - shot_len - 0.08)
        frac = (index * 0.61803398875 + 0.11) % 1.0 if n_shots > 1 else 0.0
        src = round(min(max_start, usable * frac), 3) if max_start > 0 else 0.0
        shots.append(
            {
                "at": round(at, 3),
                "src": src,
                "zoom": 1.05 if index % 2 == 0 else 1.02,
                "push": 0.035 if index % 2 == 0 else 0.028,
            }
        )

    # Bright flashes on incoming cuts (no matte: full-frame exposure flash).
    flashes: list[dict[str, Any]] = []
    for index, cut in enumerate(cuts):
        if cut <= 0.0:
            continue
        if cut <= drop + 0.02 and abs(cut - drop) < 0.02:
            continue
        if len(flashes) >= max(2, round(duration * 1.5)):
            break
        if flashes and cut - flashes[-1]["at"] < 0.45:
            continue
        flashes.append({"at": round(cut, 3), "frames": 4})

    # Picture windows preview the incoming shot in a corner before the cut.
    windows: list[dict[str, Any]] = []
    corners = ["br", "tl", "bl", "tr"]
    candidate_indices = [i for i in range(2, len(cuts)) if cuts[i] >= drop]
    chosen_windows = candidate_indices[:: max(1, len(candidate_indices) // 2)][:2]
    for order, k in enumerate(chosen_windows):
        start = round(max(cuts[k - 1] + 0.08, cuts[k] - 0.42), 3)
        if cuts[k] - start > 0.15:
            windows.append(
                {
                    "at": start,
                    "end": round(cuts[k], 3),
                    "kind": "slide",
                    "corner": corners[order % len(corners)],
                    "size": 0.32,
                    "shot": k,
                }
            )

    whips: list[dict[str, Any]] = []
    for index, cut in enumerate(cuts):
        if cut >= place_end - 0.01 and cut > 0.0 and len(whips) < 2:
            if not whips or cut - whips[-1]["at"] > 0.8:
                whips.append(
                    {
                        "at": round(cut, 3),
                        "dir": ["right", "up", "left", "in"][len(whips) % 4],
                        "frames": 8,
                    }
                )

    return {
        "style": STYLE_ID,
        "dur": round(duration, 3),
        "fps": FPS,
        "width": width,
        "height": height,
        "bpm": round(bpm, 2),
        "beat_seconds": round(60.0 / bpm, 4),
        "song_start": round(song_start, 3),
        "title": "|".join(title_lines),
        "place": place,
        "grade": dict(GRADE_DEFAULTS),
        "cuts": [round(c, 3) for c in cuts],
        "shots": shots,
        "flashes": flashes,
        "windows": windows,
        "whips": whips,
        "titles": [
            {"text": "|".join(title_lines), "at": 0.07, "end": round(drop, 3)}
        ],
        "places": [
            {"text": place, "at": round(drop, 3), "end": round(place_end, 3)}
        ],
        "rec": {"on": True},
    }


def build_plan(
    words: Iterable[dict[str, Any]] | None,
    duration: float,
    *,
    clip_start: float = 0.0,
    song_meta: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    """Build a Vlog Edits plan. No transcript is needed (music-only style)."""
    del words, clip_start, kwargs
    if duration <= 0.2:
        raise style_kit.StylePlanError("The video is too short for a Vlog Edits preview.")
    meta = song_meta or {}
    song_duration = float(meta.get("duration_seconds") or 0.0)
    return _plan_core(
        duration=float(duration),
        width=540,
        height=960,
        song_meta=song_meta,
        options=options,
        source_duration=max(song_duration, max(0.3, float(duration))),
    )


def _decode_frames(
    source: Path,
    start_seconds: float,
    count: int,
    scale_w: int,
    scale_h: int,
    ffmpeg_binary: str,
) -> list[np.ndarray]:
    if count <= 0:
        return []
    command = [
        ffmpeg_binary,
        "-v",
        "error",
        "-ss",
        f"{max(0.0, start_seconds):.3f}",
        "-i",
        str(source),
        "-frames:v",
        str(count),
        "-vf",
        f"scale={scale_w}:{scale_h}:flags=bicubic",
        "-r",
        str(FPS),
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-",
    ]
    result = subprocess.run(command, capture_output=True, timeout=180, check=False)
    if result.returncode != 0:
        detail = (result.stderr or b"").decode(errors="replace")[-240:]
        raise style_kit.StyleRenderError(f"Could not read the footage: {detail}")
    frame_size = scale_w * scale_h * 3
    buffer = np.frombuffer(result.stdout, np.uint8)
    frames = [
        buffer[i * frame_size : (i + 1) * frame_size].reshape(scale_h, scale_w, 3).copy()
        for i in range(len(buffer) // frame_size)
    ]
    return frames


def _cover_dims(src_w: int, src_h: int, width: int, height: int) -> tuple[int, int]:
    scale = max(width / max(1, src_w), height / max(1, src_h)) * 1.12
    cw = max(2, int(round(src_w * scale / 2)) * 2)
    ch = max(2, int(round(src_h * scale / 2)) * 2)
    return cw, ch


def _draw_rec(frame: np.ndarray, fonts: _Fonts, frame_index: int, width: int, height: int, unit: float) -> None:
    landscape = width >= height
    fade = 1.0
    # Faint rule-of-thirds viewfinder grid when starting.
    if frame_index < 14:
        alpha = 0.10 * fade
        for x in (width // 3, 2 * width // 3):
            frame[:, x : x + 1] = cv2.addWeighted(frame[:, x : x + 1], 1 - alpha, frame[:, x : x + 1], 0, 26 * alpha)
        for y in (height // 3, 2 * height // 3):
            frame[y : y + 1] = cv2.addWeighted(frame[y : y + 1], 1 - alpha, frame[y : y + 1], 0, 26 * alpha)
    # Corner brackets.
    bracket = max(14, int(0.0146 * unit))
    thickness = max(2, bracket // 8)
    margin = max(6, int(0.03 * unit))
    for bx, by, sx, sy in (
        (margin, margin, 1, 1),
        (width - margin - bracket, margin, -1, 1),
        (margin, height - margin - bracket, 1, -1),
        (width - margin - bracket, height - margin - bracket, -1, -1),
    ):
        mask = np.zeros((bracket, bracket), np.uint8)
        mask[:thickness, :] = 255
        mask[:, :thickness] = 255
        _paint(frame, bx, by, mask[::sy, ::sx], WHITE, 0.78)
    # REC label, pulsing dot and timecode.
    rec_mask, _ = _text_mask("REC", fonts, "InterTight.ttf", 120, 800, -0.02)
    rec_h = max(10, int(0.024 * unit))
    rec_w = max(8, int(rec_mask.shape[1] * rec_h / max(1, rec_mask.shape[0])))
    rec_mask = cv2.resize(rec_mask, (rec_w, rec_h), interpolation=cv2.INTER_AREA)
    digits: dict[str, np.ndarray] = {}
    digit_h = max(8, int(0.016 * unit))
    for ch in "0123456789:":
        mask, _ = _text_mask(ch, fonts, "SpaceMono-Bold.ttf", 80)
        scale = digit_h / max(1, mask.shape[0])
        digits[ch] = cv2.resize(
            mask,
            (max(1, int(mask.shape[1] * scale)), digit_h),
            interpolation=cv2.INTER_AREA,
        )
    if landscape:
        rx = int(0.32 * width)
        ry = int(0.86 * height)
    else:
        total_w = rec_w + digit_h + sum(m.shape[1] + 2 for m in digits.values())
        rx = max(margin, (width - int(total_w * 0.66)) // 2)
        ry = int(0.86 * height)
    _paint(frame, rx, ry, rec_mask, WHITE, 0.95)
    dot = max(6, int(0.013 * unit))
    dot_mask = np.zeros((dot, dot), np.uint8)
    cv2.circle(dot_mask, (dot // 2, dot // 2), dot // 2, 255, -1, cv2.LINE_AA)
    pulse = 0.55 + 0.45 * math.cos((frame_index - 12) * 0.69)
    dx = rx + rec_w + max(4, int(0.009 * unit))
    _paint(frame, dx, ry + (rec_h - dot) // 2, dot_mask, RED, 0.95 * pulse)
    seconds = frame_index / FPS
    text = f"{int(seconds // 3600):02d}:{int(seconds // 60) % 60:02d}:{int(seconds) % 60:02d}:{int(round((seconds % 1) * FPS)) % FPS:02d}"
    x = dx + dot + max(4, int(0.009 * unit))
    y = ry + (rec_h - digit_h) // 2
    for ch in text:
        mask = digits[ch]
        _paint(frame, x, y, mask, WHITE, 0.92)
        x += mask.shape[1] + 1


def _apply_whip(frame: np.ndarray, whips: list[dict[str, Any]], cut_frames: list[int], frame_index: int) -> None:
    for whip in whips:
        target = min(cut_frames, key=lambda f: abs(f - whip["at"] * FPS))
        offset = frame_index - target
        length = int(whip.get("frames", 8))
        if not (-3 <= offset < length - 3):
            continue
        strength = float(np.exp(-0.5 * abs(offset + 0.5)))
        direction = whip.get("dir", "right")
        height, width = frame.shape[:2]
        if direction == "in":
            zoom = 1 + 0.16 * strength
            blur = max(1, int(0.02 * width * strength))
            zoomed = cv2.warpAffine(
                frame,
                cv2.getRotationMatrix2D((width / 2, height / 2), 0, zoom),
                (width, height),
                borderMode=cv2.BORDER_REFLECT,
            )
            frame[:] = cv2.blur(zoomed, (blur, blur))
            continue
        sign = -1 if offset < 0 else 1
        shift = 0.06 * width * strength * sign
        matrix = np.float32([[1.05, 0, -0.025 * width], [0, 1.05, -0.025 * height]])
        blur = int(0.035 * width * strength) + 1
        if direction in ("right", "left"):
            matrix[0, 2] += shift * (1 if direction == "right" else -1)
            shifted = cv2.warpAffine(frame, matrix, (width, height), borderMode=cv2.BORDER_REFLECT)
            frame[:] = cv2.blur(shifted, (blur, 1))
        else:
            matrix[1, 2] += shift * (-1 if direction == "up" else 1)
            shifted = cv2.warpAffine(frame, matrix, (width, height), borderMode=cv2.BORDER_REFLECT)
            frame[:] = cv2.blur(shifted, (1, blur))


def _render_picture(
    source: Path,
    plan: dict[str, Any],
    settings: Settings,
    source_meta: dict[str, Any],
    fonts: _Fonts,
    picture: Path,
    progress_callback: Any | None = None,
) -> None:
    width, height = int(plan["width"]), int(plan["height"])
    duration = float(plan["dur"])
    fps = int(plan["fps"])
    total_frames = max(1, int(round(duration * fps)))
    cuts = [float(c) for c in plan["cuts"]]
    shots = plan["shots"]
    cut_frames = [int(round(c * fps)) for c in cuts]

    src_w = int(source_meta.get("width") or width)
    src_h = int(source_meta.get("height") or height)
    cw, ch = _cover_dims(src_w, src_h, width, height)
    unit = float(min(width, height * 16 / 9))

    # ---- type masks
    title_lines = _split_title(plan["title"])
    title_masks: list[tuple[np.ndarray, list[float]] | None] = []
    for li, line in enumerate(title_lines):
        if not line:
            title_masks.append(None)
            continue
        mask, ends = _text_mask(line, fonts, "InterTight.ttf", 200, 800, -0.035)
        h_frac = 0.028 if li == 0 else 0.058
        factor = 1.28 if li == 0 else 1.0
        h = max(7, int(h_frac * unit * 9 / 16 * (1.45 if width < height else 1.0)))
        w = int(mask.shape[1] * h / max(1, mask.shape[0]) * factor)
        w = min(w, int((0.42 if width < height else 0.30) * unit))
        scale_x = w / max(1, mask.shape[1])
        resized = cv2.resize(mask, (w, h), interpolation=cv2.INTER_AREA)
        title_masks.append((resized, [end * scale_x for end in ends]))

    place_mask, _ = _text_mask(plan["place"], fonts, "BodoniModa.ttf", 420, None, 0.01)
    if width >= height:
        place_h = int(0.54 * height)
        place_w = int(min(0.88 * width, place_mask.shape[1] / max(1, place_mask.shape[0]) * place_h * 0.42))
    else:
        place_h = int(0.30 * height)
        place_w = int(min(0.90 * width, place_mask.shape[1] / max(1, place_mask.shape[0]) * place_h * 0.42))
    place_m = cv2.resize(place_mask, (max(1, place_w), max(1, place_h)), interpolation=cv2.INTER_AREA)

    grade = plan["grade"]
    lut = _build_lut(grade["warm"], grade["exposure"], grade["contrast"])
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    nx = (xx / width) * 2 - 1
    ny = (yy / height) * 2 - 1
    vig = np.clip(1 - grade["vignette"] * (nx * nx + ny * ny) ** 1.35, 0, 1)[..., None]

    frames_of_shot: dict[int, list[np.ndarray]] = {}
    tile_cache: dict[int, list[np.ndarray]] = {}
    windows = plan.get("windows", [])
    for order, window in enumerate(windows):
        target_shot = int(window.get("shot", 0))
        start_f = int(round(window["at"] * fps))
        end_f = int(round(window["end"] * fps))
        count = max(1, end_f - start_f + 2)
        shot = shots[min(target_shot, len(shots) - 1)]
        tile_w = max(120, int(width * float(window.get("size", 0.32))))
        tile_h = max(1, int(tile_w * height / width))
        scale = max(tile_w / src_w, tile_h / src_h)
        tw = max(2, int(round(src_w * scale / 2)) * 2)
        th = max(2, int(round(src_h * scale / 2)) * 2)
        decoded = _decode_frames(
            source, float(shot["src"]), count, tw, th, settings.ffmpeg_binary
        )
        if decoded:
            tile_cache[order] = decoded

    def shot_frames(k: int, count: int) -> list[np.ndarray]:
        if k not in frames_of_shot:
            for old in [key for key in frames_of_shot if key != k]:
                frames_of_shot.pop(old, None)
            decoded = _decode_frames(
                source, float(shots[k]["src"]), count, cw, ch, settings.ffmpeg_binary
            )
            if not decoded:
                decoded = _decode_frames(
                    source, 0.0, count, cw, ch, settings.ffmpeg_binary
                )
            if not decoded:
                raise style_kit.StyleRenderError("Could not decode any frames from the footage.")
            frames_of_shot[k] = decoded
        frames = frames_of_shot[k]
        while len(frames) < count:
            frames.append(frames[-1])
        return frames

    encode = subprocess.Popen(
        [
            settings.ffmpeg_binary,
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{width}x{height}",
            "-r",
            str(fps),
            "-i",
            "-",
            "-vf",
            "scale=out_color_matrix=bt709:flags=accurate_rnd,format=yuv420p",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(picture),
        ],
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert encode.stdin is not None

    def shot_at(frame_index: int) -> int:
        for index in range(len(cut_frames)):
            if cut_frames[index] <= frame_index:
                if index + 1 >= len(cut_frames) or frame_index < cut_frames[index + 1]:
                    return index
        return len(cut_frames) - 1

    flashes = plan.get("flashes", [])
    titles = plan.get("titles", [])
    places = plan.get("places", [])
    whips = plan.get("whips", [])

    try:
        for i in range(total_frames):
            t = i / fps
            k = shot_at(i)
            shot = shots[k]
            shot_start = cut_frames[k]
            shot_end = cut_frames[k + 1] if k + 1 < len(cut_frames) else total_frames
            span = max(1, shot_end - shot_start)
            progress = min(1.0, max(0.0, (i - shot_start) / span))
            zoom = float(shot.get("zoom", 1.04)) * (1 + float(shot.get("push", 0.03)) * progress)
            frames = shot_frames(k, span + 2)
            local_index = min(len(frames) - 1, max(0, i - shot_start))
            raw = frames[local_index]

            scale = zoom / 1.12
            matrix = np.float32(
                [
                    [scale, 0, width / 2 - scale * (cw / 2)],
                    [0, scale, height / 2 - scale * (ch / 2)],
                ]
            )
            frame = cv2.warpAffine(
                raw, matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT
            )

            # Warm film grade (colour only; effects are drawn after the grade).
            gray = cv2.cvtColor(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
            frame = cv2.addWeighted(frame, grade["sat"], gray, 1 - grade["sat"], 0)
            frame = cv2.LUT(frame, lut)

            # Picture window previewing the incoming shot in a corner.
            for order, window in enumerate(windows):
                start_f = int(round(window["at"] * fps))
                end_f = int(round(window["end"] * fps))
                if not (start_f <= i < end_f):
                    continue
                tiles = tile_cache.get(order)
                if not tiles:
                    continue
                info = tiles[min(len(tiles) - 1, i - start_f)]
                s = float(window.get("size", 0.32))
                ww = max(2, int(width * s))
                hh = max(2, int(ww * height / width))
                corner = window.get("corner", "br")
                margin = max(4, int(0.045 * min(width, height)))
                tx = margin if "l" in corner else width - ww - margin
                ty = margin if "t" in corner else height - hh - margin
                elapsed = i - start_f
                ease = 1 - (1 - min(1.0, (elapsed + 1) / 6)) ** 3
                from_x = -ww if "l" in corner else width
                x = int(from_x + (tx - from_x) * ease)
                y = ty
                # Cover-crop the tile frame to the window box.
                th, tw = info.shape[:2]
                tscale = max(ww / tw, hh / th)
                tmat = np.float32(
                    [
                        [tscale, 0, ww / 2 - tscale * (tw / 2)],
                        [0, tscale, hh / 2 - tscale * (th / 2)],
                    ]
                )
                tile = cv2.warpAffine(info, tmat, (ww, hh), flags=cv2.INTER_LINEAR)
                if ease < 0.97:
                    tile = cv2.blur(tile, (max(1, int(30 * (1 - ease))), 1))
                x0, x1 = max(0, x), min(width, x + ww)
                if x1 > x0:
                    frame[ty : ty + hh, x0:x1] = tile[:, x0 - x : x1 - x]

            # Bright flash on the incoming cut (exposure flash, never a full white frame).
            for flash in flashes:
                start_f = int(round(flash["at"] * fps))
                n = int(flash.get("frames", 4))
                if start_f <= i < start_f + n:
                    amount = (0.58, 0.40, 0.24, 0.12)[min(3, i - start_f)]
                    white = np.full_like(frame, 255)
                    frame = cv2.addWeighted(frame, 1 - amount, white, amount, 0)
                    break

            # Tall gold place name on the drop, with a blink-in and soft wipe exit.
            for place in places:
                start_f = int(round(place["at"] * fps))
                end_f = int(round(place["end"] * fps))
                if not (start_f <= i < end_f):
                    continue
                if (i - start_f) in (1, 3, 5):
                    continue
                mask = place_m.astype(np.float32) / 255.0
                exit_frames = 9
                remaining = end_f - i
                if remaining <= exit_frames:
                    step = (exit_frames - remaining + 1) / exit_frames
                    cols = np.arange(mask.shape[1], dtype=np.float32)[None, :]
                    mask = mask * np.clip(
                        (cols - step * 1.15 * mask.shape[1] + 0.1 * mask.shape[1])
                        / (0.1 * mask.shape[1]),
                        0,
                        1,
                    )
                px = (width - mask.shape[1]) // 2
                py = int(0.46 * height) - mask.shape[0] // 2
                _paint(frame, px, py, mask, GOLD, 1.0)

            _apply_whip(frame, whips, cut_frames, i)

            # Vignette.
            frame = np.clip(frame.astype(np.float32) * vig, 0, 255).astype(np.uint8)

            # Typed title (two lines, small line first).
            for title in titles:
                start_f = int(round(title["at"] * fps))
                end_f = int(round(title["end"] * fps))
                if not (start_f <= i < end_f):
                    continue
                typed = i - start_f + 1
                x0 = int((0.075 if width >= height else 0.08) * width)
                y = int((0.20 if width >= height else 0.16) * height)
                used = 0
                for li, item in enumerate(title_masks):
                    if item is None:
                        continue
                    mask, ends = item
                    count = len(ends)
                    show = int(min(count, max(0, typed - used)))
                    used += count
                    if show > 0:
                        cut_x = int(ends[show - 1]) if show < count else mask.shape[1]
                        _paint(frame, x0 + (int(0.012 * unit) if li == 0 else 0), y, mask[:, :cut_x], WHITE, 1.0)
                        if show < count and (typed // 3) % 2 == 0:
                            cursor = np.full((mask.shape[0], max(2, mask.shape[0] // 2)), 255, np.uint8)
                            _paint(
                                frame,
                                x0 + (int(0.012 * unit) if li == 0 else 0) + cut_x + 3,
                                y,
                                cursor,
                                WHITE,
                                1.0,
                            )
                    y += mask.shape[0] + int(0.006 * unit)

            if plan.get("rec", {}).get("on", True):
                _draw_rec(frame, fonts, i, width, height, unit)

            encode.stdin.write(frame.tobytes())
            if progress_callback is not None and i % 10 == 0:
                progress_callback(30 + int(50 * (i + 1) / total_frames))
        encode.stdin.close()
        stderr = encode.stderr.read() if encode.stderr is not None else b""
        code = encode.wait()
        if code != 0 or not picture.is_file() or picture.stat().st_size == 0:
            detail = (stderr or b"").decode(errors="replace")[-300:]
            raise style_kit.StyleRenderError(f"FFmpeg could not encode the Vlog Edits preview: {detail}")
    finally:
        if encode.poll() is None:
            encode.kill()
            encode.wait()


def _mux_song(
    picture: Path,
    music_path: Path,
    output: Path,
    *,
    song_start: float,
    duration: float,
    ffmpeg_binary: str,
) -> None:
    result = subprocess.run(
        [
            ffmpeg_binary,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(picture),
            "-ss",
            f"{max(0.0, song_start):.3f}",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(music_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-t",
            f"{duration:.3f}",
            "-movflags",
            "+faststart",
            str(output),
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if result.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
        detail = (result.stderr or "").strip()[-240:]
        raise style_kit.StyleRenderError(f"Could not add the song to the Vlog Edits preview: {detail}")


def render_clip(
    source: Path,
    output: Path,
    *,
    words: Iterable[dict[str, Any]] | None = None,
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
    **kwargs: Any,
) -> dict[str, Any]:
    """Render a 4 s Vlog Edits preview from the clip, cut to the user's song."""
    del words, start_seconds, has_audio, kwargs
    if music_path is None or not Path(music_path).is_file():
        raise style_kit.StyleRenderError(
            "Vlog Edits needs a song you own. Add a song before rendering this style."
        )
    music_path = Path(music_path)
    if duration <= 0.2:
        raise style_kit.StylePlanError("The video is too short for a Vlog Edits preview.")

    meta = dict(song_meta or {})
    if not meta.get("beats"):
        try:
            meta = audio_beats.analyze_song(music_path, ffmpeg_binary=settings.ffmpeg_binary)
        except audio_beats.BeatAnalysisError as exc:
            raise style_kit.StyleRenderError(str(exc)) from exc
    source_meta = _source_meta(source, settings)
    source_duration = float(source_meta.get("duration_seconds") or 0.0)
    plan = _plan_core(
        duration=float(duration),
        width=int(width),
        height=int(height),
        song_meta=meta,
        options=options,
        source_duration=max(0.2, source_duration),
    )

    def report(value: int) -> None:
        if progress_callback is not None:
            progress_callback(value)

    with tempfile.TemporaryDirectory(prefix="ce_vlog_edits_") as tmp:
        tmpdir = Path(tmp)
        fonts_dir = tmpdir / "fonts"
        try:
            style_kit.extract_kit_zip(
                settings,
                "vlog-edits",
                "vlog-edits-skill.zip",
                "vlog-edits/assets/fonts",
                fonts_dir,
            )
        except style_kit.StyleRenderError:
            fonts_dir.mkdir(parents=True, exist_ok=True)
        fonts = _Fonts(fonts_dir)
        report(10)
        picture = tmpdir / "picture.mp4"
        _render_picture(source, plan, settings, source_meta, fonts, picture, progress_callback)
        report(85)
        final = tmpdir / "vlog.mp4"
        _mux_song(
            picture,
            music_path,
            final,
            song_start=float(plan["song_start"]),
            duration=duration,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        report(95)
        return style_kit.probe_and_store(final, output, plan, settings)
