from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

HEX_COLOR = r"^#[0-9A-Fa-f]{6}$"

FontFamily = Literal["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"]
Anchor = Literal[
    "center",
    "top",
    "bottom",
    "top_left",
    "top_right",
    "bottom_left",
    "bottom_right",
]
AssetKind = Literal["logo", "watermark", "intro", "outro", "font"]


class BrandColors(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary: str = Field(default="#7C3AED", pattern=HEX_COLOR)
    secondary: str = Field(default="#22D3EE", pattern=HEX_COLOR)
    background: str = Field(default="#0A0A0A", pattern=HEX_COLOR)
    text: str = Field(default="#FFFFFF", pattern=HEX_COLOR)
    highlight: str = Field(default="#FFD400", pattern=HEX_COLOR)


class BrandFonts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    heading: FontFamily = "DejaVu Sans"
    body: FontFamily = "DejaVu Sans"
    caption: FontFamily = "DejaVu Sans"


class BrandCaptionStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: Literal["bold_block", "word_highlight", "minimal", "none"] = "bold_block"
    font_family: FontFamily = "DejaVu Sans"
    font_size: int = Field(default=64, ge=8, le=200)
    font_weight: int = Field(default=800, ge=100, le=900)
    color: str = Field(default="#FFFFFF", pattern=HEX_COLOR)
    stroke_color: str = Field(default="#000000", pattern=HEX_COLOR)
    stroke_width: int = Field(default=4, ge=0, le=20)
    background: str = Field(default="#000000", pattern=HEX_COLOR)
    uppercase: bool = True
    max_words_per_line: int = Field(default=3, ge=1, le=8)
    highlight_color: str = Field(default="#FFD400", pattern=HEX_COLOR)


class BrandTextPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(default=0.5, ge=0, le=1)
    y: float = Field(default=0.78, ge=0, le=1)
    anchor: Anchor = "center"


class BrandOverlaySlot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    asset_id: UUID | None = None
    position: BrandTextPosition = Field(default_factory=BrandTextPosition)
    width: float = Field(default=0.18, ge=0.02, le=0.9)
    opacity: float = Field(default=0.9, ge=0.05, le=1.0)


def _default_logo() -> BrandOverlaySlot:
    return BrandOverlaySlot(
        enabled=False,
        position=BrandTextPosition(x=0.08, y=0.07, anchor="top_left"),
        width=0.18,
        opacity=1.0,
    )


def _default_watermark() -> BrandOverlaySlot:
    return BrandOverlaySlot(
        enabled=False,
        position=BrandTextPosition(x=0.92, y=0.06, anchor="top_right"),
        width=0.16,
        opacity=0.85,
    )


class BrandIntroOutro(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intro_asset_id: UUID | None = None
    outro_asset_id: UUID | None = None
    use_intro: bool = True
    use_outro: bool = True


class BrandDefaultFormat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aspect_ratio: Literal["9:16", "16:9", "1:1", "4:5"] = "9:16"
    fps: float = Field(default=30.0, ge=15, le=60)
    background: str = Field(default="#0A0A0A", pattern=HEX_COLOR)


class BrandEditingStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_transition: Literal["cut", "fade"] = "cut"
    transition_duration: float = Field(default=0.3, ge=0.0, le=1.0)


class BrandKitSettings(BaseModel):
    """The settings sections stored in the brand_kits table."""

    model_config = ConfigDict(extra="forbid")

    colors: BrandColors = Field(default_factory=BrandColors)
    fonts: BrandFonts = Field(default_factory=BrandFonts)
    caption_style: BrandCaptionStyle = Field(default_factory=BrandCaptionStyle)
    text_position: BrandTextPosition = Field(default_factory=BrandTextPosition)
    logo: BrandOverlaySlot = Field(default_factory=_default_logo)
    watermark: BrandOverlaySlot = Field(default_factory=_default_watermark)
    intro_outro: BrandIntroOutro = Field(default_factory=BrandIntroOutro)
    default_format: BrandDefaultFormat = Field(default_factory=BrandDefaultFormat)
    editing_style: BrandEditingStyle = Field(default_factory=BrandEditingStyle)


SECTION_FIELDS = (
    "colors",
    "fonts",
    "caption_style",
    "text_position",
    "logo",
    "watermark",
    "intro_outro",
    "default_format",
    "editing_style",
)

ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}


class BrandAsset(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    brand_kit_id: UUID
    kind: AssetKind
    name: str
    storage_key: str
    mime_type: str | None = None
    size_bytes: int | None = None
    metadata: dict = Field(default_factory=dict)
    created_at: datetime


class BrandKit(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID | None = None
    name: str
    is_default: bool = False
    colors: BrandColors = Field(default_factory=BrandColors)
    fonts: BrandFonts = Field(default_factory=BrandFonts)
    caption_style: BrandCaptionStyle = Field(default_factory=BrandCaptionStyle)
    text_position: BrandTextPosition = Field(default_factory=BrandTextPosition)
    logo: BrandOverlaySlot = Field(default_factory=_default_logo)
    watermark: BrandOverlaySlot = Field(default_factory=_default_watermark)
    intro_outro: BrandIntroOutro = Field(default_factory=BrandIntroOutro)
    default_format: BrandDefaultFormat = Field(default_factory=BrandDefaultFormat)
    editing_style: BrandEditingStyle = Field(default_factory=BrandEditingStyle)
    assets: list[BrandAsset] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class BrandKitListResponse(BaseModel):
    items: list[BrandKit]
    total: int


class BrandKitCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    project_id: UUID | None = None
    is_default: bool = False
    colors: BrandColors | None = None
    fonts: BrandFonts | None = None
    caption_style: BrandCaptionStyle | None = None
    text_position: BrandTextPosition | None = None
    logo: BrandOverlaySlot | None = None
    watermark: BrandOverlaySlot | None = None
    intro_outro: BrandIntroOutro | None = None
    default_format: BrandDefaultFormat | None = None
    editing_style: BrandEditingStyle | None = None

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A brand kit name is required.")
        return cleaned

    @model_validator(mode="after")
    def _no_assets_yet(self) -> "BrandKitCreate":
        for slot in (self.logo, self.watermark):
            if slot is not None and slot.asset_id is not None:
                raise ValueError("Upload assets after you create the brand kit.")
        if self.intro_outro is not None and (
            self.intro_outro.intro_asset_id is not None
            or self.intro_outro.outro_asset_id is not None
        ):
            raise ValueError("Upload assets after you create the brand kit.")
        return self


class BrandKitUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    is_default: bool | None = None
    colors: BrandColors | None = None
    fonts: BrandFonts | None = None
    caption_style: BrandCaptionStyle | None = None
    text_position: BrandTextPosition | None = None
    logo: BrandOverlaySlot | None = None
    watermark: BrandOverlaySlot | None = None
    intro_outro: BrandIntroOutro | None = None
    default_format: BrandDefaultFormat | None = None
    editing_style: BrandEditingStyle | None = None

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A brand kit name is required.")
        return cleaned

    def has_changes(self) -> bool:
        return bool(self.model_fields_set)


class BrandAssetUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["logo", "watermark", "intro", "outro"]
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)
    mime_type: str | None = Field(default=None, max_length=120)


class BrandAssetUploadTarget(BaseModel):
    url: str
    method: str = "PUT"
    headers: dict[str, str] = Field(default_factory=dict)
    expires_in_seconds: int
    storage_key: str


class BrandAssetUploadResponse(BaseModel):
    asset: BrandAsset
    upload: BrandAssetUploadTarget


class BrandAssetListResponse(BaseModel):
    items: list[BrandAsset]
    total: int
