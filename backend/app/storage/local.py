from __future__ import annotations

import shutil
from pathlib import Path

from settings import get_settings


class LocalStorageBackend:
    """Store files under RAW_DATA_DIR (default ./data/raw)."""

    def __init__(self, root: str | None = None) -> None:
        self.root = Path(root or get_settings().raw_data_dir)

    def exists(self, key: str) -> bool:
        return (self.root / key).exists()

    def upload_file(self, key: str, local_path: str | Path) -> str:
        dest = self.root / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        src = Path(local_path)
        if src.resolve() != dest.resolve():
            shutil.copy2(src, dest)
        return str(dest)

    def download_to_path(self, uri_or_key: str, dest: str | Path) -> Path:
        src = Path(uri_or_key)
        if not src.is_absolute():
            src = self.root / uri_or_key
        dest_path = Path(dest)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if src.resolve() != dest_path.resolve():
            shutil.copy2(src, dest_path)
        return dest_path

    def is_remote_uri(self, value: str | None) -> bool:
        return False

    def delete(self, uri_or_key: str) -> bool:
        path = Path(uri_or_key)
        if not path.is_absolute():
            path = self.root / uri_or_key
        if path.exists() and path.is_file():
            path.unlink()
            return True
        return False

    def delete_prefix(self, prefix: str) -> int:
        folder = self.root / prefix
        if not folder.exists():
            return 0
        count = 0
        for p in folder.rglob("*"):
            if p.is_file():
                p.unlink()
                count += 1
        # remove empty dirs
        for p in sorted(folder.rglob("*"), reverse=True):
            if p.is_dir():
                try:
                    p.rmdir()
                except OSError:
                    pass
        return count
