"""One-off: index RELIANCE July 2026 investor presentation into RAG."""
from __future__ import annotations

import uuid

from sqlalchemy import delete, select

from app.ingestion.chunker import chunk_text
from app.ingestion.embedder import get_document_embedder
from app.ingestion.extractor import extract_text_from_file
from app.ingestion.pipeline import IngestionPipeline
from qdrant_client.models import PointStruct
from scraper.db.models import Company, CompanyDocument, DocumentChunk
from scraper.db.session import get_session_factory, init_db


def main() -> None:
    init_db()
    session = get_session_factory()()
    try:
        company = session.scalar(select(Company).where(Company.symbol == "RELIANCE"))
        doc = session.get(CompanyDocument, 113)
        assert company and doc and doc.local_path
        print("doc", doc.title, doc.document_date)

        text = extract_text_from_file(doc.local_path, max_pages=80)
        print("chars", len(text), "has_-22%", "-22%" in text)

        old = session.scalars(
            select(DocumentChunk).where(DocumentChunk.source_doc_id == doc.id)
        ).all()
        old_ids = [r.qdrant_point_id for r in old]
        session.execute(delete(DocumentChunk).where(DocumentChunk.source_doc_id == doc.id))
        session.flush()

        chunks = chunk_text(text, chunk_size=1000, overlap=200)
        print("chunks", len(chunks))
        rows: list[DocumentChunk] = []
        for idx, content in enumerate(chunks):
            row = DocumentChunk(
                company_id=company.id,
                source_doc_id=doc.id,
                qdrant_point_id=str(uuid.uuid4()),
                doc_type=doc.doc_type,
                chunk_index=idx,
                content=content,
                token_count=len(content.split()),
            )
            session.add(row)
            rows.append(row)
        session.flush()

        pipe = IngestionPipeline()
        embedder = get_document_embedder()
        pipe.ensure_collection(embedder.vector_size)
        if old_ids:
            try:
                pipe.qdrant.delete(
                    collection_name=pipe.settings.qdrant.collection,
                    points_selector=old_ids,
                )
            except Exception as exc:
                print("qdrant delete old:", exc)

        batch = 64
        for i in range(0, len(rows), batch):
            part = rows[i : i + batch]
            vectors = embedder.embed([r.content for r in part])
            points = [
                PointStruct(
                    id=row.qdrant_point_id,
                    vector=vector,
                    payload={
                        "chunk_id": row.id,
                        "company_symbol": "RELIANCE",
                        "document_id": doc.id,
                        "page": row.chunk_index,
                        "doc_type": doc.doc_type,
                        "source_title": doc.title,
                        "financial_year": doc.financial_year,
                        "fiscal_period": doc.fiscal_period,
                        "document_date": (
                            doc.document_date.isoformat() if doc.document_date else None
                        ),
                    },
                )
                for row, vector in zip(part, vectors)
            ]
            pipe.qdrant.upsert(
                collection_name=pipe.settings.qdrant.collection,
                points=points,
                wait=True,
            )
            print("upserted", i, "-", i + len(part))

        session.commit()
        hits = session.scalars(
            select(DocumentChunk).where(
                DocumentChunk.source_doc_id == doc.id,
                DocumentChunk.content.ilike("%-22%"),
            )
        ).all()
        print("chunks with -22%:", len(hits))
        if hits:
            print(hits[0].content[:500])
        print("DONE")
    finally:
        session.close()


if __name__ == "__main__":
    main()
