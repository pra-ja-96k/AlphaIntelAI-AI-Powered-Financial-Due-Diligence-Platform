from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from pypdf import PdfReader


def _clean_extracted_text(text: str) -> str:
    """Remove NUL/control chars that PostgreSQL rejects in text columns."""
    if not text:
        return ""
    cleaned = text.replace("\x00", "")
    cleaned = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", " ", cleaned)
    return cleaned


def extract_text_from_file(path: str, *, max_pages: int | None = None) -> str:
    file_path = Path(path)
    if not file_path.exists():
        return ""

    suffix = file_path.suffix.lower()
    if suffix == ".pdf":
        return _clean_extracted_text(_extract_pdf(file_path, max_pages=max_pages))
    if suffix == ".zip":
        return _clean_extracted_text(_extract_zip_pdfs(file_path, max_pages=max_pages))
    if suffix in {".txt", ".html"}:
        return _clean_extracted_text(
            file_path.read_text(encoding="utf-8", errors="ignore")
        )
    return ""


def _extract_pdf(path: Path, *, max_pages: int | None = None) -> str:
    try:
        reader = PdfReader(str(path))
        parts = []
        for i, page in enumerate(reader.pages):
            if max_pages is not None and i >= max_pages:
                break
            text = page.extract_text() or ""
            if text.strip():
                parts.append(text)
        return "\n\n".join(parts)
    except Exception:
        return ""


def _extract_zip_pdfs(path: Path, *, max_pages: int | None = None) -> str:
    parts = []
    try:
        with zipfile.ZipFile(path, "r") as zf:
            for name in zf.namelist():
                if name.lower().endswith(".pdf"):
                    data = zf.read(name)
                    reader = PdfReader(io.BytesIO(data))
                    for i, page in enumerate(reader.pages):
                        if max_pages is not None and i >= max_pages:
                            break
                        text = page.extract_text() or ""
                        if text.strip():
                            parts.append(text)
    except Exception:
        return ""
    return "\n\n".join(parts)
