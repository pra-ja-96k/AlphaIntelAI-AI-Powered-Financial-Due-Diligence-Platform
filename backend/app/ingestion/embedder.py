from __future__ import annotations

import logging
import threading
from functools import lru_cache
from typing import Protocol

import httpx

from settings import get_settings

logger = logging.getLogger(__name__)


class EmbedderBackend(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        ...

    @property
    def vector_size(self) -> int:
        ...


class FastEmbedBackend:
    """Primary embedder — runs inside Docker without Ollama."""

    def __init__(self) -> None:
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name="BAAI/bge-small-en-v1.5")
        self._vector_size = 384

    @property
    def vector_size(self) -> int:
        return self._vector_size

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [list(vec) for vec in self._model.embed(texts)]


class OllamaEmbedBackend:
    """Fallback when FastEmbed unavailable."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._vector_size: int | None = None

    @property
    def vector_size(self) -> int:
        if self._vector_size is None:
            self._vector_size = len(self.embed(["dimension probe"]))
        return self._vector_size

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        with httpx.Client(base_url=self.settings.ollama.base_url, timeout=120.0) as client:
            for text in texts:
                last_error: Exception | None = None
                for path, payload in [
                    ("/api/embed", {"model": self.settings.ollama.embed_model, "input": text}),
                    (
                        "/api/embeddings",
                        {"model": self.settings.ollama.embed_model, "prompt": text},
                    ),
                ]:
                    try:
                        response = client.post(path, json=payload)
                        response.raise_for_status()
                        data = response.json()
                        if "embeddings" in data and data["embeddings"]:
                            vectors.append(data["embeddings"][0])
                            break
                        if "embedding" in data:
                            vectors.append(data["embedding"])
                            break
                    except Exception as exc:
                        last_error = exc
                        continue
                else:
                    raise RuntimeError(f"Ollama embedding failed: {last_error}")
        return vectors


@lru_cache(maxsize=1)
def get_embedder() -> EmbedderBackend:
    """Load embedding backend once per process."""
    try:
        backend = FastEmbedBackend()
        backend.embed(["health check"])
        logger.info("Using FastEmbed backend (BAAI/bge-small-en-v1.5)")
        return backend
    except Exception as exc:
        logger.warning("FastEmbed unavailable (%s), falling back to Ollama", exc)
        return OllamaEmbedBackend()


class DocumentEmbedder:
    def __init__(self, backend: EmbedderBackend | None = None) -> None:
        # Prefer shared backend so even ad-hoc DocumentEmbedder() reuse the model.
        self._backend = backend or get_embedder()

    @property
    def vector_size(self) -> int:
        return self._backend.vector_size

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return self._backend.embed(texts)

    def embed_query(self, text: str) -> list[float]:
        return self.embed([text])[0]


_document_embedder: DocumentEmbedder | None = None
_document_embedder_lock = threading.Lock()


def get_document_embedder() -> DocumentEmbedder:
    """Process-wide singleton used by API, ingest, and RAG."""
    global _document_embedder
    if _document_embedder is None:
        with _document_embedder_lock:
            if _document_embedder is None:
                _document_embedder = DocumentEmbedder(backend=get_embedder())
                logger.info("DocumentEmbedder singleton ready (vector_size=%s)", _document_embedder.vector_size)
    return _document_embedder
