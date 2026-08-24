from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, FieldCondition, Filter, MatchValue, PointStruct, VectorParams
from sqlalchemy import select

from settings import get_settings
from app.ingestion.chunker import chunk_text
from app.ingestion.embedder import get_document_embedder
from app.ingestion.extractor import extract_text_from_file
from app.news.fetcher import fetch_and_store_news
from app.storage import document_is_available, materialize_document
from scraper.db.models import Company, CompanyDocument, DocumentChunk
from scraper.db.session import get_session_factory
from scraper.parsers.utils import sanitize_db_text
from scraper.services.company_scraper import (
    CompanyScraperService,
    DEFAULT_DOWNLOAD_DOC_TYPES,
    is_ingestible_document,
)

logger = logging.getLogger(__name__)


class IngestionPipeline:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.embedder = get_document_embedder()
        self.qdrant = QdrantClient(url=self.settings.qdrant.url)
        self.session_factory = get_session_factory()

    def ensure_collection(self, vector_size: int) -> None:
        collections = [c.name for c in self.qdrant.get_collections().collections]
        if self.settings.qdrant.collection not in collections:
            self.qdrant.create_collection(
                collection_name=self.settings.qdrant.collection,
                vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
            )
            return
        info = self.qdrant.get_collection(self.settings.qdrant.collection)
        current_size = info.config.params.vectors.size  # type: ignore[attr-defined]
        if current_size != vector_size:
            logger.warning(
                "Recreating Qdrant collection (dim %s → %s)", current_size, vector_size
            )
            self.qdrant.delete_collection(self.settings.qdrant.collection)
            self.qdrant.create_collection(
                collection_name=self.settings.qdrant.collection,
                vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
            )

    def ingest_company(
        self,
        symbol: str,
        *,
        download_missing: bool = True,
        progress_callback: Callable[[float, str], None] | None = None,
    ) -> dict[str, int | str]:
        symbol = symbol.upper()
        session = self.session_factory()

        def report(fraction: float, message: str) -> None:
            if progress_callback:
                try:
                    progress_callback(max(0.0, min(1.0, fraction)), message)
                except Exception:
                    logger.debug("progress_callback failed", exc_info=True)

        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                raise ValueError(f"Company {symbol} not found. Run scrape first.")

            report(0.02, "Checking documents…")
            if download_missing:
                self._ensure_local_documents(session, company, symbol)

            news_count = fetch_and_store_news(session, company)

            docs = session.scalars(
                select(CompanyDocument).where(
                    CompanyDocument.company_id == company.id,
                    CompanyDocument.local_path.isnot(None),
                )
            ).all()
            docs = [
                d
                for d in docs
                if is_ingestible_document(d.doc_type, d.title)
                and document_is_available(d.local_path)
            ]

            docs_with_text = []
            total_docs = max(len(docs), 1)
            for i, doc in enumerate(docs):
                path_or_uri = doc.local_path or ""
                max_pages = (
                    self.settings.ingestion.pdf_max_pages_annual
                    if doc.doc_type == "annual_report"
                    else self.settings.ingestion.pdf_max_pages_concall
                )
                report(
                    0.05 + 0.35 * (i / total_docs),
                    f"Extracting PDF {i + 1}/{len(docs)}…",
                )
                tmp_path = None
                try:
                    local_file, is_temp = materialize_document(path_or_uri)
                    if is_temp:
                        tmp_path = local_file
                    text = extract_text_from_file(str(local_file), max_pages=max_pages)
                except FileNotFoundError:
                    logger.warning("Missing file: %s", path_or_uri)
                    continue
                finally:
                    if tmp_path is not None:
                        try:
                            tmp_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                if text.strip():
                    docs_with_text.append((doc, text))
                else:
                    logger.warning("No extractable text: %s", path_or_uri)

            if not docs_with_text:
                session.commit()
                return {
                    "documents": len(docs),
                    "documents_with_text": 0,
                    "chunks": 0,
                    "news": news_count,
                    "status": "no_documents",
                    "message": (
                        "No PDFs with extractable text. Run download-documents first: "
                        f"scraper.cli download-documents --symbol {symbol} "
                        "--doc-types annual_report,concall"
                    ),
                }

            # Clear existing chunks for this company before re-insert.
            # Use ORM delete + flush so the unique constraint is free within this transaction.
            session.query(DocumentChunk).filter(
                DocumentChunk.company_id == company.id
            ).delete(synchronize_session="fetch")
            session.flush()

            # Postgres is the single source of truth for chunk text.
            # Qdrant stores only lookup references (no duplicated content).
            report(0.42, "Chunking documents…")
            all_records: list[DocumentChunk] = []
            for doc, text in docs_with_text:
                chunks = chunk_text(
                    text,
                    chunk_size=self.settings.ingestion.chunk_size,
                    overlap=self.settings.ingestion.chunk_overlap,
                )
                for idx, content in enumerate(chunks):
                    clean = sanitize_db_text(content)
                    if not clean:
                        continue
                    row = DocumentChunk(
                        company_id=company.id,
                        source_doc_id=doc.id,
                        qdrant_point_id=str(uuid.uuid4()),
                        doc_type=doc.doc_type,
                        chunk_index=idx,
                        content=clean,
                        token_count=len(clean.split()),
                    )
                    session.add(row)
                    all_records.append(row)

            session.flush()  # assign DocumentChunk.id before Qdrant upsert
            docs_by_id = {doc.id: doc for doc, _ in docs_with_text}
            vector_size = self.embedder.vector_size
            self.ensure_collection(vector_size)
            self._delete_company_vectors(symbol)

            batch_size = 64
            total_batches = max((len(all_records) + batch_size - 1) // batch_size, 1)
            for batch_idx, i in enumerate(range(0, len(all_records), batch_size)):
                batch = all_records[i : i + batch_size]
                report(
                    0.45 + 0.50 * (batch_idx / total_batches),
                    f"Embedding batch {batch_idx + 1}/{total_batches} "
                    f"({len(all_records)} chunks)…",
                )
                vectors = self.embedder.embed([row.content for row in batch])
                points = []
                for row, vector in zip(batch, vectors):
                    doc = docs_by_id.get(row.source_doc_id)
                    payload = {
                        "chunk_id": row.id,
                        "company_symbol": symbol,
                        "document_id": row.source_doc_id,
                        "page": row.chunk_index,
                        "doc_type": row.doc_type,
                        "source_title": doc.title if doc else None,
                        "financial_year": doc.financial_year if doc else None,
                        "fiscal_period": doc.fiscal_period if doc else None,
                        "document_date": (
                            doc.document_date.isoformat()
                            if doc and doc.document_date
                            else None
                        ),
                    }
                    points.append(
                        PointStruct(
                            id=row.qdrant_point_id,
                            vector=vector,
                            payload=payload,
                        )
                    )
                self.qdrant.upsert(
                    collection_name=self.settings.qdrant.collection,
                    points=points,
                    wait=True,
                )

            session.commit()
            report(0.98, f"Indexed {len(all_records)} chunks")
            return {
                "documents": len(docs),
                "documents_with_text": len(docs_with_text),
                "chunks": len(all_records),
                "news": news_count,
                "status": "success",
            }
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def reindex_existing_chunks(
        self,
        symbol: str,
        *,
        progress_callback: Callable[[float, str], None] | None = None,
    ) -> dict[str, int | str]:
        """Rebuild Qdrant vectors from Postgres DocumentChunk rows (no PDF re-extract)."""
        symbol = symbol.upper()
        session = self.session_factory()

        def report(fraction: float, message: str) -> None:
            if progress_callback:
                try:
                    progress_callback(max(0.0, min(1.0, fraction)), message)
                except Exception:
                    logger.debug("progress_callback failed", exc_info=True)

        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                raise ValueError(f"Company {symbol} not found")

            rows = session.scalars(
                select(DocumentChunk)
                .where(DocumentChunk.company_id == company.id)
                .order_by(DocumentChunk.id.asc())
            ).all()
            if not rows:
                return {"chunks": 0, "status": "no_chunks"}

            docs = session.scalars(
                select(CompanyDocument).where(CompanyDocument.company_id == company.id)
            ).all()
            docs_by_id = {d.id: d for d in docs}

            # Ensure every chunk has a stable Qdrant point id.
            for row in rows:
                if not row.qdrant_point_id:
                    row.qdrant_point_id = str(uuid.uuid4())
            session.flush()

            vector_size = self.embedder.vector_size
            self.ensure_collection(vector_size)
            self._delete_company_vectors(symbol)

            batch_size = 16
            total_batches = max((len(rows) + batch_size - 1) // batch_size, 1)
            for batch_idx, i in enumerate(range(0, len(rows), batch_size)):
                batch = rows[i : i + batch_size]
                report(
                    0.05 + 0.9 * (batch_idx / total_batches),
                    f"Reindexing embeddings {batch_idx + 1}/{total_batches}…",
                )
                vectors = self.embedder.embed([row.content for row in batch])
                points = []
                for row, vector in zip(batch, vectors):
                    doc = docs_by_id.get(row.source_doc_id or -1)
                    points.append(
                        PointStruct(
                            id=row.qdrant_point_id,
                            vector=vector,
                            payload={
                                "chunk_id": row.id,
                                "company_symbol": symbol,
                                "document_id": row.source_doc_id,
                                "page": row.chunk_index,
                                "doc_type": row.doc_type,
                                "source_title": doc.title if doc else None,
                                "financial_year": doc.financial_year if doc else None,
                                "fiscal_period": doc.fiscal_period if doc else None,
                                "document_date": (
                                    doc.document_date.isoformat()
                                    if doc and doc.document_date
                                    else None
                                ),
                            },
                        )
                    )
                self.qdrant.upsert(
                    collection_name=self.settings.qdrant.collection,
                    points=points,
                    wait=True,
                )
                # Free batch refs promptly on memory-constrained hosts.
                del vectors, points, batch

            session.commit()
            report(1.0, f"Reindexed {len(rows)} chunks")
            return {"chunks": len(rows), "status": "success"}
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _ensure_local_documents(self, session, company: Company, symbol: str) -> None:
        candidates = session.scalars(
            select(CompanyDocument).where(
                CompanyDocument.company_id == company.id,
                CompanyDocument.local_path.is_(None),
                CompanyDocument.doc_type.in_(list(DEFAULT_DOWNLOAD_DOC_TYPES)),
            )
        ).all()
        missing = [
            d for d in candidates if is_ingestible_document(d.doc_type, d.title)
        ]
        if not missing:
            return
        logger.info("Downloading %s missing documents for %s", len(missing), symbol)
        CompanyScraperService().download_documents(symbol, doc_types=DEFAULT_DOWNLOAD_DOC_TYPES)
        session.expire_all()

    def _delete_company_vectors(self, symbol: str) -> None:
        try:
            # Delete by current payload key and legacy key (pre-refactor points).
            for key in ("company_symbol", "symbol"):
                self.qdrant.delete(
                    collection_name=self.settings.qdrant.collection,
                    points_selector=Filter(
                        must=[FieldCondition(key=key, match=MatchValue(value=symbol))]
                    ),
                )
        except Exception as exc:
            logger.warning("Qdrant delete for %s: %s", symbol, exc)
