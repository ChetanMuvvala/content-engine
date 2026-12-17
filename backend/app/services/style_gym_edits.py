"""Gym Edits music-only beat style engine (4 s live preview).

Ported from the real Gym Edits kit (``style-kit/gym-edits``): a music-only gym
edit cut on the beat, a teal-green grade with warm skin, a title band with the
huge red word over black-and-white plates, plate flicker and band devices,
white flashes on incoming shots, a border punch, a whip and an outro.

The preview shows the user's chosen clip and plays the user's own song from a
downbeat. The kit normally cuts the lifter out with an ML matte; this preview
has no matte model, so the devices that the kit puts *behind* the lifter are
drawn over the footage instead, and the white flash uses a luminance glow of
the incoming frame instead of a cut-out silhouette.
"""

from __future__ import annotations

import math
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.core.config import Settings
from app.services import audio_beats, media, style_kit

STYLE_ID = "gym-edits"
FPS = 30
WORD_COLOR = "#DE171A"
DEFAULT_WORD = "DISCIPLINE"
GRADE_DEFAULT = {
    "teal": 1.0,
    "warm_skin": 1.0,
    "exposure": 0.0,
    "contrast": 1.0,
    "desat": 0.12,
}
STEPS = [3, 3, 2, 3, 4, 3, 3, 2]
EDGE_SEQUENCE = ("left", None, "right", None)
FLASH_FRAMES = 3


def sanitize_word(value: Any) -> str:
    """Keep one short uppercase word for the red title word."""
    if not isinstance(value, str):
        return DEFAULT_WORD
    cleaned = re.sub(r"[^A-Za-z0-9' ]+", "", value).strip().upper()
    cleaned = re.sub(r"\s+", " ", cleaned)[:20].strip()
    return cleaned or DEFAULT_WORD


def _fallback_song_meta(duration: float) -> dict[str, Any]:
    period = 0.5
    count = int(duration / period) + 4
    beats = [round(index * period, 3) for index in range(count)]
    return {
        "duration_seconds": round(duration + 1.0, 3),
        "bpm": 120.0,
        "beats": beats,
        "downbeats": beats[::4],
    }


def _choose_song_start(meta: dict[str, Any], duration: float) -> float:
    song_duration = float(meta.get("duration_seconds") or 0.0)
    beats = [float(value) for value in (meta.get("beats") or [])]
    downbeats = [float(value) for value in (meta.get("downbeats") or [])]
    if not downbeats:
        downbeats = beats[::4] if beats else []
    need = duration + 0.2
    candidates = [
        beat
        for beat in downbeats
        if beat >= 0.0 and (song_duration <= 0.0 or beat + need <= song_duration)
    ]
    if not candidates:
        candidates = [
            beat
            for beat in beats
            if beat >= 0.0 and (song_duration <= 0.0 or beat + need <= song_duration)
        ]
    if candidates:
        return round(candidates[0], 3)
    if song_duration > 0.0:
        return round(max(0.0, song_duration - duration - 0.05), 3)
    return 0.0


def _relative_grid(meta: dict[str, Any], song_start: float, duration: float) -> list[float]:
    beats = sorted(float(value) for value in (meta.get("beats") or []))
    grid = [round(beat - song_start, 3) for beat in beats if beat >= song_start - 0.03]
    grid = [value for value in grid if -0.05 <= value <= duration + 0.5]
    if not grid or grid[0] > 0.06:
        grid.insert(0, 0.0)
    if grid[0] < -0.02:
        grid = [max(0.0, value) for value in grid]
    deduped: list[float] = []
    for value in grid:
        if not deduped or value - deduped[-1] > 0.05:
            deduped.append(round(max(0.0, value), 3))
    if deduped and deduped[0] > 0.0:
        deduped.insert(0, 0.0)
    return deduped


def _beat_period(meta: dict[str, Any], grid: list[float]) -> float:
    bpm = float(meta.get("bpm") or 0.0)
    if bpm > 0.0:
        return 60.0 / bpm
    if len(grid) >= 2:
        return grid[1] - grid[0]
    return 0.5


