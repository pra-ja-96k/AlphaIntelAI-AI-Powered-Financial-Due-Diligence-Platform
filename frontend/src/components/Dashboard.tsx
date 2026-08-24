import { useEffect, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Paper,
  Skeleton,
  Typography,
} from "@mui/material";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import NewsPanel from "./NewsPanel";
import PeerComparison from "./PeerComparison";
import {
  fetchCompany,
  fetchYearlyFinancials,
  type YearlyFinancial,
} from "../api";
import { chartTooltipStyle, nx } from "../theme";

type Props = {
  symbol: string;
  companyName?: string;
  busy?: boolean;
  onNavigate?: (view: string) => void;
};

function fmt(n: number | null | undefined, d = 2) {
  if (n == null || Number.isNaN(Number(n))) return "—";
  return Number(n).toLocaleString("en-IN", { maximumFractionDigits: d });
}

function SectionTitle({ title, accent }: { title: string; accent: string }) {
  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 1.25 }}>
      <Box
        sx={{
          width: 8,
          height: 8,
          borderRadius: "50%",
          bgcolor: accent,
          boxShadow: `0 0 0 3px ${accent}33`,
        }}
      />
      <Typography
        sx={{
          fontFamily: '"Sora", sans-serif',
          fontWeight: 700,
          fontSize: 15,
          color: nx.text,
        }}
      >
        {title}
      </Typography>
    </Box>
  );
}

function Panel({
  children,
  wash,
  accent,
  sx = {},
}: {
  children: React.ReactNode;
  wash: string;
  accent: string;
  sx?: object;
}) {
  return (
    <Paper
      sx={{
        p: 2.25,
        height: "100%",
        borderRadius: 2.5,
        bgcolor: nx.card,
        backgroundImage: `linear-gradient(165deg, ${wash} 0%, ${nx.card} 48%)`,
        border: `1px solid ${nx.border}`,
        borderTop: `3px solid ${accent}`,
        display: "flex",
        flexDirection: "column",
        ...sx,
      }}
    >
      {children}
    </Paper>
  );
}

