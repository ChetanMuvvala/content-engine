"""Cortex style engine.

Cortex is a Python (numpy / OpenCV / PIL) talking-head style: the frame shrinks
into a black-and-white halftone card over a green halftone copy of itself, the
forehead cracks open, a brain and green halftone objects grow out of it under a
mint neon keyword, then the card grows back to the full-colour speaker with
condensed white captions.

This module ports the kit renderer's mechanics from
``style-kit/cortex/cortex-skill.zip`` (scripts/cortex.py, reference/style.md)
into the backend. Fonts, brain art and green objects come straight from the kit
zip at render time; the plan is deterministic from transcript word timestamps.
"""

from __future__ import annotations

import functools
import math
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from app.core.config import Settings
from app.services import style_kit

STYLE_ID = "cortex"
FPS = 30
DW, DH = 540, 960  # design canvas (9:16 preview, exactly half of 1080x1920)
S2 = 0.5

# Card geometry as fractions of the design frame (from the kit's 1080x1920 card).
CARD_X0 = 116 / 1080 * DW
CARD_Y0 = 447 / 1920 * DH
CARD_X1 = 964 / 1080 * DW
CARD_Y1 = 1332 / 1920 * DH
CARD_EYE_X = 0.5 * DW
CARD_EYE_Y = 818 / 1920 * DH
CARD_FACE_W = 355 / 1080 * DW

OBJECT_NAMES = ["bulb", "cine", "tv", "reel", "watch_face", "gramo"]

GREEN_BGR = (148, 229, 18)  # PIL colour for mint core #12e594 (RGB)
NEON_BGR = np.array([111, 196, 0], np.float32)  # glow #00c46f in BGR
CAPTION_Y = 0.64  # share of the frame height for condensed captions

TEETH = np.random.default_rng(5).uniform(0.75, 1.25, 16)


# --------------------------------------------------------------------------- helpers
def _hexc(value: str) -> np.ndarray:
    value = value.lstrip("#")
    return np.array(
        [int(value[4:6], 16), int(value[2:4], 16), int(value[0:2], 16)], np.float32
    )


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _lin(t: float, a: float, b: float) -> float:
    return _clamp((t - a) / (b - a)) if b > a else float(t >= a)


def _eo(x: float) -> float:
    return 1 - (1 - x) ** 3


def _ei(x: float) -> float:
    return x**3


def _eio(x: float) -> float:
    return 4 * x**3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def _eback(x: float, s: float = 1.9) -> float:
    x = x - 1
    return 1 + (s + 1) * x**3 + s * x**2


def _over(dst: np.ndarray, src: np.ndarray, a: np.ndarray) -> np.ndarray:
    return dst * (1 - a[..., None]) + src * a[..., None]


# --------------------------------------------------------------------------- sprites and looks
@functools.lru_cache(maxsize=16)
def _field(h: int, w: int, pitch: int, ang: int = 45) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    u = (xx * c + yy * s) / pitch
    v = (-xx * s + yy * c) / pitch
    du = u - np.round(u)
    dv = v - np.round(v)
    return np.sqrt(du * du + dv * dv)


