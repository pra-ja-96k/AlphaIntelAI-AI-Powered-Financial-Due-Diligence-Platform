import { useEffect, useState } from "react";
import { Box, Chip, Link, Skeleton, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import { fetchCompany, fetchLiveQuote } from "../api";
import { BRAND, nx } from "../theme";

const LIVE_QUOTE_POLL_MS = 20_000;

export const COMPANY_TABS = [
  { id: "dashboard", label: "Overview" },
  { id: "charts", label: "Charts" },
  { id: "report", label: "Financials" },
  { id: "news", label: "News" },
  { id: "peers", label: "Peers" },
  { id: "verdict", label: "Verdict" },
] as const;

type Props = {
  symbol: string;
  companyName?: string;
  activeTab: string;
  onTabChange: (id: string) => void;
  busy?: boolean;
  onCancel?: () => void;
  children: React.ReactNode;
};

function fmtNum(n: number | null | undefined, digits = 2) {
  if (n == null || Number.isNaN(Number(n))) return "—";
  return Number(n).toLocaleString("en-IN", { maximumFractionDigits: digits });
}

export default function CompanyProfileShell({
  symbol,
  companyName,
  activeTab,
  onTabChange,
  busy,
  onCancel,
  children,
}: Props) {
  const [company, setCompany] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [live, setLive] = useState<{
    cmp?: number | null;
    change?: number | null;
    change_pct?: number | null;
    as_of?: string;
    market_state?: string | null;
  }>({});

  useEffect(() => {
    if (!symbol) {
      setCompany(null);
      return;
    }
    setLoading(true);
    fetchCompany(symbol)
      .then(setCompany)
      .catch(() => setCompany(null))
      .finally(() => setLoading(false));
  }, [symbol]);

  useEffect(() => {
    if (!symbol) return;
    let cancelled = false;
    const pull = async () => {
      try {
        const q = await fetchLiveQuote(symbol);
        if (cancelled) return;
        setLive({
          cmp: q.cmp,
          change: q.change,
          change_pct: q.change_pct,
          as_of: q.as_of,
          market_state: q.market_state,
        });
      } catch {
        /* keep scraped */
      }
    };
    void pull();
    const t = window.setInterval(pull, LIVE_QUOTE_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(t);
    };
  }, [symbol]);

  const name = company?.name || companyName || symbol;
  const cmp = live.cmp ?? company?.cmp ?? null;
  const changePct = live.change_pct;
  const up = changePct != null && changePct > 0;
  const down = changePct != null && changePct < 0;

  const facts: { label: string; value: string; tone?: "up" | "down" | "flat" }[] = [
    {
      label: "Last close",
      value: cmp != null ? `₹${fmtNum(cmp)}` : "—",
      tone: up ? "up" : down ? "down" : "flat",
    },
    {
      label: "Day change",
      value:
        changePct != null
          ? `${changePct > 0 ? "+" : ""}${fmtNum(changePct)}%`
          : "—",
      tone: up ? "up" : down ? "down" : "flat",
    },
    { label: "P/E", value: fmtNum(company?.pe, 1) },
    {
      label: "Market cap",
      value:
        company?.market_cap_cr != null ? `₹${fmtNum(company.market_cap_cr, 0)} Cr` : "—",
    },
    {
      label: "Div yield",
      value:
        company?.dividend_yield != null ? `${fmtNum(company.dividend_yield, 2)}%` : "—",
    },
  ];

  const tags: string[] = [];
  if (symbol) tags.push(symbol);
  if (company?.scrape_status) tags.push(String(company.scrape_status));
  if (live.market_state) tags.push(String(live.market_state));

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 0 }}>
      {/* Profile header */}
      <Box
        sx={{
          bgcolor: nx.headerBg,
          color: nx.headerText,
          borderRadius: { xs: 2, md: 2.5 },
          overflow: "hidden",
          boxShadow: "0 12px 32px rgba(11,42,74,0.22)",
          backgroundImage:
            "linear-gradient(125deg, #0A2342 0%, #123A66 50%, #0E6B6A 140%)",
        }}
      >
        <Box sx={{ px: { xs: 2, md: 3 }, pt: { xs: 2.25, md: 2.75 }, pb: 2 }}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, mb: 1.25 }}>
            <Box
              component="img"
              src={BRAND.logoSrc}
              alt={BRAND.name}
              sx={{ height: 36, width: "auto" }}
            />
            <Box>
              <Typography
                sx={{
                  fontFamily: '"Sora", sans-serif',
                  fontSize: 11,
                  fontWeight: 700,
                  letterSpacing: "0.12em",
                  textTransform: "uppercase",
                  color: nx.teal,
                }}
              >
                {BRAND.name}
              </Typography>
              <Typography sx={{ fontSize: 11, color: nx.headerMuted, fontWeight: 600 }}>
                {BRAND.tagline}
              </Typography>
            </Box>
          </Box>

          {loading && !company ? (
            <Skeleton width={280} height={40} sx={{ bgcolor: "rgba(255,255,255,0.12)" }} />
          ) : (
            <Typography
              sx={{
                fontFamily: '"Sora", sans-serif',
                fontWeight: 700,
                fontSize: { xs: 26, md: 34 },
                letterSpacing: "-0.03em",
                lineHeight: 1.15,
              }}
            >
              {name}
            </Typography>
          )}

          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, mt: 1.25, alignItems: "center" }}>
            {tags.map((t) => (
              <Chip
                key={t}
                size="small"
                label={t}
                sx={{
                  height: 24,
                  bgcolor: "rgba(255,255,255,0.10)",
                  color: nx.headerText,
                  border: "1px solid rgba(255,255,255,0.18)",
                  fontWeight: 600,
                  fontSize: 12,
                }}
              />
            ))}
            {company?.website && (
              <Link
                href={company.website.startsWith("http") ? company.website : `https://${company.website}`}
                target="_blank"
                rel="noreferrer"
                underline="hover"
                sx={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 0.4,
                  color: "#9EC5F0",
                  fontSize: 13,
                  fontWeight: 600,
                  ml: 0.5,
                }}
              >
                Website <OpenInNewIcon sx={{ fontSize: 14 }} />
              </Link>
            )}
            {company?.screener_url && (
              <Link
                href={
                  company.screener_url.startsWith("http")
                    ? company.screener_url
                    : `https://www.screener.in${company.screener_url}`
                }
                target="_blank"
                rel="noreferrer"
                underline="hover"
                sx={{ color: "#9EC5F0", fontSize: 13, fontWeight: 600 }}
              >
                Company page
              </Link>
            )}
          </Box>

          {company?.about && (
            <Typography
              sx={{
                mt: 1.5,
                maxWidth: 820,
                color: nx.headerMuted,
                fontSize: 14,
                lineHeight: 1.55,
                display: "-webkit-box",
                WebkitLineClamp: 2,
                WebkitBoxOrient: "vertical",
                overflow: "hidden",
              }}
            >
              {company.about}
            </Typography>
          )}
        </Box>

        {/* Facts strip */}
        <Box
          sx={{
            display: "grid",
            gridTemplateColumns: {
              xs: "repeat(2, 1fr)",
              sm: "repeat(3, 1fr)",
              md: `repeat(${Math.min(facts.length, 7)}, 1fr)`,
            },
            borderTop: "1px solid rgba(255,255,255,0.12)",
            bgcolor: "rgba(0,0,0,0.18)",
          }}
        >
          {facts.map((f) => (
            <Box
              key={f.label}
              sx={{
                px: 2,
                py: 1.5,
                borderRight: "1px solid rgba(255,255,255,0.08)",
                "&:last-child": { borderRight: "none" },
              }}
            >
              <Typography
                sx={{
                  fontSize: 11,
                  fontWeight: 600,
                  letterSpacing: "0.04em",
                  textTransform: "uppercase",
                  color: nx.headerMuted,
                  mb: 0.35,
                }}
              >
                {f.label}
              </Typography>
              <Typography
                sx={{
                  fontFamily: '"Sora", sans-serif',
                  fontWeight: 700,
                  fontSize: 16,
                  color:
                    f.tone === "up"
                      ? "#6EE7B7"
                      : f.tone === "down"
                        ? "#FCA5A5"
                        : nx.headerText,
                }}
              >
                {f.value}
              </Typography>
            </Box>
          ))}
        </Box>

        {/* Research tabs */}
        <Box
          sx={{
            display: "flex",
            gap: 0,
            overflowX: "auto",
            px: { xs: 1, md: 1.5 },
            bgcolor: "rgba(0,0,0,0.28)",
            borderTop: "1px solid rgba(255,255,255,0.10)",
          }}
        >
          {COMPANY_TABS.map((tab) => {
            const selected = activeTab === tab.id;
            return (
              <Box
                key={tab.id}
                component="button"
                type="button"
                onClick={() => onTabChange(tab.id)}
                sx={{
                  border: "none",
                  background: "transparent",
                  cursor: "pointer",
                  px: 2,
                  py: 1.35,
                  fontFamily: '"Sora", sans-serif',
                  fontSize: 13,
                  fontWeight: selected ? 700 : 500,
                  color: selected ? "#fff" : nx.headerMuted,
                  whiteSpace: "nowrap",
                  borderBottom: selected ? `2px solid #5BA3E8` : "2px solid transparent",
                  transition: "color 0.15s ease",
                  "&:hover": { color: "#fff" },
                }}
              >
                {tab.label}
              </Box>
            );
          })}
          {busy && onCancel && (
            <Box
              component="button"
              type="button"
              onClick={onCancel}
              sx={{
                border: "none",
                background: "transparent",
                cursor: "pointer",
                px: 2,
                py: 1.35,
                fontFamily: '"Sora", sans-serif',
                fontSize: 13,
                fontWeight: 700,
                color: "#FCA5A5",
                whiteSpace: "nowrap",
                borderBottom: "2px solid #FCA5A5",
                display: "inline-flex",
                alignItems: "center",
                gap: 0.6,
                transition: "color 0.15s ease",
                "&:hover": { color: "#FECACA" },
              }}
            >
              <CloseIcon sx={{ fontSize: 14 }} />
              Cancel
            </Box>
          )}
        </Box>
      </Box>

      <Box sx={{ mt: 2.25 }}>{children}</Box>
    </Box>
  );
}