export default function Dashboard({ symbol, companyName, busy, onNavigate }: Props) {
  const [company, setCompany] = useState<any>(null);
  const [yearlyFinancials, setYearlyFinancials] = useState<YearlyFinancial[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!symbol) {
      setCompany(null);
      setYearlyFinancials([]);
      setError("");
      return;
    }
    setLoading(true);
    setError("");
    Promise.all([fetchCompany(symbol), fetchYearlyFinancials(symbol)])
      .then(([c, yearly]) => {
        setCompany(c);
        setYearlyFinancials(yearly.data || []);
      })
      .catch((e) => {
        const detail = e?.response?.data?.detail || e?.message || "Failed to load overview";
        if (String(detail).toLowerCase().includes("not found") && busy) {
          setError("");
          return;
        }
        setError(String(detail));
      })
      .finally(() => setLoading(false));
  }, [symbol, busy]);

  const yearlySales = yearlyFinancials.filter((row) => row.sales != null);
  const yearlyPat = yearlyFinancials.filter((row) => row.pat != null);
  const skipRatio = new Set([
    "market cap",
    "current price",
    "stock p/e",
    "dividend yield",
    "high / low",
    "high/low",
  ]);
  const ratios = Object.entries((company?.ratios || {}) as Record<string, number | string>).filter(
    ([k]) => !skipRatio.has(String(k).toLowerCase().trim()),
  );

  const statRows: [string, string][] = [
    ["Symbol", symbol],
    ["CMP", company?.cmp != null ? `₹${fmt(company.cmp)}` : "—"],
    ["P/E", fmt(company?.pe, 1)],
    [
      "Market cap",
      company?.market_cap_cr != null ? `₹${fmt(company.market_cap_cr, 0)} Cr` : "—",
    ],
    [
      "Div yield",
      company?.dividend_yield != null ? `${fmt(company.dividend_yield)}%` : "—",
    ],
    ...ratios.slice(0, 5).map(([k, v]): [string, string] => [
      k,
      typeof v === "number" ? fmt(v) : String(v ?? "—"),
    ]),
  ];

  if (!symbol) {
    return (
      <Box sx={{ p: 4, textAlign: "center" }}>
        <Typography sx={{ color: nx.muted }}>
          Search a company in the top bar to open its profile
        </Typography>
      </Box>
    );
  }

  const tick = { fontSize: 12, fill: nx.chartTick, fontWeight: 600 };

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      {error && <Alert severity="error">{error}</Alert>}

      {/* Equal two-column overview */}
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "1fr", md: "1fr 1fr" },
          gap: 2,
          alignItems: "start",
        }}
      >
        <Panel wash={nx.washBlue} accent={nx.violetDeep}>
          <SectionTitle title="Company snapshot" accent={nx.violetDeep} />
          {loading && !company ? (
            <>
              <Skeleton height={18} />
              <Skeleton height={18} width="90%" />
              <Skeleton height={18} width="75%" />
            </>
          ) : (
            <Typography sx={{ color: nx.text, fontSize: 14.5, lineHeight: 1.65, mb: 1.5 }}>
              {company?.about ||
                `${companyName || symbol} company profile. Open Financials for the full research note, or ask the Assistant.`}
            </Typography>
          )}
          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: "1fr 1fr",
              gap: 1,
              mb: 1.75,
            }}
          >
            {[
              { label: "CMP", value: company?.cmp != null ? `₹${fmt(company.cmp)}` : "—" },
              { label: "P/E", value: fmt(company?.pe, 1) },
              {
                label: "MCap",
                value:
                  company?.market_cap_cr != null
                    ? `₹${fmt(company.market_cap_cr, 0)} Cr`
                    : "—",
              },
              {
                label: "Yield",
                value:
                  company?.dividend_yield != null
                    ? `${fmt(company.dividend_yield)}%`
                    : "—",
              },
            ].map((k) => (
              <Box
                key={k.label}
                sx={{
                  p: 1.25,
                  borderRadius: 1.5,
                  bgcolor: nx.washBlue,
                  border: `1px solid ${nx.border}`,
                }}
              >
                <Typography sx={{ fontSize: 11, fontWeight: 700, color: nx.muted, mb: 0.25 }}>
                  {k.label}
                </Typography>
                <Typography sx={{ fontFamily: '"Sora", sans-serif', fontWeight: 700, fontSize: 16 }}>
                  {k.value}
                </Typography>
              </Box>
            ))}
          </Box>
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
            {[
              { id: "verdict", label: "AI Verdict", color: nx.tealDeep },
              { id: "charts", label: "Price chart", color: nx.violetDeep },
              { id: "report", label: "Financials", color: nx.gold },
              { id: "chat", label: "Ask Assistant", color: nx.violet },
            ].map((a) => (
              <Button
                key={a.id}
                size="small"
                variant="outlined"
                onClick={() => onNavigate?.(a.id)}
                sx={{
                  borderRadius: 1.5,
                  fontWeight: 700,
                  borderColor: `${a.color}55`,
                  color: a.color,
                  bgcolor: "#fff",
                  "&:hover": { borderColor: a.color, bgcolor: `${a.color}12` },
                }}
              >
                {a.label}
              </Button>
            ))}
          </Box>
        </Panel>

        <Panel wash={nx.washTeal} accent={nx.teal}>
          <SectionTitle title="Key statistics" accent={nx.teal} />
          <Box
            sx={{
              display: "grid",
              gridTemplateColumns: "1fr 1fr",
              gap: 0,
            }}
          >
            {statRows.map(([label, value]) => (
              <Box
                key={label}
                sx={{
                  display: "flex",
                  justifyContent: "space-between",
                  gap: 1,
                  px: 1,
                  py: 0.95,
                  borderBottom: `1px solid ${nx.border}`,
                }}
              >
                <Typography sx={{ fontSize: 12.5, fontWeight: 700, color: nx.muted }}>
                  {label}
                </Typography>
                <Typography
                  sx={{
                    fontFamily: '"Sora", sans-serif',
                    fontWeight: 700,
                    fontSize: 13,
                    color: nx.text,
                    textAlign: "right",
                  }}
                >
                  {value}
                </Typography>
              </Box>
            ))}
          </Box>
        </Panel>
      </Box>

      {/* Equal charts */}
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "1fr", md: "1fr 1fr" },
          gap: 2,
          alignItems: "stretch",
        }}
      >
        <Panel wash={nx.washBlue} accent={nx.violetDeep}>
          <SectionTitle title="Yearly sales" accent={nx.violetDeep} />
          <Box sx={{ height: 220, flex: 1 }}>
            {yearlySales.length < 2 ? (
              <Box sx={{ height: "100%", display: "grid", placeItems: "center" }}>
                <Typography variant="body2" sx={{ color: nx.muted, fontWeight: 600 }}>
                  {loading ? "Loading…" : "No yearly sales yet — run Full Pipeline"}
                </Typography>
              </Box>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={yearlySales} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid stroke={nx.chartGrid} strokeDasharray="3 6" vertical={false} />
                  <XAxis dataKey="year" tick={tick} axisLine={false} tickLine={false} />
                  <YAxis tick={tick} axisLine={false} tickLine={false} width={48} />
                  <Tooltip contentStyle={chartTooltipStyle} />
                  <Bar dataKey="sales" fill={nx.violetDeep} radius={[5, 5, 0, 0]} maxBarSize={40} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </Box>
        </Panel>

        <Panel wash={nx.washMint} accent={nx.teal}>
          <SectionTitle title="Yearly PAT" accent={nx.teal} />
          <Box sx={{ height: 220, flex: 1 }}>
            {yearlyPat.length < 2 ? (
              <Box sx={{ height: "100%", display: "grid", placeItems: "center" }}>
                <Typography variant="body2" sx={{ color: nx.muted, fontWeight: 600 }}>
                  {loading ? "Loading…" : "No yearly PAT yet — run Full Pipeline"}
                </Typography>
              </Box>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={yearlyPat} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid stroke={nx.chartGrid} strokeDasharray="3 6" vertical={false} />
                  <XAxis dataKey="year" tick={tick} axisLine={false} tickLine={false} />
                  <YAxis tick={tick} axisLine={false} tickLine={false} width={48} />
                  <Tooltip contentStyle={chartTooltipStyle} />
                  <Line
                    type="monotone"
                    dataKey="pat"
                    stroke={nx.teal}
                    strokeWidth={3}
                    dot={{ r: 4, fill: nx.teal, stroke: "#fff", strokeWidth: 2 }}
                    activeDot={{ r: 6 }}
                  />
                </LineChart>
              </ResponsiveContainer>
            )}
          </Box>
        </Panel>
      </Box>

      {/* Equal peers + news */}
      <Box
        sx={{
          display: "grid",
          gridTemplateColumns: { xs: "1fr", md: "1fr 1fr" },
          gap: 2,
          alignItems: "stretch",
        }}
      >
        <Panel wash={nx.washGold} accent={nx.gold} sx={{ minHeight: 320, overflow: "hidden" }}>
          <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <SectionTitle title="Peer comparison" accent={nx.gold} />
            <Button size="small" onClick={() => onNavigate?.("peers")} sx={{ fontWeight: 700 }}>
              View all
            </Button>
          </Box>
          <Box sx={{ flex: 1, overflow: "auto", maxHeight: 360 }}>
            <PeerComparison symbol={symbol} compact />
          </Box>
        </Panel>
        <Panel wash={nx.washRose} accent={nx.rose} sx={{ minHeight: 320, overflow: "hidden" }}>
          <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <SectionTitle title="Latest news" accent={nx.rose} />
            <Button size="small" onClick={() => onNavigate?.("news")} sx={{ fontWeight: 700 }}>
              View all
            </Button>
          </Box>
          <Box sx={{ flex: 1, overflow: "auto", maxHeight: 360 }}>
            <NewsPanel symbol={symbol} />
          </Box>
        </Panel>
      </Box>
    </Box>
  );
}
