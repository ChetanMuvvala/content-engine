"""FFmpeg / ffprobe and scene detection helpers.

Every function takes explicit binary paths from settings so tests can point at
any FFmpeg build. Media validation is always done with ffprobe, never by file
extension alone.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import wave
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
EXTENSION_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".m4v": "video/x-m4v",
}


class MediaError(Exception):
    """Raised when FFmpeg or ffprobe reports a problem with the media file."""


def _run(command: list[str], *, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise MediaError(
            f"Required tool not found: {command[0]}. Install FFmpeg on the worker host "
            "or set FFMPEG_BINARY / FFPROBE_BINARY."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaError("Media processing timed out.") from exc


def _fraction(value: str | None) -> float | None:
    if not value or value in ("0/0", "N/A"):
        return None
    try:
        if "/" in value:
            numerator, denominator = value.split("/", 1)
            den = float(denominator)
            if den == 0:
                return None
            return round(float(numerator) / den, 3)
        return round(float(value), 3)
    except (ValueError, ZeroDivisionError):
        return None


def probe_video(path: Path, ffprobe_binary: str = "ffprobe") -> dict[str, Any]:
    """Inspect a media file with ffprobe and normalize the facts we store."""
    result = _run(
        [
            ffprobe_binary,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        timeout=120,
    )
    if result.returncode != 0:
        message = (result.stderr or "").strip().splitlines()
        detail = message[-1] if message else "ffprobe failed"
        raise MediaError(f"Could not read the video file: {detail[:200]}")
    try:
        data = json.loads(result.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaError("ffprobe returned invalid JSON.") from exc

    streams = data.get("streams") or []
    video = next(
        (
            stream
            for stream in streams
            if stream.get("codec_type") == "video"
            and not (stream.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    if video is None:
        raise MediaError("The file has no video stream.")
    audio = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    fmt = data.get("format") or {}

    try:
        duration = float(fmt.get("duration") or video.get("duration") or 0)
    except (TypeError, ValueError) as exc:
        raise MediaError("Could not read the video duration.") from exc
    if duration <= 0:
        raise MediaError("The video has no duration.")

    width = video.get("width")
    height = video.get("height")
    if not isinstance(width, int) or not isinstance(height, int) or width <= 0 or height <= 0:
        raise MediaError("Could not read the video dimensions.")

    rotation = 0
    try:
        rotation = int(float((video.get("tags") or {}).get("rotate", 0)))
    except (TypeError, ValueError):
        rotation = 0
    for side_data in video.get("side_data_list") or []:
        if "rotation" in side_data:
            try:
                rotation = int(float(side_data["rotation"]))
            except (TypeError, ValueError):
                pass
    display_width, display_height = (height, width) if abs(rotation) % 180 == 90 else (width, height)

    fps = _fraction(video.get("avg_frame_rate")) or _fraction(video.get("r_frame_rate"))
    if display_height > display_width:
        orientation = "portrait"
    elif display_height == display_width:
        orientation = "square"
    else:
        orientation = "landscape"

    size_bytes = None
    try:
        size_bytes = int(fmt.get("size") or path.stat().st_size)
    except (TypeError, ValueError, OSError):
        size_bytes = path.stat().st_size if path.exists() else None

    return {
        "duration_seconds": round(duration, 3),
        "width": display_width,
        "height": display_height,
        "fps": fps,
        "orientation": orientation,
        "size_bytes": size_bytes,
        "mime_type": EXTENSION_MIME_TYPES.get(path.suffix.lower()),
        "video_codec": video.get("codec_name"),
        "audio_codec": audio.get("codec_name") if audio else None,
        "has_audio": audio is not None,
        "raw": {
            "format_name": fmt.get("format_name"),
            "bit_rate": fmt.get("bit_rate"),
            "video_codec": video.get("codec_name"),
            "pix_fmt": video.get("pix_fmt"),
            "avg_frame_rate": video.get("avg_frame_rate"),
            "audio_codec": audio.get("codec_name") if audio else None,
        },
    }


def validate_video(probe: dict[str, Any], *, max_seconds: float) -> None:
    duration = float(probe.get("duration_seconds") or 0)
    if duration <= 0:
        raise MediaError("The video has no duration.")
    if duration > max_seconds:
        minutes = int(max_seconds // 60)
        raise MediaError(f"Video is longer than the {minutes} minute limit.")


def generate_thumbnail(
    video: Path,
    output: Path,
    *,
    at_seconds: float,
    width: int,
    ffmpeg_binary: str = "ffmpeg",
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    attempts = [max(at_seconds, 0.0), 0.0] if at_seconds > 0 else [0.0]
    last_error = ""
    for seek in attempts:
        result = _run(
            [
                ffmpeg_binary,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{seek:.3f}",
                "-i",
                str(video),
                "-frames:v",
                "1",
                "-vf",
                f"scale={width}:-2",
                "-q:v",
                "3",
                str(output),
            ],
            timeout=120,
        )
        if result.returncode == 0 and output.exists() and output.stat().st_size > 0:
            return
        last_error = (result.stderr or "").strip()[-200:]
    raise MediaError(f"Could not generate a thumbnail: {last_error}")


def generate_proxy(
    video: Path,
    output: Path,
    *,
    max_edge: int,
    ffmpeg_binary: str = "ffmpeg",
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    scale = (
        f"scale='min({max_edge},iw)':'min({max_edge},ih)'"
        ":force_original_aspect_ratio=decrease:force_divisible_by=2"
    )
    result = _run(
        [
            ffmpeg_binary,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-vf",
            scale,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "28",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-movflags",
            "+faststart",
            str(output),
        ],
        timeout=1800,
    )
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        raise MediaError(
            f"Could not create the preview proxy: {(result.stderr or '').strip()[-200:]}"
        )


def extract_clip(
    video: Path,
    output: Path,
    *,
    start_seconds: float,
    end_seconds: float,
    ffmpeg_binary: str = "ffmpeg",
    crf: int = 20,
    preset: str = "veryfast",
) -> None:
    """Cut a time range out of a video and re-encode it as a browser-ready MP4."""
    duration = float(end_seconds) - float(start_seconds)
    if duration <= 0:
        raise MediaError("Clip end time must be after the start time.")
    output.parent.mkdir(parents=True, exist_ok=True)
    result = _run(
        [
            ffmpeg_binary,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(float(start_seconds), 0.0):.3f}",
            "-i",
            str(video),
            "-t",
            f"{duration:.3f}",
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(output),
        ],
        timeout=900,
    )
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        raise MediaError(
            f"Could not extract the clip: {(result.stderr or '').strip()[-200:]}"
        )


def clean_and_cut_video(
    video: Path,
    output: Path,
    *,
    cuts: list[dict[str, Any]],
    denoise: bool = True,
    high_pass: bool = True,
    normalize: bool = True,
    noise_reduction_db: int = 12,
    high_pass_hz: int = 80,
    target_lufs: float = -14.0,
    true_peak_db: float = -1.5,
    duration_seconds: float | None = None,
    has_audio: bool | None = None,
    ffmpeg_binary: str = "ffmpeg",
    ffprobe_binary: str = "ffprobe",
    crf: int = 20,
    preset: str = "veryfast",
) -> None:
    """Remove cut ranges and fix the audio in one FFmpeg pass.

    Every kept range is trimmed and audio-filtered, then all ranges are joined
    with the concat filter. This keeps A/V sync without intermediate files.
    """
    probe: dict[str, Any] | None = None
    if duration_seconds is None or has_audio is None:
        probe = probe_video(video, ffprobe_binary=ffprobe_binary)
        if duration_seconds is None:
            duration_seconds = float(probe["duration_seconds"])
        if has_audio is None:
            has_audio = bool(probe["has_audio"])
    duration = max(0.0, float(duration_seconds or 0.0))
    if duration <= 0:
        raise MediaError("The video has no duration.")
    audio_present = bool(has_audio)

    ordered: list[tuple[float, float]] = []
    for cut in sorted(cuts, key=lambda item: float(item["start_seconds"])):
        start = max(0.0, min(float(cut["start_seconds"]), duration))
        end = max(0.0, min(float(cut["end_seconds"]), duration))
        if end - start < 0.01:
            continue
        if ordered and start <= ordered[-1][1] + 0.001:
            ordered[-1] = (ordered[-1][0], max(ordered[-1][1], end))
        else:
            ordered.append((start, end))

    keep_ranges: list[tuple[float, float]] = []
    cursor = 0.0
    for start, end in ordered:
        if start - cursor >= 0.05:
            keep_ranges.append((cursor, start))
        cursor = max(cursor, end)
    if duration - cursor >= 0.05:
        keep_ranges.append((cursor, duration))
    if not keep_ranges:
        raise MediaError("These cuts remove the whole video.")
    if sum(end - start for start, end in keep_ranges) < 0.1:
        raise MediaError("Too little video remains after the cuts.")

    filters: list[str] = []
    inputs: list[str] = []
    for index, (start, end) in enumerate(keep_ranges):
        filters.append(
            f"[0:v:0]trim=start={start:.3f}:end={end:.3f},"
            f"setpts=PTS-STARTPTS[v{index}]"
        )
        if audio_present:
            chain = [
                f"atrim=start={start:.3f}:end={end:.3f}",
                "asetpts=PTS-STARTPTS",
            ]
            if high_pass:
                chain.append(f"highpass=f={int(high_pass_hz)}")
            if denoise:
                chain.append(f"afftdn=nr={int(noise_reduction_db)}:nf=-40")
            filters.append(f"[0:a:0]{','.join(chain)}[a{index}]")
            inputs.append(f"[v{index}][a{index}]")
        else:
            inputs.append(f"[v{index}]")

    labels = "".join(inputs)
    if audio_present:
        filters.append(f"{labels}concat=n={len(keep_ranges)}:v=1:a=1[vc][ac]")
        audio_label = "[ac]"
        if normalize:
            filters.append(
                f"[ac]loudnorm=I={float(target_lufs):.1f}:"
                f"TP={float(true_peak_db):.1f}:LRA=11[acn]"
            )
            audio_label = "[acn]"
        audio_args = ["-map", audio_label, "-c:a", "aac", "-b:a", "160k"]
    else:
        filters.append(f"{labels}concat=n={len(keep_ranges)}:v=1:a=0[vc]")
        audio_args = ["-an"]

    output.parent.mkdir(parents=True, exist_ok=True)
    result = _run(
        [
            ffmpeg_binary,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-filter_complex",
            ";".join(filters),
            "-map",
            "[vc]",
            *audio_args,
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(output),
        ],
        timeout=1800,
    )
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        raise MediaError(
            f"Could not clean the video: {(result.stderr or '').strip()[-240:]}"
        )


ASS_ALIGNMENT = {
    "bottom_left": 1,
    "bottom": 2,
    "bottom_right": 3,
    "center": 5,
    "top_left": 7,
    "top": 8,
    "top_right": 9,
}


def _ass_color(hex_color: str | None, *, alpha: int = 0) -> str:
    value = (hex_color or "#FFFFFF").lstrip("#")
    if len(value) != 6:
        value = "FFFFFF"
    red, green, blue = value[0:2], value[2:4], value[4:6]
    return f"&H{alpha & 0xFF:02X}{blue}{green}{red}".upper()


def _ass_time(seconds: float) -> str:
    centis = max(0, int(round(float(seconds) * 100)))
    hours = centis // 360000
    minutes = (centis // 6000) % 60
    secs = (centis // 100) % 60
    rest = centis % 100
    return f"{hours}:{minutes:02d}:{secs:02d}.{rest:02d}"


def _ass_text(text: str) -> str:
    cleaned = str(text).replace("\r", " ").replace("\n", " ")
    cleaned = cleaned.replace("{", "").replace("}", "").replace("\\", "")
    return cleaned.strip()


def _filter_path(path: Path) -> str:
    text = str(path).replace("\\", "/")
    return text.replace(":", "\\:").replace("'", "\\'")


def build_ass_subtitles(
    captions: list[dict[str, Any]],
    style: dict[str, Any] | None,
    *,
    width: int,
    height: int,
) -> str:
    """Create an ASS subtitle document for libass from timeline captions."""
    style = style or {}
    preset = str(style.get("preset") or "bold_block")
    scale = width / 1080.0
    font_size = max(10, int(round(float(style.get("font_size") or 64) * scale)))
    outline_width = max(
        0, int(round(float(style.get("stroke_width") or 4) * scale))
    )
    font = str(style.get("font_family") or "DejaVu Sans")
    bold = -1 if int(style.get("font_weight") or 800) >= 700 else 0
    text_color = str(style.get("color") or "#FFFFFF")
    stroke_color = str(style.get("stroke_color") or "#000000")
    background = str(style.get("background") or "#000000")
    highlight = str(style.get("highlight_color") or "#FFD400")
    if preset == "word_highlight":
        primary = _ass_color(highlight)
        outline_color = _ass_color(stroke_color)
        back_color = _ass_color("#000000", alpha=0xFF)
        border_style = 1
    elif preset == "minimal":
        primary = _ass_color(text_color)
        outline_color = _ass_color(stroke_color)
        back_color = _ass_color("#000000", alpha=0xFF)
        border_style = 1
        outline_width = max(1, outline_width // 2)
    else:
        primary = _ass_color(text_color)
        outline_color = _ass_color(background, alpha=0x30)
        back_color = _ass_color("#000000", alpha=0xFF)
        border_style = 3
    uppercase = bool(style.get("uppercase", True))
    max_words = max(1, min(12, int(style.get("max_words_per_line") or 3)))
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: None",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Default,{font},{font_size},{primary},{primary},{outline_color},"
        f"{back_color},{bold},0,0,0,100,100,0,0,{border_style},{outline_width},0,5,40,40,40,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for caption in captions:
        text = _ass_text(caption.get("text") or "")
        if not text:
            continue
        if uppercase:
            text = text.upper()
        words = text.split()
        if max_words > 0 and len(words) > max_words:
            rows = [
                " ".join(words[index : index + max_words])
                for index in range(0, len(words), max_words)
            ]
            text = "\\N".join(rows)
        start = float(caption.get("start_seconds") or 0.0)
        end = float(caption.get("end_seconds") or 0.0)
        if end <= start + 0.01:
            continue
        position = caption.get("position") or {}
        x = max(0.0, min(1.0, float(position.get("x", 0.5)))) * width
        y = max(0.0, min(1.0, float(position.get("y", 0.78)))) * height
        anchor = str(position.get("anchor") or "center")
        alignment = ASS_ALIGNMENT.get(anchor, 5)
        lines.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Default,,0,0,0,,"
            f"{{\\an{alignment}\\pos({x:.1f},{y:.1f})}}{text}"
        )
    return "\n".join(lines) + "\n"


def _overlay_xy(anchor: str, x: float, y: float) -> tuple[str, str]:
    """FFmpeg overlay x/y expressions for a normalized position and anchor."""
    px = f"W*{x:.4f}"
    py = f"H*{y:.4f}"
    if anchor == "top_left":
        return px, py
    if anchor == "top":
        return f"{px}-w/2", py
    if anchor == "top_right":
        return f"{px}-w", py
    if anchor == "bottom_left":
        return px, f"{py}-h"
    if anchor == "bottom":
        return f"{px}-w/2", f"{py}-h"
    if anchor == "bottom_right":
        return f"{px}-w", f"{py}-h"
    return f"{px}-w/2", f"{py}-h/2"


def render_timeline(
    clips: list[dict[str, Any]],
    output: Path,
    *,
    width: int,
    height: int,
    fps: float = 30.0,
    ffmpeg_binary: str = "ffmpeg",
    crf: int = 20,
    preset: str = "veryfast",
    captions: list[dict[str, Any]] | None = None,
    caption_style: dict[str, Any] | None = None,
    overlays: list[dict[str, Any]] | None = None,
    fonts_dir: Path | str | None = None,
) -> None:
    """Render timed clips into one H.264/AAC MP4 at a fixed canvas size.

    Each clip dict has: path (Path), start_seconds, end_seconds, has_audio and
    an optional transition_out {"type": "cut"|"fade", "duration_seconds"}.
    Clips are scaled and center-cropped to cover the canvas. Optional captions
    are burned in with libass (ASS), and optional overlay images (logo or
    watermark) are composited with FFmpeg overlay.
    """
    if not clips:
        raise MediaError("There are no clips to render.")
    fps_value = max(1.0, float(fps or 30.0))
    fps_text = f"{fps_value:.3f}".rstrip("0").rstrip(".")
    durations: list[float] = []
    total = 0.0
    for clip in clips:
        start = max(0.0, float(clip["start_seconds"]))
        end = float(clip["end_seconds"])
        duration = end - start
        if duration <= 0.02:
            raise MediaError("A timeline clip has an empty time range.")
        durations.append(duration)
        total += duration
    filters: list[str] = []
    concat_inputs: list[str] = []
    fade_seconds: list[float] = []
    for index, clip in enumerate(clips):
        transition = clip.get("transition_out") or {}
        fade_out = 0.0
        if (
            index < len(clips) - 1
            and str(transition.get("type") or "cut") == "fade"
        ):
            fade_out = max(0.0, min(float(transition.get("duration_seconds") or 0.0), 1.0))
        fade_seconds.append(fade_out)
    for index, (clip, duration) in enumerate(zip(clips, durations)):
        fade_in = min(fade_seconds[index - 1], duration / 2.0) if index > 0 else 0.0
        fade_out = min(fade_seconds[index], duration / 2.0) if index < len(clips) - 1 else 0.0
        video_chain = (
            f"[{index}:v]trim=duration={duration:.3f},setpts=PTS-STARTPTS,"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps_text},setsar=1"
        )
        if fade_in >= 0.05:
            video_chain += f",fade=t=in:st=0:d={fade_in:.3f}"
        if fade_out >= 0.05:
            video_chain += f",fade=t=out:st={duration - fade_out:.3f}:d={fade_out:.3f}"
        video_chain += ",format=yuv420p"
        filters.append(video_chain + f"[v{index}]")
        if clip.get("has_audio"):
            audio_chain = (
                f"[{index}:a]atrim=duration={duration:.3f},asetpts=PTS-STARTPTS,"
                "aresample=48000,"
                "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"apad=whole_dur={duration:.3f},atrim=duration={duration:.3f}"
            )
            if fade_in >= 0.05:
                audio_chain += f",afade=t=in:st=0:d={fade_in:.3f}"
            if fade_out >= 0.05:
                audio_chain += f",afade=t=out:st={duration - fade_out:.3f}:d={fade_out:.3f}"
            filters.append(audio_chain + f"[a{index}]")
        else:
            filters.append(
                f"anullsrc=r=48000:cl=stereo,atrim=duration={duration:.3f},"
                "asetpts=PTS-STARTPTS,"
                f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[a{index}]"
            )
        concat_inputs.append(f"[v{index}][a{index}]")
    filters.append(
        "".join(concat_inputs) + f"concat=n={len(clips)}:v=1:a=1[vout][aout]"
    )

    command: list[str] = [ffmpeg_binary, "-y", "-hide_banner", "-loglevel", "error"]
    for clip, duration in zip(clips, durations):
        start = max(0.0, float(clip["start_seconds"]))
        command += [
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{duration:.3f}",
            "-i",
            str(clip["path"]),
        ]

    current = "[vout]"
    style = caption_style or {}
    caption_list = captions or []
    if caption_list and str(style.get("preset") or "bold_block") != "none":
        output.parent.mkdir(parents=True, exist_ok=True)
        subtitle_path = output.parent / "captions.ass"
        subtitle_path.write_text(
            build_ass_subtitles(caption_list, style, width=width, height=height),
            encoding="utf-8",
        )
        subtitle_filter = f"subtitles=filename='{_filter_path(subtitle_path)}'"
        if fonts_dir:
            fonts_path = Path(fonts_dir)
            if fonts_path.exists():
                subtitle_filter += f":fontsdir='{_filter_path(fonts_path)}'"
        filters.append(f"{current}{subtitle_filter}[vcap]")
        current = "[vcap]"

    overlay_list = overlays or []
    for index, overlay in enumerate(overlay_list):
        input_index = len(clips) + index
        command += [
            "-loop",
            "1",
            "-framerate",
            fps_text,
            "-t",
            f"{total:.3f}",
            "-i",
            str(overlay["path"]),
        ]
        target_width = max(2, int(round(float(overlay.get("width") or 0.18) * width)))
        opacity = max(0.0, min(1.0, float(overlay.get("opacity") or 1.0)))
        position = overlay.get("position") or {}
        x_expr, y_expr = _overlay_xy(
            str(position.get("anchor") or "center"),
            max(0.0, min(1.0, float(position.get("x", 0.5)))),
            max(0.0, min(1.0, float(position.get("y", 0.5)))),
        )
        start = float(overlay.get("start_seconds") or 0.0)
        end = float(overlay.get("end_seconds") or total)
        end = min(end, total)
        filters.append(
            f"[{input_index}:v]format=rgba,scale={target_width}:-2,"
            f"colorchannelmixer=aa={opacity:.3f}[ov{index}]"
        )
        enable = f"gte(t\\,{start:.3f})*lte(t\\,{end:.3f})"
        filters.append(
            f"{current}[ov{index}]overlay=x={x_expr}:y={y_expr}:enable={enable}[vov{index}]"
        )
        current = f"[vov{index}]"
    final_label = current.strip("[]") or "vout"
    output.parent.mkdir(parents=True, exist_ok=True)
    command += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        f"[{final_label}]",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-r",
        fps_text,
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        "-t",
        f"{total:.3f}",
        str(output),
    ]
    result = _run(command, timeout=1800)
    if result.returncode != 0 or not output.exists() or output.stat().st_size == 0:
        raise MediaError(
            f"Could not render the timeline: {(result.stderr or '').strip()[-300:]}"
        )


def extract_audio_wav(video: Path, output: Path, *, ffmpeg_binary: str = "ffmpeg") -> bool:
    """Extract 16 kHz mono PCM audio. Returns False when the file has no audio stream."""
    output.parent.mkdir(parents=True, exist_ok=True)
    result = _run(
        [
            ffmpeg_binary,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(output),
        ],
        timeout=600,
    )
    return result.returncode == 0 and output.exists() and output.stat().st_size > 44


def load_wav_mono(path: Path) -> Any:
    """Load a 16 kHz mono PCM wav file as float32 samples in [-1, 1]."""
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - worker dependency
        raise MediaError("numpy is required for audio loading.") from exc
    with wave.open(str(path), "rb") as handle:
        frames = handle.readframes(handle.getnframes())
        channels = handle.getnchannels()
        width = handle.getsampwidth()
    if width != 2:
        raise MediaError("Unexpected audio sample width.")
    samples = np.frombuffer(frames, dtype=np.int16).astype("float32") / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples


def detect_scenes(
    video: Path,
    duration_seconds: float,
    *,
    max_scenes: int = 200,
    threshold: float = 27.0,
    min_scene_len: int = 15,
) -> list[dict[str, float]]:
    """Find shot boundaries with PySceneDetect. Falls back to one scene per video."""
    try:
        from scenedetect import ContentDetector, SceneManager, open_video

        video_stream = open_video(str(video))
        manager = SceneManager()
        manager.add_detector(
            ContentDetector(threshold=threshold, min_scene_len=max(1, int(min_scene_len)))
        )
        manager.detect_scenes(video_stream)
        scene_list = manager.get_scene_list(start_in_scene=True)
        scenes = [
            {
                "start_seconds": round(float(start.seconds), 3),
                "end_seconds": round(float(end.seconds), 3),
            }
            for start, end in scene_list
        ]
    except Exception as exc:  # noqa: BLE001 - scene detection failure must not block ingest
        logger.warning("Scene detection failed for %s: %s", video, exc)
        scenes = []

    cleaned: list[dict[str, float]] = []
    for scene in scenes:
        start = max(0.0, min(scene["start_seconds"], duration_seconds))
        end = max(start, min(scene["end_seconds"], duration_seconds))
        if end - start >= 0.1:
            cleaned.append({"start_seconds": round(start, 3), "end_seconds": round(end, 3)})
    if not cleaned:
        return [{"start_seconds": 0.0, "end_seconds": round(duration_seconds, 3)}]
    if len(cleaned) > max_scenes:
        head = cleaned[: max_scenes - 1]
        tail_start = head[-1]["end_seconds"]
        head.append({"start_seconds": round(tail_start, 3), "end_seconds": round(duration_seconds, 3)})
        cleaned = head
    return cleaned


def tool_available(binary: str) -> bool:
    return shutil.which(binary) is not None or Path(binary).exists()
