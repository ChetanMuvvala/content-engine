"""Measured frame features for reference analysis (OpenCV).

For each shot segment we sample three frames, read a mid frame for the AI pass,
and measure framing (face detection), camera motion and zoom trend (optical
flow), brightness and the dominant color palette. All values are measurements
from pixels, not guesses.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_face_cascade: Any = None
_face_cascade_loaded = False


class FrameAnalysisError(Exception):
    """Raised when the worker host cannot analyze frames."""


def _get_face_cascade(cv2: Any) -> Any:
    global _face_cascade, _face_cascade_loaded
    if _face_cascade_loaded:
        return _face_cascade
    _face_cascade_loaded = True
    try:
        path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        cascade = cv2.CascadeClassifier(str(path))
        _face_cascade = None if cascade.empty() else cascade
    except Exception as exc:  # noqa: BLE001 - face detection is best effort
        logger.warning("Could not load the face detector: %s", exc)
        _face_cascade = None
    return _face_cascade


def _detect_face(cv2: Any, gray: Any) -> dict[str, float] | None:
    cascade = _get_face_cascade(cv2)
    if cascade is None:
        return None
    height, width = gray.shape[:2]
    min_side = max(24, int(round(min(width, height) * 0.07)))
    try:
        faces = cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(min_side, min_side),
        )
    except Exception:  # noqa: BLE001
        return None
    if faces is None or len(faces) == 0:
        return None
    x, y, fw, fh = max(faces, key=lambda rect: float(rect[2]) * float(rect[3]))
    return {
        "cx": round(float((x + fw / 2.0) / width), 3),
        "cy": round(float((y + fh / 2.0) / height), 3),
        "top": round(float(y / height), 3),
        "width_ratio": round(float(fw / width), 3),
        "height_ratio": round(float(fh / height), 3),
        "area_ratio": round(float((fw * fh) / float(width * height)), 3),
    }


def _palette(np: Any, cv2: Any, frame: Any, limit: int = 3) -> list[str]:
    small = cv2.resize(frame, (48, 48), interpolation=cv2.INTER_AREA)
    pixels = small.reshape(-1, 3).astype("int32")  # BGR
    quant = (pixels // 64).clip(0, 3)
    keys = quant[:, 0] * 16 + quant[:, 1] * 4 + quant[:, 2]
    counts = np.bincount(keys, minlength=64)
    colors: list[str] = []
    for key in np.argsort(-counts)[:limit]:
        if counts[key] == 0:
            continue
        selected = pixels[keys == key]
        b, g, r = selected.mean(axis=0)
        colors.append(
            f"#{max(0, min(255, int(round(float(r))))):02X}"
            f"{max(0, min(255, int(round(float(g))))):02X}"
            f"{max(0, min(255, int(round(float(b))))):02X}"
        )
    return colors


def _flow_metrics(np: Any, cv2: Any, gray_a: Any, gray_b: Any, dt: float) -> dict[str, float] | None:
    """Estimate zoom rate, translation and motion energy from optical flow."""
    if dt <= 0:
        return None
    height, width = gray_a.shape[:2]
    target_w = 160
    target_h = max(16, int(round(height * (target_w / float(width)))))
    a = cv2.resize(gray_a, (target_w, target_h), interpolation=cv2.INTER_AREA)
    b = cv2.resize(gray_b, (target_w, target_h), interpolation=cv2.INTER_AREA)
    flow = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    fx = flow[..., 0]
    fy = flow[..., 1]
    aspect = height / float(width)
    # Coordinates and flow in units of frame width.
    x = (np.arange(target_w, dtype=np.float32)[None, :] + 0.5) / target_w - 0.5
    y = ((np.arange(target_h, dtype=np.float32)[:, None] + 0.5) / target_h - 0.5) * aspect
    u = fx / float(target_w)
    v = fy * aspect / float(target_h)
    radius = np.hypot(x, y)
    mask = radius > 0.12
    if np.any(mask):
        radial = (u * x + v * y) / np.maximum(radius, 1e-6)
        zoom_rate = float(np.median(radial[mask])) / dt
    else:
        zoom_rate = 0.0
    return {
        "zoom_rate": max(-1.5, min(1.5, zoom_rate)),
        "tx": float(np.median(u)) / dt,
        "ty": float(np.median(v)) / dt,
        "energy": float(np.mean(np.hypot(u, v))) / dt,
    }


def _classify_motion(
    metrics: dict[str, float] | None, duration: float
) -> tuple[dict[str, Any], dict[str, float], float, float]:
    if metrics is None:
        return (
            {"type": "static", "intensity": 0.0},
            {"start_scale": 1.0, "end_scale": 1.0},
            0.0,
            0.0,
        )
    zoom_rate = metrics["zoom_rate"]
    tx = metrics["tx"]
    ty = metrics["ty"]
    energy = metrics["energy"]
    translation = math.hypot(tx, ty)
    if abs(zoom_rate) >= 0.05 and abs(zoom_rate) >= 1.4 * translation:
        motion_type = "push_in" if zoom_rate > 0 else "pull_out"
        intensity = min(1.0, abs(zoom_rate) / 0.35)
        zoom_delta = zoom_rate * duration
    elif translation >= 0.06:
        if abs(tx) >= abs(ty):
            motion_type = "pan_left" if tx > 0 else "pan_right"
        else:
            motion_type = "tilt_up" if ty > 0 else "tilt_down"
        intensity = min(1.0, translation / 0.25)
        zoom_delta = zoom_rate * duration
    elif energy >= 0.08:
        motion_type = "handheld"
        intensity = min(1.0, energy / 0.25)
        zoom_delta = zoom_rate * duration
    else:
        motion_type = "static"
        intensity = min(1.0, energy / 0.25)
        zoom_delta = zoom_rate * duration
    zoom_delta = max(-0.6, min(0.6, zoom_delta))
    end_scale = round(max(0.7, min(1.6, 1.0 + zoom_delta)), 3)
    if abs(end_scale - 1.0) < 0.01:
        end_scale = 1.0
    return (
        {"type": motion_type, "intensity": round(max(0.0, min(1.0, intensity)), 3)},
        {"start_scale": 1.0, "end_scale": end_scale},
        round(zoom_delta, 3),
        energy,
    )


def _default_features(index: int, start: float, end: float) -> dict[str, Any]:
    return {
        "index": index,
        "start_seconds": round(start, 3),
        "end_seconds": round(end, 3),
        "frame_path": None,
        "palette": [],
        "brightness": None,
        "face_count": 0,
        "subject": "unknown",
        "screen_position": "unknown",
        "headroom": None,
        "face_coverage": None,
        "shot_scale": None,
        "camera_motion": {"type": "static", "intensity": 0.0},
        "zoom": {"start_scale": 1.0, "end_scale": 1.0},
        "zoom_delta": 0.0,
        "motion_energy": 0.0,
    }


def _read_frame(cap: Any, cv2: Any, at_seconds: float) -> Any:
    for seek in (at_seconds, max(0.0, at_seconds - 0.1), 0.0):
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, seek) * 1000.0)
        ok, frame = cap.read()
        if ok and frame is not None:
            return frame
    return None


def analyze_segments(
    video_path: Path,
    segments: list[dict[str, float]],
    *,
    frame_dir: Path | None = None,
    frame_width: int = 320,
) -> list[dict[str, Any]]:
    """Measure framing, motion, zoom, palette and brightness per segment."""
    try:
        import cv2
        import numpy as np
    except Exception as exc:  # noqa: BLE001 - worker dependency
        raise FrameAnalysisError(
            "OpenCV and numpy are required on the worker host for reference analysis."
        ) from exc
    if not segments:
        raise FrameAnalysisError("There are no segments to analyze.")
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        cap.release()
        raise FrameAnalysisError("Could not open the video for frame analysis.")
    if frame_dir is not None:
        frame_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    try:
        for position, segment in enumerate(segments):
            start = max(0.0, float(segment["start_seconds"]))
            end = max(start + 0.001, float(segment["end_seconds"]))
            duration = end - start
            features = _default_features(position, start, end)
            try:
                times: list[float] = []
                for fraction in (0.2, 0.5, 0.8):
                    t = start + duration * fraction
                    if not times or t - times[-1] > 0.05:
                        times.append(t)
                sampled: list[tuple[float, Any]] = []
                for t in times:
                    frame = _read_frame(cap, cv2, t)
                    if frame is not None:
                        sampled.append((t, frame))
                if not sampled:
                    results.append(features)
                    continue
                mid_index = len(sampled) // 2
                mid_frame = sampled[mid_index][1]
                gray_frames = [cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) for _, frame in sampled]
                mid_gray = gray_frames[mid_index]

                features["palette"] = _palette(np, cv2, mid_frame)
                features["brightness"] = round(float(mid_gray.mean()) / 255.0, 3)

                face = _detect_face(cv2, mid_gray)
                if face is None and len(sampled) > 1:
                    for idx, gray in enumerate(gray_frames):
                        if idx == mid_index:
                            continue
                        face = _detect_face(cv2, gray)
                        if face is not None:
                            break
                if face is not None:
                    features["face_count"] = 1
                    features["subject"] = "person"
                    features["headroom"] = face["top"]
                    features["face_coverage"] = face["area_ratio"]
                    if face["cx"] < 0.38:
                        features["screen_position"] = "left"
                    elif face["cx"] > 0.62:
                        features["screen_position"] = "right"
                    else:
                        features["screen_position"] = "center"
                    ratio = face["height_ratio"]
                    if ratio >= 0.32:
                        features["shot_scale"] = "close_up"
                    elif ratio >= 0.12:
                        features["shot_scale"] = "medium"
                    else:
                        features["shot_scale"] = "wide"

                pair_metrics: list[dict[str, float]] = []
                for i in range(len(sampled) - 1):
                    dt = sampled[i + 1][0] - sampled[i][0]
                    metrics = _flow_metrics(np, cv2, gray_frames[i], gray_frames[i + 1], dt)
                    if metrics is not None:
                        pair_metrics.append(metrics)
                if pair_metrics:
                    averaged = {
                        key: sum(item[key] for item in pair_metrics) / len(pair_metrics)
                        for key in ("zoom_rate", "tx", "ty", "energy")
                    }
                else:
                    averaged = None
                motion, zoom, zoom_delta, energy = _classify_motion(averaged, duration)
                features["camera_motion"] = motion
                features["zoom"] = zoom
                features["zoom_delta"] = zoom_delta
                features["motion_energy"] = round(min(1.0, max(0.0, energy) / 0.25), 3)

                if frame_dir is not None:
                    try:
                        frame_path = frame_dir / f"segment_{position}.jpg"
                        mid_h, mid_w = mid_frame.shape[:2]
                        new_h = max(2, int(round(mid_h * frame_width / float(mid_w))))
                        small = cv2.resize(mid_frame, (frame_width, new_h), interpolation=cv2.INTER_AREA)
                        if cv2.imwrite(str(frame_path), small, [int(cv2.IMWRITE_JPEG_QUALITY), 72]):
                            features["frame_path"] = str(frame_path)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("could not save segment frame %s: %s", position, exc)
            except Exception as exc:  # noqa: BLE001 - one bad segment must not fail analysis
                logger.warning(
                    "frame analysis failed for segment %s: %s", position, exc
                )
                features = _default_features(position, start, end)
            results.append(features)
    finally:
        cap.release()
    return results
