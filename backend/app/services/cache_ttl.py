"""24h prepare-cache TTL: expire heavy company assets (S3/PDFs/chunks) to control storage cost."""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select

from app.ingestion.pipeline import IngestionPipeline
from app.storage import get_storage, is_s3_uri
from scraper.db.models import Company, CompanyDocument, DocumentChunk
from scraper.db.session import get_session_factory
from settings import get_settings

logger = logging.getLogger(__name__)

_purge_thread: threading.Thread | None = None
_purge_stop = threading.Event()


def cache_ttl() -> timedelta:
    hours = max(1, int(get_settings().cache_ttl_hours or 24))
    return timedelta(hours=hours)


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def company_cache_anchor(session, company: Company) -> datetime | None:
    """Newest prepare timestamp used for TTL (chunks preferred, else scrape/update)."""
    latest_chunk = session.scalar(
        select(func.max(DocumentChunk.created_at)).where(
            DocumentChunk.company_id == company.id
        )
    )
    candidates = [
        _aware(latest_chunk),
        _aware(company.last_scraped_at),
        _aware(company.updated_at),
    ]
    present = [c for c in candidates if c is not None]
    return max(present) if present else None


def is_cache_fresh(session, company: Company, *, now: datetime | None = None) -> bool:
    anchor = company_cache_anchor(session, company)
    if not anchor:
        return False
    now = now or datetime.now(timezone.utc)
    return (now - anchor) <= cache_ttl()


def cache_expiry_info(session, company: Company) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    anchor = company_cache_anchor(session, company)
    ttl = cache_ttl()
    if not anchor:
        return {
            "cache_ttl_hours": int(ttl.total_seconds() // 3600),
            "cached_at": None,
            "expires_at": None,
            "fresh": False,
            "seconds_remaining": 0,
        }
    expires = anchor + ttl
    remaining = max(0, int((expires - now).total_seconds()))
    return {
        "cache_ttl_hours": int(ttl.total_seconds() // 3600),
        "cached_at": anchor.isoformat(),
        "expires_at": expires.isoformat(),
        "fresh": now <= expires,
        "seconds_remaining": remaining,
    }


def purge_company_heavy_cache(symbol: str) -> dict[str, Any]:
    """
    Remove expensive assets for a company:
    - S3 / local PDF files
    - Qdrant vectors
    - document_chunks rows
    - clear local_path on company_documents (keep metadata URLs)

    Light Postgres profile (name, cmp, ratios) can stay for search; next prep re-downloads.
    """
    symbol = symbol.upper().strip()
    session = get_session_factory()()
    deleted_files = 0
    deleted_chunks = 0
    try:
        company = session.scalar(select(Company).where(Company.symbol == symbol))
        if not company:
            return {"symbol": symbol, "purged": False, "reason": "not_found"}

        docs = session.scalars(
            select(CompanyDocument).where(CompanyDocument.company_id == company.id)
        ).all()

        storage = get_storage()
        for doc in docs:
            path = (doc.local_path or "").strip()
            if not path:
                continue
            try:
                if is_s3_uri(path) or hasattr(storage, "delete"):
                    if storage.delete(path):
                        deleted_files += 1
                else:
                    p = Path(path)
                    if p.exists() and p.is_file():
                        p.unlink()
                        deleted_files += 1
            except Exception as exc:
                logger.warning("Failed delete %s: %s", path, exc)
            doc.local_path = None

        # Also wipe company prefix folder / s3 prefix
        try:
            if hasattr(storage, "delete_prefix"):
                deleted_files += int(storage.delete_prefix(f"companies/{symbol}") or 0)
        except Exception as exc:
            logger.warning("Prefix delete %s: %s", symbol, exc)

        IngestionPipeline()._delete_company_vectors(symbol)

        result = session.execute(
            delete(DocumentChunk).where(DocumentChunk.company_id == company.id)
        )
        deleted_chunks = result.rowcount or 0

        # Force re-prepare next time
        company.scrape_status = "expired"
        company.updated_at = datetime.now(timezone.utc)
        session.commit()

        logger.info(
            "Purged cache for %s files=%s chunks=%s",
            symbol,
            deleted_files,
            deleted_chunks,
        )
        return {
            "symbol": symbol,
            "purged": True,
            "deleted_files": deleted_files,
            "deleted_chunks": int(deleted_chunks),
        }
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def purge_expired_caches() -> dict[str, Any]:
    """Purge all companies whose prepare-cache is older than TTL."""
    session = get_session_factory()()
    purged: list[str] = []
    skipped = 0
    try:
        companies = session.scalars(select(Company)).all()
        symbols = []
        for c in companies:
            if not is_cache_fresh(session, c):
                # only purge if there is something heavy to remove
                chunk_n = session.scalar(
                    select(func.count())
                    .select_from(DocumentChunk)
                    .where(DocumentChunk.company_id == c.id)
                ) or 0
                docs_with_files = session.scalars(
                    select(CompanyDocument).where(
                        CompanyDocument.company_id == c.id,
                        CompanyDocument.local_path.isnot(None),
                    )
                ).all()
                if chunk_n > 0 or docs_with_files:
                    symbols.append(c.symbol)
                else:
                    skipped += 1
    finally:
        session.close()

    for sym in symbols:
        try:
            purge_company_heavy_cache(sym)
            purged.append(sym)
        except Exception as exc:
            logger.exception("Purge failed for %s: %s", sym, exc)

    return {
        "cache_ttl_hours": int(cache_ttl().total_seconds() // 3600),
        "purged_symbols": purged,
        "purged_count": len(purged),
        "skipped_already_light": skipped,
    }


def _purge_loop(interval_seconds: int = 3600) -> None:
    while not _purge_stop.wait(interval_seconds):
        try:
            result = purge_expired_caches()
            logger.info("Scheduled cache purge: %s", result)
        except Exception:
            logger.exception("Scheduled cache purge failed")


def start_cache_purge_scheduler(interval_seconds: int = 3600) -> None:
    global _purge_thread
    if _purge_thread and _purge_thread.is_alive():
        return
    _purge_stop.clear()
    _purge_thread = threading.Thread(
        target=_purge_loop,
        kwargs={"interval_seconds": interval_seconds},
        name="cache-ttl-purge",
        daemon=True,
    )
    _purge_thread.start()
    logger.info(
        "Cache TTL purge scheduler started (every %ss, ttl=%sh)",
        interval_seconds,
        int(cache_ttl().total_seconds() // 3600),
    )
