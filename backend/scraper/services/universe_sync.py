from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from scraper.client import RateLimitError, ScreenerClient
from settings import get_settings
from scraper.db.models import Company, ScrapeLog
from scraper.db.session import get_session_factory
from scraper.parsers.stock_universe import (
    page_signature,
    parse_stock_screen_max_page,
    parse_stock_screen_page,
)
from scraper.parsers.utils import parse_numeric

logger = logging.getLogger(__name__)


class UniverseSyncService:
    def __init__(self, client: ScreenerClient | None = None) -> None:
        self.client = client or ScreenerClient()
        self.settings = get_settings()
        self.session_factory = get_session_factory()

    def _screen_path(self) -> str:
        slug = self.settings.scraper.stock_screen_slug
        return f"/screens/{self.settings.scraper.stock_screen_id}/{slug}/"

    def sync(
        self,
        max_pages: int | None = None,
        start_page: int = 1,
    ) -> dict[str, int]:
        started = datetime.now(timezone.utc)
        session = self.session_factory()
        log = ScrapeLog(job_type="sync_universe", status="running", started_at=started)
        session.add(log)
        session.commit()

        pages_synced = 0
        companies_upserted = 0
        last_completed_page = start_page - 1
        path = self._screen_path()
        max_page: int | None = None
        previous_signature: tuple[str, ...] | None = None

        try:
            page = start_page
            while True:
                if max_pages is not None and page >= start_page + max_pages:
                    break
                if max_page is not None and page > max_page:
                    logger.info("Reached last page (%s). Stopping.", max_page)
                    break

                params = {"page": page} if page > 1 else None
                response = self.client.get(path, params=params)
                companies = parse_stock_screen_page(response.text)
                if not companies:
                    logger.info("No companies on page %s. Stopping.", page)
                    break

                if max_page is None:
                    max_page = parse_stock_screen_max_page(response.text)
                    if max_page:
                        logger.info("Detected %s total pages on screener.in", max_page)

                signature = page_signature(companies)
                if previous_signature is not None and signature == previous_signature:
                    logger.info(
                        "Page %s repeats previous content (%s symbols). Stopping.",
                        page,
                        len(signature),
                    )
                    break
                previous_signature = signature

                for row in companies:
                    symbol = row["symbol"]
                    if not symbol:
                        continue
                    stmt = insert(Company).values(
                        symbol=symbol,
                        name=row.get("name"),
                        screener_url=row.get("screener_url"),
                        cmp=parse_numeric(str(row.get("cmp") or "")),
                        pe=parse_numeric(str(row.get("pe") or "")),
                        market_cap_cr=parse_numeric(str(row.get("market_cap_cr") or "")),
                        dividend_yield=parse_numeric(str(row.get("dividend_yield") or "")),
                        scrape_status="pending",
                    )
                    stmt = stmt.on_conflict_do_update(
                        index_elements=[Company.symbol],
                        set_={
                            "name": stmt.excluded.name,
                            "screener_url": stmt.excluded.screener_url,
                            "cmp": stmt.excluded.cmp,
                            "pe": stmt.excluded.pe,
                            "market_cap_cr": stmt.excluded.market_cap_cr,
                            "dividend_yield": stmt.excluded.dividend_yield,
                            "updated_at": datetime.now(timezone.utc),
                        },
                    )
                    session.execute(stmt)
                    companies_upserted += 1

                session.commit()
                pages_synced += 1
                last_completed_page = page
                logger.info("Synced page %s/%s (%s companies)", page, max_page or "?", len(companies))
                page += 1

            log.status = "success"
            log.records_written = companies_upserted
            log.message = f"Synced {pages_synced} pages (last page: {last_completed_page})"
        except RateLimitError as exc:
            session.rollback()
            log.status = "partial"
            resume_page = last_completed_page + 1
            log.message = (
                f"Rate limited at page {resume_page}. "
                f"Completed through page {last_completed_page}. "
                f"Resume with: --start-page {resume_page}"
            )
            logger.error("%s", log.message)
            raise RuntimeError(log.message) from exc
        except Exception as exc:
            session.rollback()
            resume_page = last_completed_page + 1
            log.status = "failed"
            log.message = (
                f"Failed at page {resume_page} (completed through page {last_completed_page}): {exc}"
            )
            logger.exception("Universe sync failed")
            raise
        finally:
            log.finished_at = datetime.now(timezone.utc)
            session.add(log)
            session.commit()
            session.close()

        return {
            "pages_synced": pages_synced,
            "companies_upserted": companies_upserted,
            "last_page": last_completed_page,
            "max_page": max_page,
        }

    def get_pending_symbols(self, limit: int) -> list[str]:
        session = self.session_factory()
        try:
            stmt = (
                select(Company.symbol)
                .where(Company.scrape_status.in_(["pending", "failed"]))
                .order_by(Company.updated_at.asc())
                .limit(limit)
            )
            return list(session.scalars(stmt))
        finally:
            session.close()
