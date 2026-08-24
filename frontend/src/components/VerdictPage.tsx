import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Collapse,
  LinearProgress,
  Paper,
  Typography,
} from "@mui/material";
import TrendingUpIcon from "@mui/icons-material/TrendingUp";
import TrendingFlatIcon from "@mui/icons-material/TrendingFlat";
import TrendingDownIcon from "@mui/icons-material/TrendingDown";
import RefreshIcon from "@mui/icons-material/Refresh";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import { analyzeCompany, fetchReport } from "../api";
import { nx } from "../theme";
import ChatMarkdown from "./ChatMarkdown";

type Props = { symbol: string; companyName?: string };

type Verdict = "BUY" | "HOLD" | "SELL";

const VERDICT_META: Record<
  Verdict,
  { color: string; soft: string; label: string; blurb: string; Icon: typeof TrendingUpIcon }
> = {
  BUY: {
    color: nx.mint,
    soft: "rgba(52,211,153,0.15)",
    label: "Buy",
    blurb: "AI tilts constructive — fundamentals and risk/reward look favorable vs peers.",
    Icon: TrendingUpIcon,
  },
  HOLD: {
    color: nx.gold,
    soft: "rgba(245,197,66,0.15)",
    label: "Hold",
    blurb: "AI sees a balanced setup — wait for clearer catalysts or better entry.",
    Icon: TrendingFlatIcon,
  },
  SELL: {
    color: nx.rose,
    soft: "rgba(248,113,113,0.15)",
    label: "Sell / Avoid",
    blurb: "AI flags elevated risk or weak outlook relative to valuation.",
    Icon: TrendingDownIcon,
  },
};

const SECTION_META: { key: string; title: string; hint: string }[] = [
  { key: "financial_health", title: "Financial health", hint: "Growth, margins, balance sheet" },
  { key: "governance", title: "Governance", hint: "Promoters, institutions, red flags" },
  { key: "news_events", title: "News & events", hint: "Recent catalysts and noise" },
  { key: "competitive_landscape", title: "Competition", hint: "Peers and positioning" },
  { key: "risks_and_recommendation", title: "Risks & rationale", hint: "Why this verdict" },
];

function normalizeVerdict(raw?: string | null): Verdict | null {
  const v = String(raw || "")
    .trim()
    .toUpperCase();
  if (v === "BUY" || v === "HOLD" || v === "SELL") return v;
  if (/\bBUY\b/.test(v)) return "BUY";
  if (/\bSELL\b/.test(v)) return "SELL";
  if (/\bHOLD\b/.test(v)) return "HOLD";
  return null;
}

function extractRisks(riskText: string): { risk: string; severity: string }[] {
  try {
    const match = riskText.match(/\{[\s\S]*\}/);
    if (!match) return [];
    const data = JSON.parse(match[0]);
    if (Array.isArray(data.risks)) {
      return data.risks
        .slice(0, 6)
        .map((r: any) => ({
          risk: String(r.risk || r.description || "").trim(),
          severity: String(r.severity || r.level || "Medium").trim(),
        }))
        .filter((r: { risk: string }) => r.risk);
    }
  } catch {
    /* plain prose */
  }
  return [];
}

function extractRationale(riskText: string): string {
  try {
    const match = riskText.match(/\{[\s\S]*\}/);
    if (match) {
      const data = JSON.parse(match[0]);
      if (data.rationale) return String(data.rationale);
    }
  } catch {
    /* fall through */
  }
  return riskText || "";
}

