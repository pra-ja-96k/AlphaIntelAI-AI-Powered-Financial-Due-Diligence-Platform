import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Paper, Typography } from "@mui/material";
import DownloadIcon from "@mui/icons-material/Download";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { analyzeCompany, fetchReport, reportPdfUrl } from "../api";

type Props = { symbol: string };

const SECTION_HEADINGS: Record<string, string> = {
  financial_health: "Financial Health & Performance",
  governance: "Governance & Shareholding",
  news_events: "News & Material Events",
  competitive_landscape: "Competitive Positioning",
  risks_and_recommendation: "Investment Risks & Recommendation",
};

const chartCardSx = {
  p: 2,
  minHeight: 320,
  border: "1px solid",
  borderColor: "divider",
  borderRadius: 2,
  bgcolor: "background.paper",
};

// Inline Markdown: **bold**, *italic*, `code`. Mirrors the PDF renderer so the
// dashboard and downloaded report format LLM output identically.
function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const regex = /(\*\*([^*]+)\*\*|\*([^*\n]+)\*|`([^`\n]+)`)/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let i = 0;
  while ((match = regex.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index));
    if (match[2] !== undefined) nodes.push(<strong key={`${keyPrefix}-b-${i}`}>{match[2]}</strong>);
    else if (match[3] !== undefined) nodes.push(<em key={`${keyPrefix}-i-${i}`}>{match[3]}</em>);
    else if (match[4] !== undefined) nodes.push(<code key={`${keyPrefix}-c-${i}`}>{match[4]}</code>);
    last = match.index + match[0].length;
    i += 1;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

// Block Markdown: paragraphs, headings, unordered lists (-/*/+), numbered lists.
function renderMarkdown(raw: string): ReactNode[] {
  const lines = raw.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let para: string[] = [];
  let list: { type: "ul" | "ol"; items: string[] } | null = null;
  let key = 0;

  const flushPara = () => {
    if (!para.length) return;
    const current = para;
    blocks.push(
      <Typography key={`p-${key++}`} variant="body2" sx={{ mb: 1, lineHeight: 1.8 }}>
        {current.map((line, idx) => (
          <span key={idx}>
            {renderInline(line, `p${key}-${idx}`)}
            {idx < current.length - 1 ? <br /> : null}
          </span>
        ))}
      </Typography>,
    );
    para = [];
  };

  const flushList = () => {
    if (!list) return;
    const current = list;
    blocks.push(
      <Box
        component={current.type}
        key={`l-${key++}`}
        sx={{ pl: 3, mb: 1, mt: 0 }}
      >
        {current.items.map((item, idx) => (
          <Typography component="li" variant="body2" key={idx} sx={{ mb: 0.5, lineHeight: 1.7 }}>
            {renderInline(item, `l${key}-${idx}`)}
          </Typography>
        ))}
      </Box>,
    );
    list = null;
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      flushPara();
      flushList();
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.*?)\s*#*$/);
    const bullet = line.match(/^[-*+]\s+(.*)$/);
    const numbered = line.match(/^\d+[.)]\s+(.*)$/);

    if (heading) {
      flushPara();
      flushList();
      blocks.push(
        <Typography key={`h-${key++}`} variant="subtitle2" sx={{ fontWeight: 700, mt: 1, mb: 0.5 }}>
          {renderInline(heading[1], `h${key}`)}
        </Typography>,
      );
    } else if (bullet) {
      flushPara();
      if (list && list.type !== "ul") flushList();
      if (!list) list = { type: "ul", items: [] };
      list.items.push(bullet[1]);
    } else if (numbered) {
      flushPara();
      if (list && list.type !== "ol") flushList();
      if (!list) list = { type: "ol", items: [] };
      list.items.push(numbered[1]);
    } else {
      flushList();
      para.push(line);
    }
  }
  flushPara();
  flushList();
  return blocks;
}

export default function ReportPanel({ symbol }: Props) {
  const [report, setReport] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState("");

  const load = async () => {
    if (!symbol) return;
    setLoading(true);
    setError("");
    try {
      const data = await fetchReport(symbol);
      setReport(data);
    } catch {
      setReport(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, [symbol]);

  const generate = async () => {
    setGenerating(true);
    setError("");
    try {
      await analyzeCompany(symbol);
      await load();
    } catch (e: any) {
      setError(e?.response?.data?.detail || "Report generation failed");
    } finally {
      setGenerating(false);
    }
  };

  if (!symbol) return <Typography color="text.secondary">Select a company.</Typography>;
  if (loading) return <CircularProgress size={32} sx={{ color: "#718096" }} />;

  const charts = report?.content?.chart_data || {};
  const salesHistory = charts.sales_history || [];
  const marketShare = charts.market_share || [];
  const peComparison = charts.pe_comparison
    ? [
        { name: `${symbol} P/E`, value: charts.pe_comparison.stock_pe },
        { name: "Industry Median P/E", value: charts.pe_comparison.industry_pe },
      ].filter((item) => item.value != null)
    : [];

  return (
    <Paper sx={{ p: { xs: 2, md: 3 } }}>
      <Box sx={{ display: "flex", justifyContent: "space-between", mb: 2, flexWrap: "wrap", gap: 1 }}>
        <Box>
          <Typography variant="h5" sx={{ fontWeight: 700 }}>
            Equity Due Diligence Report
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Financial, competitive and risk assessment
          </Typography>
        </Box>
        <Box sx={{ display: "flex", gap: 1 }}>
          <Button variant="outlined" onClick={generate} disabled={generating}>
            {generating ? "Generating..." : "Generate Report"}
          </Button>
          {report && (
            <Button
              variant="contained"
              href={reportPdfUrl(symbol)}
              target="_blank"
              startIcon={<DownloadIcon />}
            >
              Download PDF
            </Button>
          )}
        </Box>
      </Box>
      {error && <Alert severity="error" sx={{ mb: 2 }}>{error}</Alert>}
      {!report && (
        <Typography color="text.secondary">
          No report yet. Run Generate Report for multi-agent analysis (Financial, Governance, News, Competitor, Risk).
        </Typography>
      )}
      {report && (
        <>
          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: { xs: "1fr", sm: "repeat(3, 1fr)" },
              gap: 1.5,
              my: 3,
            }}
          >
            {[
              ["Company", report.content?.company_name || symbol],
              ["Recommendation", report.rating || "N/A"],
              ["Current Market Price", report.cmp != null ? `₹ ${Number(report.cmp).toLocaleString()}` : "N/A"],
            ].map(([label, value]) => (
              <Box key={label} sx={{ p: 2, borderRadius: 2, bgcolor: "action.hover" }}>
                <Typography variant="caption" color="text.secondary">{label}</Typography>
                <Typography variant="h6" sx={{ mt: 0.5, fontWeight: 700 }}>{value}</Typography>
              </Box>
            ))}
          </Box>

          {(peComparison.length > 0 || salesHistory.length > 0 || marketShare.length > 0) && (
            <>
              <Typography variant="h6" sx={{ mb: 1.5, fontWeight: 700 }}>
                Visual Financial Overview
              </Typography>
              <Box
                sx={{
                  display: "grid",
                  gridTemplateColumns: { xs: "1fr", lg: "repeat(2, 1fr)" },
                  gap: 2,
                  mb: 3,
                }}
              >
                {peComparison.length > 0 && (
                  <Box sx={chartCardSx}>
                    <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                      Stock P/E vs Industry
                    </Typography>
                    {charts.pe_comparison?.industry_peer_count && (
                      <Typography variant="caption" color="text.secondary">
                        Industry median based on {charts.pe_comparison.industry_peer_count} peers
                      </Typography>
                    )}
                    <ResponsiveContainer width="100%" height={250}>
                      <BarChart data={peComparison} margin={{ top: 20, right: 20, left: 0, bottom: 15 }}>
                        <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
                        <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                        <YAxis unit="x" />
                        <Tooltip formatter={(value: number) => [`${value.toFixed(2)}x`, "P/E"]} />
                        <Bar dataKey="value" name="P/E" fill="#0b8f87" radius={[6, 6, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </Box>
                )}

                {salesHistory.length > 0 && (
                  <Box sx={chartCardSx}>
                    <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                      Sales Growth Path
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      Annual sales values and year-on-year direction
                    </Typography>
                    <ResponsiveContainer width="100%" height={250}>
                      <LineChart data={salesHistory} margin={{ top: 20, right: 20, left: 5, bottom: 15 }}>
                        <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
                        <XAxis dataKey="period" tick={{ fontSize: 11 }} />
                        <YAxis />
                        <Tooltip
                          formatter={(value: number, name: string) => [
                            Number(value).toLocaleString(),
                            name === "value" ? "Sales" : name,
                          ]}
                        />
                        <Legend />
                        <Line
                          type="monotone"
                          dataKey="value"
                          name="Sales"
                          stroke="#2f80ed"
                          strokeWidth={3}
                          dot={{ r: 4 }}
                          activeDot={{ r: 7 }}
                        />
                      </LineChart>
                    </ResponsiveContainer>
                  </Box>
                )}

                {marketShare.length > 0 && (
                  <Box sx={chartCardSx}>
                    <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                      Market Share Trend
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      Shown only where reported market-share data is available
                    </Typography>
                    <ResponsiveContainer width="100%" height={250}>
                      <LineChart data={marketShare} margin={{ top: 20, right: 20, left: 5, bottom: 15 }}>
                        <CartesianGrid strokeDasharray="3 3" opacity={0.25} />
                        <XAxis dataKey="period" tick={{ fontSize: 11 }} />
                        <YAxis unit="%" />
                        <Tooltip formatter={(value: number) => [`${value}%`, "Market share"]} />
                        <Line
                          type="monotone"
                          dataKey="value"
                          stroke="#f2994a"
                          strokeWidth={3}
                          dot={{ r: 4 }}
                          activeDot={{ r: 7 }}
                        />
                      </LineChart>
                    </ResponsiveContainer>
                  </Box>
                )}
              </Box>
            </>
          )}

          {Object.entries(report.content?.sections || {}).map(([key, text]) => (
            <Box
              key={key}
              sx={{ mb: 2, p: { xs: 2, md: 2.5 }, border: "1px solid", borderColor: "divider", borderRadius: 2 }}
            >
              <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 1 }}>
                <Chip label={String(Object.keys(report.content?.sections || {}).indexOf(key) + 1)} size="small" color="primary" />
                <Typography variant="h6" sx={{ fontWeight: 700 }}>
                  {SECTION_HEADINGS[key] || key.replace(/_/g, " ")}
                </Typography>
              </Box>
              <Box sx={{ "& code": { fontFamily: "monospace", fontSize: "0.85em" } }}>
                {renderMarkdown(String(text).slice(0, 4000))}
              </Box>
            </Box>
          ))}
        </>
      )}
    </Paper>
  );
}
