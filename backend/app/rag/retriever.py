from __future__ import annotations

import re
from datetime import date, datetime

from qdrant_client import QdrantClient
from qdrant_client.models import FieldCondition, Filter, MatchValue
from sqlalchemy import select

from settings import get_settings
from app.ingestion.embedder import get_document_embedder
from scraper.db.models import Company, CompanyDocument, DocumentChunk
from scraper.db.session import get_session_factory

# Common finance typos that hurt dense retrieval.
_QUERY_FIXES = {
    r"\bploymer\b": "polymer",
    r"\bpolymar\b": "polymer",
    r"\bpolyethlene\b": "polyethylene",
    r"\bpolypropelene\b": "polypropylene",
    r"\brelience\b": "reliance",
}

_STOPWORDS = {
    "who",
    "what",
    "when",
    "where",
    "why",
    "how",
    "is",
    "are",
    "was",
    "were",
    "the",
    "a",
    "an",
    "of",
    "to",
    "in",
    "on",
    "for",
    "and",
    "or",
    "with",
    "from",
    "about",
    "please",
    "tell",
    "me",
    "this",
    "that",
    "these",
    "those",
    "company",
    "stock",
    "share",
    "shares",
    "ltd",
    "limited",
    "india",
    "their",
    "they",
    "them",
    "does",
    "did",
    "do",
    "can",
    "could",
    "would",
    "should",
    "any",
    "some",
    "give",
    "name",
}


def normalize_query(query: str) -> str:
    out = query
    for pattern, repl in _QUERY_FIXES.items():
        out = re.sub(pattern, repl, out, flags=re.IGNORECASE)
    return out


def _extract_keywords(query: str) -> list[str]:
    """Pull distinctive tokens for lexical/Postgres fallback search."""
    q = normalize_query(query)
    keywords: list[str] = []
    # Prefer multi-word finance phrases first.
    for phrase in (
        "polymer demand",
        "polyester demand",
        "sharp decline",
        "least affected",
        "highest affected",
        "chief executive",
        "managing director",
    ):
        if phrase in q.lower():
            keywords.append(phrase)
    # Leadership / role synonyms (help factoid questions like "who is the CEO")
    if re.search(r"\bceo\b", q, re.I):
        keywords.extend(["CEO", "chief executive", "MD", "Managing Director"])
    if re.search(r"\b(cfo|chief financial)\b", q, re.I):
        keywords.extend(["CFO", "chief financial"])
    if re.search(r"\b(md|managing director)\b", q, re.I):
        keywords.extend(["MD", "Managing Director", "CEO"])
    if re.search(r"\bchairman\b", q, re.I):
        keywords.append("Chairman")

    # percentages and numbers like 22%
    keywords.extend(re.findall(r"\b\d+(?:\.\d+)?%\b", q))
    keywords.extend(re.findall(r"\b\d{1,3}\b", q))
    # domain terms + common abbreviations used on slides
    for term in (
        "polymer",
        "polyethylene",
        "polypropylene",
        "pvc",
        "pe",
        "pp",
        "petchem",
        "petrochemical",
        "demand",
        "delta",
        "ebitda",
        "margin",
        "ceo",
        "cfo",
        "chairman",
        "promoter",
        "guidance",
        "revenue",
        "attrition",
    ):
        if re.search(rf"\b{re.escape(term)}\b", q, re.IGNORECASE):
            keywords.append(term)
    # If user said polyethylene, also search slide abbreviation PE (and vice versa).
    lowered = {k.lower() for k in keywords}
    if "polyethylene" in lowered and "pe" not in lowered:
        keywords.append("PE")
    if "polypropylene" in lowered and "pp" not in lowered:
        keywords.append("PP")
    if "pe" in lowered and "polyethylene" not in lowered:
        keywords.append("polyethylene")
    if "pp" in lowered and "polypropylene" not in lowered:
        keywords.append("polypropylene")
    # fiscal hints
    keywords.extend(
        re.findall(r"\b(?:Q[1-4]|FY\d{2,4}|July|Jul|June|Jun|April|Apr)\b", q, re.I)
    )
    # General content tokens (skip stopwords) — critical for short factoid queries.
    for tok in re.findall(r"[A-Za-z][A-Za-z\-']{1,}", q):
        if tok.lower() in _STOPWORDS:
            continue
        if len(tok) < 2:
            continue
        keywords.append(tok)

    seen: set[str] = set()
    out: list[str] = []
    for k in keywords:
        key = k.lower()
        if key not in seen and len(k) >= 2:
            seen.add(key)
            out.append(k)
    return out[:12]