export default function VerdictPage({ symbol, companyName }: Props) {
  const [report, setReport] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [openSection, setOpenSection] = useState<string | null>("risks_and_recommendation");
  const [preview, setPreview] = useState<Verdict | null>(null);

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
    void load();
    setPreview(null);
  }, [symbol]);

  const runVerdict = async () => {
    if (!symbol) return;
    setRunning(true);
    setError("");
    try {
      await analyzeCompany(symbol);
      await load();
    } catch (e: any) {
      setError(e?.response?.data?.detail || e?.message || "AI verdict failed");
    } finally {
      setRunning(false);
    }
  };

  const verdict =
    preview ||
    normalizeVerdict(report?.rating) ||
    normalizeVerdict(report?.content?.rating) ||
    null;

  const riskRaw = report?.content?.sections?.risks_and_recommendation || "";
  const risks = useMemo(() => extractRisks(riskRaw), [riskRaw]);
  const rationale = useMemo(() => extractRationale(riskRaw), [riskRaw]);

  const score = verdict === "BUY" ? 78 : verdict === "SELL" ? 28 : verdict ? 52 : 0;
  const meta = verdict ? VERDICT_META[verdict] : null;

  if (!symbol) {
    return (
      <Typography color="text.secondary">Search a company to get a Buy / Hold / Sell view.</Typography>
    );
  }

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2.5 }}>
      <Paper
        sx={{
          p: { xs: 2.5, md: 3.5 },
          borderRadius: 4,
          background: `radial-gradient(circle at 90% 10%, rgba(124,58,237,0.28), transparent 42%), linear-gradient(160deg, ${nx.cardHover}, ${nx.card})`,
        }}
      >
        <Box
          sx={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "flex-start",
            gap: 2,
            flexWrap: "wrap",
            mb: 2,
          }}
        >
          <Box>
            <Typography sx={{ color: nx.muted, fontWeight: 700, fontSize: 13, letterSpacing: 0.6 }}>
              AI VERDICT
            </Typography>
            <Typography sx={{ fontWeight: 800, fontSize: { xs: 22, md: 28 }, letterSpacing: "-0.03em" }}>
              {symbol}
              {companyName ? (
                <Box component="span" sx={{ color: nx.muted, fontWeight: 600, fontSize: 16, ml: 1 }}>
                  {companyName}
                </Box>
              ) : null}
            </Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5, maxWidth: 520 }}>
              Multi-agent model (financials · governance · news · peers · risk) → one clear action.
              Not investment advice — use as a research starting point.
            </Typography>
          </Box>
          <Button
            variant="contained"
            startIcon={running ? <CircularProgress size={16} color="inherit" /> : <RefreshIcon />}
            onClick={() => void runVerdict()}
            disabled={running || loading}
            sx={{ borderRadius: 999, px: 2.5 }}
          >
            {running ? "Analyzing…" : report ? "Refresh verdict" : "Run AI verdict"}
          </Button>
        </Box>

        {error && (
          <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError("")}>
            {error}
          </Alert>
        )}

        {loading && !report ? (
          <Box sx={{ py: 6, textAlign: "center" }}>
            <CircularProgress sx={{ color: nx.violet }} />
          </Box>
        ) : !report && !running ? (
          <Box
            sx={{
              py: 5,
              px: 2,
              textAlign: "center",
              borderRadius: 3,
              border: `1px dashed ${nx.borderStrong}`,
              bgcolor: "rgba(255,255,255,0.02)",
            }}
          >
            <Typography sx={{ fontWeight: 700, mb: 1 }}>No verdict yet</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
              Click <strong>Run AI verdict</strong> to generate Buy / Hold / Sell with rationale.
            </Typography>
          </Box>
        ) : (
          <>
            {/* Interactive Buy / Hold / Sell selector */}
            <Box
              sx={{
                display: "grid",
                gridTemplateColumns: { xs: "1fr", sm: "repeat(3, 1fr)" },
                gap: 1.25,
                mb: 2.5,
              }}
            >
              {(["BUY", "HOLD", "SELL"] as Verdict[]).map((v) => {
                const m = VERDICT_META[v];
                const active = verdict === v;
                return (
                  <Box
                    key={v}
                    component="button"
                    type="button"
                    onClick={() => setPreview(v)}
                    sx={{
                      border: active ? `2px solid ${m.color}` : `1px solid ${nx.border}`,
                      bgcolor: active ? m.soft : "rgba(255,255,255,0.03)",
                      borderRadius: 3,
                      p: 2,
                      cursor: "pointer",
                      textAlign: "left",
                      color: nx.text,
                      transition: "transform 0.15s ease, border-color 0.15s ease",
                      boxShadow: active ? `0 0 24px ${m.soft}` : "none",
                      "&:hover": { transform: "translateY(-2px)", borderColor: m.color },
                    }}
                  >
                    <Box sx={{ display: "flex", alignItems: "center", gap: 1, mb: 0.75 }}>
                      <m.Icon sx={{ color: m.color }} />
                      <Typography sx={{ fontWeight: 800, color: m.color }}>{m.label}</Typography>
                      {active && !preview && (
                        <Chip
                          size="small"
                          label="AI pick"
                          sx={{
                            ml: "auto",
                            height: 22,
                            fontWeight: 700,
                            bgcolor: m.soft,
                            color: m.color,
                          }}
                        />
                      )}
                      {preview === v && (
                        <Chip
                          size="small"
                          label="Preview"
                          sx={{
                            ml: "auto",
                            height: 22,
                            fontWeight: 700,
                            bgcolor: nx.pill,
                            color: nx.muted,
                          }}
                        />
                      )}
                    </Box>
                    <Typography variant="caption" sx={{ color: nx.muted, lineHeight: 1.45 }}>
                      {m.blurb}
                    </Typography>
                  </Box>
                );
              })}
            </Box>

            {meta && (
              <Box
                sx={{
                  display: "grid",
                  gridTemplateColumns: { xs: "1fr", md: "1.2fr 1fr" },
                  gap: 2,
                  alignItems: "center",
                }}
              >
                <Box>
                  <Typography variant="caption" sx={{ color: nx.muted, fontWeight: 700 }}>
                    Conviction meter
                  </Typography>
                  <Box sx={{ display: "flex", alignItems: "baseline", gap: 1.5, mt: 0.5 }}>
                    <Typography
                      sx={{
                        fontSize: { xs: 40, md: 52 },
                        fontWeight: 900,
                        letterSpacing: "-0.04em",
                        color: meta.color,
                        lineHeight: 1,
                      }}
                    >
                      {meta.label.toUpperCase()}
                    </Typography>
                    {report?.cmp != null && (
                      <Typography sx={{ color: nx.muted, fontWeight: 600 }}>
                        @ ₹{Number(report.cmp).toLocaleString("en-IN")}
                      </Typography>
                    )}
                  </Box>
                  <LinearProgress
                    variant="determinate"
                    value={score}
                    sx={{
                      mt: 2,
                      height: 12,
                      borderRadius: 999,
                      bgcolor: "rgba(255,255,255,0.06)",
                      "& .MuiLinearProgress-bar": {
                        borderRadius: 999,
                        bgcolor: meta.color,
                      },
                    }}
                  />
                  <Typography variant="caption" sx={{ color: nx.muted, mt: 0.75, display: "block" }}>
                    {preview
                      ? "Preview mode — click Refresh to re-run the model, or pick another card."
                      : `Model conviction ~${score}/100 for this stance`}
                  </Typography>
                </Box>

                <Box
                  sx={{
                    p: 2,
                    borderRadius: 3,
                    border: `1px solid ${nx.border}`,
                    bgcolor: "rgba(0,0,0,0.2)",
                    maxHeight: 160,
                    overflow: "auto",
                  }}
                >
                  <Typography variant="caption" sx={{ color: nx.muted, fontWeight: 700 }}>
                    Rationale
                  </Typography>
                  <Box sx={{ mt: 0.75 }}>
                    <ChatMarkdown content={rationale.slice(0, 900) || "Run analysis for rationale."} />
                  </Box>
                </Box>
              </Box>
            )}
          </>
        )}
      </Paper>

      {risks.length > 0 && (
        <Paper sx={{ p: 2.5, borderRadius: 4 }}>
          <Typography sx={{ fontWeight: 800, mb: 1.5 }}>Key risks</Typography>
          <Box sx={{ display: "grid", gap: 1 }}>
            {risks.map((r, i) => {
              const sev = r.severity.toLowerCase();
              const color =
                sev.includes("high") ? nx.rose : sev.includes("low") ? nx.mint : nx.gold;
              return (
                <Box
                  key={i}
                  sx={{
                    display: "flex",
                    gap: 1.5,
                    alignItems: "flex-start",
                    p: 1.5,
                    borderRadius: 2,
                    border: `1px solid ${nx.border}`,
                    bgcolor: nx.bgElevated,
                  }}
                >
                  <Chip
                    size="small"
                    label={r.severity}
                    sx={{
                      fontWeight: 800,
                      bgcolor: `${color}22`,
                      color,
                      minWidth: 72,
                    }}
                  />
                  <Typography variant="body2" sx={{ fontWeight: 600, pt: 0.35 }}>
                    {r.risk}
                  </Typography>
                </Box>
              );
            })}
          </Box>
        </Paper>
      )}

      {report?.content?.sections && (
        <Paper sx={{ p: 2, borderRadius: 4 }}>
          <Typography sx={{ fontWeight: 800, mb: 1, px: 0.5 }}>Deep dive</Typography>
          {SECTION_META.map((sec) => {
            const text = report.content.sections[sec.key];
            if (!text) return null;
            const open = openSection === sec.key;
            return (
              <Box key={sec.key} sx={{ mb: 0.75 }}>
                <Box
                  component="button"
                  type="button"
                  onClick={() => setOpenSection(open ? null : sec.key)}
                  sx={{
                    width: "100%",
                    display: "flex",
                    alignItems: "center",
                    gap: 1,
                    px: 1.5,
                    py: 1.25,
                    border: `1px solid ${nx.border}`,
                    borderRadius: 2,
                    bgcolor: open ? "rgba(124,58,237,0.1)" : nx.bgElevated,
                    color: nx.text,
                    cursor: "pointer",
                    textAlign: "left",
                  }}
                >
                  <Box sx={{ flex: 1 }}>
                    <Typography sx={{ fontWeight: 700 }}>{sec.title}</Typography>
                    <Typography variant="caption" sx={{ color: nx.muted }}>
                      {sec.hint}
                    </Typography>
                  </Box>
                  <ExpandMoreIcon
                    sx={{
                      color: nx.muted,
                      transform: open ? "rotate(180deg)" : "none",
                      transition: "transform 0.2s",
                    }}
                  />
                </Box>
                <Collapse in={open}>
                  <Box sx={{ px: 2, py: 1.5 }}>
                    <ChatMarkdown content={String(text)} />
                  </Box>
                </Collapse>
              </Box>
            );
          })}
        </Paper>
      )}
    </Box>
  );
}
