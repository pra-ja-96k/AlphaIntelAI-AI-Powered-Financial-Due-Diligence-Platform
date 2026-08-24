from __future__ import annotations

import logging
import tempfile
from functools import lru_cache
from pathlib import Path

from settings import get_settings

from app.storage.local import LocalStorageBackend

logger = logging.getLogger(__name__)


@lru_cache
def get_storage():
    """Return configured storage backend (local disk or AWS S3)."""
    s = get_settings()
    backend = (s.storage_backend or "local").strip().lower()
    if backend in {"s3", "aws", "aws_s3"}:
        from app.storage.s3 import S3StorageBackend

        logger.info("Using AWS S3 storage bucket=%s", s.s3_bucket)
        return S3StorageBackend()
    logger.info("Using local file storage root=%s", s.raw_data_dir)
    return LocalStorageBackend(s.raw_data_dir)


def is_s3_uri(value: str | None) -> bool:
    return bool(value) and str(value).startswith("s3://")


def document_is_available(path_or_uri: str | None) -> bool:
    """True if local file exists or S3 URI is set (object assumed uploaded)."""
    if not path_or_uri:
        return False
    if is_s3_uri(path_or_uri):
        return True
    return Path(path_or_uri).exists()


def materialize_document(path_or_uri: str) -> tuple[Path, bool]:
    """
    Ensure a local filesystem path for extraction.

    Returns (path, is_temp) — caller should delete temp files when is_temp is True.
    """
    if not path_or_uri:
        raise FileNotFoundError("Empty document path")

    if is_s3_uri(path_or_uri):
        storage = get_storage()
        suffix = Path(path_or_uri).suffix or ".pdf"
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
        tmp.close()
        dest = Path(tmp.name)
        storage.download_to_path(path_or_uri, dest)
        return dest, True

    path = Path(path_or_uri)
    if not path.exists():
        raise FileNotFoundError(path_or_uri)
    return path, False
