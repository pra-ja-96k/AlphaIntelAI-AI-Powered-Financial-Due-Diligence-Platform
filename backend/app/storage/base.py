"""Document file storage — local disk or AWS S3 (industry-standard)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class StorageBackend(Protocol):
    def exists(self, key: str) -> bool: ...

    def upload_file(self, key: str, local_path: str | Path) -> str:
        """Upload and return a durable URI (local path or s3://bucket/key)."""
        ...

    def download_to_path(self, uri_or_key: str, dest: str | Path) -> Path:
        """Materialize object to dest; return dest path."""
        ...

    def is_remote_uri(self, value: str | None) -> bool: ...
