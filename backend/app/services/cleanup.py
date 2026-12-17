"""Deterministic talking-head cleanup plan from word timestamps.

The plan is always computed locally from transcript words. No AI call is made,
so the same transcript gives the same cuts every time.
"""

from __future__ import annotations

import math
import re
from typing import Any, Iterable
from uuid import UUID

from app.schemas.cleanup import (
    CleanupAudioSettings,
    CleanupCut,
    CleanupCutKind,
    CleanupCutRange,
    CleanupPlan,
)

PAUSE_THRESHOLD_SECONDS = 0.35
PAUSE_KEEP_SECONDS = 0.10
SILENCE_THRESHOLD_SECONDS = 0.60
SILENCE_KEEP_SECONDS = 0.15
FILLER_PAD_SECONDS = 0.03
REPEATED_START_PAD_SECONDS = 0.03
MIN_CUT_SECONDS = 0.05
MIN_KEEP_SECONDS = 0.5

FILLER_WORDS = {
    "um",
    "umm",
    "uh",
    "uhh",
    "uhm",
    "erm",
    "er",
    "ah",
    "ahh",
    "hmm",
    "mm",
    "mmm",
}

_KIND_PRIORITY = {
    CleanupCutKind.silence: 1,
    CleanupCutKind.pause: 2,
    CleanupCutKind.filler: 3,
    CleanupCutKind.repeated_start: 4,
}

_KIND_LABELS = {
    CleanupCutKind.pause: "Pause",
    CleanupCutKind.filler: "Filler word",
    CleanupCutKind.repeated_start: "Repeated start",
    CleanupCutKind.silence: "Silence",
}


def _token(value: str) -> str:
    return re.sub(r"[^a-z0-9']+", "", value.lower())


