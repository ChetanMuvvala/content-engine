from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. All values come from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "AI Content Engine API"
    app_version: str = "0.8.0"
    environment: Literal["development", "test", "production"] = "development"
    api_prefix: str = "/api/v1"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Public URL of this API (used for OAuth callback URLs).
    api_public_url: str = "http://localhost:8000"
    # Public URL of the web app (used for redirects after OAuth).
    frontend_url: str = "http://localhost:3000"

    # PostgreSQL (Supabase)
    database_url: str | None = None
    db_min_pool_size: int = Field(default=1, ge=1, le=20)
    db_max_pool_size: int = Field(default=10, ge=1, le=50)

    # Supabase Auth (JWT verification)
    supabase_url: str | None = None
    supabase_jwt_secret: str | None = None
    supabase_jwt_audience: str = "authenticated"
    supabase_jwks_url: str | None = None

    # Object storage: private Supabase Storage bucket (backend-only secret key).
    supabase_secret_key: str | None = None
    supabase_storage_bucket: str = "content-engine"

    # Upload limits (enforced in the API and again in the worker).
    max_upload_bytes: int = Field(default=2 * 1024 * 1024 * 1024, ge=1024)
    max_video_seconds: float = Field(default=3600.0, gt=0)
    upload_url_expiry_seconds: int = Field(default=900, ge=60, le=604800)
    signed_url_expiry_seconds: int = Field(default=300, ge=30, le=3600)

    # Worker / media processing
    worker_poll_interval: float = Field(default=1.0, gt=0, le=60)
    job_lease_seconds: int = Field(default=900, ge=30)
    job_backoff_seconds: float = Field(default=5.0, ge=0)
    ffmpeg_binary: str = "ffmpeg"
    ffprobe_binary: str = "ffprobe"
    proxy_max_edge: int = Field(default=1280, ge=240)
    thumbnail_width: int = Field(default=640, ge=160)
    max_scene_keyframes: int = Field(default=40, ge=0, le=200)
    models_cache_dir: str | None = None

    # Transcription (faster-whisper)
    transcription_enabled: bool = True
    whisper_model: str = "base.en"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"

    # Embeddings (fastembed ONNX: MiniLM 384, CLIP ViT-B/32 512)
    embeddings_enabled: bool = True
    embedding_text_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_image_model: str = "Qdrant/clip-ViT-B-32-vision"

    # Gemini (AI description, category, tags)
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.5-flash-lite"

    # Long-form clip suggestions (Phase 3)
    clip_min_seconds: float = Field(default=15.0, ge=3.0, le=600.0)
    clip_max_seconds: float = Field(default=90.0, ge=5.0, le=1800.0)
    max_suggested_clips: int = Field(default=8, ge=1, le=20)

    # Reference analysis (Phase 4)
    reference_max_seconds: float = Field(default=900.0, ge=10.0, le=7200.0)
    reference_max_segments: int = Field(default=80, ge=1, le=300)
    reference_max_ai_frames: int = Field(default=16, ge=1, le=60)
    reference_cut_threshold: float = Field(default=27.0, ge=5.0, le=100.0)
    reference_min_cut_seconds: float = Field(default=0.35, ge=0.05, le=5.0)

    # Recreation engine (Phase 5)
    match_candidates: int = Field(default=8, ge=1, le=20)
    match_min_score: float = Field(default=0.35, ge=0.0, le=1.0)
    render_max_seconds: float = Field(default=300.0, ge=5.0, le=3600.0)
    render_preview_max_edge: int = Field(default=540, ge=240, le=1920)

    # Research (Phase 6): YouTube Data API v3 public metadata
    youtube_api_key: str | None = None
    youtube_api_base_url: str = "https://www.googleapis.com/youtube/v3"
    research_max_videos: int = Field(default=50, ge=5, le=100)
    research_window_videos: int = Field(default=30, ge=1, le=100)
    research_window_days: int = Field(default=90, ge=1, le=3650)
    research_min_videos: int = Field(default=5, ge=1, le=100)

    # Brand Kit and Production Studio (Phase 7)
    brand_image_max_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    brand_video_max_bytes: int = Field(default=200 * 1024 * 1024, ge=1024)
    brand_intro_max_seconds: float = Field(default=15.0, ge=1.0, le=60.0)
    brand_fonts_dir: str | None = None
    # Style kit folder (named style zips, reference clips and docs).
    style_kit_dir: str | None = None
    # User songs for music-only styles (Gym Edits, Vlog Edits).
    style_song_max_bytes: int = Field(default=60 * 1024 * 1024, ge=1024)
    # Longest clip a full-length style edit renders in one job.
    style_edit_max_seconds: float = Field(default=90.0, ge=2.0, le=600.0)
    # HyperFrames renderer for named styles (Graphite preview and full edit).
    hyperframes_version: str = "0.10.46"
    hyperframes_binary: str | None = None
    hyperframes_browser_path: str | None = None
    hyperframes_library_path: str | None = None
    hyperframes_fontconfig_file: str | None = None

    # Insights and automation (Phase 8): YouTube publishing, metrics and comments.
    # Base URLs are configurable so tests and local verification can use a
    # YouTube-API-compatible server without real credentials.
    youtube_upload_base_url: str = "https://www.googleapis.com/upload/youtube/v3"
    google_oauth_auth_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_oauth_token_url: str = "https://oauth2.googleapis.com/token"
    google_oauth_userinfo_url: str = "https://openidconnect.googleapis.com/v1/userinfo"
    comments_sync_max_results: int = Field(default=100, ge=1, le=100)

    # Google Drive OAuth + token encryption (Fernet key)
    google_oauth_client_id: str | None = None
    google_oauth_client_secret: str | None = None
    google_oauth_redirect_uri: str | None = None
    integration_encryption_key: str | None = None

    @field_validator(
        "database_url",
        "supabase_url",
        "supabase_jwt_secret",
        "supabase_jwks_url",
        "supabase_secret_key",
        "models_cache_dir",
        "brand_fonts_dir",
        "style_kit_dir",
        "hyperframes_binary",
        "hyperframes_browser_path",
        "hyperframes_library_path",
        "hyperframes_fontconfig_file",
        "gemini_api_key",
        "youtube_api_key",
        "google_oauth_client_id",
        "google_oauth_client_secret",
        "google_oauth_redirect_uri",
        "integration_encryption_key",
        mode="before",
    )
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("api_prefix")
    @classmethod
    def _check_prefix(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith("/"):
            raise ValueError("api_prefix must start with '/'.")
        return value.rstrip("/") or "/api/v1"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def supabase_issuer(self) -> str | None:
        if not self.supabase_url:
            return None
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def resolved_jwks_url(self) -> str | None:
        if self.supabase_jwks_url:
            return self.supabase_jwks_url
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        return None

    @property
    def storage_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_secret_key and self.supabase_storage_bucket)

    @property
    def embeddings_configured(self) -> bool:
        return bool(self.embeddings_enabled)

    @property
    def ai_configured(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def youtube_configured(self) -> bool:
        return bool(self.youtube_api_key)

    @property
    def drive_configured(self) -> bool:
        return bool(
            self.google_oauth_client_id
            and self.google_oauth_client_secret
            and self.integration_encryption_key
        )

    @property
    def youtube_publish_configured(self) -> bool:
        return bool(
            self.google_oauth_client_id
            and self.google_oauth_client_secret
            and self.integration_encryption_key
        )

    @property
    def resolved_google_redirect_uri(self) -> str | None:
        if not self.google_oauth_client_id or not self.google_oauth_client_secret:
            return None
        if self.google_oauth_redirect_uri:
            return self.google_oauth_redirect_uri
        return f"{self.api_public_url.rstrip('/')}{self.api_prefix}/integrations/google-drive/callback"

    @property
    def model_cache_path(self) -> Path | None:
        return Path(self.models_cache_dir) if self.models_cache_dir else None

    @property
    def brand_fonts_path(self) -> Path:
        if self.brand_fonts_dir:
            return Path(self.brand_fonts_dir)
        return Path(__file__).resolve().parents[1] / "assets" / "fonts"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
