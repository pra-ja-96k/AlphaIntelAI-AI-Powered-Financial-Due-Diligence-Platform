import { useEffect, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from "@mui/material";
import { analyzeIpo, fetchIpoList } from "../api";
import { nx } from "../theme";

const ACTION_META: Record<string, { color: string; soft: string }> = {
  SUBSCRIBE: { color: nx.mint, soft: "rgba(52,211,153,0.15)" },
  AVOID: { color: nx.rose, soft: "rgba(248,113,113,0.15)" },
  WAIT: { color: nx.gold, soft: "rgba(245,197,66,0.15)" },
};

export default function IpoPage() {
  const [kind, setKind] = useState<"recent" | "upcoming" | "all">("recent");
  const [ipos, setIpos] = useState<any[]>([]);
  const [listLoading, setListLoading] = useState(false);
  const [listError, setListError] = useState("");

  const [query, setQuery] = useState("");
  const [capital, setCapital] = useState("100000");
  const [risk, setRisk] = useState<"conservative" | "moderate" | "aggressive">("moderate");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<any>(null);

  const loadList = async () => {
    setListLoading(true);
    setListError("");
    try {
      const data = await fetchIpoList(kind, 30);
      setIpos(data.ipos || []);
    } catch (e: any) {
      setListError(e?.response?.data?.detail || e?.message || "Failed to load IPO list");
    } finally {
      setListLoading(false);
    }
  };

  useEffect(() => {
    void loadList();
  }, [kind]);

  const runAnalyze = async (q?: string) => {
    const name = (q || query).trim();
    if (!name) {
      setError("Enter an IPO / company name");
      return;
    }
    setRunning(true);
    setError("");
    setResult(null);
    try {
      const data = await analyzeIpo({
        query: name,
        capital_inr: Number(capital) || 100000,
        risk,
      });
      setResult(data);
      setQuery(name);
    } catch (e: any) {
      setError(e?.response?.data?.detail || e?.message || "IPO analysis failed");
    } finally {
      setRunning(false);
    }
  };

  const action = result?.analysis?.action || "WAIT";
  const meta = ACTION_META[action] || ACTION_META.WAIT;

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 2.5 }}>
      <Paper sx={{ p: 2.75, borderRadius: 4 }}>
        <Typography sx={{ fontWeight: 800, fontSize: 22, letterSpacing: "-0.02em" }}>
          IPO Desk
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5, mb: 2 }}>
          Should you subscribe? Latest headlines, company situation, and a suggested size based on
          your capital — educational only, not investment advice.
        </Typography>

        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1.25, alignItems: "center" }}>
          <TextField
            size="small"
            label="IPO / company"
            placeholder="e.g. Caliber Mining / SBI Funds"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            sx={{ minWidth: 260, flex: 1 }}
            onKeyDown={(e) => e.key === "Enter" && void runAnalyze()}
          />
          <TextField
            size="small"
            label="Capital (₹)"
            value={capital}
            onChange={(e) => setCapital(e.target.value)}
            sx={{ width: 140 }}
          />
          <FormControl size="small" sx={{ minWidth: 140 }}>
            <InputLabel>Risk</InputLabel>
            <Select
              label="Risk"
              value={risk}
              onChange={(e) => setRisk(e.target.value as typeof risk)}
            >
              <MenuItem value="conservative">Conservative</MenuItem>
              <MenuItem value="moderate">Moderate</MenuItem>
              <MenuItem value="aggressive">Aggressive</MenuItem>
            </Select>
          </FormControl>
          <Button
            variant="contained"
            onClick={() => void runAnalyze()}
            disabled={running}
            sx={{ borderRadius: 999, px: 2.5 }}
          >
            {running ? "Analyzing…" : "Analyze IPO"}
          </Button>
        </Box>
        {error && (
          <Alert severity="error" sx={{ mt: 2 }} onClose={() => setError("")}>
            {error}
          </Alert>
        )}
      </Paper>

      {running && (
        <Box sx={{ display: "flex", justifyContent: "center", py: 4 }}>
          <CircularProgress sx={{ color: nx.violet }} />
        </Box>
      )}

      {result && !running && (
        <Box
          sx={{
            display: "grid",
            gridTemplateColumns: { xs: "1fr", md: "1.2fr 1fr" },
            gap: 2,
          }}
        >
          <Paper sx={{ p: 2.75, borderRadius: 4, border: `1px solid ${meta.color}55` }}>
            <Chip
              label={action}
              sx={{
                fontWeight: 800,
                bgcolor: meta.soft,
                color: meta.color,
                mb: 1.5,
              }}
            />
            <Typography sx={{ fontWeight: 800, fontSize: 20 }}>
              {result.analysis?.one_liner}
            </Typography>
            <Typography variant="caption" sx={{ color: nx.muted }}>
              Confidence {result.analysis?.confidence}/100
            </Typography>
            <Typography sx={{ mt: 2, fontWeight: 700 }}>Company situation</Typography>
            <Typography variant="body2" sx={{ mt: 0.5, lineHeight: 1.6, color: nx.muted }}>
              {result.analysis?.company_situation}
            </Typography>
            <Typography sx={{ mt: 2, fontWeight: 700 }}>How much to buy?</Typography>
            <Typography variant="body2" sx={{ mt: 0.5, color: nx.gold, fontWeight: 700 }}>
              {result.sizing?.suggestion_text}
            </Typography>
            <Typography variant="caption" sx={{ color: nx.muted, display: "block", mt: 0.5 }}>
              {result.sizing?.allocation_pct}% of ₹
              {Number(result.sizing?.capital_inr || 0).toLocaleString("en-IN")} ≈ ₹
              {Number(result.sizing?.deploy_inr || 0).toLocaleString("en-IN")}
            </Typography>
            <Typography variant="body2" sx={{ mt: 1, color: nx.muted }}>
              {result.analysis?.quantity_rationale}
            </Typography>
            <Alert severity="info" sx={{ mt: 2 }}>
              {result.disclaimer}
            </Alert>
          </Paper>

          <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
            <Paper sx={{ p: 2.25, borderRadius: 4 }}>
              <Typography sx={{ fontWeight: 700, mb: 1 }}>News takeaways</Typography>
              {(result.analysis?.news_takeaways || []).map((n: string, i: number) => (
                <Typography key={i} variant="body2" sx={{ mb: 0.75, color: nx.muted }}>
                  • {n}
                </Typography>
              ))}
              {(result.news || []).slice(0, 5).map((n: any, i: number) => (
                <Typography key={`h-${i}`} variant="caption" display="block" sx={{ mb: 0.5 }}>
                  {n.title}
                </Typography>
              ))}
            </Paper>
            <Paper sx={{ p: 2.25, borderRadius: 4 }}>
              <Typography sx={{ fontWeight: 700, color: nx.mint, mb: 1 }}>Bull case</Typography>
              {(result.analysis?.bull_case || []).map((n: string, i: number) => (
                <Typography key={i} variant="body2" sx={{ mb: 0.5 }}>
                  • {n}
                </Typography>
              ))}
              <Typography sx={{ fontWeight: 700, color: nx.rose, mt: 1.5, mb: 1 }}>
                Bear case
              </Typography>
              {(result.analysis?.bear_case || []).map((n: string, i: number) => (
                <Typography key={i} variant="body2" sx={{ mb: 0.5 }}>
                  • {n}
                </Typography>
              ))}
            </Paper>
          </Box>
        </Box>
      )}

      <Paper sx={{ p: 2.5, borderRadius: 4 }}>
        <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", mb: 1.5 }}>
          <Typography sx={{ fontWeight: 800 }}>IPO board</Typography>
          <FormControl size="small" sx={{ minWidth: 140 }}>
            <InputLabel>List</InputLabel>
            <Select
              label="List"
              value={kind}
              onChange={(e) => setKind(e.target.value as typeof kind)}
            >
              <MenuItem value="recent">Recent</MenuItem>
              <MenuItem value="upcoming">Upcoming</MenuItem>
              <MenuItem value="all">All</MenuItem>
            </Select>
          </FormControl>
        </Box>
        {listError && <Alert severity="warning">{listError}</Alert>}
        {listLoading ? (
          <CircularProgress size={28} sx={{ color: nx.violet }} />
        ) : (
          <Table size="small">
            <TableHead>
              <TableRow>
                {["Name", "Listing", "IPO ₹", "Now ₹", "Gain", ""].map((h) => (
                  <TableCell key={h} sx={{ color: nx.muted, fontWeight: 700 }}>
                    {h}
                  </TableCell>
                ))}
              </TableRow>
            </TableHead>
            <TableBody>
              {ipos.map((row) => (
                <TableRow key={`${row.symbol}-${row.name}`} hover>
                  <TableCell sx={{ fontWeight: 700 }}>{row.name}</TableCell>
                  <TableCell>{row.listing_date || "—"}</TableCell>
                  <TableCell>{row.ipo_price ?? "—"}</TableCell>
                  <TableCell>{row.current_price ?? "—"}</TableCell>
                  <TableCell
                    sx={{
                      color:
                        (row.listing_gain_pct || 0) > 0
                          ? nx.mint
                          : (row.listing_gain_pct || 0) < 0
                            ? nx.rose
                            : nx.muted,
                    }}
                  >
                    {row.listing_gain_pct != null ? `${row.listing_gain_pct}%` : "—"}
                  </TableCell>
                  <TableCell>
                    <Button size="small" onClick={() => void runAnalyze(row.name)}>
                      Analyze
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Paper>
    </Box>
  );
}