def _build_detailed_plan(
    duration: float,
    *,
    song_meta: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    source_duration: float | None = None,
) -> dict[str, Any]:
    options = options or {}
    meta = song_meta if song_meta and song_meta.get("beats") else _fallback_song_meta(duration)
    word = sanitize_word(options.get("word"))
    song_start = _choose_song_start(meta, duration)
    grid = _relative_grid(meta, song_start, duration)
    period = max(0.18, _beat_period(meta, grid))
    beat_step = 1 if period >= 0.4 else 2
    cut_step = period * beat_step

    total_frames = max(1, int(round(duration * FPS)))
    # Hook: first shot with the title band.
    hook_target = min(1.05, max(0.55, duration * 0.28))
    hook_candidates = [
        value
        for value in grid
        if 0.4 <= value <= min(1.45, duration - 0.55)
    ]
    if hook_candidates:
        hook_end = min(hook_candidates, key=lambda value: (abs(value - hook_target), value))
    else:
        hook_end = round(min(hook_target, max(0.3, duration - 0.4)), 3)
    if duration <= 1.1:
        hook_end = round(duration, 3)

    # Body cuts on every beat (or every second beat for fast songs).
    boundaries = [0.0, round(hook_end, 3)]
    if duration > 1.25:
        index = 1
        while True:
            cut = index * cut_step
            index += 1
            if cut <= boundaries[-1] + 0.2:
                continue
            if cut >= duration - 0.42:
                break
            boundaries.append(round(cut, 3))
    boundaries.append(round(duration, 3))
    # Final shot needs some frames: merge a tiny tail into the previous shot.
    if len(boundaries) >= 3 and boundaries[-1] - boundaries[-2] < 0.28:
        boundaries.pop(-2)
    boundaries = sorted({round(value, 3) for value in boundaries if value <= duration})
    if boundaries[-1] < duration:
        boundaries.append(round(duration, 3))

    available_source = max(
        0.0,
        float(source_duration if source_duration is not None else duration + 1.0) - 0.25,
    )
    fractions = [0.0, 0.55, 0.25, 0.8, 0.4, 0.65, 0.12, 0.9, 0.33, 0.72]
    shots: list[dict[str, Any]] = []
    devices: list[dict[str, Any]] = []
    shot_count = len(boundaries) - 1
    for index in range(shot_count):
        start = boundaries[index]
        end = boundaries[index + 1]
        length = round(end - start, 3)
        if length <= 0.02:
            continue
        is_hook = index == 0 and shot_count > 1
        is_final = index == shot_count - 1 and shot_count >= 3
        room = max(0.0, available_source - length)
        src = round(fractions[index % len(fractions)] * room, 3)
        shot: dict[str, Any] = {
            "at": round(start, 3),
            "end": round(end, 3),
            "duration": length,
            "src": src,
            "zoom": 1.08 if is_hook else 1.03,
            "zoom_to": 1.16 if is_hook else 1.09,
            "center": [0.5, 0.5],
            "speed": 1.0,
            "label": "hook" if is_hook else ("outro" if is_final else f"shot {index + 1}"),
        }
        edge = EDGE_SEQUENCE[index % len(EDGE_SEQUENCE)]
        if edge and not is_final:
            shot["edge"] = edge
        if index > 0 and (index % 2 == 1 or is_final) and not is_hook:
            shot["flash"] = FLASH_FRAMES
        shots.append(shot)

        length_frames = max(1, int(round(length * FPS)))
        if is_hook:
            title_at = max(0.1, min(0.5, round(start + min(0.18, length * 0.3), 3)))
            title_frames = int(round((end - title_at) * FPS)) - 2
            if title_frames >= 6:
                devices.append(
                    {"type": "title", "at": title_at, "frames": min(title_frames, length_frames)}
                )
        elif is_final:
            outro_frames = max(6, length_frames - 2)
            devices.append(
                {"type": "outro", "at": round(start + 0.04, 3), "frames": outro_frames}
            )
        else:
            seat = index - 1
            kind = seat % 5
            if kind == 0 and length_frames >= 8:
                devices.append(
                    {
                        "type": "flicker",
                        "at": round(start + 0.12, 3),
                        "frames": min(8, length_frames - 3),
                        "word": False,
                    }
                )
            elif kind == 1 and length_frames >= 9:
                devices.append(
                    {"type": "whip", "at": round(start, 3), "frames": 3, "dir": 1 if seat % 2 == 0 else -1}
                )
                devices.append(
                    {
                        "type": "diagonal",
                        "at": round(start + 0.14, 3),
                        "frames": min(9, length_frames - 4),
                        "dir": 1 if seat % 2 == 0 else -1,
                    }
                )
            elif kind == 2 and length_frames >= 7:
                devices.append(
                    {
                        "type": "panels",
                        "at": round(start + 0.1, 3),
                        "frames": min(7, length_frames - 2),
                    }
                )
            elif kind == 3 and length_frames >= 5:
                devices.append(
                    {"type": "border", "at": round(start, 3), "frames": 4}
                )
            elif kind == 4 and length_frames >= 8:
                devices.append(
                    {
                        "type": "vertical",
                        "at": round(start + 0.08, 3),
                        "frames": min(8, length_frames - 2),
                        "from": "right" if seat % 2 == 0 else "left",
                    }
                )
    # Only one flash start is useful in a short preview; drop flashes that are
    # too close together, as the kit does.
    last_flash = -99
    for shot in shots:
        if shot.get("flash"):
            start_frame = int(round(shot["at"] * FPS))
            if start_frame - last_flash < FLASH_FRAMES + 9:
                shot.pop("flash", None)
            else:
                last_flash = start_frame

    return {
        "style": STYLE_ID,
        "dur": round(duration, 3),
        "fps": FPS,
        "word": word,
        "word_color": WORD_COLOR,
        "bpm": round(float(meta.get("bpm") or 0.0), 2),
        "song_start": song_start,
        "beat_period": round(period, 4),
        "grid": grid,
        "grade": dict(GRADE_DEFAULT),
        "shots": shots,
        "devices": devices,
    }