def _halftone(img: np.ndarray, pitch: int = 5, strength: float = 0.55) -> np.ndarray:
    """Round dots on a 45 degree grid, larger in the darks."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY)
    lum = gray.astype(np.float32) / 255.0
    r = np.sqrt(np.clip(1 - lum, 0, 1)) * 0.62
    m = np.clip((r - _field(h, w, max(2, int(pitch)))) / 0.09 + 0.5, 0, 1)
    return img.astype(np.float32) * (1 - strength * m[..., None])


def _bw(img: np.ndarray, tint: tuple[float, float, float] = (0.93, 1.0, 0.95)) -> np.ndarray:
    g = cv2.cvtColor(np.clip(img, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY)
    g = g.astype(np.float32) / 255.0
    g = np.clip((g - 0.06) / 0.86, 0, 1)
    g = g * g * (3 - 2 * g) * 0.55 + g * 0.45
    return np.dstack([g * 255 * tint[0], g * 255 * tint[1], g * 255 * tint[2]])


def _rgbsplit(img: np.ndarray, d: int) -> np.ndarray:
    if d == 0:
        return img
    out = img.copy()
    out[:, :, 2] = np.roll(img[:, :, 2], d, 1)
    out[:, :, 0] = np.roll(img[:, :, 0], -d, 1)
    return out


def _ramp(lum: np.ndarray, stops: list[str]) -> np.ndarray:
    xs = np.linspace(0, 1, len(stops))
    cols = np.stack([_hexc(stop) for stop in stops])
    out = np.zeros(lum.shape + (3,), np.float32)
    for channel in range(3):
        out[..., channel] = np.interp(lum, xs, cols[:, channel])
    return out


@functools.lru_cache(maxsize=4)
def _rr_mask(w: int, h: int, r: int) -> np.ndarray:
    w, h, r = max(1, w), max(1, h), max(0, min(r, w // 2, h // 2))
    m = np.zeros((h * 2, w * 2), np.uint8)
    if r > 0:
        cv2.rectangle(m, (r * 2, 0), (w * 2 - r * 2, h * 2), 255, -1)
        cv2.rectangle(m, (0, r * 2), (w * 2, h * 2 - r * 2), 255, -1)
        for cx, cy in [
            (r * 2, r * 2),
            (w * 2 - r * 2, r * 2),
            (r * 2, h * 2 - r * 2),
            (w * 2 - r * 2, h * 2 - r * 2),
        ]:
            cv2.circle(m, (cx, cy), r * 2, 255, -1)
    else:
        cv2.rectangle(m, (0, 0), (w * 2, h * 2), 255, -1)
    return cv2.resize(m, (w, h), interpolation=cv2.INTER_AREA).astype(np.float32) / 255


def _load_rgba(path: Path) -> np.ndarray | None:
    if not path.is_file():
        return None
    data = np.fromfile(str(path), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    elif img.shape[2] == 3:
        img = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])
    alpha = img[:, :, 3]
    ys, xs = np.where(alpha > 8)
    if len(ys):
        img = img[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    return img


def _lum(img: np.ndarray, lo: float = 2, hi: float = 98) -> np.ndarray:
    gray = cv2.cvtColor(np.clip(img[:, :, :3], 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY)
    gray = gray.astype(np.float32)
    a, b = np.percentile(gray, [lo, hi])
    return np.clip((gray - a) / max(1.0, b - a), 0, 1)


def _fit_h(img: np.ndarray, h: int) -> np.ndarray:
    w = max(1, int(round(img.shape[1] * h / max(1, img.shape[0]))))
    return cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA)


def _prepare_brain(path: Path) -> tuple[np.ndarray, np.ndarray] | None:
    raw = _load_rgba(path)
    if raw is None:
        return None
    raw = raw[: int(raw.shape[0] * 0.60)]
    raw = cv2.resize(raw, (310, max(1, int(raw.shape[0] * 310 / max(1, raw.shape[1])))), interpolation=cv2.INTER_AREA)
    lum = _lum(raw, 1, 99)
    clahe = cv2.createCLAHE(2.0, (4, 4)).apply((lum * 255).astype(np.uint8))
    lum = clahe.astype(np.float32) / 255.0
    rgb = _ramp(lum, ["#3a1511", "#7a3b31", "#b8705f", "#e6a896"])
    rgb = _halftone(rgb, 4, 0.55)
    return rgb.astype(np.float32), (raw[:, :, 3].astype(np.float32) / 255.0)


def _prepare_object(path: Path) -> tuple[np.ndarray, np.ndarray] | None:
    raw = _load_rgba(path)
    if raw is None:
        return None
    raw = _fit_h(raw, int(420 * S2))
    lum = _lum(raw, 2, 98)
    rgb = _ramp(lum, ["#0c2412", "#2f6a3a", "#6fb27a", "#d6ffc0"])
    rgb = _halftone(rgb, 3, 0.62)
    return rgb.astype(np.float32), (raw[:, :, 3].astype(np.float32) / 255.0)


def _green_bg(frame_out: np.ndarray) -> np.ndarray:
    small = cv2.resize(frame_out, (DW // 4, DH // 4), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), 4)
    gray = cv2.cvtColor(np.clip(small, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY)
    lum = gray.astype(np.float32) / 255.0
    g = _ramp(lum, ["#10261a", "#2f5a3d", "#5f8c6b", "#a9cdb0"])
    g = cv2.resize(g, (DW, DH), interpolation=cv2.INTER_LINEAR)
    grad = np.linspace(1.08, 0.72, DH, dtype=np.float32)[:, None, None]
    return _halftone(g * grad, 5, 0.22)


# --------------------------------------------------------------------------- geometry
def _zig_pts(xl: float, xr: float, yc: float, amp: float, n: int = 4, tilt: float = -0.06) -> np.ndarray:
    xs = np.linspace(xl, xr, 2 * n + 1)
    ys = [
        yc
        + (x - (xl + xr) / 2) * tilt
        + (amp * TEETH[i % 16] if i % 2 else -amp * TEETH[i % 16] * 0.6)
        for i, x in enumerate(xs)
    ]
    return np.stack([xs, ys], 1).astype(np.float32)


def _below_mask(pts: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    h, w = shape
    poly = np.vstack(
        [
            pts,
            [
                [pts[-1][0] + 400, pts[-1][1]],
                [pts[-1][0] + 400, h + 10],
                [pts[0][0] - 400, h + 10],
                [pts[0][0] - 400, pts[0][1]],
            ],
        ]
    ).astype(np.int32)
    m = np.zeros((h, w), np.uint8)
    cv2.fillPoly(m, [poly], 255, cv2.LINE_AA)
    return m.astype(np.float32) / 255


def _paste_full(
    dst: np.ndarray,
    rgb: np.ndarray,
    alpha: np.ndarray,
    cx: float,
    cy: float,
    scale: float,
    rot: float = 0.0,
    *,
    extra_mask: np.ndarray | None = None,
    opacity: float = 1.0,
    glow: np.ndarray | None = None,
    glow_amt: float = 0.0,
    bright: float = 1.0,
) -> np.ndarray:
    if scale <= 0.01 or opacity <= 0 or alpha.size == 0:
        return dst
    h, w = alpha.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), rot, scale)
    matrix[0, 2] += cx - w / 2
    matrix[1, 2] += cy - h / 2
    aa = cv2.warpAffine(alpha, matrix, (DW, DH), flags=cv2.INTER_LINEAR) * opacity
    cc = cv2.warpAffine(rgb, matrix, (DW, DH), flags=cv2.INTER_LINEAR) * bright
    if extra_mask is not None:
        aa = aa * extra_mask
    if glow is not None and glow_amt > 0:
        g = cv2.GaussianBlur(aa, (0, 0), 12 * max(scale, 0.3)) * glow_amt
        dst = dst + g[..., None] * glow[None, None, :]
    return dst * (1 - aa[..., None]) + cc * aa[..., None]


# --------------------------------------------------------------------------- text
class _Fonts:
    def __init__(self, folder: Path) -> None:
        self.mont = folder / "Montserrat.ttf"
        self.bold = folder / "BarlowCondensed-Bold.ttf"
        self.semi = folder / "BarlowCondensed-SemiBold.ttf"

    @functools.lru_cache(maxsize=64)  # type: ignore[misc]
    def get(self, path_key: str, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
        path = getattr(self, path_key)
        f = ImageFont.truetype(str(path), int(max(8, size)))
        if weight:
            try:
                f.set_variation_by_axes([weight])
            except Exception:  # noqa: BLE001 - static font fallback
                pass
        return f


def _neon_text(
    dst: np.ndarray,
    fonts: _Fonts,
    text: str,
    small: str,
    t: float,
    t0: float,
    x: float,
    y: float,
    opacity: float = 1.0,
) -> np.ndarray:
    """Mint neon keyword typed in with a glow, optional small white lead word."""
    if opacity <= 0 or not text:
        return dst
    big_size = int(0.085 * DH)
    big = fonts.get("mont", big_size, 700)
    width = big.getlength(text)
    if width > 0.72 * DW:
        big_size = max(18, int(big_size * 0.72 * DW / width))
        big = fonts.get("mont", big_size, 700)
        width = big.getlength(text)
    duration = min(0.32, 0.045 * len(text) + 0.06)
    small_size = int(0.045 * DH)
    small_font = fonts.get("mont", small_size, 400)
    layer = Image.new("RGBA", (DW, DH), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    if small:
        s_width = small_font.getlength(small)
        sy = y - big_size * 0.72
        sx = x - s_width / 2
        for ci, ch in enumerate(small):
            tc = t0 + duration * ci / max(1, len(small)) * 0.8
            if t < tc:
                break
            alpha = int(255 * _clamp((t - tc) / 0.07))
            draw.text((sx, sy), ch, font=small_font, fill=(255, 255, 255, alpha), anchor="ls")
            sx += small_font.getlength(ch)
    cursor = x - width / 2
    for ci, ch in enumerate(text):
        tc = t0 + duration * ci / max(1, len(text))
        if t >= tc:
            alpha = int(255 * _clamp((t - tc) / 0.07))
            flash = _clamp(1 - (t - tc) / 0.12)
            col = tuple(int(c + (255 - c) * flash * 0.7) for c in GREEN_BGR)
            dy = 0.055 * big_size * math.sin(ci * 1.15 + len(text))
            draw.text((cursor, y + dy), ch, font=big, fill=col + (alpha,), anchor="ls")
        cursor += big.getlength(ch)
    arr = np.array(layer).astype(np.float32)
    alpha = arr[:, :, 3] / 255.0 * opacity
    if not np.any(alpha > 0):
        return dst
    rgb = arr[:, :, [2, 1, 0]]
    sigma = max(2.0, big_size * 0.14)
    glow_alpha = cv2.GaussianBlur(alpha, (0, 0), sigma) * 1.15 + cv2.GaussianBlur(alpha, (0, 0), sigma * 3) * 0.6
    dst = dst + glow_alpha[..., None] * NEON_BGR[None, None, :]
    return dst * (1 - alpha[..., None]) + rgb * alpha[..., None]


def _caption(
    dst: np.ndarray,
    fonts: _Fonts,
    words: list[tuple[str, str]],
    t: float,
    t0: float,
    y: float,
) -> np.ndarray:
    """One chunk of condensed white words (s / m / b) that pops in."""
    p = _eo(_lin(t, t0, t0 + 0.1))
    if p <= 0:
        return dst
    sizes = {"s": (0.030, 600), "m": (0.040, 700), "b": (0.050, 700)}
    font_list: list[ImageFont.FreeTypeFont] = []
    widths: list[float] = []
    for _, style in words:
        base, weight = sizes.get(style, sizes["m"])
        f = fonts.get("semi" if style == "s" else "bold", int(DH * base), weight)
        font_list.append(f)
    widths = [f.getlength(word) for (word, _), f in zip(words, font_list)]
    spacing = 0.024 * DH
    total = sum(widths) + spacing * (len(words) - 1)
    condense = min(1.0, 0.86 * DW / max(total, 1))
    layer = Image.new("RGBA", (DW, DH), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cursor = 0.0
    # draw on a temporary wide strip, then center it
    strip_w = int(total + 80)
    strip = Image.new("RGBA", (strip_w, int(DH * 0.22)), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(strip)
    baseline = int(strip.height * 0.72)
    xx = 40.0
    for (word, _), f, w in zip(words, font_list, widths):
        sdraw.text((xx, baseline), word, font=f, fill=(255, 255, 255, 255), anchor="ls")
        xx += w + spacing
    pop = (0.9 + 0.1 * p) * condense
    strip = strip.resize(
        (max(1, int(strip.width * pop)), max(1, int(strip.height * pop))),
        Image.BICUBIC,
    )
    ox = int(DW / 2 - strip.width / 2)
    oy = int(y - baseline * pop)
    layer.alpha_composite(strip, (max(0, ox), max(0, oy)))
    arr = np.array(layer).astype(np.float32)
    a = arr[:, :, 3] / 255.0 * p
    shadow = np.zeros_like(a)
    blurred = cv2.GaussianBlur(a, (0, 0), 4) * 0.55 * p
    shadow[4:] = blurred[:-4]
    dst = dst * (1 - shadow[..., None])
    return dst * (1 - a[..., None]) + arr[:, :, [2, 1, 0]] * a[..., None]


# --------------------------------------------------------------------------- transitions
def _glitch(img: np.ndarray, t: float, amt: float, seed: int = 0, mono: bool = False) -> np.ndarray:
    rng = np.random.default_rng(int(t * FPS) * 31 + seed)
    out = img.copy()
    for _ in range(int(5 + 16 * amt)):
        y = int(rng.integers(0, DH))
        h = int(rng.integers(4, max(5, int(16 + 85 * amt))))
        dx = int(rng.normal(0, 25 * amt + 4))
        out[y : y + h] = np.roll(img[y : y + h], dx, 1)
        if not mono and rng.random() < 0.3:
            out[y : y + h, :, int(rng.integers(0, 3))] *= 0.4
    for _ in range(int(3 * amt + 1)):
        x = int(rng.integers(0, max(1, DW - 110)))
        y = int(rng.integers(0, max(1, DH - 80)))
        w = int(rng.integers(60, 260))
        h = int(rng.integers(15, 80))
        blk = out[y : y + h, x : x + w]
        if blk.size:
            sm = cv2.resize(blk, (max(1, w // 26), max(1, h // 26)), interpolation=cv2.INTER_AREA)
            out[y : y + h, x : x + w] = cv2.resize(sm, (blk.shape[1], blk.shape[0]), interpolation=cv2.INTER_NEAREST)
    for _ in range(int(2 * amt)):
        y = int(rng.integers(0, max(1, DH - 30)))
        h = int(rng.integers(5, 30))
        x = int(rng.integers(50, max(51, DW - 50)))
        out[y : y + h, x:] = out[y : y + h, x : x + 1]
    return _rgbsplit(out, int(2 + 3 * amt) if mono else int(4 + 10 * amt))


# --------------------------------------------------------------------------- plan
def _split_time(words: list[dict[str, Any]], duration: float) -> float:
    if duration < 2.0:
        return 0.0
    if duration >= 3.4:
        target = 2.7
        lower = 2.4
        upper = min(3.1, duration - 0.8)
    else:
        target = duration * 0.6
        lower = max(1.2, duration * 0.5)
        upper = duration - 0.6
    if upper < lower:
        upper = lower
    split = style_kit.snap_to_word(words, target, lower=lower, upper=upper)
    return float(min(max(split, 1.2), duration - 0.5))


def _caption_chunks(
    words: list[dict[str, Any]],
    split: float,
    duration: float,
    *,
    reused: bool,
) -> list[list[Any]]:
    if not words:
        return []
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for word in words:
        if current and (len(current) >= 3 or word["start"] - current[0]["start"] > 1.1):
            chunks.append(current)
            current = []
        current.append(word)
    if current:
        chunks.append(current)
    entries: list[list[Any]] = []
    for index, chunk in enumerate(chunks):
        first_start = chunk[0]["start"]
        on = split if reused else max(split, first_start)
        if index + 1 < len(chunks):
            next_on = chunks[index + 1][0]["start"]
            off = max(on + 0.2, min(duration, next_on))
        else:
            off = duration
        if reused:
            spacing = max(0.18, min(0.4, (duration - split) / max(1, len(chunk) + 1)))
            on = min(duration - 0.15, split + 0.05 + index * len(chunk) * spacing)
            off = min(duration, on + max(0.45, len(chunk) * spacing + 0.25))
        if off <= on + 0.02:
            off = min(duration, on + 0.25)
        keyword_index = style_kit.pick_keyword(chunk)
        styled: list[list[str]] = []
        for word_index, word in enumerate(chunk):
            text = re.sub(r"[.,?!;:]+$", "", word["text"])
            if not text:
                continue
            if word_index == keyword_index:
                style = "b"
            elif word["token"] not in style_kit.STOPWORDS and len(word["token"]) >= 4:
                style = "m"
            else:
                style = "s"
            styled.append([text, style])
        if styled:
            entries.append([round(on, 3), round(off, 3), styled])
    return entries


def build_plan(
    words: Iterable[dict[str, Any]],
    duration: float,
    *,
    clip_start: float = 0.0,
    full: bool = False,
) -> dict[str, Any]:
    """Build the deterministic Cortex plan for a clip of ``duration`` seconds."""
    del full
    if duration <= 0.2:
        raise style_kit.StylePlanError("The video is too short for a Cortex preview.")
    cleaned = style_kit.clean_words(words, clip_start=clip_start, duration=duration)
    if not cleaned:
        raise style_kit.StylePlanError(
            "This clip has no transcript words in the preview range. "
            "Wait for transcription to finish, then try again."
        )

    split = _split_time(cleaned, duration)
    open_words = [word for word in cleaned if word["start"] < split] if split else []
    keyword_pool = open_words or cleaned
    keyword_index = style_kit.pick_keyword(keyword_pool)
    keyword_word = keyword_pool[keyword_index]
    keyword = re.sub(r"[^A-Za-z0-9$'&]", "", keyword_word["text"]).upper()
    keyword = keyword[:14] if keyword else "IDEAS"
    if not keyword:
        keyword = "IDEAS"
    small = ""
    if keyword_index > 0:
        small = re.sub(r"[^A-Za-z0-9'\-]", "", keyword_pool[keyword_index - 1]["text"]).lower()

    fades = max(0.2, split - 0.55)
    t_neon = max(0.25, min(keyword_word["start"], split - 0.9)) if split else 0.0
    t_neon = min(t_neon, max(0.25, fades - 0.2))

    offset = sum(ord(ch) for ch in keyword) % 3
    objects = [OBJECT_NAMES[(offset + i) % len(OBJECT_NAMES)] for i in range(3)]

    talk_words = [word for word in cleaned if word["start"] >= split] if split else cleaned
    reused = False
    if split and not talk_words:
        talk_words = cleaned[-3:]
        reused = True
    captions = _caption_chunks(talk_words, split, duration, reused=reused)

    glitches: list[list[Any]] = []
    if split:
        if split >= 1.2:
            glitches.append([0.68, 0.88, 0.9, True])
        glitches.append(
            [round(max(0.0, split - 0.07), 3), round(min(duration, split + 0.07), 3), 0.9, False]
        )

    scenes: list[dict[str, Any]] = []
    if split:
        scenes.append(
            {
                "id": "open",
                "type": "open",
                "t0": 0.0,
                "t1": round(split, 3),
                "word": keyword,
                "crack": 0.42,
                "objects": objects,
            }
        )
    scenes.append(
        {
            "id": "talk",
            "type": "face",
            "t0": round(split, 3),
            "t1": round(duration, 3),
        }
    )

    return {
        "style": STYLE_ID,
        "dur": round(duration, 3),
        "word": keyword,
        "scenes": scenes,
        "neon": (
            {
                "t0": round(t_neon, 3),
                "t1": round(split, 3),
                "text": keyword,
                "small": small,
            }
            if split
            else None
        ),
        "captions": captions,
        "caption_y": CAPTION_Y,
        "objects": objects,
        "glitches": glitches,
    }


# --------------------------------------------------------------------------- frame renderer
class _FaceFinder:
    def __init__(self, model_path: Path) -> None:
        self.detector: Any | None = None
        if model_path.is_file():
            try:
                self.detector = cv2.FaceDetectorYN.create(
                    str(model_path), "", (DW, DH), 0.6, 0.3, 5000
                )
            except Exception:  # noqa: BLE001 - optional face hints
                self.detector = None
        self.history: list[tuple[float, float, float, float, float]] = []

    def _fallback(self) -> tuple[float, float, float, float, float]:
        fw = 0.36 * DW
        fh = 1.28 * fw
        ex = 0.5 * DW
        ey = 0.37 * DH
        return ex, ey, fw, fh, max(0.0, ey - 0.44 * fh)

    def face(self, frame: np.ndarray) -> tuple[float, float, float, float, float]:
        """Return (eye_x, eye_y, face_w, face_h, face_top) in design pixels."""
        detected: tuple[float, float, float, float, float] | None = None
        if self.detector is not None:
            try:
                self.detector.setInputSize((DW, DH))
                _retval, faces = self.detector.detect(np.clip(frame, 0, 255).astype(np.uint8))
                if faces is not None and len(faces):
                    best = max(faces, key=lambda row: float(row[2]) * float(row[3]))
                    x, y, w, h = [float(v) for v in best[:4]]
                    right_eye = best[4:6]
                    left_eye = best[6:8]
                    ex = float((right_eye[0] + left_eye[0]) / 2)
                    ey = float((right_eye[1] + left_eye[1]) / 2)
                    if w > 20 and h > 20:
                        detected = (ex, ey, w, h, max(0.0, y))
            except Exception:  # noqa: BLE001 - fall back to centre framing
                detected = None
        if detected is None:
            if self.history:
                detected = self.history[-1]
            else:
                detected = self._fallback()
        self.history.append(detected)
        self.history = self.history[-4:]
        recent = np.array(self.history, np.float32)
        avg = np.median(recent, axis=0)
        return float(avg[0]), float(avg[1]), float(avg[2]), float(avg[3]), float(avg[4])


def _render_open_frame(
    frame: np.ndarray,
    t: float,
    split: float,
    plan: dict[str, Any],
    resources: dict[str, Any],
    finder: _FaceFinder,
) -> np.ndarray:
    fonts: _Fonts = resources["fonts"]
    brain = resources["brain"]
    objects: dict[str, tuple[np.ndarray, np.ndarray]] = resources["objects"]

    full = frame.astype(np.float32).copy()
    ex, ey, fw, fh, top = finder.face(full)

    shrink0, shrink1 = 0.10, 0.33
    bw0, bw1 = 0.20, 0.33
    brain0 = 0.20
    obj0 = 0.34
    fade0 = max(0.2, split - 0.55)
    fade1 = fade0 + 0.14
    grow0 = max(0.0, split - 0.36)
    grow1 = max(grow0 + 0.05, split - 0.02)

    p = 1 - _eio(_lin(t, shrink0, shrink1))
    gr = _eio(_lin(t, grow0, grow1))
    q = p * (1 - gr)

    kc = max(CARD_FACE_W / max(fw, 1.0), 0.84, 0.50)
    tx = CARD_EYE_X - kc * ex
    ty = CARD_EYE_Y - kc * ey
    matrix = np.array([[kc, 0, tx], [0, kc, ty]], np.float32)
    content = cv2.warpAffine(full, matrix, (DW, DH), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)

    ex_out = tx + kc * ex
    ey_out = ty + kc * ey
    top_out = ty + kc * top
    fw_out = fw * kc
    crack = float(plan.get("scenes", [{}])[0].get("crack", 0.42))
    yc = ey_out - crack * (ey_out - top_out)
    xl = ex_out - fw_out * 0.56
    xr = ex_out + fw_out * 0.56
    pts = _zig_pts(xl, xr, yc, fw_out * 0.11, n=4, tilt=-0.06)

    wbw = _lin(t, bw0, bw1) * (1 - gr)
    if gr > 0:
        content = full
        wbw = 0.0
    if wbw > 0:
        content = _over(content, _halftone(_bw(content), 5, 0.55), np.full((DH, DW), wbw, np.float32))

    if t >= 0.12 and gr <= 0:
        # Dark zigzag gap across the forehead with a light skin-coloured upper lip.
        gap_mask = np.zeros((DH, DW), np.uint8)
        cv2.polylines(gap_mask, [pts.astype(np.int32)], False, 255, 5, cv2.LINE_AA)
        a = cv2.GaussianBlur(gap_mask.astype(np.float32) / 255.0, (0, 0), 1.1) * 0.92
        cavity = np.full_like(content, 255.0) * _hexc("#06110d")[None, None, :]
        content = _over(content, cavity, a)
        lip = np.zeros((DH, DW), np.float32)
        cv2.polylines(lip, [(pts - np.array([0, 3], np.float32)).astype(np.int32)], False, 1.0, 2, cv2.LINE_AA)
        content = content + cv2.GaussianBlur(lip, (0, 0), 0.8)[..., None] * np.array([150, 170, 200], np.float32) * 0.55

    if q >= 0.999:
        out = content
    else:
        x0 = int(round(CARD_X0 * q))
        y0 = int(round(CARD_Y0 * q))
        x1 = int(round(DW + (CARD_X1 - DW) * q))
        y1 = int(round(DH + (CARD_Y1 - DH) * q))
        x1, y1 = min(DW, max(x0 + 2, x1)), min(DH, max(y0 + 2, y1))
        rad = int(round((40 / 1080 * DW) * q)) + 1
        bg = _green_bg(full) if q > 0.02 else full
        mask = np.zeros((DH, DW), np.float32)
        mask[y0:y1, x0:x1] = _rr_mask(x1 - x0, y1 - y0, rad)
        if q > 0.02:
            shadow = cv2.GaussianBlur(np.roll(mask, 7, 0), (0, 0), 9) * 0.45
            bg = bg * (1 - shadow[..., None])
        out = _over(bg, content, mask)

    # Brain fills the skull below the crack.
    brain_h = 0.0
    if brain is not None and brain0 <= t < fade1 and gr <= 0:
        brain_rgb, brain_a = brain
        rb = _eo(_lin(t, brain0, brain0 + 0.13))
        fade = _lin(t, fade0 + 0.03, fade0 + 0.14)
        brain_w = fw_out * 1.12
        sc = brain_w / max(1, brain_a.shape[1])
        bh = brain_a.shape[0] * sc
        brain_h = bh
        bcy = yc - bh / 2 + bh * 0.30 + (1 - rb) * bh * 0.9
        below = _below_mask(pts + np.array([0, 2], np.float32), (DH, DW))
        out = _paste_full(
            out,
            brain_rgb,
            brain_a,
            ex_out,
            bcy,
            sc,
            -4.0,
            extra_mask=below,
            opacity=(1 - fade),
            bright=1 + fade * 0.5,
        )

    # Green halftone objects grow out of the brain on stems.
    fo = _lin(t, fade0, fade0 + 0.12)
    if gr <= 0 and t >= obj0 and fo < 1:
        btop = yc - (brain_h if brain_h else fw_out * 0.35) * 0.28
        placements = [(-0.52, 0.34, 0.52), (0.0, 0.72, 0.60), (0.50, 0.26, 0.48)]
        for idx, name in enumerate(plan.get("objects", [])[:3]):
            sprite = objects.get(name)
            if sprite is None:
                continue
            dx_frac, up_frac, size_frac = placements[idx]
            start = obj0 + idx * 0.08
            qg = _lin(t, start, start + 0.30)
            if qg <= 0:
                continue
            e = _eback(qg, 1.9)
            size_px = fw_out * size_frac * (0.35 + 0.65 * e)
            cx = ex_out + dx_frac * fw_out
            cy = yc - up_frac * fw_out - 0.08 * fw_out + (1 - e) * 0.25 * fw_out
            stem_x = ex_out + dx_frac * fw_out * 0.35
            stem_y = btop
            stem = np.zeros((DH, DW, 3), np.float32)
            cv2.line(
                stem,
                (int(stem_x), int(stem_y)),
                (int(cx), int(cy + size_px * 0.3)),
                (111, 196, 0),
                2,
                cv2.LINE_AA,
            )
            out = out + stem * (0.75 * e * (1 - fo))
            rgb, alpha = sprite
            sc = size_px / max(1, alpha.shape[0])
            out = _paste_full(
                out,
                rgb,
                alpha,
                cx,
                cy,
                sc,
                rot=6 * math.sin(t * 2 + idx),
                opacity=(1 - fo),
                glow=NEON_BGR,
                glow_amt=0.45 * e * (1 - fo),
                bright=1.05,
            )

    # Mint neon keyword typed in above the crack.
    neon = plan.get("neon")
    if neon and t >= neon["t0"] and gr <= 0:
        out = _neon_text(
            out,
            fonts,
            neon["text"],
            neon.get("small", ""),
            t,
            neon["t0"],
            ex_out,
            max(0.13 * DH, yc - 0.42 * fw_out),
            opacity=(1 - fo),
        )

    return out


def _render_talk_frame(
    frame: np.ndarray,
    t: float,
    split: float,
    duration: float,
) -> np.ndarray:
    full = frame.astype(np.float32).copy()
    span = max(0.2, duration - split)
    z = 1.0 + 0.035 * _lin(t, split, duration)
    if span > 0 and z != 1.0:
        matrix = np.array([[z, 0, DW / 2 - z * DW / 2], [0, z, DH / 2 - z * DH / 2]], np.float32)
        full = cv2.warpAffine(full, matrix, (DW, DH), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    return full


def _render_frame(
    frame: np.ndarray,
    index: int,
    plan: dict[str, Any],
    resources: dict[str, Any],
    finder: _FaceFinder,
) -> np.ndarray:
    t = index / FPS
    duration = float(plan["dur"])
    scenes = plan.get("scenes", [])
    split = 0.0
    if scenes and scenes[0]["type"] == "open":
        split = float(scenes[0]["t1"])
    if split and t < split:
        out = _render_open_frame(frame, t, split, plan, resources, finder)
    else:
        out = _render_talk_frame(frame, t, split, duration)

    fonts: _Fonts = resources["fonts"]
    cap_y = float(plan.get("caption_y", CAPTION_Y)) * DH
    for entry in plan.get("captions", []):
        on, off, words = entry[0], entry[1], entry[2]
        if on <= t < off:
            out = _caption(out, fonts, [(str(w[0]), str(w[1])) for w in words], t, on, cap_y)

    for entry in plan.get("glitches", []):
        a, b, amt = float(entry[0]), float(entry[1]), float(entry[2])
        mono = bool(entry[3]) if len(entry) > 3 else False
        if a <= t < b:
            out = _glitch(out, t, amt * math.sin(math.pi * _lin(t, a, b)) + 0.3, mono=mono)

    rng = np.random.default_rng(index + 17)
    out = out + rng.normal(0, 3.0, (DH, DW, 1)).astype(np.float32)
    return np.clip(out, 0, 255).astype(np.uint8)


def _fit_target(frame: np.ndarray, width: int, height: int) -> np.ndarray:
    if width == DW and height == DH:
        return frame
    scale = min(width / DW, height / DH)
    new_w = max(2, int(round(DW * scale)) // 2 * 2)
    new_h = max(2, int(round(DH * scale)) // 2 * 2)
    resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    canvas = np.zeros((height, width, 3), np.uint8)
    canvas[:] = np.clip(_hexc("#141416"), 0, 255).astype(np.uint8)
    x0 = (width - new_w) // 2
    y0 = (height - new_h) // 2
    canvas[y0 : y0 + new_h, x0 : x0 + new_w] = resized
    return canvas


# --------------------------------------------------------------------------- render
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
    **kwargs: Any,
) -> dict[str, Any]:
    """Render a real Cortex preview clip with numpy/OpenCV/PIL and FFmpeg."""
    del kwargs
    plan = build_plan(words, duration, clip_start=start_seconds, full=full)
    target_w = width if width and width > 0 else DW
    target_h = height if height and height > 0 else DH

    def report(value: int) -> None:
        if progress_callback is not None:
            progress_callback(value)

    report(10)
    with tempfile.TemporaryDirectory(prefix="ce_cortex_") as tmp:
        tmpdir = Path(tmp)
        base = tmpdir / "base.mp4"
        style_kit.prepare_talk_video(
            source,
            base,
            start_seconds=start_seconds,
            duration=duration,
            width=DW,
            height=DH,
            ffmpeg_binary=settings.ffmpeg_binary,
            error_prefix="Cortex",
        )
        report(25)

        assets = style_kit.extract_kit_zip(
            settings, "cortex", "cortex-skill.zip", "cortex/assets", tmpdir / "assets"
        )
        art = style_kit.extract_kit_zip(
            settings, "cortex", "cortex-skill.zip", "cortex/art", tmpdir / "art"
        )
        fonts = _Fonts(assets / "fonts")
        brain = _prepare_brain(assets / "brain.png")
        object_sprites: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for name in plan.get("objects", []):
            for ext in (".webp", ".png"):
                sprite = _prepare_object(art / f"{name}{ext}")
                if sprite is not None:
                    object_sprites[name] = sprite
                    break
        if brain is None:
            raise style_kit.StyleRenderError(
                "The Cortex kit brain art is missing from the style kit zip."
            )
        resources = {"fonts": fonts, "brain": brain, "objects": object_sprites}
        finder = _FaceFinder(assets / "face_detection_yunet_2023mar.onnx")

        capture = cv2.VideoCapture(str(base))
        if not capture.isOpened():
            raise style_kit.StyleRenderError("Could not read the prepared Cortex base clip.")
        silent = tmpdir / "silent.mp4"
        writer = subprocess.Popen(
            [
                settings.ffmpeg_binary,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-s",
                f"{target_w}x{target_h}",
                "-r",
                str(FPS),
                "-i",
                "-",
                "-an",
                "-c:v",
                "libx264",
                "-crf",
                "20",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-g",
                "15",
                "-movflags",
                "+faststart",
                str(silent),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        frame_count = int(round(duration * FPS))
        last_frame: np.ndarray | None = None
        try:
            assert writer.stdin is not None
            for index in range(frame_count):
                ok, raw = capture.read()
                if not ok or raw is None:
                    if last_frame is None:
                        raise style_kit.StyleRenderError(
                            "Could not read frames from the prepared Cortex base clip."
                        )
                    raw = last_frame
                if raw.shape[0] != DH or raw.shape[1] != DW:
                    raw = cv2.resize(raw, (DW, DH), interpolation=cv2.INTER_AREA)
                last_frame = raw
                rendered = _render_frame(raw, index, plan, resources, finder)
                target = _fit_target(rendered, target_w, target_h)
                writer.stdin.write(np.ascontiguousarray(target).tobytes())
                if index % 15 == 0:
                    report(30 + int(55 * (index + 1) / max(1, frame_count)))
        finally:
            capture.release()
            try:
                if writer.stdin is not None:
                    writer.stdin.close()
            except Exception:  # noqa: BLE001
                pass
            stderr = writer.stderr.read().decode(errors="replace") if writer.stderr is not None else ""
            code = writer.wait()
        if code != 0 or not silent.exists() or silent.stat().st_size == 0:
            raise style_kit.StyleRenderError(
                f"FFmpeg could not encode the Cortex preview: {stderr.strip()[-300:]}"
            )
        report(88)

        final = tmpdir / "cortex.mp4"
        style_kit.mux_audio(
            silent,
            source,
            final,
            start_seconds=start_seconds,
            duration=duration,
            has_audio=has_audio,
            ffmpeg_binary=settings.ffmpeg_binary,
            error_prefix="Cortex",
        )
        report(95)
        result = style_kit.probe_and_store(final, output, plan, settings)
        report(100)
        return result
