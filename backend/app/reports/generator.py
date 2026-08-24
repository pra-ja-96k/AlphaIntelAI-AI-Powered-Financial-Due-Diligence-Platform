from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.linecharts import HorizontalLineChart
from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    ListFlowable,
    ListItem,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from settings import get_settings
from app.agents.orchestrator import AgentState
from app.services.peer_service import PeerService
from scraper.db.models import (
    AnalysisRun,
    Company,
    CompanyPeer,
    CompanyRatio,
    DueDiligenceReport,
    FinancialMetric,
    YearlyFinancial,
)
from scraper.db.session import get_session_factory
from scraper.parsers.utils import parse_numeric

SECTION_HEADINGS = {
    "financial_health": "Financial Health & Performance",
    "governance": "Governance & Shareholding",
    "news_events": "News & Material Events",
    "competitive_landscape": "Competitive Positioning",
    "risks_and_recommendation": "Investment Risks & Recommendation",
}


class ReportGenerator:
    def __init__(self) -> None:
        self.settings = get_settings()
        Path(self.settings.api.reports_dir).mkdir(parents=True, exist_ok=True)

    def generate(self, symbol: str, analysis: AgentState) -> DueDiligenceReport:
        session = get_session_factory()()
        try:
            company = session.query(Company).filter(Company.symbol == symbol.upper()).first()
            if not company:
                raise ValueError(f"Company {symbol} not found")

            run = AnalysisRun(
                company_id=company.id,
                status="completed",
                financial_summary=analysis["financial_summary"],
                governance_summary=analysis["governance_summary"],
                news_summary=analysis["news_summary"],
                competitor_summary=analysis["competitor_summary"],
                risk_summary=analysis["risk_summary"],
                recommendation=analysis["recommendation"],
                target_view=analysis["target_view"],
            )
            session.add(run)
            session.flush()

            content = {
                "symbol": symbol.upper(),
                "company_name": analysis["company_name"],
                "rating": analysis["recommendation"],
                "cmp": company.cmp,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "chart_data": self._build_chart_data(session, company),
                "sections": {
                    "financial_health": analysis["financial_summary"],
                    "governance": analysis["governance_summary"],
                    "news_events": analysis["news_summary"],
                    "competitive_landscape": analysis["competitor_summary"],
                    "risks_and_recommendation": analysis["risk_summary"],
                },
            }

            pdf_path = self._write_pdf(symbol, content)
            report = DueDiligenceReport(
                company_id=company.id,
                analysis_run_id=run.id,
                title=f"{analysis['company_name']} — Due Diligence Report",
                rating=analysis["recommendation"],
                cmp=company.cmp,
                content_json=json.dumps(content),
                pdf_path=str(pdf_path),
            )
            session.add(report)
            session.commit()
            session.refresh(report)
            return report
        finally:
            session.close()

    def _build_chart_data(self, session, company: Company) -> dict:
        metrics = (
            session.query(FinancialMetric)
            .filter(FinancialMetric.company_id == company.id)
            .all()
        )

        sales_rows = [
            row
            for row in metrics
            if row.section == "profit-loss"
            and row.metric.strip().lower().rstrip("+").strip() == "sales"
            and row.value_numeric is not None
        ]
        sales_rows.sort(key=lambda row: self._period_sort_key(row.period))
        sales_growth = self._build_sales_growth(sales_rows)
        sales_rows = sales_rows[-8:]

        sales_history = []
        previous = None
        for row in sales_rows:
            value = float(row.value_numeric)
            growth = (
                round(((value - previous) / abs(previous)) * 100, 1)
                if previous not in (None, 0)
                else None
            )
            sales_history.append(
                {"period": row.period, "value": value, "growth_pct": growth}
            )
            previous = value

        market_share_rows = [
            row
            for row in metrics
            if "market share" in row.metric.lower() and row.value_numeric is not None
        ]
        market_share_rows.sort(key=lambda row: self._period_sort_key(row.period))
        market_share = [
            {
                "period": row.period,
                "value": float(row.value_numeric),
                "metric": row.metric,
            }
            for row in market_share_rows[-8:]
        ]

        peers = PeerService(session).get_peers(company, top_k=8)
        target_pe = self._postgres_pe_for_company(session, company)
        peer_pe_comparison = self._postgres_peer_pe_comparison(
            session, company, peers, target_pe
        )
        peer_comparison_rows = self._postgres_peer_comparison_rows(
            session, company, peers, target_pe
        )
        yearly_financials = [
            {
                "year": row.year,
                "period": row.period,
                "sales": self._finite_float(row.sales),
                "pat": self._finite_float(row.pat),
            }
            for row in session.query(YearlyFinancial)
            .filter(
                YearlyFinancial.company_id == company.id,
                YearlyFinancial.basis == "standalone",
            )
            .order_by(YearlyFinancial.year.asc())
            .all()
        ]

        pe_comparison = None
        if target_pe is not None or company.industry_median_pe is not None:
            pe_comparison = {
                "stock_pe": target_pe,
                "industry_pe": company.industry_median_pe,
                "industry_peer_count": company.industry_peer_count,
            }

        return {
            "sales_history": sales_history,
            "sales_growth": sales_growth,
            "pe_comparison": pe_comparison,
            "peer_pe_comparison": peer_pe_comparison,
            "peer_comparison_rows": peer_comparison_rows,
            "yearly_financials": yearly_financials,
            "market_share": market_share,
            "peers": peers,
            "peer_source": "neo4j_peer_of",
        }

    @staticmethod
    def _build_sales_growth(sales_rows: list[FinancialMetric]) -> dict:
        """
        Calculate up to five YoY growth points from annual PostgreSQL sales rows.

        Six source observations are retained when available so the first of five
        displayed years has a valid preceding-year baseline.
        """
        source_rows = sales_rows[-6:]
        points = []
        skipped_zero_baselines = 0
        for previous, current in zip(source_rows, source_rows[1:]):
            previous_sales = float(previous.value_numeric)
            current_sales = float(current.value_numeric)
            if previous_sales == 0:
                skipped_zero_baselines += 1
                continue
            growth = ((current_sales - previous_sales) / abs(previous_sales)) * 100
            year_match = re.search(r"(19|20)\d{2}", current.period or "")
            points.append(
                {
                    "year": year_match.group() if year_match else current.period,
                    "period": current.period,
                    "sales": current_sales,
                    "previous_sales": previous_sales,
                    "growth_pct": round(growth, 2),
                }
            )

        points = points[-5:]
        growth_years = len(points)
        source_years = len(source_rows)
        if growth_years:
            note = (
                f"{growth_years} year{'s' if growth_years != 1 else ''} of YoY sales "
                f"growth shown, calculated from {source_years} annual sales "
                f"observation{'s' if source_years != 1 else ''}."
            )
            if growth_years < 5:
                note += " Fewer than five growth years are currently available."
        elif source_years == 1:
            note = (
                "Only one annual sales observation is available; at least two are "
                "required to calculate year-over-year growth."
            )
        else:
            note = "No annual sales data is available to calculate year-over-year growth."

        if skipped_zero_baselines:
            note += (
                f" {skipped_zero_baselines} period"
                f"{'s were' if skipped_zero_baselines != 1 else ' was'} omitted "
                "because the prior-year sales value was zero."
            )

        return {
            "points": points,
            "growth_years": growth_years,
            "source_years": source_years,
            "note": note,
        }

    @staticmethod
    def _postgres_pe_for_company(session, company: Company) -> float | None:
        """Read P/E from PostgreSQL ratios, falling back to its denormalized column."""
        ratios = (
            session.query(CompanyRatio)
            .filter(CompanyRatio.company_id == company.id)
            .order_by(CompanyRatio.scraped_at.desc())
            .all()
        )
        for ratio in ratios:
            name = ratio.ratio_name.strip().lower()
            if name in {"stock p/e", "p/e", "stock pe", "pe"}:
                value = parse_numeric(ratio.ratio_value)
                if value is not None:
                    return float(value)
        return float(company.pe) if company.pe is not None else None

    def _postgres_peer_pe_comparison(
        self,
        session,
        company: Company,
        graph_peers: list[dict],
        target_pe: float | None,
    ) -> dict:
        """
        Neo4j determines membership; PostgreSQL supplies every P/E used here.

        Fully scraped peer companies use company_ratios/companies. Peers that only
        exist in the scraped peer snapshot use company_peers.pe.
        """
        peer_symbols = [peer["symbol"].upper() for peer in graph_peers]
        if not peer_symbols:
            return {
                "company_pe": target_pe,
                "peer_average_pe": None,
                "peer_count": 0,
                "missing_peer_symbols": [],
                "note": "No peer data available for this company yet.",
            }

        peer_companies = {
            row.symbol.upper(): row
            for row in session.query(Company)
            .filter(Company.symbol.in_(peer_symbols))
            .all()
        }
        peer_snapshots = {
            row.peer_symbol.upper(): row
            for row in session.query(CompanyPeer)
            .filter(
                CompanyPeer.company_id == company.id,
                CompanyPeer.peer_symbol.in_(peer_symbols),
            )
            .all()
        }

        peer_values = []
        missing = []
        for peer in graph_peers:
            symbol = peer["symbol"].upper()
            peer_company = peer_companies.get(symbol)
            pe = (
                self._postgres_pe_for_company(session, peer_company)
                if peer_company
                else None
            )
            if pe is None and symbol in peer_snapshots:
                pe = peer_snapshots[symbol].pe

            # Non-positive P/E is not meaningful for a peer-group P/E average.
            if pe is not None and math.isfinite(float(pe)) and float(pe) > 0:
                pe = float(pe)
                peer_values.append({"symbol": symbol, "pe": pe})
                peer["pe"] = pe
            else:
                missing.append(symbol)
                peer["pe"] = None

        average = (
            sum(item["pe"] for item in peer_values) / len(peer_values)
            if peer_values
            else None
        )
        if target_pe is None:
            note = "P/E comparison unavailable: this company's P/E is missing in PostgreSQL."
        elif average is None:
            note = (
                "P/E comparison unavailable: none of the Neo4j-linked peers has "
                "a valid positive P/E in PostgreSQL."
            )
        else:
            note = None

        return {
            "company_pe": target_pe,
            "peer_average_pe": round(average, 2) if average is not None else None,
            "peer_count": len(peer_values),
            "peer_values": peer_values,
            "missing_peer_symbols": missing,
            "note": note,
        }

    def _postgres_peer_comparison_rows(
        self,
        session,
        company: Company,
        graph_peers: list[dict],
        target_pe: float | None,
    ) -> list[dict]:
        """
        Build table rows using Neo4j only for membership and PostgreSQL for metrics.

        A fully scraped peer reads from companies/company_ratios/financial_metrics.
        If that company has not been scraped independently, its PostgreSQL
        company_peers snapshot supplies the available metrics instead.
        """
        peer_symbols = [peer["symbol"].upper() for peer in graph_peers]
        peer_companies = {
            row.symbol.upper(): row
            for row in session.query(Company)
            .filter(Company.symbol.in_(peer_symbols))
            .all()
        }
        peer_snapshots = {
            row.peer_symbol.upper(): row
            for row in session.query(CompanyPeer)
            .filter(
                CompanyPeer.company_id == company.id,
                CompanyPeer.peer_symbol.in_(peer_symbols),
            )
            .order_by(CompanyPeer.scraped_at.desc())
            .all()
        }

        rows = [
            {
                "symbol": company.symbol.upper(),
                "name": company.name or company.symbol.upper(),
                "market_cap_cr": self._finite_float(company.market_cap_cr),
                "pe": self._finite_float(target_pe),
                "cmp": self._finite_float(company.cmp),
                "sales_growth_pct": self._latest_postgres_sales_growth(
                    session, company
                ),
                "is_target": True,
            }
        ]

        for graph_peer in graph_peers:
            symbol = graph_peer["symbol"].upper()
            peer_company = peer_companies.get(symbol)
            snapshot = peer_snapshots.get(symbol)

            pe = (
                self._postgres_pe_for_company(session, peer_company)
                if peer_company
                else None
            )
            sales_growth = (
                self._latest_postgres_sales_growth(session, peer_company)
                if peer_company
                else None
            )
            if snapshot:
                pe = pe if pe is not None else snapshot.pe
                sales_growth = (
                    sales_growth
                    if sales_growth is not None
                    else snapshot.qtr_sales_var
                )

            rows.append(
                {
                    "symbol": symbol,
                    "name": (
                        (peer_company.name if peer_company else None)
                        or (snapshot.peer_name if snapshot else None)
                        or graph_peer.get("name")
                        or symbol
                    ),
                    "market_cap_cr": self._finite_float(
                        (
                            peer_company.market_cap_cr
                            if peer_company and peer_company.market_cap_cr is not None
                            else snapshot.market_cap_cr if snapshot else None
                        )
                    ),
                    "pe": self._finite_float(pe),
                    "cmp": self._finite_float(
                        (
                            peer_company.cmp
                            if peer_company and peer_company.cmp is not None
                            else snapshot.cmp if snapshot else None
                        )
                    ),
                    "sales_growth_pct": self._finite_float(sales_growth),
                    "is_target": False,
                }
            )
        return rows

    @classmethod
    def _latest_postgres_sales_growth(
        cls, session, company: Company
    ) -> float | None:
        """Calculate the latest available annual sales growth from PostgreSQL."""
        sales_rows = (
            session.query(FinancialMetric)
            .filter(
                FinancialMetric.company_id == company.id,
                FinancialMetric.section == "profit-loss",
                FinancialMetric.value_numeric.isnot(None),
            )
            .all()
        )
        annual_sales = [
            row
            for row in sales_rows
            if row.metric.strip().lower().rstrip("+").strip() == "sales"
            and re.search(r"(19|20)\d{2}", row.period or "")
        ]
        annual_sales.sort(key=lambda row: cls._period_sort_key(row.period))
        if len(annual_sales) < 2:
            return None

        previous = float(annual_sales[-2].value_numeric)
        current = float(annual_sales[-1].value_numeric)
        if previous == 0:
            return None
        return round(((current - previous) / abs(previous)) * 100, 2)

    @staticmethod
    def _finite_float(value) -> float | None:
        """Normalize PostgreSQL numeric values and reject NaN/infinity."""
        if value is None:
            return None
        number = float(value)
        return number if math.isfinite(number) else None

    @staticmethod
    def _period_sort_key(period: str) -> tuple[int, int, str]:
        text = period or ""
        year_match = re.search(r"(19|20)\d{2}", text)
        year = int(year_match.group()) if year_match else 0
        month_order = {
            "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
            "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
        }
        month = next(
            (number for name, number in month_order.items() if name in text.lower()),
            0,
        )
        return year, month, text

    @staticmethod
    def _bar_chart(
        title: str,
        labels: list[str],
        values: list[float],
        color: colors.Color,
        value_suffix: str = "",
        y_axis_title: str | None = None,
    ) -> Drawing:
        drawing = Drawing(500, 225)
        drawing.add(
            String(
                250,
                207,
                title,
                textAnchor="middle",
                fontName="Helvetica-Bold",
                fontSize=12,
                fillColor=colors.HexColor("#15324A"),
            )
        )
        chart = VerticalBarChart()
        chart.x = 48
        chart.y = 42
        chart.width = 420
        chart.height = 145
        chart.data = [values]
        chart.categoryAxis.categoryNames = labels
        chart.categoryAxis.labels.fontSize = 7
        chart.categoryAxis.labels.angle = 30
        chart.categoryAxis.labels.dy = -10
        chart.valueAxis.valueMin = min(0, min(values, default=0))
        chart.valueAxis.valueMax = max(values, default=1) * 1.15 or 1
        chart.valueAxis.labels.fontSize = 7
        chart.valueAxis.labelTextFormat = f"%0.1f{value_suffix}"
        chart.bars[0].fillColor = color
        chart.bars[0].strokeColor = color
        chart.barWidth = 22
        chart.groupSpacing = 10
        drawing.add(chart)
        if y_axis_title:
            drawing.add(
                String(
                    13,
                    115,
                    y_axis_title,
                    textAnchor="middle",
                    fontName="Helvetica-Bold",
                    fontSize=8,
                    fillColor=colors.HexColor("#37474F"),
                    angle=90,
                )
            )
        return drawing

    @staticmethod
    def _peer_average_pe_chart(
        company_pe: float,
        peer_average_pe: float,
        peer_count: int,
    ) -> Drawing:
        """Two-bar P/E chart with explicit values for PDF rendering."""
        drawing = Drawing(500, 235)
        drawing.add(
            String(
                250,
                218,
                "P/E Ratio: Company vs Neo4j-Linked Peer Average",
                textAnchor="middle",
                fontName="Helvetica-Bold",
                fontSize=12,
                fillColor=colors.HexColor("#15324A"),
            )
        )
        drawing.add(
            String(
                250,
                202,
                f"Peer average calculated from {peer_count} valid PostgreSQL P/E values",
                textAnchor="middle",
                fontName="Helvetica",
                fontSize=8,
                fillColor=colors.HexColor("#607D8B"),
            )
        )

        baseline_y = 48
        max_height = 125
        max_value = max(company_pe, peer_average_pe)
        scale = max_height / max_value if max_value > 0 else 0
        bars = [
            ("This Company's P/E", company_pe, 130, colors.HexColor("#0B6E69")),
            ("Industry Average P/E", peer_average_pe, 305, colors.HexColor("#7B61FF")),
        ]

        drawing.add(Line(70, baseline_y, 455, baseline_y, strokeColor=colors.HexColor("#90A4AE")))
        for label, value, x, fill_color in bars:
            height = value * scale
            drawing.add(
                Rect(
                    x,
                    baseline_y,
                    80,
                    height,
                    fillColor=fill_color,
                    strokeColor=fill_color,
                    rx=3,
                    ry=3,
                )
            )
            drawing.add(
                String(
                    x + 40,
                    baseline_y + height + 8,
                    f"{value:.2f}x",
                    textAnchor="middle",
                    fontName="Helvetica-Bold",
                    fontSize=10,
                    fillColor=colors.HexColor("#15324A"),
                )
            )
            drawing.add(
                String(
                    x + 40,
                    29,
                    label,
                    textAnchor="middle",
                    fontName="Helvetica-Bold",
                    fontSize=8,
                    fillColor=colors.HexColor("#37474F"),
                )
            )
        return drawing

    @staticmethod
    def _sales_growth_chart(points: list[dict]) -> Drawing:
        """Render annual YoY sales growth with Year and Growth % axes."""
        values = [float(point["growth_pct"]) for point in points]
        drawing = Drawing(500, 245)
        drawing.add(
            String(
                250,
                228,
                "Year-over-Year Sales Growth",
                textAnchor="middle",
                fontName="Helvetica-Bold",
                fontSize=12,
                fillColor=colors.HexColor("#15324A"),
            )
        )

        chart = VerticalBarChart()
        chart.x = 58
        chart.y = 48
        chart.width = 405
        chart.height = 150
        chart.data = [values]
        chart.categoryAxis.categoryNames = [point["year"] for point in points]
        chart.categoryAxis.labels.fontSize = 8
        chart.categoryAxis.labels.dy = -8

        minimum = min(values)
        maximum = max(values)
        spread = max(maximum - minimum, abs(maximum), abs(minimum), 1)
        chart.valueAxis.valueMin = min(0, minimum - spread * 0.15)
        chart.valueAxis.valueMax = max(0, maximum + spread * 0.15)
        if chart.valueAxis.valueMin == chart.valueAxis.valueMax:
            chart.valueAxis.valueMax = chart.valueAxis.valueMin + 1
        chart.valueAxis.labels.fontSize = 8
        chart.valueAxis.labelTextFormat = "%0.1f%%"

        chart.bars[0].fillColor = colors.HexColor("#2F80ED")
        chart.bars[0].strokeColor = colors.HexColor("#1B5FAE")
        chart.barWidth = 34
        chart.groupSpacing = 14
        chart.barLabelFormat = "%0.2f%%"
        chart.barLabels.fontName = "Helvetica-Bold"
        chart.barLabels.fontSize = 8
        chart.barLabels.fillColor = colors.HexColor("#15324A")
        drawing.add(chart)
        drawing.add(
            String(
                260,
                14,
                "Year",
                textAnchor="middle",
                fontName="Helvetica-Bold",
                fontSize=8,
                fillColor=colors.HexColor("#37474F"),
            )
        )
        drawing.add(
            String(
                13,
                122,
                "Sales Growth %",
                textAnchor="middle",
                fontName="Helvetica-Bold",
                fontSize=8,
                fillColor=colors.HexColor("#37474F"),
                angle=90,
            )
        )
        return drawing

    @staticmethod
    def _yearly_pat_chart(points: list[dict]) -> Drawing:
        """Render absolute annual Profit After Tax values as a line chart."""
        values = [float(point["pat"]) for point in points]
        drawing = Drawing(500, 245)
        drawing.add(
            String(
                250,
                228,
                "Yearly Profit After Tax (PAT)",
                textAnchor="middle",
                fontName="Helvetica-Bold",
                fontSize=12,
                fillColor=colors.HexColor("#15324A"),
            )
        )

        chart = HorizontalLineChart()
        chart.x = 58
        chart.y = 48
        chart.width = 405
        chart.height = 150
        chart.data = [values]
        chart.categoryAxis.categoryNames = [
            str(point["year"]) for point in points
        ]
        chart.categoryAxis.labels.fontSize = 7
        chart.categoryAxis.labels.dy = -8

        minimum = min(values)
        maximum = max(values)
        spread = max(maximum - minimum, abs(maximum), abs(minimum), 1)
        chart.valueAxis.valueMin = min(0, minimum - spread * 0.1)
        chart.valueAxis.valueMax = max(0, maximum + spread * 0.1)
        if chart.valueAxis.valueMin == chart.valueAxis.valueMax:
            chart.valueAxis.valueMax += 1
        chart.valueAxis.labels.fontSize = 8
        chart.valueAxis.labelTextFormat = "%0.1f"

        chart.lines[0].strokeColor = colors.HexColor("#7B61FF")
        chart.lines[0].strokeWidth = 2.5
        chart.lines[0].symbol = None
        drawing.add(chart)
        drawing.add(
            String(
                260,
                14,
                "Year",
                textAnchor="middle",
                fontName="Helvetica-Bold",
                fontSize=8,
                fillColor=colors.HexColor("#37474F"),
            )
        )
        drawing.add(
            String(
                13,
                122,
                "PAT (INR Cr)",
                textAnchor="middle",
                fontName="Helvetica-Bold",
                fontSize=8,
                fillColor=colors.HexColor("#37474F"),
                angle=90,
            )
        )
        return drawing

    @classmethod
    def _peer_comparison_table(
        cls, rows: list[dict], body_style: ParagraphStyle
    ) -> Table:
        """Render the target and its Neo4j-linked peers as a PDF table."""
        header_style = ParagraphStyle(
            "PeerTableHeader",
            parent=body_style,
            fontName="Helvetica-Bold",
            fontSize=7.5,
            leading=9,
            textColor=colors.white,
            alignment=1,
        )
        company_style = ParagraphStyle(
            "PeerTableCompany",
            parent=body_style,
            fontSize=7.5,
            leading=9,
        )
        target_company_style = ParagraphStyle(
            "PeerTableTargetCompany",
            parent=company_style,
            fontName="Helvetica-Bold",
            textColor=colors.HexColor("#0B4F4C"),
        )
        data = [
            [
                Paragraph("Company", header_style),
                Paragraph("Market Cap<br/>(INR Cr)", header_style),
                Paragraph("P/E Ratio", header_style),
                Paragraph("CMP<br/>(INR)", header_style),
                Paragraph("Latest Sales<br/>Growth", header_style),
            ]
        ]
        for row in rows:
            label = (
                f"{escape(str(row['name']), quote=False)}"
                f"<br/><font size='6.5'>({escape(str(row['symbol']), quote=False)})</font>"
            )
            if row.get("is_target"):
                label = f"{label}<br/><font size='6.5'>(Target company)</font>"
            data.append(
                [
                    Paragraph(
                        label,
                        target_company_style
                        if row.get("is_target")
                        else company_style,
                    ),
                    cls._display_number(row.get("market_cap_cr")),
                    cls._display_number(row.get("pe"), "x"),
                    cls._display_number(row.get("cmp")),
                    cls._display_number(row.get("sales_growth_pct"), "%"),
                ]
            )

        table = Table(
            data,
            repeatRows=1,
            colWidths=[150, 95, 70, 80, 95],
            hAlign="LEFT",
        )
        style_commands = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#15324A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 1), (-1, -1), 7.5),
            ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            (
                "ROWBACKGROUNDS",
                (0, 2),
                (-1, -1),
                [colors.white, colors.HexColor("#F2F7F7")],
            ),
            ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#D8F0ED")),
            ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
            ("BOX", (0, 1), (-1, 1), 1, colors.HexColor("#0B6E69")),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#B0BEC5")),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ]
        table.setStyle(TableStyle(style_commands))
        return table

    @staticmethod
    def _markdown_inline(text: str) -> str:
        """Convert safe inline Markdown into ReportLab Paragraph markup."""
        formatted = escape(text, quote=False)
        formatted = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", formatted)
        formatted = re.sub(r"__(.+?)__", r"<b>\1</b>", formatted)
        formatted = re.sub(
            r"`([^`\n]+)`",
            r'<font name="Courier">\1</font>',
            formatted,
        )
        formatted = re.sub(
            r"(?<!\*)\*([^*\n]+)\*(?!\*)",
            r"<i>\1</i>",
            formatted,
        )
        formatted = re.sub(
            r"(?<!\w)_([^_\n]+)_(?!\w)",
            r"<i>\1</i>",
            formatted,
        )
        return formatted

    @classmethod
    def _markdown_to_flowables(
        cls,
        text: str,
        body_style: ParagraphStyle,
        heading_style: ParagraphStyle,
    ) -> list:
        """
        Convert common LLM Markdown blocks to native ReportLab flowables.

        Supported blocks: paragraphs, # headings, unordered lists (-/*/+), and
        numbered lists. Inline **bold**, *italic*, and `code` are also supported.
        """
        flowables = []
        paragraph_lines: list[str] = []
        list_items: list[str] = []
        list_type: str | None = None
        list_start = 1

        def flush_paragraph() -> None:
            if not paragraph_lines:
                return
            markup = "<br/>".join(
                cls._markdown_inline(line.strip())
                for line in paragraph_lines
                if line.strip()
            )
            if markup:
                flowables.append(Paragraph(markup, body_style))
            paragraph_lines.clear()

        def flush_list() -> None:
            nonlocal list_type, list_start
            if not list_items:
                return
            items = [
                ListItem(
                    Paragraph(cls._markdown_inline(item), body_style),
                    leftIndent=10,
                )
                for item in list_items
            ]
            list_options = {
                "bulletType": list_type or "bullet",
                "leftIndent": 22,
                "bulletFontName": "Helvetica",
                "bulletFontSize": 8,
                "spaceAfter": 8,
            }
            if list_type == "1":
                list_options["start"] = list_start
            flowables.append(
                ListFlowable(
                    items,
                    **list_options,
                )
            )
            list_items.clear()
            list_type = None
            list_start = 1

        for raw_line in (text or "").replace("\r\n", "\n").split("\n"):
            line = raw_line.strip()
            if not line:
                flush_paragraph()
                flush_list()
                continue

            heading_match = re.match(r"^#{1,6}\s+(.+?)\s*#*$", line)
            bullet_match = re.match(r"^[-*+]\s+(.+)$", line)
            number_match = re.match(r"^(\d+)[.)]\s+(.+)$", line)

            if heading_match:
                flush_paragraph()
                flush_list()
                flowables.append(
                    Paragraph(
                        cls._markdown_inline(heading_match.group(1)),
                        heading_style,
                    )
                )
            elif bullet_match:
                flush_paragraph()
                if list_type not in (None, "bullet"):
                    flush_list()
                list_type = "bullet"
                list_items.append(bullet_match.group(1))
            elif number_match:
                flush_paragraph()
                if list_type not in (None, "1"):
                    flush_list()
                if not list_items:
                    list_start = int(number_match.group(1))
                list_type = "1"
                list_items.append(number_match.group(2))
            else:
                flush_list()
                paragraph_lines.append(line)

        flush_paragraph()
        flush_list()
        return flowables

    def _write_pdf(self, symbol: str, content: dict) -> Path:
        path = Path(self.settings.api.reports_dir) / f"{symbol.upper()}_report.pdf"
        doc = SimpleDocTemplate(
            str(path),
            pagesize=A4,
            rightMargin=42,
            leftMargin=42,
            topMargin=42,
            bottomMargin=42,
            title=f"{content['company_name']} Equity Due Diligence Report",
        )
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "ReportTitle",
            parent=styles["Title"],
            fontSize=23,
            leading=28,
            textColor=colors.HexColor("#15324A"),
            spaceAfter=8,
        )
        subtitle_style = ParagraphStyle(
            "Subtitle",
            parent=styles["Normal"],
            fontSize=11,
            textColor=colors.HexColor("#607D8B"),
            spaceAfter=16,
        )
        h_style = ParagraphStyle(
            "SectionHeading",
            parent=styles["Heading2"],
            fontSize=15,
            leading=19,
            textColor=colors.HexColor("#0B6E69"),
            spaceBefore=8,
            spaceAfter=9,
        )
        body = ParagraphStyle(
            "Body",
            parent=styles["Normal"],
            fontSize=9.5,
            leading=14,
            textColor=colors.HexColor("#263238"),
            spaceAfter=8,
        )
        markdown_heading = ParagraphStyle(
            "MarkdownHeading",
            parent=styles["Heading3"],
            fontSize=11,
            leading=14,
            textColor=colors.HexColor("#15324A"),
            spaceBefore=5,
            spaceAfter=5,
        )
        chart_note = ParagraphStyle(
            "ChartNote",
            parent=body,
            textColor=colors.HexColor("#7A4E00"),
            backColor=colors.HexColor("#FFF4D6"),
            borderColor=colors.HexColor("#E5B84B"),
            borderWidth=0.5,
            borderPadding=8,
            spaceBefore=5,
            spaceAfter=12,
        )

        story = [
            Spacer(1, 0.3 * inch),
            Paragraph("Equity Due Diligence Report", title_style),
            Paragraph(
                f"{content['company_name']} ({content['symbol']})<br/>"
                f"Independent financial, competitive and risk assessment",
                subtitle_style,
            ),
        ]

        metrics = [
            ["RECOMMENDATION", "CURRENT MARKET PRICE", "REPORT DATE"],
            [
                content["rating"],
                f"INR {content['cmp']:,.2f}" if content.get("cmp") is not None else "N/A",
                content["generated_at"][:10],
            ],
        ]
        summary_table = Table(metrics, colWidths=[165, 165, 165], rowHeights=[24, 32])
        summary_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#15324A")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#EAF4F3")),
                    ("TEXTCOLOR", (0, 1), (-1, 1), colors.HexColor("#15324A")),
                    ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, 0), 8),
                    ("FONTSIZE", (0, 1), (-1, 1), 12),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#B0BEC5")),
                ]
            )
        )
        story.extend([summary_table, Spacer(1, 0.3 * inch)])

        chart_data = content.get("chart_data", {})
        market_share = chart_data.get("market_share") or []
        if market_share:
            story.append(
                self._bar_chart(
                    "Market Share Trend",
                    [row["period"] for row in market_share],
                    [row["value"] for row in market_share],
                    colors.HexColor("#F2994A"),
                    "%",
                )
            )

        if market_share:
            story.append(PageBreak())

        for heading, text in content["sections"].items():
            section_heading = SECTION_HEADINGS.get(
                heading, heading.replace("_", " ").title()
            )
            story.append(Paragraph(section_heading, h_style))
            if heading == "financial_health":
                yearly = chart_data.get("yearly_financials") or []
                if len(yearly) < 2:
                    story.append(
                        Paragraph(
                            "Limited historical data available: at least two annual "
                            "observations are required for the Sales and PAT charts.",
                            chart_note,
                        )
                    )
                else:
                    yearly_sales = [
                        point for point in yearly if point.get("sales") is not None
                    ]
                    yearly_pat = [
                        point for point in yearly if point.get("pat") is not None
                    ]
                    if len(yearly_sales) >= 2:
                        story.append(
                            self._bar_chart(
                                "Yearly Sales",
                                [str(point["year"]) for point in yearly_sales],
                                [float(point["sales"]) for point in yearly_sales],
                                colors.HexColor("#2F80ED"),
                                y_axis_title="Sales (INR Cr)",
                            )
                        )
                    else:
                        story.append(
                            Paragraph(
                                "Limited historical Sales data available.",
                                chart_note,
                            )
                        )
                    if len(yearly_pat) >= 2:
                        story.append(self._yearly_pat_chart(yearly_pat))
                    else:
                        story.append(
                            Paragraph(
                                "Limited historical PAT data available.",
                                chart_note,
                            )
                        )
                growth_data = chart_data.get("sales_growth") or {}
                growth_points = growth_data.get("points") or []
                if growth_points:
                    story.append(self._sales_growth_chart(growth_points))
                growth_note = growth_data.get("note") or (
                    "No annual sales data is available to calculate year-over-year growth."
                )
                note_style = (
                    chart_note
                    if int(growth_data.get("growth_years") or 0) < 5
                    else body
                )
                story.append(Paragraph(growth_note, note_style))
            if heading == "competitive_landscape":
                comparison = chart_data.get("peer_pe_comparison") or {}
                company_pe = comparison.get("company_pe")
                peer_average = comparison.get("peer_average_pe")
                if company_pe is not None and peer_average is not None:
                    story.append(
                        self._peer_average_pe_chart(
                            float(company_pe),
                            float(peer_average),
                            int(comparison.get("peer_count") or 0),
                        )
                    )
                else:
                    note = comparison.get("note") or (
                        "P/E comparison unavailable because company or peer P/E data "
                        "is missing in PostgreSQL."
                    )
                    story.append(Paragraph(note, chart_note))
                peer_rows = chart_data.get("peer_comparison_rows") or []
                if peer_rows:
                    story.extend(
                        [
                            Paragraph("Peer Metrics Comparison", markdown_heading),
                            Paragraph(
                                "Peer membership: Neo4j PEER_OF. Metrics: PostgreSQL. "
                                "Sales growth is the latest annual YoY value when annual "
                                "financials exist; otherwise the latest stored quarterly "
                                "peer growth is used.",
                                body,
                            ),
                            self._peer_comparison_table(peer_rows, body),
                            Spacer(1, 0.12 * inch),
                        ]
                    )
            section_text = (text or "").replace("₹", "INR ")
            story.extend(
                self._markdown_to_flowables(
                    section_text,
                    body,
                    markdown_heading,
                )
            )
            story.append(Spacer(1, 0.12 * inch))

        doc.build(story)
        return path

    @staticmethod
    def _display_number(value, suffix: str = "") -> str:
        return f"{value:,.2f}{suffix}" if value is not None else "N/A"