def build_plan(
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
    **kwargs: Any,
) -> dict[str, Any]:
    """Lenient plan builder: music-only styles do not need transcript words."""
    del words, clip_start
    if duration <= 0.05:
        raise style_kit.StylePlanError("The video is too short for a Gym Edits preview.")
    song_meta = kwargs.get("song_meta")
    options = kwargs.get("options")
    source_duration = kwargs.get("source_duration")
    return _build_detailed_plan(
        duration,
        song_meta=song_meta if isinstance(song_meta, dict) else None,
        options=options if isinstance(options, dict) else None,
        source_duration=float(source_duration) if source_duration else None,
    )


# ---------------------------------------------------------------- render helpers
def _lut3(b: list[float], g: list[float], r: list[float]) -> np.ndarray:
    xs = (0, 8, 16, 24, 32, 48, 64, 96, 128, 168, 205, 235, 255)
    return np.stack(
        [np.interp(np.arange(256), xs, values) for values in (b, g, r)], 1
    ).round().clip(0, 255).astype(np.uint8)[None]


TEAL = _lut3(
    [1, 6, 16, 30, 44, 73, 98, 133, 162, 190, 218, 237, 246],
    [1, 7, 18, 33, 50, 82, 110, 147, 177, 208, 233, 247, 252],
    [0, 4, 11, 21, 32, 55, 77, 105, 125, 155, 181, 215, 235],
)
WARM = _lut3(
    [0, 4, 10, 18, 26, 38, 56, 85, 112, 148, 192, 226, 240],
    [0, 6, 15, 27, 42, 61, 80, 113, 147, 185, 217, 238, 245],
    [0, 5, 14, 23, 37, 61, 85, 121, 154, 196, 226, 244, 251],
)


def _tone_lut(exposure: float, contrast: float) -> np.ndarray:
    x = np.arange(256) / 255.0
    y = np.interp(
        x,
        [0, 4 / 255, 9 / 255, 16 / 255, 25 / 255, 40 / 255, 65 / 255, 100 / 255,
         150 / 255, 210 / 255, 240 / 255, 1],
        [2 / 255, 9 / 255, 16 / 255, 24 / 255, 33 / 255, 51 / 255, 87 / 255,
         133 / 255, 181 / 255, 223 / 255, 246 / 255, 1],
    )
    y = np.clip(y * (2 ** exposure), 0, 1)
    y = np.clip(0.5 + (y - 0.5) * contrast, 0, 1)
    return (y * 255).round().astype(np.uint8)


