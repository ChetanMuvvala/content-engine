from __future__ import annotations

from enum import Enum
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.footage import FootageAsset
from app.schemas.job import Job


class CleanupCutKind(str, Enum):
    pause = "pause"
    filler = "filler"
    repeated_start = "repeated_start"
    silence = "silence"


class CleanupCut(BaseModel):
    id: str
    kind: CleanupCutKind
    start_seconds: float = Field(ge=0)
    end_seconds: float
    label: str
    detail: str
    text: str | None = None


class CleanupAudioSettings(BaseModel):
    denoise: bool = True
    high_pass: bool = True
    normalize: bool = True
    noise_reduction_db: int = Field(default=12, ge=0, le=30)
    high_pass_hz: int = Field(default=80, ge=20, le=200)
    target_lufs: float = Field(default=-14.0, ge=-24.0, le=-10.0)
    true_peak_db: float = Field(default=-1.5, ge=-9.0, le=-0.5)

    def has_action(self) -> bool:
        return self.denoise or self.high_pass or self.normalize


class CleanupPlan(BaseModel):
    footage_id: UUID
    duration_seconds: float
    cuts: list[CleanupCut] = Field(default_factory=list)
    removed_seconds: float = 0.0
    keep_seconds: float = 0.0
    audio: CleanupAudioSettings = Field(default_factory=CleanupAudioSettings)
    has_word_timestamps: bool = False
    notes: list[str] = Field(default_factory=list)


class CleanupCutRange(BaseModel):
    start_seconds: float = Field(ge=0)
    end_seconds: float


class CleanupApplyRequest(BaseModel):
    cuts: list[CleanupCutRange] = Field(default_factory=list, max_length=200)
    audio: CleanupAudioSettings = Field(default_factory=CleanupAudioSettings)


class CleanupApplyResponse(BaseModel):
    asset: FootageAsset
    job: Job
    removed_seconds: float
    cuts_applied: int
