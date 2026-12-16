"""Clip suggestion validation and normalization (pure functions).

Gemini proposes rough candidates from a timestamped transcript. This module
snaps them to real transcript boundaries, enforces length limits, removes
overlaps and builds excerpts from the stored transcript so the database only
contains facts we can verify.
"""

from __future__ import annotations

from typing import Any

CONTENT_TYPES = ("hook", "educational", "story", "reaction", "cta", "insight", "other")


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
    elif isinstance(value, str):
        try:
            result = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    if result != result or result in (float("inf"), float("-inf")):
        return None
    return result


def _normalize_content_type(value: Any) -> str:
    if not isinstance(value, str):
        return "other"
    cleaned = value.strip().lower().replace("-", "_").replace(" ", "_")
    return cleaned if cleaned in CONTENT_TYPES else "other"


def _normalize_score(value: Any) -> float:
    score = _number(value)
    if score is None:
        return 0.5
    if score > 1.0:
        score = score / 100.0 if score <= 100.0 else 1.0
    return round(_clamp(score, 0.0, 1.0), 3)


def _text(value: Any, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def _segment_bounds(segments: list[dict[str, Any]]) -> list[tuple[float, float]]:
    bounds: list[tuple[float, float]] = []
    for segment in sorted(segments, key=lambda item: float(item["start_seconds"])):
        start = float(segment["start_seconds"])
        end = float(segment["end_seconds"])
        if end > start:
            bounds.append((start, end))
    return bounds


def _snap_start(value: float, bounds: list[tuple[float, float]]) -> float:
    starts = [start for start, _ in bounds]
    return min(starts, key=lambda start: abs(start - value))


def _snap_end(value: float, bounds: list[tuple[float, float]]) -> float:
    ends = [end for _, end in bounds]
    return min(ends, key=lambda end: abs(end - value))


def _excerpt(
    bounds: list[tuple[float, float]],
    segments: list[dict[str, Any]],
    start: float,
    end: float,
) -> str:
    ordered = sorted(segments, key=lambda item: float(item["start_seconds"]))
    parts: list[str] = []
    for segment in ordered:
        seg_start = float(segment["start_seconds"])
        seg_end = float(segment["end_seconds"])
        if seg_end <= start + 0.05:
            continue
        if seg_start >= end - 0.05:
            break
        text = str(segment.get("text") or "").strip()
        if text:
            parts.append(text)
    return " ".join(parts)[:1500]


def normalize_suggestions(
    candidates: list[dict[str, Any]],
    segments: list[dict[str, Any]],
    duration_seconds: float,
    *,
    min_seconds: float,
    max_seconds: float,
    max_clips: int,
) -> list[dict[str, Any]]:
    """Turn model candidates into valid, non-overlapping suggestions.

    Each candidate is snapped to the nearest transcript segment start and end,
    clamped to the video duration, then checked against the length limits. The
    resulting excerpt is always built from the stored transcript.
    """
    bounds = _segment_bounds(segments)
    if not bounds:
        return []
    duration = max(float(duration_seconds), bounds[-1][1])
    min_len = max(1.0, float(min_seconds))
    max_len = max(min_len, float(max_seconds))

    accepted: list[dict[str, Any]] = []
    normalized: list[dict[str, Any]] = []
    for candidate in candidates:
        raw_start = _number(candidate.get("start_seconds"))
        raw_end = _number(candidate.get("end_seconds"))
        if raw_start is None or raw_end is None:
            continue
        start = _snap_start(_clamp(raw_start, 0.0, duration), bounds)
        end = _snap_end(_clamp(raw_end, 0.0, duration), bounds)
        start = _clamp(start, 0.0, duration)
        end = _clamp(end, 0.0, duration)
        if end <= start:
            continue

        if end - start < min_len:
            longer = [edge for edge in (b[1] for b in bounds) if edge >= start + min_len - 0.05]
            if not longer:
                continue
            end = min(longer)
        if end - start > max_len:
            shorter = [
                b[1]
                for b in bounds
                if b[1] >= start + min_len - 0.05
                and b[1] <= start + max_len + 0.05
                and b[1] > start
            ]
            if not shorter:
                continue
            end = max(shorter)
        if end - start < min_len or end - start > max_len + 0.1:
            continue

        excerpt = _excerpt(bounds, segments, start, end)
        if not excerpt:
            continue

        title = _text(candidate.get("title"), 120)
        if not title:
            minutes = int(start // 60)
            seconds = int(start % 60)
            title = f"Clip at {minutes}:{seconds:02d}"
        normalized.append(
            {
                "title": title,
                "description": _text(candidate.get("description"), 600) or None,
                "content_type": _normalize_content_type(candidate.get("content_type")),
                "start_seconds": round(start, 3),
                "end_seconds": round(end, 3),
                "transcript_excerpt": excerpt,
                "score": _normalize_score(candidate.get("score")),
                "rationale": _text(candidate.get("rationale"), 600) or None,
            }
        )

    # Keep the best-scoring candidate when two overlap, then put them in time order.
    normalized.sort(key=lambda item: (-item["score"], item["start_seconds"]))
    for item in normalized:
        item_len = item["end_seconds"] - item["start_seconds"]
        overlaps = False
        for kept in accepted:
            kept_len = kept["end_seconds"] - kept["start_seconds"]
            overlap = min(item["end_seconds"], kept["end_seconds"]) - max(
                item["start_seconds"], kept["start_seconds"]
            )
            if overlap > 0 and overlap / max(min(item_len, kept_len), 0.001) > 0.25:
                overlaps = True
                break
        if not overlaps:
            accepted.append(item)
        if len(accepted) >= max_clips:
            break
    accepted.sort(key=lambda item: item["start_seconds"])
    return accepted
