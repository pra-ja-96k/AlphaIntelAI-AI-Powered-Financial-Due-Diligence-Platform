from __future__ import annotations

import hashlib
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import delete, select

from scraper.client import ScreenerClient
from settings import get_settings
from scraper.db.models import (
    Company,
    CompanyDocument,
    CompanyPeer,
    CompanyRatio,
    FinancialMetric,
    PricePoint,
    ScrapeLog,
    YearlyFinancial,
)
from scraper.db.session import get_session_factory
from scraper.parsers.company import parse_company_page
from scraper.parsers.documents import parse_documents
from scraper.parsers.peers import parse_peers_html
from scraper.parsers.anand_rathi_peers import (
    anand_rathi_peer_url,
    extract_bse_code,
    parse_anand_rathi_peers_html,
)
from scraper.parsers.moneycontrol_peers import (
    fetch_moneycontrol_peers,
    rank_peers_by_mcap_proximity,
)
from scraper.parsers.utils import extract_symbol_from_url, parse_numeric, sanitize_db_text


def _ratios_have_numbers(ratios: dict | None) -> bool:
    for value in (ratios or {}).values():
        if parse_numeric(value) is not None:
            return True
    return False


def _quarters_have_periods(financial_sections: dict | None) -> bool:
    quarters = (financial_sections or {}).get("quarters") or {}
    return bool(quarters.get("periods"))
from app.storage import document_is_available, get_storage

DEFAULT_DOWNLOAD_DOC_TYPES = frozenset({"annual_report", "concall", "announcement"})

# Only investor-facing announcements (not every BSE notice).
INGESTIBLE_ANNOUNCEMENT_RE = re.compile(
    r"investor presentation|analyst\s*/?\s*investor meet|transcript|"
    r"earnings call|concall|q[1-4]\s*fy|financial results",
    re.IGNORECASE,
)

logger = logging.getLogger(__name__)


def is_ingestible_document(doc_type: str | None, title: str | None) -> bool:
    """Whether a stored document should be downloaded/embedded for RAG."""
    dtype = (doc_type or "").lower()
    if dtype in {"annual_report", "concall"}:
        return True
    if dtype == "announcement":
        return bool(INGESTIBLE_ANNOUNCEMENT_RE.search(title or ""))
    return False


