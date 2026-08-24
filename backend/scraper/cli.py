from __future__ import annotations

import argparse
import json
import logging
import sys

from scraper.db.session import init_db
from scraper.services.company_scraper import CompanyScraperService, DEFAULT_DOWNLOAD_DOC_TYPES
from scraper.services.universe_sync import UniverseSyncService

VALID_DOC_TYPES = sorted(DEFAULT_DOWNLOAD_DOC_TYPES | {"announcement", "credit_rating"})


def configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def parse_doc_types(value: str | None) -> set[str] | None:
    if not value:
        return None
    types = {part.strip() for part in value.split(",") if part.strip()}
    invalid = types - set(VALID_DOC_TYPES)
    if invalid:
        raise argparse.ArgumentTypeError(
            f"Invalid doc types: {', '.join(sorted(invalid))}. "
            f"Valid: {', '.join(VALID_DOC_TYPES)}"
        )
    return types


def add_doc_type_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--doc-types",
        type=parse_doc_types,
        default=None,
        help=(
            "Comma-separated document types to download. "
            f"Default: annual_report,concall. Valid: {', '.join(VALID_DOC_TYPES)}"
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Screener.in scraping CLI")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    init_parser = sub.add_parser(
        "init-db",
        help="Apply Alembic migrations (alembic upgrade head)",
    )
    init_parser.set_defaults(func=_cmd_init_db)

    sync_parser = sub.add_parser("sync-universe", help="Sync NSE/BSE stock list from screener.in")
    sync_parser.add_argument("--max-pages", type=int, default=None, help="Limit pages for testing")
    sync_parser.add_argument(
        "--start-page",
        type=int,
        default=1,
        help="Resume from this page after a rate-limit stop (e.g. --start-page 20)",
    )
    sync_parser.set_defaults(func=_cmd_sync_universe)

    scrape_parser = sub.add_parser("scrape", help="Scrape a company from screener.in")
    scrape_parser.add_argument("--symbol", help="NSE/BSE symbol, e.g. GREENPANEL")
    scrape_parser.add_argument("--batch", action="store_true", help="Scrape pending/failed companies")
    scrape_parser.add_argument("--limit", type=int, default=None)
    scrape_parser.add_argument(
        "--download-pdfs",
        action="store_true",
        help="Download PDFs during scrape (use with --doc-types)",
    )
    add_doc_type_args(scrape_parser)
    scrape_parser.set_defaults(func=_cmd_scrape)

    download_parser = sub.add_parser(
        "download-documents",
        help="Download PDFs for already-scraped companies (no re-scrape)",
    )
    download_parser.add_argument(
        "--symbol",
        action="append",
        required=True,
        help="Symbol to download (repeat for multiple)",
    )
    download_parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download even if a local file path already exists",
    )
    add_doc_type_args(download_parser)
    download_parser.set_defaults(func=_cmd_download_documents)

    args = parser.parse_args(argv)
    configure_logging(args.verbose)
    return args.func(args)


def _cmd_init_db(_args: argparse.Namespace) -> int:
    init_db()
    print("Database migrations applied (Alembic head).")
    return 0


def _cmd_sync_universe(args: argparse.Namespace) -> int:
    # Schema must already be migrated: alembic upgrade head
    service = UniverseSyncService()
    result = service.sync(max_pages=args.max_pages, start_page=args.start_page)
    print(json.dumps(result, indent=2))
    return 0


def _cmd_scrape(args: argparse.Namespace) -> int:
    service = CompanyScraperService()
    doc_types = args.doc_types or DEFAULT_DOWNLOAD_DOC_TYPES

    if args.symbol:
        result = service.scrape_symbol(
            args.symbol,
            download_pdfs=args.download_pdfs,
            doc_types=doc_types if args.download_pdfs else None,
        )
        print(json.dumps({"symbol": args.symbol, "status": "success", "counts": result}, indent=2))
        return 0
    if args.batch:
        results = service.scrape_stale(
            limit=args.limit,
            download_pdfs=args.download_pdfs,
            doc_types=doc_types if args.download_pdfs else None,
        )
        print(json.dumps(results, indent=2))
        return 0
    print("Provide --symbol or --batch", file=sys.stderr)
    return 1


def _cmd_download_documents(args: argparse.Namespace) -> int:
    service = CompanyScraperService()
    doc_types = args.doc_types or DEFAULT_DOWNLOAD_DOC_TYPES
    results = []
    for symbol in args.symbol:
        try:
            counts = service.download_documents(
                symbol, doc_types=doc_types, force=args.force
            )
            results.append({"symbol": symbol.upper(), "status": "success", **counts})
        except Exception as exc:
            results.append({"symbol": symbol.upper(), "status": "failed", "error": str(exc)})
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
