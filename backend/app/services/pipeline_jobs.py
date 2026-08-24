"""Async due-diligence pipeline jobs with progress + ETA.

Skips stages that are already complete so previously visited companies
return quickly (cache hit on Postgres / Qdrant / Neo4j data).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from app.agents.orchestrator import MultiAgentAnalyzer
from app.graph.builder import GraphBuilder
from app.ingestion.pipeline import IngestionPipeline
from app.reports.generator import ReportGenerator
from app.storage import document_is_available
from app.services.cache_ttl import (
    cache_expiry_info,
    is_cache_fresh,
    purge_company_heavy_cache,
)
from scraper.db.models import Company, CompanyDocument, DocumentChunk, DueDiligenceReport
from scraper.db.session import get_session_factory
from scraper.services.company_scraper import (
    CompanyScraperService,
    DEFAULT_DOWNLOAD_DOC_TYPES,
)

logger = logging.getLogger(__name__)

# Empirical stage durations (seconds) — ingest scales with PDF count.
STAGE_ETA_SECONDS = {
    "scrape": 25,
    "download": 45,
    "ingest": 900,  # large names like RELIANCE (~50+ PDFs)
    "analyze": 120,
}

STAGE_WEIGHTS = {
    "scrape": 10,
    "download": 15,
    "ingest": 60,
    "analyze": 15,
}


class PipelineCancelled(Exception):
    """Raised when a user cancels an in-flight prepare job."""


@dataclass
class PipelineJob:
    job_id: str
    symbol: str
    status: str = "queued"  # queued | running | completed | failed | cached | cancelled
    stage: str = "queued"
    percent: float = 0.0
    message: str = ""
    eta_seconds: int | None = None
    skip_analyze: bool = False
    error: str | None = None
    result: dict[str, Any] = field(default_factory=dict)
    cancel_requested: bool = False
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    started_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "symbol": self.symbol,
            "status": self.status,
            "stage": self.stage,
            "percent": round(self.percent, 1),
            "message": self.message,
            "eta_seconds": self.eta_seconds,
            "eta_human": _format_eta(self.eta_seconds),
            "error": self.error,
            "result": self.result,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


_jobs: dict[str, PipelineJob] = {}
_lock = threading.Lock()


def _format_eta(seconds: int | None) -> str | None:
    if seconds is None:
        return None
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"~{seconds}s"
    mins, secs = divmod(seconds, 60)
    if mins < 60:
        return f"~{mins}m {secs}s" if secs else f"~{mins}m"
    hours, mins = divmod(mins, 60)
    return f"~{hours}h {mins}m"


def get_job(job_id: str) -> PipelineJob | None:
    with _lock:
        return _jobs.get(job_id)


def cancel_pipeline_job(job_id: str) -> PipelineJob | None:
    """Request cancel; worker stops between stages. Immediate if already terminal."""
    job = get_job(job_id)
    if not job:
        return None
    if job.status in {"completed", "failed", "cached", "cancelled"}:
        return job
    job.cancel_requested = True
    _touch(
        job,
        status="cancelled",
        stage="cancelled",
        message="Cancelled by user",
        eta_seconds=None,
        error=None,
    )
    return job


def cancel_active_jobs_for_symbol(symbol: str) -> list[str]:
    symbol = symbol.upper().strip()
    cancelled: list[str] = []
    with _lock:
        jobs = list(_jobs.values())
    for job in jobs:
        if job.symbol == symbol and job.status in {"queued", "running"}:
            if cancel_pipeline_job(job.job_id):
                cancelled.append(job.job_id)
    return cancelled


def _ensure_not_cancelled(job: PipelineJob) -> None:
    if job.cancel_requested or job.status == "cancelled":
        raise PipelineCancelled("Pipeline cancelled by user")


def _touch(job: PipelineJob, **kwargs: Any) -> None:
    for key, value in kwargs.items():
        setattr(job, key, value)
    job.updated_at = datetime.now(timezone.utc).isoformat()


def company_pipeline_status(symbol: str) -> dict[str, Any]:
    """Inspect what is already cached for a company."""
    symbol = symbol.upper().strip()
    session = get_session_factory()()
    try:
        company = session.scalar(select(Company).where(Company.symbol == symbol))
        if not company:
            return {
                "symbol": symbol,
                "exists": False,
                "ready_for_chat": False,
                "cached": False,
                "stages": {
                    "scraped": False,
                    "documents_downloaded": False,
                    "ingested": False,
                    "report": False,
                },
                "counts": {},
                "estimated_full_pipeline_seconds": sum(STAGE_ETA_SECONDS.values()),
                "estimated_full_pipeline_human": _format_eta(
                    sum(STAGE_ETA_SECONDS.values())
                ),
            }

        scraped = company.scrape_status == "success"
        docs = session.scalars(
            select(CompanyDocument).where(CompanyDocument.company_id == company.id)
        ).all()
        downloadable = [
            d for d in docs if d.doc_type in DEFAULT_DOWNLOAD_DOC_TYPES
        ]
        downloaded = [
            d for d in downloadable if document_is_available(d.local_path)
        ]
        documents_downloaded = bool(downloadable) and len(downloaded) >= min(
            max(1, len(downloadable) // 2),
            12,  # enough recent filings for useful chat without waiting on every PDF
        )
        # If scrape found no downloadable docs yet, treat download as incomplete.
        if scraped and not downloadable:
            documents_downloaded = False

        chunk_count = session.scalar(
            select(func.count())
            .select_from(DocumentChunk)
            .where(DocumentChunk.company_id == company.id)
        ) or 0
        ingested = chunk_count > 0
        docs_count = len(docs)
        downloaded_count = len(downloaded)

        report = session.scalar(
            select(DueDiligenceReport)
            .where(DueDiligenceReport.company_id == company.id)
            .order_by(DueDiligenceReport.created_at.desc())
            .limit(1)
        )
        has_report = report is not None

        ttl_info = cache_expiry_info(session, company)
        fresh = is_cache_fresh(session, company)
        ready_for_chat = scraped and ingested and fresh

        # Expired prepare-cache: drop heavy assets so S3/disk don't grow forever
        if scraped and ingested and not fresh:
            try:
                session.close()
                purge_company_heavy_cache(symbol)
                session = get_session_factory()()
                company = session.scalar(select(Company).where(Company.symbol == symbol))
                scraped = bool(company and company.scrape_status == "success")
                chunk_count = 0
                ingested = False
                documents_downloaded = False
                downloaded_count = 0
                ready_for_chat = False
                ttl_info = {
                    **ttl_info,
                    "fresh": False,
                    "purged_on_read": True,
                    "seconds_remaining": 0,
                }
            except Exception as exc:
                logger.warning("Auto-purge expired cache for %s failed: %s", symbol, exc)

        remaining = []
        if (not scraped) or (company is not None and company.scrape_status == "expired"):
            remaining.append("scrape")
            scraped = False
        if scraped and not documents_downloaded:
            remaining.append("download")
        if not ingested:
            remaining.append("ingest")

        eta = sum(STAGE_ETA_SECONDS[s] for s in remaining) if remaining else 0

        return {
            "symbol": symbol,
            "name": company.name if company else None,
            "exists": True,
            "ready_for_chat": ready_for_chat,
            "cached": ready_for_chat,
            "cache": ttl_info,
            "stages": {
                "scraped": scraped,
                "documents_downloaded": documents_downloaded,
                "ingested": ingested,
                "report": has_report,
            },
            "counts": {
                "documents": docs_count,
                "downloaded": downloaded_count,
                "chunks": int(chunk_count),
            },
            "remaining_stages": remaining,
            "estimated_remaining_seconds": eta,
            "estimated_remaining_human": _format_eta(eta) if remaining else "~0s (cached)",
            "estimated_full_pipeline_seconds": sum(STAGE_ETA_SECONDS.values()),
            "estimated_full_pipeline_human": _format_eta(
                sum(STAGE_ETA_SECONDS.values())
            ),
        }
    finally:
        session.close()


def start_pipeline_job(
    symbol: str,
    *,
    skip_analyze: bool = True,
    force: bool = False,
) -> PipelineJob:
    symbol = symbol.upper().strip()
    status = company_pipeline_status(symbol)

    job = PipelineJob(
        job_id=str(uuid.uuid4()),
        symbol=symbol,
        skip_analyze=skip_analyze,
    )

    if status.get("ready_for_chat") and not force and skip_analyze:
        # Already cached — instant return, optional report still missing is OK for chat.
        _touch(
            job,
            status="cached",
            stage="done",
            percent=100.0,
            message="Company already prepared — loading from cache",
            eta_seconds=0,
            result={"cached": True, "status": status},
        )
        with _lock:
            _jobs[job.job_id] = job
        return job

    if (
        status.get("ready_for_chat")
        and status.get("stages", {}).get("report")
        and not force
        and not skip_analyze
    ):
        _touch(
            job,
            status="cached",
            stage="done",
            percent=100.0,
            message="Full pipeline already complete — loading from cache",
            eta_seconds=0,
            result={"cached": True, "status": status},
        )
        with _lock:
            _jobs[job.job_id] = job
        return job

    with _lock:
        _jobs[job.job_id] = job

    thread = threading.Thread(
        target=_run_pipeline,
        args=(job.job_id, force),
        daemon=True,
        name=f"pipeline-{symbol}",
    )
    thread.start()
    return job


def _planned_stages(status: dict[str, Any], skip_analyze: bool, force: bool) -> list[str]:
    if force:
        stages = ["scrape", "download", "ingest"]
        if not skip_analyze:
            stages.append("analyze")
        return stages

    stages: list[str] = []
    st = status.get("stages") or {}
    if not st.get("scraped"):
        stages.append("scrape")
    if not st.get("documents_downloaded"):
        stages.append("download")
    if not st.get("ingested"):
        stages.append("ingest")
    if not skip_analyze and not st.get("report"):
        stages.append("analyze")
    # Always ensure scrape runs first if company does not exist
    if not status.get("exists") and "scrape" not in stages:
        stages.insert(0, "scrape")
    return stages or ["done"]


def _run_pipeline(job_id: str, force: bool) -> None:
    job = get_job(job_id)
    if not job:
        return

    symbol = job.symbol
    job.started_at = time.time()
    _touch(job, status="running", message="Starting pipeline…")

    try:
        status = company_pipeline_status(symbol)
        stages = _planned_stages(status, job.skip_analyze, force)
        if stages == ["done"]:
            _touch(
                job,
                status="cached",
                stage="done",
                percent=100.0,
                message="Nothing to do — already cached",
                eta_seconds=0,
                result={"cached": True, "status": status},
            )
            return

        total_weight = sum(STAGE_WEIGHTS[s] for s in stages)
        done_weight = 0.0

        def set_progress(stage: str, within: float, message: str) -> None:
            """within is 0..1 progress inside the current stage."""
            weight = STAGE_WEIGHTS.get(stage, 10)
            pct = ((done_weight + weight * within) / total_weight) * 100
            remaining_weight = total_weight - (done_weight + weight * within)
            # Rough ETA: scale remaining weight by typical full-pipeline seconds
            typical_total = sum(STAGE_ETA_SECONDS[s] for s in stages)
            eta = int((remaining_weight / total_weight) * typical_total) if total_weight else 0
            _touch(
                job,
                stage=stage,
                percent=min(99.0, pct),
                message=message,
                eta_seconds=eta,
            )

        scraper = CompanyScraperService()
        result: dict[str, Any] = {"stages_run": [], "skipped": []}

        for stage in stages:
            _ensure_not_cancelled(job)
            if stage == "scrape":
                set_progress("scrape", 0.1, f"Scraping {symbol} from screener.in…")
                counts = scraper.scrape_symbol(symbol)
                _ensure_not_cancelled(job)
                result["scrape"] = counts
                result["stages_run"].append("scrape")
                set_progress("scrape", 1.0, "Scrape complete")
            elif stage == "download":
                set_progress("download", 0.05, "Downloading PDFs…")

                def on_dl_progress(fraction: float, message: str) -> None:
                    _ensure_not_cancelled(job)
                    set_progress("download", 0.05 + 0.9 * fraction, message)

                # Cap docs so Telegram prep doesn't hang for 30–60+ files on slow networks.
                dl = scraper.download_documents(
                    symbol,
                    doc_types=DEFAULT_DOWNLOAD_DOC_TYPES,
                    max_docs=20,
                    progress_callback=on_dl_progress,
                )
                _ensure_not_cancelled(job)
                result["download"] = dl
                result["stages_run"].append("download")
                set_progress(
                    "download",
                    1.0,
                    f"Downloaded {dl.get('downloaded', 0)} PDFs "
                    f"(skipped {dl.get('skipped', 0)}, failed {dl.get('failed', 0)})",
                )
            elif stage == "ingest":
                set_progress("ingest", 0.02, "Extracting & embedding documents…")

                def on_ingest_progress(fraction: float, message: str) -> None:
                    # Keep room for graph build at the end of this stage.
                    _ensure_not_cancelled(job)
                    set_progress("ingest", 0.02 + 0.83 * fraction, message)

                ingest = IngestionPipeline().ingest_company(
                    symbol,
                    download_missing=True,
                    progress_callback=on_ingest_progress,
                )
                _ensure_not_cancelled(job)
                if ingest.get("status") == "no_documents":
                    raise RuntimeError(
                        ingest.get("message")
                        or "No documents to ingest. Try again after download."
                    )
                set_progress("ingest", 0.90, "Building knowledge graph…")
                graph = GraphBuilder().build_for_company(symbol)
                _ensure_not_cancelled(job)
                result["ingestion"] = ingest
                result["graph"] = graph
                result["stages_run"].append("ingest")
                set_progress("ingest", 1.0, "Ingest & graph complete")
            elif stage == "analyze":
                set_progress("analyze", 0.1, "Running multi-agent analysis (Groq)…")
                analysis = MultiAgentAnalyzer().run(symbol)
                _ensure_not_cancelled(job)
                set_progress("analyze", 0.8, "Generating PDF report…")
                report = ReportGenerator().generate(symbol, analysis)
                _ensure_not_cancelled(job)
                result["analyze"] = {
                    "recommendation": analysis.get("recommendation"),
                    "report_id": report.id,
                }
                result["stages_run"].append("analyze")
                set_progress("analyze", 1.0, "Analysis complete")

            done_weight += STAGE_WEIGHTS[stage]

        # Mark stages that were already done
        for name, ok in (status.get("stages") or {}).items():
            mapped = {
                "scraped": "scrape",
                "documents_downloaded": "download",
                "ingested": "ingest",
                "report": "analyze",
            }.get(name)
            if ok and mapped and mapped not in result["stages_run"]:
                if job.skip_analyze and mapped == "analyze":
                    continue
                result["skipped"].append(mapped)

        _ensure_not_cancelled(job)
        final_status = company_pipeline_status(symbol)
        _touch(
            job,
            status="completed",
            stage="done",
            percent=100.0,
            message="Pipeline complete — company ready",
            eta_seconds=0,
            result={**result, "status": final_status},
        )
    except PipelineCancelled:
        _touch(
            job,
            status="cancelled",
            stage="cancelled",
            message="Cancelled by user",
            eta_seconds=None,
            error=None,
        )
        logger.info("Pipeline job %s cancelled for %s", job_id, symbol)
    except Exception as exc:
        if job.cancel_requested or job.status == "cancelled":
            _touch(
                job,
                status="cancelled",
                stage="cancelled",
                message="Cancelled by user",
                eta_seconds=None,
                error=None,
            )
            return
        logger.exception("Pipeline job %s failed for %s", job_id, symbol)
        _touch(
            job,
            status="failed",
            message="Pipeline failed",
            error=str(exc),
            eta_seconds=None,
        )
