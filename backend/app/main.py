from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from qdrant_client import QdrantClient
from sqlalchemy import desc, select

from settings import get_settings

from app.agents.orchestrator import MultiAgentAnalyzer
from app.graph.builder import GraphBuilder
from app.graph.neo4j_client import Neo4jClient
from app.ingestion.pipeline import IngestionPipeline
from app.ingestion.embedder import get_document_embedder
from app.rag.service import RAGService
from app.reports.generator import ReportGenerator
from app.services.peer_comparison import PeerComparisonService
from app.services.live_quote import fetch_live_quote
from app.services.ohlcv import fetch_ohlcv
from app.services.compare_analysis import CompareService
from app.services.ipo_analysis import IpoService
from app.services.pipeline_jobs import (
    cancel_active_jobs_for_symbol,
    cancel_pipeline_job,
    company_pipeline_status,
    get_job,
    start_pipeline_job,
)
from app.services.cache_ttl import purge_expired_caches, start_cache_purge_scheduler
from app.storage import document_is_available
from scraper.db.models import (
    Company,
    CompanyDocument,
    CompanyRatio,
    DueDiligenceReport,
    FinancialMetric,
    NewsArticle,
    YearlyFinancial,
)
from scraper.db.session import get_session_factory, init_db
from scraper.services.company_scraper import (
    CompanyScraperService,
    DEFAULT_DOWNLOAD_DOC_TYPES,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

settings = get_settings()
app = FastAPI(title="AI Financial Due Diligence Platform", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.api.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    symbol: str
    question: str = Field(min_length=2)


class MultiChatRequest(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=5)
    question: str = Field(min_length=2)


class CompareAnalysisRequest(BaseModel):
    symbols: list[str] = Field(min_length=2, max_length=5)


class SymbolRequest(BaseModel):
    symbol: str


class PipelineRunRequest(BaseModel):
    symbol: str
    skip_analyze: bool = True
    force: bool = False


class IpoAnalyzeRequest(BaseModel):
    query: str = Field(min_length=2, description="IPO / company name or symbol")
    capital_inr: float | None = Field(default=100000, ge=1000, le=100_000_000)
    risk: str = Field(default="moderate", description="conservative | moderate | aggressive")


@app.on_event("startup")
def startup() -> None:
    # Schema is owned by Alembic — apply pending revisions on boot.
    logger.info("Startup step: init_db")
    init_db()
    logger.info("Startup step done: init_db")
    # Free-tier deployment may run without Neo4j; keep API booting in degraded mode.
    logger.info("Startup step: neo4j verify")
    try:
        Neo4jClient().verify()
    except Exception as exc:
        logger.warning("Neo4j startup verify skipped: %s", exc)
    logger.info("Startup step done: neo4j verify")
    # On free-tier hosts, eager embedder init can fail at boot; load lazily on first use.
    # Expire heavy company cache (S3/PDFs/chunks) after CACHE_TTL_HOURS (default 24h).
    logger.info("Startup step: cache scheduler")
    start_cache_purge_scheduler(interval_seconds=3600)
    logger.info("Startup complete")


@app.get("/api/health")
def health():
    neo = Neo4jClient().verify()
    qdrant_ok = False
    embed_ok = False
    try:
        QdrantClient(url=settings.qdrant.url).get_collections()
        qdrant_ok = True
    except Exception as exc:
        logger.warning("Qdrant health: %s", exc)
    try:
        get_document_embedder().embed(["ok"])
        embed_ok = True
    except Exception as exc:
        logger.warning("Embedder health: %s", exc)

    return {
        "status": "ok" if neo.get("connected") and qdrant_ok and embed_ok else "degraded",
        "services": {
            "postgres": True,
            "qdrant": qdrant_ok,
            "neo4j": neo.get("connected", False),
            "embedder": embed_ok,
            "llm_provider": "groq",
            "llm_model": settings.llm.model,
            "llm_configured": bool(settings.llm.api_key),
            "storage_backend": settings.storage_backend,
            "s3_bucket": settings.s3_bucket or None,
        },
        "urls": {
            "api_docs": "/docs",
            "neo4j_browser": settings.neo4j.browser_url,
            "neo4j_connect": "bolt://localhost:7687",
            "qdrant_dashboard": settings.qdrant.dashboard_url,
        },
    }


@app.get("/api/companies")
def list_companies(
    limit: int = Query(100, le=500),
    scraped_only: bool = True,
    symbol: str | None = None,
    q: str | None = None,
):
    session = get_session_factory()()
    try:
        query = session.query(Company)
        if symbol:
            query = query.filter(Company.symbol == symbol.upper())
        elif q:
            term = f"%{q.strip()}%"
            query = query.filter(
                (Company.symbol.ilike(term)) | (Company.name.ilike(term))
            )
        if scraped_only and not q and not symbol:
            query = query.filter(Company.scrape_status == "success")
        rows = query.order_by(Company.market_cap_cr.desc().nullslast()).limit(limit).all()
        if not rows and symbol:
            row = session.query(Company).filter(Company.symbol == symbol.upper()).first()
            rows = [row] if row else []
        return [
            {
                "symbol": c.symbol,
                "name": c.name,
                "cmp": c.cmp,
                "pe": c.pe,
                "market_cap_cr": c.market_cap_cr,
                "scrape_status": c.scrape_status,
            }
            for c in rows
            if c
        ]
    finally:
        session.close()


@app.get("/api/companies/search")
def search_companies(q: str = Query(..., min_length=1), limit: int = Query(20, le=50)):
    """Search by symbol or company name (e.g. INFOSYS → INFY)."""
    session = get_session_factory()()
    try:
        term = q.strip()
        like = f"%{term}%"
        rows = (
            session.query(Company)
            .filter((Company.symbol.ilike(like)) | (Company.name.ilike(like)))
            .order_by(Company.market_cap_cr.desc().nullslast())
            .limit(limit)
            .all()
        )
        results = [
            {
                "symbol": c.symbol,
                "name": c.name,
                "cmp": c.cmp,
                "pe": c.pe,
                "market_cap_cr": c.market_cap_cr,
                "scrape_status": c.scrape_status,
                "in_database": True,
            }
            for c in rows
            if c.scrape_status == "success"
        ]

        # Resolve via screener.in when DB has no usable hit (name → ticker).
        token = term.upper().replace(" ", "")
        has_success = any(r.get("scrape_status") == "success" for r in results)
        if not has_success:
            try:
                hits = CompanyScraperService().client.search_company(term, limit=5)
            except Exception:
                hits = []
            for hit in hits:
                # screener search usually returns {id, name, url} — parse symbol from url
                url = str(hit.get("url") or hit.get("url_name") or "")
                m = re.search(r"/company/([^/]+)/", url)
                sym = (m.group(1) if m else str(hit.get("symbol") or "")).upper()
                if not sym or any(r["symbol"] == sym for r in results):
                    continue
                results.insert(
                    0,
                    {
                        "symbol": sym,
                        "name": hit.get("name") or sym,
                        "scrape_status": "pending",
                        "in_database": False,
                        "resolved_from": term,
                    },
                )

        # Offer raw ticker only if it still isn't represented.
        if (
            token.isalnum()
            and 2 <= len(token) <= 20
            and " " not in term.strip()
            and not any(r["symbol"] == token for r in results)
            and not any(
                (r.get("name") or "").lower().startswith(term.lower()) for r in results
            )
        ):
            results.append(
                {
                    "symbol": token,
                    "name": f"Scrape {token} from screener.in",
                    "scrape_status": "pending",
                    "in_database": False,
                }
            )
        return results[:limit]
    finally:
        session.close()


@app.get("/api/companies/resolve")
def resolve_company(q: str = Query(..., min_length=1)):
    """Resolve a name or alias to the canonical NSE/BSE symbol."""
    hits = search_companies(q=q, limit=5)
    if not hits:
        raise HTTPException(404, detail=f"No company match for '{q}'")
    # Prefer successful DB rows, then any real name (not 'Scrape …').
    preferred = next(
        (h for h in hits if h.get("scrape_status") == "success"),
        None,
    ) or next(
        (h for h in hits if not str(h.get("name") or "").startswith("Scrape ")),
        hits[0],
    )
    return {
        "query": q,
        "symbol": preferred["symbol"],
        "name": preferred.get("name") or preferred["symbol"],
        "resolved_from": preferred.get("resolved_from") or q,
        "scrape_status": preferred.get("scrape_status"),
        "in_database": preferred.get("in_database", False),
    }


@app.get("/api/companies/{symbol}/pipeline/status")
def pipeline_status(symbol: str):
    return company_pipeline_status(symbol.upper())


@app.post("/api/cache/purge-expired")
def cache_purge_expired():
    """Delete heavy prepare-cache assets older than CACHE_TTL_HOURS (S3 PDFs, chunks, vectors)."""
    return purge_expired_caches()


@app.post("/api/companies/{symbol}/pipeline/run")
def pipeline_run(
    symbol: str,
    skip_analyze: bool = Query(True),
    force: bool = Query(False),
):
    """Start (or instantly return cached) pipeline job with progress tracking."""
    job = start_pipeline_job(
        symbol.upper(),
        skip_analyze=skip_analyze,
        force=force,
    )
    return job.to_dict()


@app.get("/api/pipeline/jobs/{job_id}")
def pipeline_job(job_id: str):
    job = get_job(job_id)
    if not job:
        raise HTTPException(404, detail="Job not found")
    return job.to_dict()


@app.post("/api/pipeline/jobs/{job_id}/cancel")
def pipeline_job_cancel(job_id: str):
    job = cancel_pipeline_job(job_id)
    if not job:
        raise HTTPException(404, detail="Job not found")
    return job.to_dict()


@app.post("/api/companies/{symbol}/pipeline/cancel")
def pipeline_cancel_symbol(symbol: str):
    cancelled = cancel_active_jobs_for_symbol(symbol.upper())
    return {"symbol": symbol.upper(), "cancelled_job_ids": cancelled, "count": len(cancelled)}


@app.get("/api/companies/{symbol}")
def get_company(symbol: str):
    session = get_session_factory()()
    try:
        c = session.query(Company).filter(Company.symbol == symbol.upper()).first()
        if not c:
            raise HTTPException(404, detail=f"Company {symbol} not found")
        ratios = session.query(CompanyRatio).filter(CompanyRatio.company_id == c.id).all()
        return {
            "symbol": c.symbol,
            "name": c.name,
            "about": c.about,
            "cmp": c.cmp,
            "pe": c.pe,
            "market_cap_cr": c.market_cap_cr,
            "dividend_yield": c.dividend_yield,
            "website": c.website,
            "bse_url": c.bse_url,
            "nse_url": c.nse_url,
            "screener_url": c.screener_url,
            "last_scraped_at": c.last_scraped_at,
            "ratios": {r.ratio_name: r.ratio_value for r in ratios},
        }
    finally:
        session.close()


@app.get("/api/companies/{symbol}/quote/live")
def live_company_quote(symbol: str):
    """Near-real-time CMP via Yahoo Finance, with screener.in fallback."""
    session = get_session_factory()()
    try:
        c = session.query(Company).filter(Company.symbol == symbol.upper()).first()
        cached = c.cmp if c else None
        try:
            quote = fetch_live_quote(symbol.upper(), cached_cmp=cached)
        except Exception as exc:
            logger.exception("Live quote failed for %s", symbol)
            raise HTTPException(502, detail=str(exc)) from exc

        # Soft-refresh stored CMP when we got a fresh external quote.
        if c is not None and quote.get("source") in {"yahoo", "screener"} and quote.get("cmp") is not None:
            c.cmp = float(quote["cmp"])
            session.commit()
        return quote
    finally:
        session.close()


@app.get("/api/companies/{symbol}/financials")
def get_financials(symbol: str, section: str | None = None):
    session = get_session_factory()()
    try:
        c = session.query(Company).filter(Company.symbol == symbol.upper()).first()
        if not c:
            raise HTTPException(404, detail="Company not found")
        q = session.query(FinancialMetric).filter(FinancialMetric.company_id == c.id)
        if section:
            q = q.filter(FinancialMetric.section == section)
        rows = q.all()
        return [
            {
                "section": r.section,
                "metric": r.metric,
                "period": r.period,
                "value_raw": r.value_raw,
                "value_numeric": r.value_numeric,
            }
            for r in rows
        ]
    finally:
        session.close()


@app.get("/api/companies/{symbol}/financials/yearly")
def get_yearly_financials(symbol: str):
    """Return all available standalone annual Sales and PAT observations."""
    session = get_session_factory()()
    try:
        company = (
            session.query(Company)
            .filter(Company.symbol == symbol.upper())
            .first()
        )
        if not company:
            raise HTTPException(404, detail="Company not found")
        rows = (
            session.query(YearlyFinancial)
            .filter(
                YearlyFinancial.company_id == company.id,
                YearlyFinancial.basis == "standalone",
            )
            .order_by(YearlyFinancial.year.asc())
            .all()
        )
        return {
            "symbol": company.symbol,
            "basis": "standalone",
            "count": len(rows),
            "data": [
                {
                    "year": row.year,
                    "period": row.period,
                    "sales": row.sales,
                    "pat": row.pat,
                }
                for row in rows
            ],
        }
    finally:
        session.close()


@app.get("/api/companies/{symbol}/news")
def get_news(
    symbol: str,
    category: str | None = None,
    sentiment: str | None = None,
    limit: int = Query(50, le=200),
):
    session = get_session_factory()()
    try:
        c = session.query(Company).filter(Company.symbol == symbol.upper()).first()
        if not c:
            raise HTTPException(404, detail="Company not found")
        q = session.query(NewsArticle).filter(NewsArticle.company_id == c.id)
        if category:
            q = q.filter(NewsArticle.category == category)
        if sentiment:
            q = q.filter(NewsArticle.sentiment == sentiment)
        articles = q.order_by(desc(NewsArticle.published_at)).limit(limit).all()
        return [
            {
                "id": a.id,
                "title": a.title,
                "summary": a.summary,
                "url": a.url,
                "source": a.source,
                "category": a.category,
                "sentiment": a.sentiment,
                "published_at": a.published_at,
            }
            for a in articles
        ]
    finally:
        session.close()


@app.get("/api/companies/{symbol}/peers")
def get_peers(symbol: str, limit: int = Query(5, le=10)):
    try:
        return PeerComparisonService().compare(symbol.upper(), limit=limit)
    except ValueError as exc:
        raise HTTPException(404, detail=str(exc)) from exc


@app.get("/api/companies/{symbol}/documents")
def get_documents(symbol: str):
    session = get_session_factory()()
    try:
        c = session.query(Company).filter(Company.symbol == symbol.upper()).first()
        if not c:
            raise HTTPException(404, detail="Company not found")
        docs = session.query(CompanyDocument).filter(CompanyDocument.company_id == c.id).all()
        return [
            {
                "id": d.id,
                "doc_type": d.doc_type,
                "title": d.title,
                "url": d.url,
                "source": d.source,
                "financial_year": d.financial_year,
                "document_date": d.document_date.isoformat()
                if d.document_date
                else None,
                "fiscal_period": d.fiscal_period,
                "downloaded": document_is_available(d.local_path),
                "storage": "s3" if (d.local_path or "").startswith("s3://") else "local",
            }
            for d in docs
        ]
    finally:
        session.close()


@app.post("/api/companies/{symbol}/scrape")
def scrape_company(symbol: str):
    try:
        counts = CompanyScraperService().scrape_symbol(symbol.upper())
        return {"symbol": symbol.upper(), "counts": counts}
    except Exception as exc:
        logger.exception("Scrape failed")
        raise HTTPException(500, detail=str(exc)) from exc


@app.post("/api/companies/{symbol}/download-documents")
def download_documents(symbol: str):
    try:
        result = CompanyScraperService().download_documents(
            symbol.upper(), doc_types=DEFAULT_DOWNLOAD_DOC_TYPES
        )
        return {"symbol": symbol.upper(), **result}
    except Exception as exc:
        raise HTTPException(500, detail=str(exc)) from exc


@app.post("/api/companies/{symbol}/ingest")
def ingest_company(symbol: str):
    try:
        pipeline = IngestionPipeline()
        ingest_stats = pipeline.ingest_company(symbol.upper(), download_missing=True)
        if ingest_stats.get("status") == "no_documents":
            raise HTTPException(
                422,
                detail=ingest_stats.get("message", "No documents to ingest"),
            )
        graph_stats = GraphBuilder().build_for_company(symbol.upper())
        return {"ingestion": ingest_stats, "graph": graph_stats}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Ingest failed")
        raise HTTPException(500, detail=str(exc)) from exc


@app.post("/api/companies/{symbol}/reindex")
def reindex_company(symbol: str):
    """Rebuild Qdrant vectors from existing Postgres chunks (fixes stale indexes)."""
    try:
        result = IngestionPipeline().reindex_existing_chunks(symbol.upper())
        return {"symbol": symbol.upper(), "reindex": result}
    except Exception as exc:
        logger.exception("Reindex failed")
        raise HTTPException(500, detail=str(exc)) from exc


@app.post("/api/companies/{symbol}/analyze")
def analyze_company(symbol: str):
    try:
        result = MultiAgentAnalyzer().run(symbol.upper())
        report = ReportGenerator().generate(symbol.upper(), result)
        return {
            "symbol": symbol.upper(),
            "recommendation": result["recommendation"],
            "report_id": report.id,
            "pdf_url": f"/api/companies/{symbol.upper()}/report/pdf",
        }
    except Exception as exc:
        logger.exception("Analyze failed")
        raise HTTPException(500, detail=str(exc)) from exc


@app.post("/api/chat")
def chat(req: ChatRequest):
    try:
        return RAGService().answer(req.symbol.upper(), req.question)
    except Exception as exc:
        logger.exception("Chat failed")
        detail = str(exc)
        # Surface Groq free-tier rate limits clearly in the UI
        if "rate_limit" in detail.lower() or "429" in detail:
            detail = (
                "Groq rate limit reached (free tier tokens/day). "
                "Wait a few minutes and try again, or upgrade at console.groq.com."
            )
        raise HTTPException(500, detail=detail) from exc


@app.post("/api/chat/compare")
def chat_compare(req: MultiChatRequest):
    try:
        return CompareService().answer_multi(req.symbols, req.question)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Multi-chat failed")
        detail = str(exc)
        if "rate_limit" in detail.lower() or "429" in detail:
            detail = (
                "Groq rate limit reached (free tier tokens/day). "
                "Wait a few minutes and try again, or upgrade at console.groq.com."
            )
        raise HTTPException(500, detail=detail) from exc


@app.post("/api/compare/headwinds-tailwinds")
def compare_headwinds_tailwinds(req: CompareAnalysisRequest):
    try:
        return CompareService().headwinds_tailwinds(req.symbols)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Headwinds/tailwinds failed")
        detail = str(exc)
        if "rate_limit" in detail.lower() or "429" in detail:
            detail = (
                "Groq rate limit reached (free tier tokens/day). "
                "Wait a few minutes and try again, or upgrade at console.groq.com."
            )
        raise HTTPException(500, detail=detail) from exc


@app.get("/api/ipo/list")
def ipo_list(kind: str = Query("recent"), limit: int = Query(40, le=100)):
    try:
        return IpoService().list_ipos(kind=kind, limit=limit)
    except Exception as exc:
        logger.exception("IPO list failed")
        raise HTTPException(500, detail=str(exc)) from exc


@app.post("/api/ipo/analyze")
def ipo_analyze(req: IpoAnalyzeRequest):
    try:
        return IpoService().analyze(
            req.query,
            capital_inr=req.capital_inr,
            risk=req.risk,
        )
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("IPO analyze failed")
        detail = str(exc)
        if "rate_limit" in detail.lower() or "429" in detail:
            detail = (
                "Groq rate limit reached (free tier tokens/day). "
                "Wait a few minutes and try again."
            )
        raise HTTPException(500, detail=detail) from exc


@app.get("/api/companies/{symbol}/ohlcv")
def company_ohlcv(
    symbol: str,
    interval: str = Query("1d"),
    range: str = Query("1y", alias="range"),
):
    try:
        return fetch_ohlcv(symbol.upper(), interval=interval, range_=range)
    except ValueError as exc:
        raise HTTPException(400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("OHLCV failed")
        raise HTTPException(502, detail=str(exc)) from exc


@app.get("/api/companies/{symbol}/graph")
def company_graph(symbol: str):
    try:
        return GraphBuilder().get_graph_for_ui(symbol.upper())
    except Exception as exc:
        logger.exception("Graph failed")
        raise HTTPException(500, detail=str(exc)) from exc


@app.get("/api/companies/{symbol}/report")
def get_report(symbol: str):
    session = get_session_factory()()
    try:
        report = (
            session.query(DueDiligenceReport)
            .join(Company)
            .filter(Company.symbol == symbol.upper())
            .order_by(DueDiligenceReport.created_at.desc())
            .first()
        )
        if not report:
            raise HTTPException(404, detail="Report not found. Run POST /analyze first.")
        return {
            "id": report.id,
            "title": report.title,
            "rating": report.rating,
            "cmp": report.cmp,
            "content": json.loads(report.content_json or "{}"),
            "pdf_url": f"/api/companies/{symbol.upper()}/report/pdf",
        }
    finally:
        session.close()


@app.get("/api/companies/{symbol}/report/pdf")
def download_report_pdf(symbol: str):
    session = get_session_factory()()
    try:
        report = (
            session.query(DueDiligenceReport)
            .join(Company)
            .filter(Company.symbol == symbol.upper())
            .order_by(DueDiligenceReport.created_at.desc())
            .first()
        )
        if not report or not report.pdf_path:
            raise HTTPException(404, detail="PDF not found")
        path = Path(report.pdf_path)
        if not path.exists():
            raise HTTPException(404, detail=f"PDF file missing at {report.pdf_path}")
        return FileResponse(path, media_type="application/pdf", filename=path.name)
    finally:
        session.close()


@app.post("/api/pipeline/full")
def full_pipeline(req: SymbolRequest):
    sym = req.symbol.upper()
    try:
        CompanyScraperService().scrape_symbol(sym)
        CompanyScraperService().download_documents(sym, doc_types=DEFAULT_DOWNLOAD_DOC_TYPES)
        ingest = IngestionPipeline().ingest_company(sym, download_missing=False)
        if ingest.get("status") == "no_documents":
            raise HTTPException(422, detail=ingest.get("message"))
        GraphBuilder().build_for_company(sym)
        analysis = MultiAgentAnalyzer().run(sym)
        report = ReportGenerator().generate(sym, analysis)
        return {
            "symbol": sym,
            "recommendation": analysis["recommendation"],
            "report_id": report.id,
            "ingestion": ingest,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Pipeline failed")
        raise HTTPException(500, detail=str(exc)) from exc