class _FrameRenderer:
    """Renders Gym Edits preview frames for one clip, song grid and canvas."""

    def __init__(
        self,
        *,
        width: int,
        height: int,
        plan: dict[str, Any],
        proxy_frames: list[np.ndarray],
        word_font: Path,
    ) -> None:
        self.W = int(width) // 2 * 2
        self.H = int(height) // 2 * 2
        self.plan = plan
        self.proxy_frames = proxy_frames
        self.word = str(plan.get("word") or DEFAULT_WORD).upper()
        self.word_bgr = self._hex_bgr(str(plan.get("word_color") or WORD_COLOR))

        yy, xx = np.mgrid[0 : self.H, 0 : self.W].astype(np.float32)
        nx, ny = (xx / self.W) * 2 - 1, (yy / self.H) * 2 - 1
        self.nx = nx
        self.ny = ny
        vig = np.clip(1 - 0.153 * (nx * nx + ny * ny) ** 1.35, 0, 1)
        self.vig8 = cv2.merge([vig] * 3)
        self.vig8 = (self.vig8 * 255).astype(np.uint8)
        self.tone_default = _tone_lut(
            float(plan.get("grade", {}).get("exposure", 0.0)),
            float(plan.get("grade", {}).get("contrast", 1.0)),
        )
        self.ew = max(2, int(self.W * 0.156))
        self.edge_u = np.linspace(0.78, 0, self.ew, dtype=np.float32) ** 2

        # Red word mask from the kit font.
        font = ImageFont.truetype(str(word_font), 600)
        canvas = Image.new("L", (600 * max(4, len(self.word)), 900))
        ImageDraw.Draw(canvas).text((20, 20), self.word, font=font, fill=255)
        bbox = canvas.getbbox()
        mask = np.array(canvas.crop(bbox)) if bbox else np.full((900, 600), 255, np.uint8)
        if mask.size == 0:
            mask = np.full((900, 600), 255, np.uint8)
        self.word_mask = mask
        self.word_w = int(self.W * (0.715 if self.W > self.H else 0.9))

        # B&W plate pool drawn from the user's own clip.
        pool: list[np.ndarray] = []
        for frames in proxy_frames:
            if not frames:
                continue
            pool.append(frames[0])
            pool.append(frames[len(frames) // 2])
            pool.append(frames[-1])
        if not pool:
            raise style_kit.StyleRenderError("Could not read frames from the clip.")
        self.pool = pool
        self.gray_pool = [cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) for frame in pool]
        self._plate_cache: dict[int, np.ndarray] = {}

        self.shots = []
        for shot in plan.get("shots", []):
            row = dict(shot)
            row["start_frame"] = int(round(float(row["at"]) * FPS))
            row["end_frame"] = max(
                row["start_frame"] + 1, int(round(float(row["end"]) * FPS))
            )
            self.shots.append(row)
        if not self.shots:
            raise style_kit.StyleRenderError("The Gym Edits plan has no shots.")
        self.total_frames = max(1, int(round(float(plan["dur"]) * FPS)))
        self.shots[-1]["end_frame"] = self.total_frames
        self.devices = []
        for device in plan.get("devices", []):
            row = dict(device)
            row["s"] = int(round(float(row["at"]) * FPS))
            row["n"] = int(row.get("frames", 6))
            self.devices.append(row)
        for index, device in enumerate(self.devices):
            device["_shift"] = index * 5
        # Shot frames are read lazily per shot and kept for flash look-back.
        self._shot_frames: dict[int, list[np.ndarray]] = {}
        self._base_cache: dict[tuple[int, int], np.ndarray] = {}

    @staticmethod
    def _hex_bgr(value: str) -> tuple[int, int, int]:
        hexc = value.lstrip("#")
        if len(hexc) != 6:
            hexc = WORD_COLOR.lstrip("#")
        return (int(hexc[4:6], 16), int(hexc[2:4], 16), int(hexc[0:2], 16))

    def set_shot_frames(self, index: int, frames: list[np.ndarray]) -> None:
        self._shot_frames[index] = frames

    def _shot_index(self, t: int) -> int:
        for index, shot in enumerate(self.shots):
            if shot["start_frame"] <= t < shot["end_frame"]:
                return index
        return len(self.shots) - 1

    def _mono(self, k: int) -> np.ndarray:
        cached = self._plate_cache.get(k)
        if cached is not None:
            return cached.copy()
        source = self.gray_pool[(k * 7) % len(self.gray_pool)]
        gh, gw = source.shape[:2]
        zoom = [1.28, 1.06, 1.48, 1.17, 1.37][k % 5]
        w, h = max(2, int(gw / zoom)), max(2, int(gh / zoom))
        x = int((gw - w) * [0.5, 0.75, 0.22][k % 3])
        y = int((gh - h) * 0.39)
        cropped = cv2.resize(source[y : y + h, x : x + w], (self.W, self.H))
        q = np.percentile(cropped[::9, ::9], [12, 52, 88])
        factor = [0.67, 1.74, 0.77, 1.58][k % 4]
        hi, lo = max(66, q[2]), min(38, q[0])
        if factor > 1.5:
            mid = max(lo + 4, q[1])
            lut = np.interp(
                np.arange(256),
                [0, lo + 1, mid, max(mid + 2, hi), 255],
                [2, 21, 128 if factor > 1.7 else 105, 219, 245],
            )
        else:
            lut = np.interp(
                np.arange(256), [0, lo + 1, hi, 255], [2, 8, min(222, 130 * factor), 245]
            )
        z8 = cv2.LUT(cropped, lut.astype(np.uint8))
        plate = cv2.merge([z8, z8, cv2.convertScaleAbs(z8, alpha=0.961)])
        if len(self._plate_cache) < 24:
            self._plate_cache[k] = plate
        return plate.copy()

    def _mono_at(self, t: int, s: int, shift: int = 0) -> np.ndarray:
        k, acc, x = 0, 0, t - s
        while acc + STEPS[k % len(STEPS)] <= x:
            acc += STEPS[k % len(STEPS)]
            k += 1
        return self._mono(k + shift)

    def _paint_word(self, img: np.ndarray, h: float, cy: float = 0.49) -> np.ndarray:
        height = int(max(4, min(h, self.H)))
        mask = cv2.resize(self.word_mask, (self.word_w, height), interpolation=cv2.INTER_AREA)
        x0 = (self.W - self.word_w) // 2
        y0 = int(self.H * cy - height / 2)
        ya, yb = max(0, y0), min(self.H, y0 + height)
        if yb <= ya:
            return img
        area = img[ya:yb, x0 : x0 + self.word_w]
        layer = np.empty_like(area)
        layer[:] = self.word_bgr
        alpha = (mask[ya - y0 : yb - y0].astype(np.float32) / 255.0)[..., None]
        area[:] = (layer.astype(np.float32) * alpha + area.astype(np.float32) * (1 - alpha)).astype(np.uint8)
        return img

    # ---- grading and shot processing
    def _grade(self, frame: np.ndarray, overrides: dict[str, Any] | None = None) -> np.ndarray:
        g = {**self.plan.get("grade", GRADE_DEFAULT), **(overrides or {})}
        teal, warm = float(g.get("teal", 1.0)), float(g.get("warm_skin", 1.0))
        a_ = cv2.LUT(frame, TEAL)
        if teal != 1.0:
            a_ = cv2.addWeighted(a_, teal, frame, 1 - teal, 0)
        small = cv2.resize(frame, (max(2, self.W // 4), max(2, self.H // 4)), interpolation=cv2.INTER_AREA).astype(np.float32)
        b, gg, r = cv2.split(small)
        key = np.clip((r - b - 5) * 0.045, 0, 1) * np.clip((r - 35) / 38, 0, 1) * warm
        key = cv2.resize(cv2.GaussianBlur(key, (9, 9), 2.1), (self.W, self.H))
        w_ = cv2.LUT(frame, WARM)
        a_ = cv2.blendLinear(w_, a_, key, 1 - key)
        a_ = cv2.convertScaleAbs(a_, alpha=1.0, beta=0.0)
        a_ = ((a_.astype(np.float32) * (self.vig8.astype(np.float32) / 255.0))).astype(np.uint8)
        a_ = cv2.LUT(a_, self.tone_default)
        d = float(g.get("desat", 0.12))
        if d > 0:
            gray = cv2.cvtColor(cv2.cvtColor(a_, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
            a_ = cv2.addWeighted(a_, 1 - d, gray, d, 0)
        return a_

    def _edge_blur(self, im: np.ndarray, side: str) -> np.ndarray:
        ew = min(self.ew, self.W // 2)
        if ew < 2:
            return im
        cut = im[:, :ew] if side == "left" else im[:, -ew:]
        u = np.linspace(0.78, 0, ew, dtype=np.float32) ** 2
        if side != "left":
            u = u[::-1]
        m = np.tile(u, (self.H, 1))
        soft = cv2.convertScaleAbs(
            cv2.resize(
                cv2.GaussianBlur(
                    cv2.resize(cut, (max(2, ew // 6), max(2, self.H // 6))), (0, 0), 4
                ),
                (ew, self.H),
            ),
            alpha=0.54,
        )
        blended = cv2.blendLinear(soft, cut, m, 1 - m).astype(np.uint8)
        cut[:] = blended
        return im

    def _zoom_frame(self, frame: np.ndarray, zoom: float) -> np.ndarray:
        if zoom <= 1.001:
            return frame
        h, w = frame.shape[:2]
        cw, ch = max(2, int(round(w / zoom))), max(2, int(round(h / zoom)))
        x0, y0 = (w - cw) // 2, (h - ch) // 2
        return cv2.resize(frame[y0 : y0 + ch, x0 : x0 + cw], (self.W, self.H), interpolation=cv2.INTER_LINEAR)

    def _flash(self, old: np.ndarray, incoming: np.ndarray, j: int, total: int) -> np.ndarray:
        gray = cv2.cvtColor(incoming, cv2.COLOR_BGR2GRAY).astype(np.float32)
        mask = np.clip((gray - 90.0) * 2.2, 0, 255).astype(np.uint8)
        mask = cv2.GaussianBlur(mask, (0, 0), 7)
        sil = mask.astype(np.float32)[..., None] / 255.0
        wave = 0.62 + 0.18 * (j / max(1, total))
        out = old.astype(np.float32) * (1 - wave) + 252.0 * wave
        out = out * (1 - sil) + 251.0 * sil
        return np.clip(out, 0, 255).astype(np.uint8)

    # ---- devices drawn over the footage (no person matte in the preview)
    def _device(self, out: np.ndarray, device: dict[str, Any], t: int) -> np.ndarray:
        s, n, kind = device["s"], device["n"], device["type"]
        u = (t - s + 0.5) / max(1, n)
        shift = int(device.get("_shift", 0))
        if kind == "title":
            plate = self._mono_at(t, s, shift)
            height = min(self.H, int(self.H * (u ** 0.60) * 1.245))
            word_h = np.interp(
                u, [0, 0.24, 0.89, 1], [0.199 * self.H, 0.251 * self.H, 0.503 * self.H, 0.503 * self.H]
            )
            self._paint_word(plate, float(word_h))
            top = max(0, (self.H - height) // 2)
            bottom = min(self.H, top + height)
            out[top:bottom] = plate[top:bottom]
        elif kind == "flicker":
            plate = self._mono_at(t, s, shift)
            if device.get("word"):
                self._paint_word(plate, 0.5 * self.H)
            out[:] = plate
        elif kind == "outro":
            plate = self._mono_at(t, s, shift + 7)
            height = max(0, int(round(self.H * (1 - u * 1.03))))
            out[:] = (4, 5, 3) if u < 0.73 else 0
            top = max(0, (self.H - height) // 2)
            bottom = min(self.H, top + height)
            if bottom > top:
                out[top:bottom] = plate[top:bottom]
        elif kind == "vertical":
            plate = self._mono_at(t, s, shift + 4)
            c = (1.05 - u * 1.1) if device.get("from", "right") == "right" else (u * 1.1 - 0.05)
            center_x = int(c * self.W)
            half = int(self.W * 0.1225)
            x0, x1 = max(0, center_x - half), min(self.W, center_x + half)
            if x1 > x0:
                out[:, x0:x1] = plate[:, x0:x1]
        elif kind == "diagonal":
            plate = self._mono_at(t, s, shift + 13)
            if device.get("pivot"):
                th = (u - 0.5) * 2.12
                band = np.abs(self.nx * math.cos(th) + self.ny * 0.56 * math.sin(th) - 0.12) < 0.31
            else:
                v = u if device.get("dir", 1) >= 0 else 1 - u
                band = np.abs(self.nx * 0.94 + self.ny - (v * 4.18 - 2.09)) < 0.32
            out[band] = plate[band]
        elif kind == "panels":
            plate = self._mono_at(t, s, shift + 8)
            width = int(self.W * 0.406 * (1 - (1 - min(1.0, u)) ** 1.4))
            if width > 0:
                out[:, :width] = plate[:, :width]
                out[:, -width:] = plate[:, -width:]
        elif kind == "whip":
            q = max(0, t - s)
            direction = 1 if device.get("dir", 1) >= 0 else -1
            off = [0.091, 0.05, 0.019, 0.005, 0.0, 0.0][min(q, 5)] * self.W * direction
            kx = int([0.091, 0.044, 0.017, 0.006, 0.002, 0.001][min(q, 5)] * self.W) | 1
            warp = np.float32([[1, 0, off], [0, 1, 0]])
            shifted = cv2.warpAffine(out, warp, (self.W, self.H), borderMode=cv2.BORDER_REFLECT)
            out[:] = cv2.blur(shifted, (max(1, kx), 3))
        elif kind == "border":
            z = 1 + 0.04 * (1 - u)
            matrix = cv2.getRotationMatrix2D((self.W / 2, self.H / 2), 0, z)
            warped = cv2.warpAffine(out, matrix, (self.W, self.H), borderMode=cv2.BORDER_REFLECT)
            border = max(2, int(self.H * 0.045 * (1 - u * 0.6)))
            warped[:border] = 245
            warped[-border:] = 245
            warped[:, :border] = 245
            warped[:, -border:] = 245
            out[:] = warped
        elif kind == "focus":
            q = max(0, t - s)
            sigma = [6, 3, 1.5, 0.8][min(q, 3)] * self.W / 1920
            out[:] = cv2.GaussianBlur(out, (0, 0), max(0.3, sigma))
        return out

    def render_frame(self, t: int) -> np.ndarray:
        index = self._shot_index(t)
        shot = self.shots[index]
        start = shot["start_frame"]
        j = t - start
        flash = int(shot.get("flash", 0))
        if index > 0 and flash and j < flash:
            prev = self.shots[index - 1]
            prev_frames = self._shot_frames.get(index - 1) or self.proxy_frames[0]
            prev_local = j + (prev["end_frame"] - prev["start_frame"])
            old_raw = prev_frames[min(prev_local, len(prev_frames) - 1)]
            old = self._grade(self._zoom_frame(old_raw, float(prev.get("zoom_to", 1.0))))
            incoming_frames = self._shot_frames.get(index) or self.proxy_frames[0]
            incoming = incoming_frames[min(j, len(incoming_frames) - 1)]
            return self._flash(old, incoming, j, flash)

        frames = self._shot_frames.get(index) or self.proxy_frames[0]
        raw = frames[min(j, len(frames) - 1)]
        length_frames = max(1, shot["end_frame"] - start)
        u = min(1.0, max(0.0, j / max(1, length_frames - 1)))
        zoom = float(shot.get("zoom", 1.0)) + (
            float(shot.get("zoom_to", shot.get("zoom", 1.0))) - float(shot.get("zoom", 1.0))
        ) * u
        out = self._zoom_frame(raw, zoom)
        out = self._grade(out, shot.get("grade"))
        edge = shot.get("edge")
        if edge in ("left", "right"):
            out = self._edge_blur(out, edge)
        active = [d for d in self.devices if d["s"] <= t < d["s"] + d["n"]]
        for device in active:
            if device["type"] in ("title", "flicker", "outro", "vertical", "diagonal", "panels"):
                out = self._device(out, device, t)
        for device in active:
            if device["type"] in ("whip", "border", "focus"):
                out = self._device(out, device, t)
        return out


def _read_shot_frames(
    proxy: Path,
    *,
    start_seconds: float,
    count: int,
    width: int,
    height: int,
    ffmpeg_binary: str,
) -> list[np.ndarray]:
    command = [
        ffmpeg_binary,
        "-v",
        "error",
        "-ss",
        f"{max(0.0, start_seconds):.3f}",
        "-i",
        str(proxy),
        "-frames:v",
        str(max(1, count)),
        "-an",
        "-vf",
        f"scale={width}:{height}:flags=area",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "pipe:1",
    ]
    result = subprocess.run(command, capture_output=True, timeout=120, check=False)
    frame_bytes = width * height * 3
    data = result.stdout
    frames: list[np.ndarray] = []
    for index in range(max(1, count)):
        chunk = data[index * frame_bytes : (index + 1) * frame_bytes]
        if len(chunk) < frame_bytes:
            break
        frames.append(np.frombuffer(chunk, dtype=np.uint8).reshape(height, width, 3).copy())
    if not frames:
        raise style_kit.StyleRenderError(
            "Could not read frames from the clip for Gym Edits."
        )
    while len(frames) < count:
        frames.append(frames[-1].copy())
    return frames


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
        timeout=180,
        check=False,
    )
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        raise style_kit.StyleRenderError(
            "Could not add the song to the Gym Edits preview: "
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
    music_path: Path | None = None,
    song_meta: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    """Render a 4 s Gym Edits preview from the clip and the user's song."""
    del words, has_audio, start_seconds
    if not music_path or not Path(music_path).is_file():
        raise style_kit.StyleRenderError(
            "Gym Edits needs a song you own. Add a song before rendering this style."
        )
    if duration <= 0.1:
        raise style_kit.StylePlanError("The video is too short for a Gym Edits preview.")

    def report(value: int) -> None:
        if progress_callback is not None:
            progress_callback(value)

    report(10)
    music_path = Path(music_path)
    meta = song_meta if song_meta and song_meta.get("beats") else None
    if meta is None:
        try:
            meta = audio_beats.analyze_song(
                music_path, ffmpeg_binary=settings.ffmpeg_binary
            )
        except audio_beats.BeatAnalysisError as exc:
            raise style_kit.StyleRenderError(str(exc)) from exc

    try:
        source_info = media.probe_video(source, ffprobe_binary=settings.ffprobe_binary)
    except media.MediaError as exc:
        raise style_kit.StyleRenderError(str(exc)) from exc
    source_duration = float(source_info.get("duration_seconds") or duration)

    W = max(2, int(width) // 2 * 2)
    H = max(2, int(height) // 2 * 2)
    plan = _build_detailed_plan(
        duration, song_meta=meta, options=options, source_duration=source_duration
    )
    song_start = float(plan.get("song_start") or 0.0)
    frames_total = max(1, int(round(duration * FPS)))

    with tempfile.TemporaryDirectory(prefix="ce_gym_edits_") as tmp:
        tmpdir = Path(tmp)
        fonts_dir = tmpdir / "fonts"
        try:
            style_kit.extract_kit_zip(
                settings,
                "gym-edits",
                "gym-edits-skill.zip",
                "gym-edits/assets/fonts",
                fonts_dir,
            )
        except style_kit.StyleRenderError:
            raise
        word_font = fonts_dir / "Anton-Regular.ttf"
        if not word_font.is_file():
            raise style_kit.StyleRenderError(
                "The Gym Edits kit font Anton-Regular.ttf is missing."
            )

        proxy = tmpdir / "proxy.mp4"
        proxy_duration = min(source_duration, duration + 2.0)
        style_kit.prepare_talk_video(
            source,
            proxy,
            start_seconds=0.0,
            duration=max(0.2, proxy_duration),
            width=W,
            height=H,
            ffmpeg_binary=settings.ffmpeg_binary,
            error_prefix="Gym Edits",
        )
        report(25)

        # Read a shot's base frames only while it is on screen (keeps long edits small).
        shot_windows: list[tuple[float, int]] = []
        for shot in plan["shots"]:
            start_frame = int(round(float(shot["at"]) * FPS))
            end_frame = int(round(float(shot["end"]) * FPS))
            length_frames = max(1, end_frame - start_frame)
            src = float(shot.get("src") or 0.0)
            src = min(src, max(0.0, proxy_duration - length_frames / FPS - 0.1))
            shot_windows.append((src, length_frames + FLASH_FRAMES + 2))

        # Small plate pool drawn from the start, middle and end of the clip.
        plate_frames: list[np.ndarray] = []
        for at in (
            0.0,
            max(0.0, proxy_duration / 2.0 - 0.05),
            max(0.0, proxy_duration - 0.2),
        ):
            plate_frames.extend(
                _read_shot_frames(
                    proxy,
                    start_seconds=at,
                    count=1,
                    width=W,
                    height=H,
                    ffmpeg_binary=settings.ffmpeg_binary,
                )
            )
        renderer = _FrameRenderer(
            width=W,
            height=H,
            plan=plan,
            proxy_frames=[plate_frames],
            word_font=word_font,
        )
        cached_frames: dict[int, list[np.ndarray]] = {}

        def ensure_frames(index: int) -> None:
            if index < 0 or index >= len(shot_windows):
                return
            wanted = {index}
            if index > 0:
                wanted.add(index - 1)
            for old in list(cached_frames):
                if old not in wanted:
                    cached_frames.pop(old, None)
            for needed in sorted(wanted):
                if needed in cached_frames:
                    continue
                src, count = shot_windows[needed]
                frames = _read_shot_frames(
                    proxy,
                    start_seconds=src,
                    count=count,
                    width=W,
                    height=H,
                    ffmpeg_binary=settings.ffmpeg_binary,
                )
                cached_frames[needed] = frames
                renderer.set_shot_frames(needed, frames)

        report(45)

        picture = tmpdir / "picture.mp4"
        encoder = subprocess.Popen(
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
                f"{W}x{H}",
                "-r",
                str(FPS),
                "-i",
                "pipe:0",
                "-vf",
                "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-colorspace",
                "bt709",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
                "-movflags",
                "+faststart",
                str(picture),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            assert encoder.stdin is not None
            for t in range(frames_total):
                ensure_frames(renderer._shot_index(t))
                frame = renderer.render_frame(t)
                encoder.stdin.write(np.ascontiguousarray(frame).tobytes())
                if t % 30 == 0:
                    report(45 + int(35 * t / max(1, frames_total)))
            encoder.stdin.close()
        except BrokenPipeError:
            pass
        finally:
            if encoder.stdin and not encoder.stdin.closed:
                encoder.stdin.close()
        if encoder.wait() != 0 or not picture.is_file() or picture.stat().st_size == 0:
            detail = (encoder.stderr.read() if encoder.stderr else b"").decode(errors="replace")[-240:]
            raise style_kit.StyleRenderError(
                f"FFmpeg could not encode the Gym Edits preview: {detail.strip()}"
            )
        report(88)

        final = tmpdir / "gym-edits.mp4"
        _mux_song(
            picture,
            music_path,
            final,
            song_start=song_start,
            duration=duration,
            ffmpeg_binary=settings.ffmpeg_binary,
        )
        report(95)
        return style_kit.probe_and_store(final, output, plan, settings)
