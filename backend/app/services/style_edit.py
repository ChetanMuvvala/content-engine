"""Full-length style edit helpers.

A full style edit uses the same four steps as the short-form method:

1. Cut dead space from word timestamps (stutters, filler, pauses).
2. Remap the remaining words onto the cleaned timeline.
3. Render the complete style plan (captions and cards mapped to words).
4. Mix a song bed under the voice for talking-head styles when a song is given.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Iterable
from uuid import UUID

from app.services import cleanup

MIN_EDIT_SECONDS = 0.8


class StyleEditError(ValueError):
    """Raised when a full style edit cannot be prepared or mixed."""


def edit_canvas(width: int | None, height: int | None) -> tuple[int, int]:
    """Pick the full-edit canvas from the source shape."""
    try:
        w = int(width or 0)
        h = int(height or 0)
    except (TypeError, ValueError):
        w, h = 0, 0
    if w <= 0 or h <= 0:
        return (1080, 1920)
    if h > w:
        return (1080, 1920)
    if w > h:
        return (1920, 1080)
    return (1080, 1080)


def collect_words(segments: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return raw word dictionaries from stored transcript segments."""
    words: list[dict[str, Any]] = []
    for segment in segments:
        segment_words = segment.get("words") or []
        if not isinstance(segment_words, list):
            continue
        for word in segment_words:
            if isinstance(word, dict):
                words.append(word)
    return words


def build_cleanup(footage_id: UUID, duration: float, words: list[dict[str, Any]]) -> dict[str, Any]:
    """Return enabled cleanup cuts and facts for a full edit."""
    try:
        plan = cleanup.build_cleanup_plan(footage_id, duration, words)
        ranges = cleanup.normalize_cut_ranges(
            [
                {
                    "start_seconds": cut.start_seconds,
                    "end_seconds": cut.end_seconds,
                }
                for cut in plan.cuts
            ],
            duration,
        )
    except ValueError as exc:
        raise StyleEditError(str(exc)) from exc
    cuts = [
        {
            "start_seconds": round(cut.start_seconds, 3),
            "end_seconds": round(cut.end_seconds, 3),
        }
        for cut in ranges
    ]
    removed = round(sum(cut["end_seconds"] - cut["start_seconds"] for cut in cuts), 3)
    return {
        "cuts": cuts,
        "removed_seconds": removed,
        "kept_seconds": round(max(0.0, duration - removed), 3),
    }


def keep_ranges(cuts: Iterable[dict[str, Any]], duration: float) -> list[tuple[float, float]]:
    """Return the untouched ranges between merged cut ranges."""
    duration = max(0.0, float(duration))
    ordered: list[tuple[float, float]] = []
    for cut in sorted(cuts, key=lambda item: float(item["start_seconds"])):
        start = max(0.0, min(float(cut["start_seconds"]), duration))
        end = max(0.0, min(float(cut["end_seconds"]), duration))
        if end - start < 0.001:
            continue
        if ordered and start <= ordered[-1][1] + 0.001:
            ordered[-1] = (ordered[-1][0], max(ordered[-1][1], end))
        else:
            ordered.append((start, end))
    kept: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in ordered:
        if start > cursor + 0.001:
            kept.append((round(cursor, 3), round(start, 3)))
        cursor = max(cursor, end)
    if duration - cursor > 0.001:
        kept.append((round(cursor, 3), round(duration, 3)))
    return kept


def remap_words(
    words: Iterable[dict[str, Any]],
    kept: list[tuple[float, float]],
    duration: float,
) -> list[dict[str, Any]]:
    """Move words onto the cleaned timeline after dead-space cuts."""
    mapped: list[dict[str, Any]] = []
    offset = 0.0
    limits = [0.0]
    for start, end in kept:
        offset += max(0.0, end - start)
        limits.append(offset)
    total = min(float(duration), offset)

    for word in words:
        if not isinstance(word, dict):
            continue
        raw = str(word.get("word") or "").strip()
        if not raw:
            continue
        try:
            start = float(word.get("start"))
            end = float(word.get("end"))
        except (TypeError, ValueError):
            continue
        if end < start:
            continue
        for index, (keep_start, keep_end) in enumerate(kept):
            overlap = min(end, keep_end) - max(start, keep_start)
            if overlap <= 0.001:
                continue
            new_start = limits[index] + max(0.0, start - keep_start)
            new_end = limits[index] + min(keep_end, end) - keep_start
            if new_end - new_start < 0.02:
                new_end = new_start + 0.06
            new_start = round(min(new_start, total), 3)
            new_end = round(min(max(new_end, new_start), total), 3)
            if new_end <= new_start:
                new_end = round(min(total, new_start + 0.06), 3)
            if new_end <= new_start:
                continue
            mapped.append(
                {"word": raw, "start": new_start, "end": new_end}
            )
            break
    mapped.sort(key=lambda item: (item["start"], item["end"]))
    return mapped


def music_start(song_meta: dict[str, Any] | None, duration: float) -> float:
    """Start the music bed on a downbeat when the song has one."""
    del duration
    if not isinstance(song_meta, dict):
        return 0.0
    for key in ("downbeats", "beats"):
        values = song_meta.get(key) or []
        if isinstance(values, list):
            for value in values:
                try:
                    point = float(value)
                except (TypeError, ValueError):
                    continue
                if 0.0 <= point <= 60.0:
                    return round(point, 3)
    return 0.0


def mix_music_bed(
    video: Path,
    output: Path,
    *,
    music_path: Path,
    duration: float,
    song_start: float = 0.0,
    ffmpeg_binary: str = "ffmpeg",
    voice_present: bool = True,
    level: float = 0.16,
) -> None:
    """Loop the song under the spoken video and duck it below the voice."""
    duration = float(duration)
    if duration <= 0.05:
        raise StyleEditError("The edit has no duration for the music bed.")
    if not video.is_file():
        raise StyleEditError("The rendered edit video is missing.")
    if not music_path.is_file():
        raise StyleEditError("The music file is missing.")
    if voice_present:
        chain = (
            f"[1:a]atrim=start={song_start:.3f}:duration={duration:.3f},"
            "asetpts=PTS-STARTPTS,"
            "aformat=sample_fmts=fltp:channel_layouts=stereo[mus];"
            f"[mus]volume={level:.3f}[bed];"
            "[bed][0:a]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=250[duck];"
            "[0:a][duck]amix=inputs=2:duration=first:normalize=0,"
            "alimiter=limit=0.95[a]"
        )
        audio_map = "[a]"
    else:
        chain = (
            f"[1:a]atrim=start={song_start:.3f}:duration={duration:.3f},"
            "asetpts=PTS-STARTPTS,"
            f"aformat=sample_fmts=fltp:channel_layouts=stereo,volume={min(0.6, level * 2):.3f}[a]"
        )
        audio_map = "[a]"
    command = [
        ffmpeg_binary,
        "-v",
        "error",
        "-y",
        "-i",
        str(video),
        "-stream_loop",
        "-1",
        "-i",
        str(music_path),
        "-filter_complex",
        chain,
        "-map",
        "0:v:0",
        "-map",
        audio_map,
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
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=300, check=False)
    if result.returncode != 0 or not output.is_file() or output.stat().st_size == 0:
        detail = (result.stderr or "").strip()[-240:]
        raise StyleEditError(
            f"FFmpeg could not mix the music under the voice. {detail}".strip()
        )
