"""Named style registry for the short-form engine.

The style kits live in `style-kit/` at the repo root. This module is the one
source of truth for style ids, families, engine type and preview media. Style
engines are added in later phases; until then each style reports `built=False`
and the menu shows its real reference clip when the kit has one.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.schemas.styles import (
    StyleEngine,
    StyleFamily,
    StyleListResponse,
    StylePreviewInfo,
    StyleSummary,
)

PREVIEW_SECONDS = 4.0
PREVIEW_MAX_EDGE = 540


class StyleNotFound(Exception):
    """Raised when a style id is not in the registry."""


class StylePreviewUnavailable(Exception):
    """Raised when a style has no local reference clip or poster."""


@dataclass(frozen=True)
class StyleDefinition:
    id: str
    name: str
    family: StyleFamily
    engine: StyleEngine
    tagline: str
    description: str
    features: tuple[str, ...]
    inputs: tuple[str, ...]
    folder: str
    reference_video: str | None = None
    reference_duration_seconds: float | None = None
    reference_width: int | None = None
    reference_height: int | None = None
    source: str = "style-kit"
    built: bool = False


STYLES: tuple[StyleDefinition, ...] = (
    StyleDefinition(
        id="papercut",
        name="Papercut",
        family=StyleFamily.talking_head,
        engine=StyleEngine.hyperframes,
        tagline="Podcast clip cut like a loud editor's portfolio reel.",
        description=(
            "The 16:9 talk sits in a black 9:16 reel. It cuts to paper and "
            "grid cards with archive pictures, one red keyword per card and "
            "a new hit every second."
        ),
        features=(
            "Paper and black grid cards with archive pictures",
            "One red keyword per card",
            "Word-by-word type on the spoken word",
            "Fast impact sound and beat cuts",
        ),
        inputs=("Talking-head or podcast clip", "Word timestamps", "Optional Brand Kit"),
        folder="papercut",
        built=True,
    ),
    StyleDefinition(
        id="skylight",
        name="Skylight",
        family=StyleFamily.talking_head,
        engine=StyleEngine.hyperframes,
        tagline="Premium 9:16 podcast clip with a tracked speaker.",
        description=(
            "The speaker sits in the top half with two-tier captions. Light "
            "paper animations, B-roll and generated worlds fill the rest, "
            "with a soft focus on every cut."
        ),
        features=(
            "Tracked speaker in the top half",
            "Two-tier captions with keyword pop",
            "Light paper graphs, cards and worlds",
            "Soft focus cuts",
        ),
        inputs=(
            "40-60 s podcast or talking clip",
            "Word timestamps",
            "Optional B-roll and Brand Kit",
        ),
        folder="skylight",
        built=True,
    ),
    StyleDefinition(
        id="graphite",
        name="Graphite",
        family=StyleFamily.talking_head,
        engine=StyleEngine.hyperframes,
        tagline="White captions with a red glow word, cut to grey graph cards.",
        description=(
            "The speaker has white bold captions and one red glowing word per "
            "line. Every two seconds it hard-cuts to a grey graph-paper card "
            "with one greyscale 3D object."
        ),
        features=(
            "White captions with a red glowing keyword",
            "Grey graph-paper cards with a 3D object",
            "Hard cuts about every 2 seconds",
            "Small dry clicks, pops and shimmer",
        ),
        inputs=("Talking-head clip or voiceover", "Word timestamps", "Optional Brand Kit"),
        folder="graphite",
        built=True,
    ),
    StyleDefinition(
        id="eclipse",
        name="Eclipse",
        family=StyleFamily.talking_head,
        engine=StyleEngine.hyperframes,
        tagline="Moving posters in black, white and red around the speaker.",
        description=(
            "The speaker talks in real colour with red discs and giant words "
            "behind their head. Every phrase gets a moving poster in black, "
            "white and one red."
        ),
        features=(
            "Black, white and red poster scenes",
            "Giant objects and words behind the speaker",
            "Type that lands on the spoken words",
            "Red eclipse ending",
        ),
        inputs=("Talking-head clip or voiceover", "Word timestamps", "Optional Brand Kit"),
        folder="eclipse",
        reference_video="eclipse/eclipse_free_skill_-preview.mp4",
        reference_duration_seconds=50.133,
        reference_width=1080,
        reference_height=1920,
        built=True,
    ),
    StyleDefinition(
        id="lightbox",
        name="Lightbox",
        family=StyleFamily.talking_head,
        engine=StyleEngine.hyperframes,
        tagline="Premium speaker edit with one big idea behind the head.",
        description=(
            "The speaker talks in real colour with two-word captions under "
            "the chin. A huge word, clip or 3D object sits behind the head, "
            "then a white circle wipe opens a lit scene."
        ),
        features=(
            "White circle wipes into lit scenes",
            "Objects and clips behind the speaker",
            "Light grey 3D object scenes",
            "Two-word captions under the chin",
        ),
        inputs=(
            "Raw talking-head clip",
            "Word timestamps",
            "Optional B-roll and Brand Kit",
        ),
        folder="lightbox",
        reference_video="lightbox/lightbox_free_skill_-preview.mp4",
        reference_duration_seconds=54.967,
        reference_width=1080,
        reference_height=1920,
        built=True,
    ),
    StyleDefinition(
        id="amethyst",
        name="Amethyst",
        family=StyleFamily.talking_head,
        engine=StyleEngine.hyperframes,
        tagline="Lavender motion posters with glossy violet glass objects.",
        description=(
            "Every line becomes a lavender poster with a huge italic violet "
            "word and one glossy glass object. By default the voice is on "
            "screen without a face."
        ),
        features=(
            "Lavender posters with a dashed grid",
            "Giant italic violet display words",
            "Glossy violet glass 3D objects",
            "White bloom cuts",
        ),
        inputs=(
            "Talking take, voice note or script",
            "Word timestamps",
            "Optional face mode",
        ),
        folder="amethyst",
        reference_video="amethyst/amethyst_free_skill_-preview.mp4",
        reference_duration_seconds=28.643,
        reference_width=1080,
        reference_height=1920,
        built=True,
    ),
    StyleDefinition(
        id="cortex",
        name="Cortex",
        family=StyleFamily.talking_head,
        engine=StyleEngine.python,
        tagline="The head cracks open into a mint neon brain scene.",
        description=(
            "The frame shrinks into a halftone card, the head opens and a "
            "brain grows glowing green objects. CRT screens, mint neon words "
            "and glitches connect the talking shots."
        ),
        features=(
            "Head-open halftone card scene",
            "Mint neon words and glowing objects",
            "CRT screens and glitches",
            "Green end card",
        ),
        inputs=(
            "Talking-head clip",
            "Word timestamps",
            "Face tracking model from the kit",
        ),
        folder="cortex",
        reference_video="cortex/cortex_free_skill_-preview.mp4",
        reference_duration_seconds=21.733,
        reference_width=720,
        reference_height=1280,
        built=True,
    ),
    StyleDefinition(
        id="hyperframes",
        name="HyperFrames",
        family=StyleFamily.talking_head,
        engine=StyleEngine.hyperframes,
        tagline="Clean motion-graphics edit in your Brand Kit colours.",
        description=(
            "Built with the HyperFrames engine. Animated captions, keyword "
            "cards and simple overlays follow the speaker, with one clear "
            "idea per card and motion on the beat."
        ),
        features=(
            "Animated captions with active word",
            "Kinetic keyword cards and overlays",
            "Punch-ins and B-roll on sentence cuts",
            "Sound cues on visible actions",
        ),
        inputs=(
            "Talking-head clip or voiceover",
            "Word timestamps",
            "Optional B-roll, music and Brand Kit",
        ),
        folder="hyperframes",
        source="Freebuff account skill: hyperframes",
        built=True,
    ),
    StyleDefinition(
        id="gym-edits",
        name="Gym Edits",
        family=StyleFamily.tof,
        engine=StyleEngine.python,
        tagline="Music-only gym edit cut on every beat.",
        description=(
            "The lifter is cut out in colour in front of a band with one huge "
            "red word. Black-and-white plates flicker on the beat, with white "
            "silhouette flashes and a teal grade."
        ),
        features=(
            "Lifter cut-out in front of bold backdrops",
            "One huge red word",
            "Beat cuts, strips, clone and whip effects",
            "Teal-green grade and white flashes",
        ),
        inputs=("Workout footage", "A song you own", "No voiceover needed"),
        folder="gym-edits",
        reference_video="gym-edits/Gym-Edits-Free-Skill-Preview.mp4",
        reference_duration_seconds=20.97,
        reference_width=1280,
        reference_height=720,
        built=True,
    ),
    StyleDefinition(
        id="vlog-edits",
        name="Vlog Edits",
        family=StyleFamily.tof,
        engine=StyleEngine.python,
        tagline="Cinematic music-only travel hook cut on the beat.",
        description=(
            "A typed title, REC overlay and white silhouette flashes lead to "
            "one tall gold place name on the drop. Picture windows, whips and "
            "a warm film grade carry the hook."
        ),
        features=(
            "Typed title and REC camcorder overlay",
            "Gold place name on the drop",
            "Picture-in-picture windows and whips",
            "Warm film grade",
        ),
        inputs=("Vlog or travel footage", "A song you own", "No voiceover needed"),
        folder="vlog-edits",
        reference_video="vlog-edits/Vlog-Edits-Free-Skill-Preview.mp4",
        reference_duration_seconds=25.002,
        reference_width=1280,
        reference_height=720,
        built=True,
    ),
)

STYLES_BY_ID: dict[str, StyleDefinition] = {style.id: style for style in STYLES}


def resolve_style_kit_dir(configured: str | None = None) -> Path:
    """Resolve the style kit folder. Defaults to `<repo>/style-kit`."""
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "style-kit"


def styles_assets_dir() -> Path:
    return Path(__file__).resolve().parents[1] / "assets" / "styles"


def get_style(style_id: str) -> StyleDefinition:
    style = STYLES_BY_ID.get(style_id)
    if style is None:
        raise StyleNotFound(style_id)
    return style


def reference_video_path(
    style_id: str, *, kit_root: Path | None = None
) -> Path:
    style = get_style(style_id)
    if not style.reference_video:
        raise StylePreviewUnavailable(style_id)
    root = kit_root or resolve_style_kit_dir()
    path = root / style.reference_video
    if not path.is_file():
        raise StylePreviewUnavailable(style_id)
    return path


def poster_path(style_id: str) -> Path:
    style = get_style(style_id)
    path = styles_assets_dir() / f"{style.id}.jpg"
    if not path.is_file():
        raise StylePreviewUnavailable(style_id)
    return path


def style_preview_info(
    style: StyleDefinition, *, kit_root: Path | None = None
) -> StylePreviewInfo:
    root = kit_root or resolve_style_kit_dir()
    video_path = (
        root / style.reference_video if style.reference_video else None
    )
    has_video = bool(video_path and video_path.is_file())
    has_poster = (styles_assets_dir() / f"{style.id}.jpg").is_file()
    return StylePreviewInfo(
        sample_kind="reference_video" if has_video else "none",
        has_reference_video=has_video,
        has_poster=has_poster,
        duration_seconds=style.reference_duration_seconds if has_video else None,
        width=style.reference_width if has_video else None,
        height=style.reference_height if has_video else None,
        live_preview=style.built,
        live_preview_seconds=PREVIEW_SECONDS,
        live_preview_max_edge=PREVIEW_MAX_EDGE,
    )


def style_summary(
    style: StyleDefinition, *, kit_root: Path | None = None
) -> StyleSummary:
    return StyleSummary(
        id=style.id,
        name=style.name,
        family=style.family,
        engine=style.engine,
        tagline=style.tagline,
        description=style.description,
        features=list(style.features),
        inputs=list(style.inputs),
        built=style.built,
        source=style.source,
        preview=style_preview_info(style, kit_root=kit_root),
    )


def list_styles(*, kit_root: Path | None = None) -> StyleListResponse:
    items = [style_summary(style, kit_root=kit_root) for style in STYLES]
    return StyleListResponse(items=items, total=len(items))
