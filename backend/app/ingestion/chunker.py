from __future__ import annotations


def chunk_text(text: str, chunk_size: int = 1000, overlap: int = 200) -> list[str]:
    text = " ".join(text.split())
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunk = text[start:end]
        if end < len(text):
            break_at = chunk.rfind(". ")
            if break_at > chunk_size // 2:
                end = start + break_at + 1
                chunk = text[start:end]
        chunks.append(chunk.strip())
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]
