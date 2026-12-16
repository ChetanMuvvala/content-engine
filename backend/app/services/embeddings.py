"""Local embedding models through fastembed (ONNX, no GPU required).

Text   -> sentence-transformers/all-MiniLM-L6-v2 -> 384 dims (footage_embeddings)
Images -> Qdrant/clip-ViT-B-32-vision             -> 512 dims (scene_embeddings)
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from app.core.config import Settings

logger = logging.getLogger(__name__)

TEXT_EMBEDDING_DIM = 384
IMAGE_EMBEDDING_DIM = 512


class EmbeddingsUnavailable(Exception):
    """Raised when the embedding model cannot be loaded or run."""


class EmbeddingService:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._text_model: Any = None
        self._image_model: Any = None
        self._lock = threading.Lock()

    def _cache_dir(self) -> str | None:
        if self._settings.model_cache_path is None:
            return None
        path = self._settings.model_cache_path / "fastembed"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

    def _get_text_model(self) -> Any:
        if self._text_model is None:
            with self._lock:
                if self._text_model is None:
                    try:
                        from fastembed import TextEmbedding

                        kwargs: dict[str, Any] = {"model_name": self._settings.embedding_text_model}
                        cache_dir = self._cache_dir()
                        if cache_dir:
                            kwargs["cache_dir"] = cache_dir
                        self._text_model = TextEmbedding(**kwargs)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Could not load the text embedding model: %s", exc)
                        raise EmbeddingsUnavailable(
                            "The text embedding model is not available in this environment."
                        ) from exc
        return self._text_model

    def _get_image_model(self) -> Any:
        if self._image_model is None:
            with self._lock:
                if self._image_model is None:
                    try:
                        from fastembed import ImageEmbedding

                        kwargs: dict[str, Any] = {"model_name": self._settings.embedding_image_model}
                        cache_dir = self._cache_dir()
                        if cache_dir:
                            kwargs["cache_dir"] = cache_dir
                        self._image_model = ImageEmbedding(**kwargs)
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Could not load the image embedding model: %s", exc)
                        raise EmbeddingsUnavailable(
                            "The image embedding model is not available in this environment."
                        ) from exc
        return self._image_model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            model = self._get_text_model()
            vectors = [list(map(float, vector)) for vector in model.embed(texts)]
        except EmbeddingsUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingsUnavailable(f"Text embedding failed: {exc}") from exc
        for vector in vectors:
            if len(vector) != TEXT_EMBEDDING_DIM:
                raise EmbeddingsUnavailable(
                    f"Unexpected text embedding dimension {len(vector)}."
                )
        return vectors

    def embed_query(self, query: str) -> list[float]:
        vectors = self.embed_texts([query.strip()])
        return vectors[0]

    def embed_images(self, paths: list[Path]) -> list[list[float]]:
        if not paths:
            return []
        try:
            model = self._get_image_model()
            vectors = [
                list(map(float, vector)) for vector in model.embed([str(path) for path in paths])
            ]
        except EmbeddingsUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EmbeddingsUnavailable(f"Image embedding failed: {exc}") from exc
        for vector in vectors:
            if len(vector) != IMAGE_EMBEDDING_DIM:
                raise EmbeddingsUnavailable(
                    f"Unexpected image embedding dimension {len(vector)}."
                )
        return vectors