def _collect_words(words: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    collected: list[dict[str, Any]] = []
    for item in words:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(start) or not math.isfinite(end) or end < start:
            continue
        raw = str(item.get("word") or "").strip()
        token = _token(raw)
        if not token:
            continue
        collected.append(
            {
                "token": token,
                "raw": raw,
                "start": max(0.0, start),
                "end": max(0.0, end),
            }
        )
    collected.sort(key=lambda word: (word["start"], word["end"]))
    return collected


def _at_phrase_boundary(words: list[dict[str, Any]], index: int) -> bool:
    if index == 0:
        return True
    previous = words[index - 1]
    if previous["raw"][-1:] in ".?!":
        return True
    return words[index]["start"] - previous["end"] > 0.15


def _is_like_filler(words: list[dict[str, Any]], index: int) -> bool:
    """Treat "like" as a filler only when it is clearly isolated."""
    if words[index]["token"] != "like":
        return False
    before_gap = (
        words[index]["start"] - words[index - 1]["end"] if index > 0 else float("inf")
    )
    after_gap = (
        words[index + 1]["start"] - words[index]["end"]
        if index + 1 < len(words)
        else float("inf")
    )
    neighbour_filler = (
        index > 0 and words[index - 1]["token"] in FILLER_WORDS
    ) or (
        index + 1 < len(words) and words[index + 1]["token"] in FILLER_WORDS
    )
    if neighbour_filler:
        return True
    return before_gap >= 0.25 and after_gap >= 0.20


def _repeated_start_cuts(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cuts: list[dict[str, Any]] = []
    used = [False] * len(words)
    index = 0
    total = len(words)
    while index < total:
        if used[index] or not _at_phrase_boundary(words, index):
            index += 1
            continue
        match: tuple[int, int] | None = None
        for length in (4, 3, 2):
            if index + length > total:
                continue
            first = [word["token"] for word in words[index : index + length]]
            search_end = min(total - length, index + length + 2)
            for second_start in range(index + length, search_end + 1):
                second = [
                    word["token"]
                    for word in words[second_start : second_start + length]
                ]
                if first != second:
                    continue
                gap = words[second_start]["start"] - words[second_start - 1]["end"]
                if gap > 1.5:
                    continue
                match = (length, second_start)
                break
            if match is not None:
                break
        if match is None:
            index += 1
            continue
        length, second_start = match
        start = max(0.0, words[index]["start"] - REPEATED_START_PAD_SECONDS)
        end = max(
            start,
            words[second_start]["start"] - REPEATED_START_PAD_SECONDS,
        )
        if end - start >= MIN_CUT_SECONDS:
            text = " ".join(word["raw"] for word in words[index:second_start])
            cuts.append(
                {
                    "kind": CleanupCutKind.repeated_start,
                    "start": start,
                    "end": end,
                    "detail": "Repeated start; the earlier take is removed",
                    "text": text,
                }
            )
        for position in range(index, second_start):
            used[position] = True
        index = second_start + length
    return cuts


def _filler_cuts(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cuts: list[dict[str, Any]] = []
    for index, word in enumerate(words):
        if word["token"] in FILLER_WORDS or _is_like_filler(words, index):
            start = max(0.0, word["start"] - FILLER_PAD_SECONDS)
            end = word["end"] + FILLER_PAD_SECONDS
            if end - start >= MIN_CUT_SECONDS:
                cuts.append(
                    {
                        "kind": CleanupCutKind.filler,
                        "start": start,
                        "end": end,
                        "detail": f"Filler word: {word['raw']}",
                        "text": word["raw"],
                    }
                )
    return cuts


def _pause_cuts(
    words: list[dict[str, Any]],
    duration: float,
    pause_threshold_seconds: float = PAUSE_THRESHOLD_SECONDS,
) -> list[dict[str, Any]]:
    cuts: list[dict[str, Any]] = []
    if not words or duration <= 0:
        return cuts

    if words[0]["start"] > SILENCE_THRESHOLD_SECONDS:
        end = max(0.0, words[0]["start"] - SILENCE_KEEP_SECONDS)
        if end >= MIN_CUT_SECONDS:
            cuts.append(
                {
                    "kind": CleanupCutKind.silence,
                    "start": 0.0,
                    "end": end,
                    "detail": f"Leading silence {words[0]['start']:.2f} s",
                    "text": None,
                }
            )

    for index in range(1, len(words)):
        previous = words[index - 1]
        current = words[index]
        gap = current["start"] - previous["end"]
        if gap <= pause_threshold_seconds:
            continue
        start = previous["end"] + PAUSE_KEEP_SECONDS
        end = current["start"] - PAUSE_KEEP_SECONDS
        if end - start >= MIN_CUT_SECONDS:
            cuts.append(
                {
                    "kind": CleanupCutKind.pause,
                    "start": start,
                    "end": end,
                    "detail": f"Pause {gap:.2f} s",
                    "text": None,
                }
            )

    trailing = duration - words[-1]["end"]
    if trailing > SILENCE_THRESHOLD_SECONDS:
        start = min(duration, words[-1]["end"] + SILENCE_KEEP_SECONDS)
        end = duration
        if end - start >= MIN_CUT_SECONDS:
            cuts.append(
                {
                    "kind": CleanupCutKind.silence,
                    "start": start,
                    "end": end,
                    "detail": f"Trailing silence {trailing:.2f} s",
                    "text": None,
                }
            )
    return cuts


def _merge_cuts(
    raw_cuts: list[dict[str, Any]], duration: float
) -> list[CleanupCut]:
    cleaned: list[dict[str, Any]] = []
    for cut in raw_cuts:
        start = max(0.0, min(float(cut["start"]), duration))
        end = max(0.0, min(float(cut["end"]), duration))
        if end - start < MIN_CUT_SECONDS:
            continue
        cleaned.append({**cut, "start": start, "end": end})
    cleaned.sort(key=lambda cut: (cut["start"], cut["end"]))

    merged: list[dict[str, Any]] = []
    for cut in cleaned:
        if merged and cut["start"] <= merged[-1]["end"] + 0.02:
            current = merged[-1]
            current["end"] = max(current["end"], cut["end"])
            current["kinds"].append(cut["kind"])
            current["details"].append(cut["detail"])
            if cut.get("text"):
                current["texts"].append(cut["text"])
            continue
        merged.append(
            {
                "start": cut["start"],
                "end": cut["end"],
                "kinds": [cut["kind"]],
                "details": [cut["detail"]],
                "texts": [cut["text"]] if cut.get("text") else [],
            }
        )
    if merged and merged[0]["start"] <= 0.02:
        merged[0]["start"] = 0.0

    result: list[CleanupCut] = []
    for index, item in enumerate(merged, start=1):
        primary_kind = max(item["kinds"], key=lambda kind: _KIND_PRIORITY[kind])
        unique_details: list[str] = []
        for detail in item["details"]:
            if detail not in unique_details:
                unique_details.append(detail)
        unique_texts: list[str] = []
        for text in item["texts"]:
            if text not in unique_texts:
                unique_texts.append(text)
        result.append(
            CleanupCut(
                id=f"cut-{index}",
                kind=primary_kind,
                start_seconds=round(item["start"], 3),
                end_seconds=round(item["end"], 3),
                label=_KIND_LABELS[primary_kind],
                detail=" · ".join(unique_details)[:300],
                text=" ".join(unique_texts)[:300] or None,
            )
        )
    return result


def build_cleanup_plan(
    footage_id: UUID,
    duration_seconds: float,
    words: Iterable[dict[str, Any]],
    *,
    pause_threshold_seconds: float = PAUSE_THRESHOLD_SECONDS,
) -> CleanupPlan:
    """Build a reviewable cleanup plan. Every cut starts enabled for the UI."""
    duration = max(0.0, float(duration_seconds or 0.0))
    collected = _collect_words(words)
    notes: list[str] = []
    cuts: list[CleanupCut] = []
    if not collected:
        notes.append(
            "No word timestamps were found for this clip. You can still fix the audio."
        )
    else:
        raw = [
            *_repeated_start_cuts(collected),
            *_filler_cuts(collected),
            *_pause_cuts(collected, duration, pause_threshold_seconds),
        ]
        cuts = _merge_cuts(raw, duration)
        if not cuts:
            notes.append(
                "No pauses, fillers or repeated starts were found. You can still fix the audio."
            )

    removed = round(sum(cut.end_seconds - cut.start_seconds for cut in cuts), 3)
    if duration > 0 and duration - removed < MIN_KEEP_SECONDS and cuts:
        notes.append(
            "These cuts would remove almost all of the clip. Uncheck some cuts before you apply."
        )
    return CleanupPlan(
        footage_id=footage_id,
        duration_seconds=round(duration, 3),
        cuts=cuts,
        removed_seconds=removed,
        keep_seconds=round(max(0.0, duration - removed), 3),
        audio=CleanupAudioSettings(),
        has_word_timestamps=bool(collected),
        notes=notes,
    )


def normalize_cut_ranges(
    cuts: Iterable[CleanupCutRange | dict[str, Any]],
    duration_seconds: float,
    *,
    min_keep_seconds: float = MIN_KEEP_SECONDS,
) -> list[CleanupCutRange]:
    """Validate user-approved cuts against the video duration and merge overlaps."""
    duration = float(duration_seconds)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("The video has no duration.")
    ranges: list[tuple[float, float]] = []
    for item in cuts:
        if isinstance(item, CleanupCutRange):
            start, end = item.start_seconds, item.end_seconds
        else:
            start, end = float(item["start_seconds"]), float(item["end_seconds"])
        if not math.isfinite(start) or not math.isfinite(end):
            raise ValueError("A cut has an invalid time.")
        if end <= start:
            raise ValueError("Each cut must end after it starts.")
        if start < 0 or start >= duration:
            raise ValueError("A cut starts outside the video.")
        if end > duration + 0.05:
            raise ValueError("A cut ends after the video.")
        ranges.append((max(0.0, start), min(duration, end)))
    ranges.sort()
    merged: list[list[float]] = []
    for start, end in ranges:
        if merged and start <= merged[-1][1] + 0.001:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    removed = sum(end - start for start, end in merged)
    if duration - removed < min_keep_seconds:
        raise ValueError(
            "These cuts remove too much of the video. Keep at least 0.5 seconds."
        )
    return [
        CleanupCutRange(start_seconds=round(start, 3), end_seconds=round(end, 3))
        for start, end in merged
    ]