class CompanyScraperService:
    def __init__(self, client: ScreenerClient | None = None) -> None:
        self.client = client or ScreenerClient()
        self.settings = get_settings()
        self.session_factory = get_session_factory()

    def scrape_symbol(
        self,
        symbol: str,
        *,
        download_pdfs: bool = False,
        doc_types: set[str] | None = None,
    ) -> dict[str, int]:
        symbol = symbol.upper()
        started = datetime.now(timezone.utc)
        session = self.session_factory()
        log = ScrapeLog(job_type="scrape_company", symbol=symbol, status="running", started_at=started)
        session.add(log)
        session.commit()

        counts = {
            "ratios": 0,
            "financials": 0,
            "documents": 0,
            "pdfs_downloaded": 0,
            "price_points": 0,
            "peers": 0,
            "yearly_financials": 0,
        }
        allowed_doc_types = doc_types if doc_types is not None else DEFAULT_DOWNLOAD_DOC_TYPES

        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if company is None:
                company = Company(symbol=symbol, scrape_status="running")
                session.add(company)
                session.flush()

            company.scrape_status = "running"
            company.scrape_error = None
            session.commit()

            page_path = self.client.company_page_path(symbol)
            referer = f"{self.settings.scraper.base_url}/"
            html = self.client.get_html(page_path, referer=referer)
            parsed = parse_company_page(html)
            docs = parse_documents(html)
            standalone_path = self.client.company_page_path(
                symbol, consolidated=False
            )
            standalone_html = self.client.get_html(
                standalone_path, referer=referer
            )
            standalone_parsed = parse_company_page(standalone_html)

            # Some names (e.g. TIPSMUSIC) serve empty top-ratios / quarters on the
            # consolidated page while standalone has the real numbers + warehouse_id.
            if not _ratios_have_numbers(parsed.get("ratios")) and _ratios_have_numbers(
                standalone_parsed.get("ratios")
            ):
                parsed["ratios"] = standalone_parsed.get("ratios") or {}
                logger.info(
                    "%s: consolidated ratios empty — using standalone top-ratios",
                    symbol,
                )
            if not _quarters_have_periods(
                parsed.get("financial_sections")
            ) and _quarters_have_periods(standalone_parsed.get("financial_sections")):
                # Keep other consolidated sections if present; replace empty quarters
                # and prefer standalone P&L/BS/CF when consolidated tables lack periods.
                cons_sections = dict(parsed.get("financial_sections") or {})
                stand_sections = standalone_parsed.get("financial_sections") or {}
                for key, table in stand_sections.items():
                    if not (cons_sections.get(key) or {}).get("periods"):
                        cons_sections[key] = table
                parsed["financial_sections"] = cons_sections
                logger.info(
                    "%s: consolidated financial tables empty — using standalone",
                    symbol,
                )

            if not parsed.get("screener_id"):
                search = self.client.search_company(symbol, limit=1)
                if search:
                    parsed["screener_id"] = search[0]["id"]
                    if not parsed.get("name"):
                        parsed["name"] = search[0].get("name")

            company.name = sanitize_db_text(
                parsed.get("name") or standalone_parsed.get("name") or company.name
            )
            company.screener_id = (
                parsed.get("screener_id")
                or standalone_parsed.get("screener_id")
                or company.screener_id
            )
            company.warehouse_id = (
                parsed.get("warehouse_id")
                or standalone_parsed.get("warehouse_id")
                or company.warehouse_id
            )
            company.about = sanitize_db_text(
                parsed.get("about") or standalone_parsed.get("about")
            )
            links = parsed.get("links") or standalone_parsed.get("links") or {}
            company.website = sanitize_db_text(links.get("website"))
            company.bse_url = sanitize_db_text(links.get("bse"))
            company.nse_url = sanitize_db_text(links.get("nse"))
            # Prefer standalone URL when that page holds the usable ratios/warehouse.
            company.screener_url = (
                standalone_path
                if company.warehouse_id and not parsed.get("warehouse_id")
                else page_path
            )
            peers_page_path = company.screener_url or page_path
            session.flush()

            scraped_at = datetime.now(timezone.utc)
            session.execute(delete(CompanyRatio).where(CompanyRatio.company_id == company.id))
            for ratio_name, ratio_value in parsed.get("ratios", {}).items():
                clean_name = sanitize_db_text(ratio_name) or "unknown"
                clean_value = sanitize_db_text(ratio_value) or ""
                session.add(
                    CompanyRatio(
                        company_id=company.id,
                        ratio_name=clean_name,
                        ratio_value=clean_value,
                        scraped_at=scraped_at,
                    )
                )
                counts["ratios"] += 1
                # Keep denormalized headline fields on companies
                key = clean_name.lower()
                if key in {"current price", "cmp"}:
                    parsed_val = parse_numeric(clean_value)
                    if parsed_val is not None:
                        company.cmp = parsed_val
                elif key in {"stock p/e", "p/e"}:
                    parsed_val = parse_numeric(clean_value)
                    if parsed_val is not None:
                        company.pe = parsed_val
                elif "market cap" in key:
                    parsed_val = parse_numeric(clean_value)
                    if parsed_val is not None:
                        company.market_cap_cr = parsed_val
                elif "dividend yield" in key:
                    parsed_val = parse_numeric(clean_value)
                    if parsed_val is not None:
                        company.dividend_yield = parsed_val

            session.execute(delete(FinancialMetric).where(FinancialMetric.company_id == company.id))
            for section, table in parsed.get("financial_sections", {}).items():
                for row in table.get("rows", []):
                    metric = sanitize_db_text(row["metric"]) or "metric"
                    for period, raw in row["values"].items():
                        session.add(
                            FinancialMetric(
                                company_id=company.id,
                                section=section,
                                metric=metric,
                                period=sanitize_db_text(period) or "",
                                value_raw=sanitize_db_text(raw),
                                value_numeric=row["numeric_values"].get(period),
                            )
                        )
                        counts["financials"] += 1

            # Preserve the existing consolidated metrics above, while storing the
            # full standalone annual history separately for long-range charts.
            session.execute(
                delete(YearlyFinancial).where(
                    YearlyFinancial.company_id == company.id,
                    YearlyFinancial.basis == "standalone",
                )
            )
            yearly_rows = self._extract_yearly_financials(standalone_parsed)
            for row in yearly_rows:
                session.add(
                    YearlyFinancial(
                        company_id=company.id,
                        year=row["year"],
                        period=sanitize_db_text(row["period"]) or str(row["year"]),
                        sales=row["sales"],
                        pat=row["pat"],
                        basis="standalone",
                        scraped_at=scraped_at,
                    )
                )
                counts["yearly_financials"] += 1

            session.execute(delete(CompanyDocument).where(CompanyDocument.company_id == company.id))
            seen_urls: set[str] = set()
            for doc in docs:
                if doc["url"] in seen_urls:
                    continue
                seen_urls.add(doc["url"])
                local_path = None
                if download_pdfs and self._should_download_doc(doc, allowed_doc_types):
                    local_path = self._download_pdf(symbol, doc)
                    if local_path:
                        counts["pdfs_downloaded"] += 1
                session.add(
                    CompanyDocument(
                        company_id=company.id,
                        doc_type=doc["doc_type"],
                        title=sanitize_db_text(doc["title"]) or "Document",
                        url=sanitize_db_text(doc["url"]) or "",
                        meta=sanitize_db_text(doc.get("meta")),
                        financial_year=sanitize_db_text(doc.get("financial_year")),
                        document_date=doc.get("document_date"),
                        fiscal_period=sanitize_db_text(doc.get("fiscal_period")),
                        source=sanitize_db_text(doc.get("source")),
                        local_path=sanitize_db_text(local_path),
                    )
                )
                counts["documents"] += 1

            if company.screener_id:
                counts["price_points"] = self._scrape_price_history(session, company)

            counts["peers"] = self._scrape_peers(session, company, peers_page_path)

            company.last_scraped_at = scraped_at
            company.scrape_status = "success"
            log.status = "success"
            log.records_written = sum(counts.values())
            log.message = f"Scraped {symbol}"
            session.commit()
            logger.info("Scraped %s: %s", symbol, counts)
            return counts

        except Exception as exc:
            session.rollback()
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if company:
                company.scrape_status = "failed"
                company.scrape_error = sanitize_db_text(str(exc), max_len=2000)
            log.status = "failed"
            log.message = sanitize_db_text(str(exc), max_len=2000)
            session.commit()
            logger.exception("Failed to scrape %s", symbol)
            raise
        finally:
            log.finished_at = datetime.now(timezone.utc)
            session.add(log)
            session.commit()
            session.close()

    @staticmethod
    def _extract_yearly_financials(parsed: dict) -> list[dict]:
        """Extract every dated Sales/PAT column from the Profit & Loss table."""
        table = parsed.get("financial_sections", {}).get("profit-loss", {})
        rows_by_metric = {
            row["metric"].strip().lower().rstrip("+").strip(): row
            for row in table.get("rows", [])
        }
        sales_row = rows_by_metric.get("sales")
        pat_row = (
            rows_by_metric.get("net profit")
            or rows_by_metric.get("profit after tax")
            or rows_by_metric.get("pat")
        )

        yearly = []
        for period in table.get("periods", []):
            year_match = re.search(r"(19|20)\d{2}", period or "")
            if not year_match:
                continue
            sales = (
                sales_row["numeric_values"].get(period)
                if sales_row
                else None
            )
            pat = pat_row["numeric_values"].get(period) if pat_row else None
            if sales is None and pat is None:
                continue
            yearly.append(
                {
                    "year": int(year_match.group()),
                    "period": period,
                    "sales": sales,
                    "pat": pat,
                }
            )
        return yearly

    def scrape_batch(
        self,
        symbols: list[str],
        *,
        download_pdfs: bool = False,
        doc_types: set[str] | None = None,
    ) -> list[dict]:
        results = []
        for symbol in symbols:
            try:
                counts = self.scrape_symbol(
                    symbol, download_pdfs=download_pdfs, doc_types=doc_types
                )
                results.append({"symbol": symbol, "status": "success", "counts": counts})
            except Exception as exc:
                results.append({"symbol": symbol, "status": "failed", "error": str(exc)})
        return results

    def scrape_stale(
        self,
        limit: int | None = None,
        *,
        download_pdfs: bool = False,
        doc_types: set[str] | None = None,
    ) -> list[dict]:
        limit = limit or self.settings.scraper.scrape_batch_size
        session = self.session_factory()
        try:
            stmt = (
                select(Company.symbol)
                .where(Company.scrape_status.in_(["pending", "failed"]))
                .order_by(Company.updated_at.asc())
                .limit(limit)
            )
            symbols = list(session.scalars(stmt))
        finally:
            session.close()
        return self.scrape_batch(symbols, download_pdfs=download_pdfs, doc_types=doc_types)

    def download_documents(
        self,
        symbol: str,
        doc_types: set[str] | None = None,
        *,
        force: bool = False,
        max_docs: int | None = None,
        progress_callback=None,
    ) -> dict[str, int]:
        """Download PDFs for documents already stored in the database."""
        symbol = symbol.upper()
        allowed = doc_types if doc_types is not None else DEFAULT_DOWNLOAD_DOC_TYPES
        session = self.session_factory()
        downloaded = 0
        skipped = 0
        failed = 0

        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if company is None:
                raise ValueError(f"Company {symbol} not found. Run scrape first.")

            docs = list(
                session.scalars(
                    select(CompanyDocument).where(CompanyDocument.company_id == company.id)
                ).all()
            )
            # Prefer newer filings first so chat/verdict become useful sooner.
            docs.sort(
                key=lambda d: (
                    str(d.financial_year or ""),
                    str(d.doc_type or ""),
                    str(d.title or ""),
                ),
                reverse=True,
            )

            pending: list = []
            for doc in docs:
                doc_dict = {
                    "doc_type": doc.doc_type,
                    "title": doc.title,
                    "url": doc.url,
                    "financial_year": doc.financial_year,
                    "meta": doc.meta,
                }
                if not self._should_download_doc(doc_dict, allowed):
                    continue
                if force:
                    doc.local_path = None
                elif document_is_available(doc.local_path):
                    skipped += 1
                    continue
                elif doc.local_path and not document_is_available(doc.local_path):
                    doc.local_path = None
                pending.append((doc, doc_dict))

            if max_docs is not None and max_docs > 0:
                pending = pending[:max_docs]

            total = len(pending)
            for idx, (doc, doc_dict) in enumerate(pending, start=1):
                if progress_callback:
                    try:
                        progress_callback(
                            idx / max(total, 1),
                            f"Downloading PDFs ({idx}/{total})…",
                        )
                    except Exception:
                        pass
                local_path = self._download_pdf(symbol, doc_dict)
                if local_path:
                    doc.local_path = local_path
                    downloaded += 1
                    # Commit incrementally so status API shows progress
                    session.commit()
                else:
                    failed += 1

            session.commit()
            logger.info(
                "Downloaded documents for %s: %s new, %s skipped, %s failed",
                symbol,
                downloaded,
                skipped,
                failed,
            )
            return {"downloaded": downloaded, "skipped": skipped, "failed": failed}
        finally:
            session.close()

    @staticmethod
    def _should_download_doc(doc: dict, allowed_types: set[str]) -> bool:
        doc_type = doc.get("doc_type") or ""
        if doc_type not in allowed_types:
            return False
        if not is_ingestible_document(doc_type, doc.get("title")):
            return False
        url = doc.get("url", "").lower()
        return url.endswith(".pdf") or url.endswith(".zip") or "pdf" in url

    def _scrape_price_history(self, session, company: Company) -> int:
        referer = f"{self.settings.scraper.base_url}{company.screener_url or ''}"
        chart = self.client.get_json(
            f"/api/company/{company.screener_id}/chart/",
            referer=referer,
        )
        session.execute(delete(PricePoint).where(PricePoint.company_id == company.id))
        written = 0
        for dataset in chart.get("datasets", []):
            metric = dataset.get("metric", "Price")
            for point in dataset.get("values", []):
                if not point or len(point) < 2:
                    continue
                date_str, value_str = point[0], point[1]
                session.add(
                    PricePoint(
                        company_id=company.id,
                        trade_date=datetime.strptime(date_str, "%Y-%m-%d").date(),
                        metric=metric,
                        value=float(value_str),
                    )
                )
                written += 1
        return written

    def refresh_peers(self, symbol: str) -> dict[str, int]:
        """Re-scrape peers only (Moneycontrol → Anand Rathi → Screener) and persist."""
        symbol = symbol.upper()
        session = self.session_factory()
        try:
            company = session.scalar(select(Company).where(Company.symbol == symbol))
            if not company:
                raise ValueError(f"Company {symbol} not found")
            page_path = company.screener_url or self.client.company_page_path(symbol)
            written = self._scrape_peers(session, company, page_path)
            session.commit()
            return {"peers": written}
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def _scrape_peers(self, session, company: Company, page_path: str) -> int:
        """
        Build a comparable peer set for any company.

        Priority:
          1) Moneycontrol sector peers (best industry classification), ranked by mcap proximity
          2) Anand Rathi peers (filtered), if MC fails
          3) Screener peers ranked by mcap proximity
        Metrics are enriched from Screener wherever possible.
        """
        referer = f"{self.settings.scraper.base_url}{page_path}"
        screener_parsed: dict = {"peers": [], "median": None, "industry_peer_count": None}
        if company.warehouse_id:
            try:
                html = self.client.get_html(
                    f"/api/company/{company.warehouse_id}/peers/",
                    referer=referer,
                )
                screener_parsed = parse_peers_html(html)
            except Exception as exc:
                logger.warning("Screener peers fetch failed for %s: %s", company.symbol, exc)

        # Industry medians still come from Screener's peer table when available.
        median = screener_parsed.get("median") or {}
        company.industry_median_pe = median.get("pe")
        company.industry_median_cmp = median.get("cmp")
        company.industry_median_mcap_cr = median.get("market_cap_cr")
        company.industry_peer_count = screener_parsed.get("industry_peer_count")

        subject_mcap = company.market_cap_cr
        if subject_mcap is None:
            # Prefer mcap from screener peer row for the subject when company row is empty.
            for row in screener_parsed.get("peers") or []:
                if (row.get("symbol") or "").upper() == company.symbol.upper():
                    subject_mcap = row.get("market_cap_cr")
                    break

        peers: list[dict] = []
        source = "moneycontrol"
        peers = self._peers_from_moneycontrol(company, subject_mcap, screener_parsed)
        if len(peers) < 2:
            logger.info(
                "Moneycontrol peers insufficient for %s (n=%s) — trying Anand Rathi",
                company.symbol,
                len(peers),
            )
            peers = self._peers_from_anand_rathi(company, page_path, screener_parsed)
            source = "anand_rathi"
            peers = rank_peers_by_mcap_proximity(peers, subject_mcap, top_k=8)

        if len(peers) < 2 or self._peer_set_size_mismatch(subject_mcap, peers):
            logger.info(
                "Falling back to Screener peers for %s (n=%s)",
                company.symbol,
                len(peers),
            )
            peers = rank_peers_by_mcap_proximity(
                self._peers_from_screener_parsed(screener_parsed, company.symbol),
                subject_mcap,
                top_k=8,
            )
            source = "screener"

        session.execute(delete(CompanyPeer).where(CompanyPeer.company_id == company.id))
        written = 0
        for peer in peers:
            peer_symbol = (peer.get("symbol") or "").upper()
            if not peer_symbol or peer_symbol == company.symbol.upper():
                continue
            if not self._is_nse_style_symbol(peer_symbol):
                continue
            session.add(
                CompanyPeer(
                    company_id=company.id,
                    peer_symbol=peer_symbol,
                    peer_name=sanitize_db_text(peer.get("name")),
                    rank=peer.get("rank") or written + 1,
                    cmp=peer.get("cmp"),
                    pe=peer.get("pe"),
                    market_cap_cr=peer.get("market_cap_cr"),
                    dividend_yield=peer.get("dividend_yield"),
                    np_qtr=peer.get("np_qtr"),
                    qtr_profit_var=peer.get("qtr_profit_var"),
                    sales_qtr=peer.get("sales_qtr"),
                    qtr_sales_var=peer.get("qtr_sales_var"),
                    roce=peer.get("roce"),
                    source=source,
                )
            )
            written += 1

        session.flush()
        return written

    @staticmethod
    def _peer_set_size_mismatch(subject_mcap: float | None, peers: list[dict]) -> bool:
        """True when peer mcaps are all far from the subject (bad comps)."""
        if not subject_mcap or subject_mcap <= 0 or len(peers) < 2:
            return False
        ratios = []
        for p in peers:
            m = p.get("market_cap_cr")
            if m is None or m <= 0:
                continue
            ratios.append(float(m) / float(subject_mcap))
        if len(ratios) < 2:
            return False
        # At least one peer should be within ~5x either way
        return not any(0.2 <= r <= 5.0 for r in ratios)

    def _peers_from_moneycontrol(
        self,
        company: Company,
        subject_mcap: float | None,
        screener_parsed: dict | None = None,
    ) -> list[dict]:
        try:
            payload = fetch_moneycontrol_peers(company.symbol)
        except Exception as exc:
            logger.warning("Moneycontrol peers failed for %s: %s", company.symbol, exc)
            return []

        raw_peers = payload.get("peers") or []
        if not raw_peers:
            return []

        # Use MC subject mcap when company mcap missing
        if (not subject_mcap or subject_mcap <= 0) and payload.get("subject"):
            subject_mcap = (payload["subject"] or {}).get("mcap") or subject_mcap

        ranked = rank_peers_by_mcap_proximity(raw_peers, subject_mcap, top_k=10)

        screener_by_symbol: dict[str, dict] = {}
        for row in (screener_parsed or {}).get("peers") or []:
            sym = (row.get("symbol") or "").upper()
            if sym:
                screener_by_symbol[sym] = row

        resolved: list[dict] = []
        seen: set[str] = set()
        for peer in ranked:
            mapped = self._resolve_moneycontrol_peer(peer, company.symbol)
            if not mapped:
                continue
            symbol, resolved_name = mapped
            if symbol in seen:
                continue
            seen.add(symbol)

            metrics = dict(screener_by_symbol.get(symbol) or {})
            if metrics.get("pe") is None or metrics.get("market_cap_cr") is None:
                metrics.update(
                    {k: v for k, v in self._fetch_peer_top_ratios(symbol).items() if v is not None}
                )

            mcap = metrics.get("market_cap_cr")
            if mcap is None:
                mcap = peer.get("mcap")

            resolved.append(
                {
                    "symbol": symbol,
                    "name": resolved_name or peer.get("name"),
                    "rank": len(resolved) + 1,
                    "cmp": metrics.get("cmp"),
                    "pe": metrics.get("pe"),
                    "market_cap_cr": mcap,
                    "dividend_yield": metrics.get("dividend_yield"),
                    "np_qtr": metrics.get("np_qtr"),
                    "qtr_profit_var": metrics.get("qtr_profit_var"),
                    "sales_qtr": metrics.get("sales_qtr"),
                    "qtr_sales_var": metrics.get("qtr_sales_var"),
                    "roce": metrics.get("roce"),
                }
            )
            if len(resolved) >= 8:
                break

        # Final proximity pass after enrichment with real Screener mcaps
        return rank_peers_by_mcap_proximity(resolved, subject_mcap or company.market_cap_cr, top_k=8)

    def _resolve_moneycontrol_peer(
        self, peer: dict, subject_symbol: str
    ) -> tuple[str, str] | None:
        stock_name = (peer.get("stock_name") or peer.get("name") or "").strip()
        if not stock_name:
            return None
        # Moneycontrol often uses the NSE symbol itself for the subject and some peers
        if re.fullmatch(r"[A-Z0-9][A-Z0-9&\-]{0,20}", stock_name.upper()) and " " not in stock_name:
            candidate = stock_name.upper()
            if candidate != subject_symbol.upper():
                # verify via screener search when possible
                mapped = self._resolve_peer_name_to_symbol(candidate, subject_symbol)
                if mapped:
                    return mapped
                return candidate, stock_name
        return self._resolve_peer_name_to_symbol(stock_name, subject_symbol)

    @staticmethod
    def _ar_peers_size_mismatch(company: Company, peers: list[dict]) -> bool:
        return CompanyScraperService._peer_set_size_mismatch(company.market_cap_cr, peers)

    def _peers_from_screener_parsed(self, parsed: dict, subject_symbol: str) -> list[dict]:
        out: list[dict] = []
        for peer in parsed.get("peers") or []:
            peer_symbol = (peer.get("symbol") or "").upper()
            if not peer_symbol or peer_symbol == subject_symbol.upper():
                continue
            row = dict(peer)
            row["symbol"] = peer_symbol
            out.append(row)
        return out

    def _peers_from_anand_rathi(
        self, company: Company, page_path: str, screener_parsed: dict | None = None
    ) -> list[dict]:
        """Fetch Anand Rathi peer names, map to NSE symbols, enrich ratios from Screener."""
        try:
            company_html = self.client.get_html(page_path)
        except Exception as exc:
            logger.warning("Could not reload company page for BSE code (%s): %s", company.symbol, exc)
            company_html = ""

        bse_code = extract_bse_code(company_html, company.bse_url)
        if not bse_code:
            logger.warning("No BSE code for %s — cannot query Anand Rathi peers", company.symbol)
            return []

        if not company.bse_url:
            m = re.search(
                r'https?://www\.bseindia\.com/stock-share-price/[^"\']+',
                company_html,
                flags=re.I,
            )
            if m:
                company.bse_url = sanitize_db_text(m.group(0))

        url = anand_rathi_peer_url(company.name or company.symbol, bse_code)
        try:
            import requests

            resp = requests.get(
                url,
                headers={"User-Agent": self.settings.scraper.user_agent},
                timeout=45,
            )
            resp.raise_for_status()
            ar_html = resp.text
        except Exception as exc:
            logger.warning("Anand Rathi peers fetch failed for %s (%s): %s", company.symbol, url, exc)
            return []

        ar_peers = parse_anand_rathi_peers_html(ar_html)
        if not ar_peers:
            return []

        screener_by_symbol: dict[str, dict] = {}
        for row in (screener_parsed or {}).get("peers") or []:
            sym = (row.get("symbol") or "").upper()
            if sym:
                screener_by_symbol[sym] = row

        resolved: list[dict] = []
        seen: set[str] = set()
        for ar in ar_peers:
            mapped = self._resolve_peer_name_to_symbol(ar.get("name") or "", company.symbol)
            if not mapped:
                continue
            symbol, resolved_name = mapped
            if symbol in seen:
                continue
            seen.add(symbol)

            metrics = dict(screener_by_symbol.get(symbol) or {})
            if metrics.get("pe") is None or metrics.get("market_cap_cr") is None:
                metrics.update({k: v for k, v in self._fetch_peer_top_ratios(symbol).items() if v is not None})

            resolved.append(
                {
                    "symbol": symbol,
                    "name": resolved_name or ar.get("name"),
                    "rank": len(resolved) + 1,
                    "cmp": metrics.get("cmp") if metrics.get("cmp") is not None else ar.get("cmp"),
                    "pe": metrics.get("pe"),
                    "market_cap_cr": metrics.get("market_cap_cr"),
                    "dividend_yield": metrics.get("dividend_yield"),
                    "np_qtr": metrics.get("np_qtr"),
                    "qtr_profit_var": metrics.get("qtr_profit_var"),
                    "sales_qtr": metrics.get("sales_qtr"),
                    "qtr_sales_var": metrics.get("qtr_sales_var"),
                    "roce": metrics.get("roce"),
                }
            )
            if len(resolved) >= 8:
                break
        return resolved

    def _resolve_peer_name_to_symbol(
        self, name: str, subject_symbol: str
    ) -> tuple[str, str] | None:
        cleaned = re.sub(r"\s*\(.*?\)\s*", " ", name or "").strip()
        cleaned = cleaned.replace("&amp;", "&")
        if not cleaned:
            return None

        # Anand Rathi / Moneycontrol shortens names ("Network 18 Media Inv", "UTV Software Commns.").
        queries = [cleaned]
        stripped = re.sub(
            r"\b(inv|commns?|comms?|ent|enterprises?|ltd|limited)\.?$",
            "",
            cleaned,
            flags=re.I,
        ).strip(" .")
        if stripped and stripped.lower() != cleaned.lower():
            queries.append(stripped)
        tokens = [t for t in re.split(r"\s+", cleaned) if t]
        if len(tokens) >= 2:
            queries.append(" ".join(tokens[:2]))
        if len(tokens) >= 3:
            queries.append(" ".join(tokens[:3]))

        subject = subject_symbol.upper()
        seen_q: set[str] = set()
        for query in queries:
            q = query.strip()
            if not q or q.lower() in seen_q:
                continue
            seen_q.add(q.lower())
            try:
                hits = self.client.search_company(q, limit=5)
            except Exception as exc:
                logger.warning("Peer symbol resolve failed for %r: %s", q, exc)
                continue
            # Prefer NSE-like ticker URLs over pure BSE numeric codes.
            ranked_hits = sorted(
                hits,
                key=lambda h: (
                    0
                    if self._is_nse_style_symbol(extract_symbol_from_url(h.get("url") or ""))
                    else 1
                ),
            )
            for hit in ranked_hits:
                hit_name = hit.get("name") or ""
                if re.search(r"merged|amalgam|delisted", hit_name, re.I):
                    continue
                symbol = extract_symbol_from_url(hit.get("url") or "")
                if not symbol or symbol == subject:
                    continue
                if not self._is_nse_style_symbol(symbol):
                    continue
                return symbol, hit_name
        return None

    @staticmethod
    def _is_nse_style_symbol(symbol: str | None) -> bool:
        if not symbol:
            return False
        sym = symbol.upper()
        # Reject pure BSE scrip codes like 540404
        if sym.isdigit():
            return False
        return bool(re.fullmatch(r"[A-Z][A-Z0-9&\-]{0,24}", sym))

    def _fetch_peer_top_ratios(self, symbol: str) -> dict:
        """Pull CMP / PE / MCap / Div Yield / ROCE from a peer's Screener page."""
        out: dict = {}
        for consolidated in (True, False):
            path = self.client.company_page_path(symbol, consolidated=consolidated)
            try:
                html = self.client.get_html(path)
            except Exception:
                continue
            parsed = parse_company_page(html)
            ratios = parsed.get("ratios") or {}
            if not _ratios_have_numbers(ratios):
                continue
            out = {
                "cmp": parse_numeric(
                    ratios.get("Current Price") or ratios.get("CMP") or ratios.get("Price")
                ),
                "pe": parse_numeric(
                    ratios.get("Stock P/E") or ratios.get("P/E") or ratios.get("PE")
                ),
                "market_cap_cr": parse_numeric(
                    ratios.get("Market Cap") or ratios.get("Market Capitalisation")
                ),
                "dividend_yield": parse_numeric(
                    ratios.get("Dividend Yield") or ratios.get("Div Yield")
                ),
                "roce": parse_numeric(ratios.get("ROCE") or ratios.get("ROCE %")),
            }
            break
        return out

    def _download_pdf(self, symbol: str, doc: dict) -> str | None:
        """Download from source URL, optionally upload to AWS S3, return path/URI."""
        raw_dir = Path(self.settings.scraper.raw_data_dir) / symbol / doc.get("doc_type", "documents")
        raw_dir.mkdir(parents=True, exist_ok=True)
        filename = self._safe_filename(doc)
        dest = raw_dir / filename
        key = f"companies/{symbol.upper()}/{doc.get('doc_type', 'documents')}/{filename}"

        storage = get_storage()
        backend = (get_settings().storage_backend or "local").lower()

        # Already have a local cache — reuse / re-upload if needed.
        if dest.exists():
            if backend in {"s3", "aws", "aws_s3"}:
                try:
                    return storage.upload_file(key, dest)
                except Exception:
                    logger.exception("S3 upload failed for cached file %s", dest)
                    return str(dest)
            return str(dest)

        try:
            self.client.download_file(doc["url"], str(dest))
        except Exception:
            logger.warning("Could not download %s", doc["url"])
            return None

        if backend in {"s3", "aws", "aws_s3"}:
            try:
                return storage.upload_file(key, dest)
            except Exception:
                logger.exception("S3 upload failed; keeping local path for %s", dest)
                return str(dest)
        return str(dest)

    @staticmethod
    def _safe_filename(doc: dict) -> str:
        title = doc.get("title", "document").strip()
        base = re.sub(r"[^\w\-]+", "_", title)[:50] or "document"
        parts = [doc.get("doc_type", "doc"), base]
        if doc.get("financial_year"):
            parts.insert(0, doc["financial_year"])
        if doc.get("meta"):
            meta_slug = re.sub(r"[^\w\-]+", "_", doc["meta"][:30])
            parts.append(meta_slug)
        url_hash = hashlib.md5(doc["url"].encode()).hexdigest()[:10]
        parts.append(url_hash)
        name = "_".join(p for p in parts if p)
        parsed = urlparse(doc["url"])
        ext = os.path.splitext(parsed.path)[1].lower()
        if ext not in {".pdf", ".zip"}:
            ext = ".pdf"
        return f"{name}{ext}"