class RAGRetriever:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.qdrant = QdrantClient(url=self.settings.qdrant.url)
        self.embedder = get_document_embedder()
        self.session_factory = get_session_factory()

    def retrieve(self, symbol: str, query: str, limit: int | None = None) -> list[dict]:
        """Hybrid retrieval: dense vector search + keyword Postgres + recency boost."""
        symbol = symbol.upper()
        query = normalize_query(query)
        limit = limit or self.settings.ingestion.rag_top_k

        dense = self._dense_search(symbol, query, limit=max(limit, 8))
        lexical = self._keyword_search(symbol, query, limit=self.settings.ingestion.rag_keyword_limit)
        merged = self._merge_and_rerank(dense, lexical, limit=limit, query=query)
        # Stale Qdrant payloads can hydrate to empty; fall back to Postgres fulltext.
        if not merged:
            merged = self._postgres_factoid_search(symbol, query, limit=limit)
        return merged

    def _dense_search(self, symbol: str, query: str, limit: int) -> list[dict]:
        vector = self.embedder.embed_query(query)
        try:
            results = self.qdrant.search(
                collection_name=self.settings.qdrant.collection,
                query_vector=vector,
                query_filter=Filter(
                    should=[
                        FieldCondition(key="company_symbol", match=MatchValue(value=symbol)),
                        FieldCondition(key="symbol", match=MatchValue(value=symbol)),
                    ]
                ),
                limit=limit,
            )
        except Exception as exc:
            if "doesn't exist" in str(exc).lower() or "not found" in str(exc).lower():
                return []
            raise
        if not results:
            return []

        scored: list[tuple[int | None, float, dict]] = []
        for hit in results:
            payload = hit.payload or {}
            scored.append((payload.get("chunk_id"), float(hit.score or 0.0), payload))
        return self._hydrate(scored)

    def _keyword_search(self, symbol: str, query: str, limit: int) -> list[dict]:
        from sqlalchemy import or_, and_

        keywords = _extract_keywords(query)
        if not keywords:
            return []

        session = self.session_factory()
        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                return []

            # Prefer OR for short factoid questions ("who is the CEO") so a single
            # role keyword can surface the right concall chunk.
            is_factoid = bool(
                re.search(r"\b(who|what|when|where|which|name)\b", query, re.I)
            )
            core = [k for k in keywords if not k.isdigit()][:4]
            percent_terms = [k for k in keywords if "%" in k or k.isdigit()]

            and_filters = [DocumentChunk.content.ilike(f"%{term}%") for term in core[:2]]
            if percent_terms:
                and_filters.append(
                    or_(*[DocumentChunk.content.ilike(f"%{t}%") for t in percent_terms[:3]])
                )

            q = (
                session.query(DocumentChunk, CompanyDocument)
                .outerjoin(CompanyDocument, CompanyDocument.id == DocumentChunk.source_doc_id)
                .filter(DocumentChunk.company_id == company.id)
            )
            if and_filters and not is_factoid:
                q = q.filter(and_(*and_filters))
            elif keywords:
                q = q.filter(
                    or_(*[DocumentChunk.content.ilike(f"%{t}%") for t in keywords[:8]])
                )
            rows = (
                q.order_by(CompanyDocument.document_date.desc().nullslast())
                .limit(limit * 3)
                .all()
            )

            # If AND is too strict, fall back to OR on distinctive terms.
            if len(rows) < 2 and keywords:
                q = (
                    session.query(DocumentChunk, CompanyDocument)
                    .outerjoin(
                        CompanyDocument, CompanyDocument.id == DocumentChunk.source_doc_id
                    )
                    .filter(DocumentChunk.company_id == company.id)
                    .filter(
                        or_(
                            *[
                                DocumentChunk.content.ilike(f"%{t}%")
                                for t in keywords[:6]
                            ]
                        )
                    )
                )
                rows = (
                    q.order_by(CompanyDocument.document_date.desc().nullslast())
                    .limit(limit * 3)
                    .all()
                )

            # Score by keyword hit count + recency.
            scored_rows: list[tuple[float, object, object]] = []
            for row, doc in rows:
                content_l = (row.content or "").lower()
                hits = sum(1 for t in keywords if t.lower() in content_l)
                # Strong boost for exact polymer-demand slide language.
                if "polymer demand" in content_l and (
                    "-22%" in content_l or "22%" in content_l
                ):
                    hits += 5
                # Leadership intro lines from concalls / filings
                if "ceo and md" in content_l or "chief executive officer and managing director" in content_l:
                    hits += 8
                elif "ceo" in content_l and (
                    "managing director" in content_l
                    or "chief executive" in content_l
                    or " mr." in content_l
                ):
                    hits += 5
                if "joining us on this call" in content_l and "ceo" in content_l:
                    hits += 3
                doc_date = doc.document_date if doc else None
                days_old = (date.today() - doc_date).days if doc_date else 4000
                score = hits + max(0.0, 1.0 - days_old / 3650.0)
                scored_rows.append((score, row, doc))
            scored_rows.sort(key=lambda x: x[0], reverse=True)

            output: list[dict] = []
            for score, row, doc in scored_rows[:limit]:
                output.append(
                    {
                        "content": row.content,
                        "doc_type": row.doc_type,
                        "source_title": doc.title if doc else None,
                        "financial_year": doc.financial_year if doc else None,
                        "fiscal_period": doc.fiscal_period if doc else None,
                        "document_date": (
                            doc.document_date.isoformat()
                            if doc and doc.document_date
                            else None
                        ),
                        "score": 0.45 + min(0.4, score * 0.05),
                        "chunk_id": row.id,
                        "document_id": row.source_doc_id,
                        "page": row.chunk_index,
                        "match_type": "keyword",
                    }
                )
            return output
        finally:
            session.close()

    def _postgres_factoid_search(self, symbol: str, query: str, limit: int) -> list[dict]:
        """Last-resort lexical search when Qdrant hydration is empty/stale."""
        return self._keyword_search(symbol, query, limit=max(limit, 8))

    def _hydrate(self, scored: list[tuple[int | None, float, dict]]) -> list[dict]:
        chunk_ids = [cid for cid, _, _ in scored if cid is not None]
        rows_by_id: dict[int, DocumentChunk] = {}
        docs_by_id: dict[int, CompanyDocument] = {}

        if chunk_ids:
            session = self.session_factory()
            try:
                rows = session.scalars(
                    select(DocumentChunk).where(DocumentChunk.id.in_(chunk_ids))
                ).all()
                rows_by_id = {row.id: row for row in rows}
                doc_ids = {row.source_doc_id for row in rows if row.source_doc_id}
                if doc_ids:
                    docs = session.scalars(
                        select(CompanyDocument).where(CompanyDocument.id.in_(doc_ids))
                    ).all()
                    docs_by_id = {doc.id: doc for doc in docs}
            finally:
                session.close()

        output: list[dict] = []
        for chunk_id, score, payload in scored:
            row = rows_by_id.get(chunk_id) if chunk_id is not None else None
            if row is None:
                content = payload.get("content")
                if not content:
                    continue
                output.append(
                    {
                        "content": content,
                        "doc_type": payload.get("doc_type"),
                        "source_title": payload.get("source_title"),
                        "financial_year": payload.get("financial_year"),
                        "fiscal_period": payload.get("fiscal_period"),
                        "document_date": payload.get("document_date"),
                        "score": score,
                        "chunk_id": chunk_id,
                        "match_type": "dense",
                    }
                )
                continue

            doc = docs_by_id.get(row.source_doc_id or -1)
            output.append(
                {
                    "content": row.content,
                    "doc_type": row.doc_type,
                    "source_title": doc.title if doc else None,
                    "financial_year": doc.financial_year if doc else None,
                    "fiscal_period": doc.fiscal_period if doc else None,
                    "document_date": (
                        doc.document_date.isoformat()
                        if doc and doc.document_date
                        else None
                    ),
                    "score": score,
                    "chunk_id": row.id,
                    "document_id": row.source_doc_id,
                    "page": row.chunk_index,
                    "match_type": "dense",
                }
            )
        return output

    def _merge_and_rerank(
        self, dense: list[dict], lexical: list[dict], *, limit: int, query: str = ""
    ) -> list[dict]:
        by_id: dict[str, dict] = {}
        query_l = (query or "").lower()
        query_percents = set(re.findall(r"\b\d+(?:\.\d+)?%?\b", query_l))

        def key_of(item: dict) -> str:
            if item.get("chunk_id") is not None:
                return f"id:{item['chunk_id']}"
            return f"txt:{hash((item.get('content') or '')[:200])}"

        for item in dense + lexical:
            k = key_of(item)
            if k not in by_id:
                by_id[k] = item
            else:
                existing = by_id[k]
                if float(item.get("score") or 0) > float(existing.get("score") or 0):
                    merged = {**existing, **item, "score": item.get("score")}
                else:
                    merged = existing
                merged["match_type"] = "hybrid"
                by_id[k] = merged

        today = date.today()

        def rank_key(item: dict) -> tuple:
            score = float(item.get("score") or 0.0)
            doc_date = self._parse_date(item.get("document_date"))
            days_old = (today - doc_date).days if doc_date else 3650
            recency = max(0.0, 1.0 - (days_old / 3650.0))
            hybrid_bonus = 0.05 if item.get("match_type") == "hybrid" else 0.0
            keyword_bonus = 0.08 if item.get("match_type") == "keyword" else 0.0
            content_l = (item.get("content") or "").lower()
            percent_bonus = 0.0
            for p in query_percents:
                if p and (p in content_l or f"-{p}" in content_l or f"{p}%" in content_l):
                    percent_bonus += 0.12
            if "polymer demand" in content_l:
                percent_bonus += 0.1
            if "ceo" in query_l and "ceo" in content_l:
                percent_bonus += 0.15
            if "ceo" in query_l and (
                "ceo and md" in content_l
                or "chief executive officer and managing director" in content_l
            ):
                percent_bonus += 0.35
            elif "ceo" in query_l and (
                "managing director" in content_l or "chief executive" in content_l
            ):
                percent_bonus += 0.2
            return (
                score + 0.2 * recency + hybrid_bonus + keyword_bonus + percent_bonus,
                -days_old,
            )

        ranked = sorted(by_id.values(), key=rank_key, reverse=True)
        return ranked[:limit]

    @staticmethod
    def _parse_date(value: str | date | datetime | None) -> date | None:
        if not value:
            return None
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        try:
            return datetime.fromisoformat(str(value)).date()
        except ValueError:
            return None
