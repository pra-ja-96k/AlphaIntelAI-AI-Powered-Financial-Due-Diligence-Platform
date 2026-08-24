import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Chip,
  CircularProgress,
  Divider,
  LinearProgress,
  Paper,
  Tab,
  Tabs,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  Typography,
  List,
  ListItem,
} from "@mui/material";
import SendIcon from "@mui/icons-material/Send";
import CompareArrowsIcon from "@mui/icons-material/CompareArrows";
import ChatMarkdown from "./ChatMarkdown";
import CompareMetricsChart from "./CompareMetricsChart";
import {
  chatCompare,
  fetchHeadwindsTailwinds,
  fetchPipelineStatus,
  resolveCompany,
  searchCompanies,
  startPipeline,
  fetchPipelineJob,
  type Company,
  type PipelineJob,
} from "../api";
import { nx } from "../theme";

type PrepState = {
  status: "idle" | "running" | "ready" | "failed";
  message: string;
  eta_human?: string | null;
  percent?: number;
};

type Message = {
  role: "user" | "assistant";
  text: string;
  sources?: string[];
  chartSymbols?: string[];
  chartMetric?: "pat" | "sales";
};

type Props = {
  primarySymbol: string;
  primaryName?: string;
};

const MAX_COMPARE = 4; // plus primary = 5

async function resolveSym(raw: string): Promise<{ symbol: string; name: string }> {
  const q = raw.trim();
  if (!q) return { symbol: "", name: "" };
  try {
    const r = await resolveCompany(q);
    return { symbol: r.symbol, name: r.name || r.symbol };
  } catch {
    const rows = await searchCompanies(q).catch(() => [] as Company[]);
    const best = rows[0];
    if (best) return { symbol: best.symbol, name: best.name || best.symbol };
    return { symbol: q.toUpperCase(), name: q };
  }
}

export default function ComparePage({ primarySymbol, primaryName }: Props) {
  const [tab, setTab] = useState(0);
  const [peers, setPeers] = useState<Array<{ symbol: string; name: string }>>([]);
  const [peerInput, setPeerInput] = useState("");
  const [options, setOptions] = useState<Company[]>([]);
  const [prep, setPrep] = useState<Record<string, PrepState>>({});
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [chatLoading, setChatLoading] = useState(false);
  const [hwLoading, setHwLoading] = useState(false);
  const [hwData, setHwData] = useState<Awaited<ReturnType<typeof fetchHeadwindsTailwinds>> | null>(
    null,
  );
  const [error, setError] = useState("");

  const symbols = useMemo(() => {
    const list = [primarySymbol.toUpperCase(), ...peers.map((p) => p.symbol.toUpperCase())];
    return [...new Set(list.filter(Boolean))];
  }, [primarySymbol, peers]);

  const allReady = symbols.every((s) => prep[s]?.status === "ready");

  const searchPeers = (q: string) => {
    setPeerInput(q);
    if (q.trim().length < 1) {
      setOptions([]);
      return;
    }
    void searchCompanies(q.trim()).then(setOptions).catch(() => setOptions([]));
  };

  const prepareOne = useCallback(async (symbol: string, name: string) => {
    const sym = symbol.toUpperCase();
    setPrep((p) => ({
      ...p,
      [sym]: { status: "running", message: `Checking ${sym}…`, percent: 5 },
    }));
    try {
      const status = await fetchPipelineStatus(sym);
      if (status.ready_for_chat) {
        setPrep((p) => ({
          ...p,
          [sym]: {
            status: "ready",
            message: `Cached — ready (~0s)`,
            eta_human: "~0s",
            percent: 100,
          },
        }));
        return;
      }
      const eta = status.estimated_remaining_human || status.estimated_full_pipeline_human || "2–5 min";
      setPrep((p) => ({
        ...p,
        [sym]: {
          status: "running",
          message: `Preparing ${name || sym} (scrape → download → ingest)… ETA ${eta}`,
          eta_human: eta,
          percent: 10,
        },
      }));
      const started = await startPipeline(sym, { skip_analyze: true, force: false });
      if (started.status === "cached") {
        setPrep((p) => ({
          ...p,
          [sym]: { status: "ready", message: "Ready (cache)", eta_human: "~0s", percent: 100 },
        }));
        return;
      }
      let latest: PipelineJob = started;
      for (;;) {
        latest = await fetchPipelineJob(started.job_id);
        setPrep((p) => ({
          ...p,
          [sym]: {
            status: latest.status === "failed" ? "failed" : "running",
            message: latest.message || `Working on ${sym}…`,
            eta_human: latest.eta_human,
            percent: latest.percent,
          },
        }));
        if (["completed", "failed", "cached"].includes(latest.status)) break;
        await new Promise((r) => setTimeout(r, 1500));
      }
      if (latest.status === "failed") {
        setPrep((p) => ({
          ...p,
          [sym]: {
            status: "failed",
            message: latest.error || "Prepare failed",
            percent: 0,
          },
        }));
        return;
      }
      setPrep((p) => ({
        ...p,
        [sym]: {
          status: "ready",
          message: `Ready — took pipeline stages (ETA was ${started.eta_human || eta})`,
          eta_human: "~0s",
          percent: 100,
        },
      }));
    } catch (e: any) {
      setPrep((p) => ({
        ...p,
        [sym]: {
          status: "failed",
          message: e?.response?.data?.detail || e?.message || "Prepare failed",
          percent: 0,
        },
      }));
    }
  }, []);

  useEffect(() => {
    if (!primarySymbol) return;
    void prepareOne(primarySymbol, primaryName || primarySymbol);
  }, [primarySymbol, primaryName, prepareOne]);

  const addPeer = async (raw: string) => {
    setError("");
    const resolved = await resolveSym(raw);
    if (!resolved.symbol) return;
    if (resolved.symbol === primarySymbol.toUpperCase()) {
      setError("That is already the primary company.");
      return;
    }
    if (peers.some((p) => p.symbol === resolved.symbol)) return;
    if (peers.length >= MAX_COMPARE) {
      setError(`You can compare up to ${MAX_COMPARE + 1} companies total.`);
      return;
    }
    setPeers((p) => [...p, resolved]);
    setPeerInput("");
    void prepareOne(resolved.symbol, resolved.name);
  };

  const prepareAll = async () => {
    setError("");
    const jobs = [
      prepareOne(primarySymbol, primaryName || primarySymbol),
      ...peers.map((p) => prepareOne(p.symbol, p.name)),
    ];
    await Promise.all(jobs);
  };

  const sendChat = async () => {
    if (!question.trim() || symbols.length < 1) return;
    if (!allReady) {
      setError("Wait until all selected companies are prepared (see ETA above).");
      return;
    }
    const q = question.trim();
    setQuestion("");
    setMessages((m) => [...m, { role: "user", text: q }]);
    setChatLoading(true);
    setError("");
    try {
      const metricHint: "pat" | "sales" = /\b(sales|revenue)\b/i.test(q) ? "sales" : "pat";
      const res = await chatCompare(symbols, q);
      setMessages((m) => [
        ...m,
        {
          role: "assistant",
          text: res.answer,
          sources: [...(res.sources?.documents || []), ...(res.sources?.news || [])],
          chartSymbols: symbols.length >= 2 ? symbols : undefined,
          chartMetric: symbols.length >= 2 ? metricHint : undefined,
        },
      ]);
    } catch (e: any) {
      setMessages((m) => [
        ...m,
        { role: "assistant", text: String(e?.response?.data?.detail || e?.message || "Chat failed") },
      ]);
    } finally {
      setChatLoading(false);
    }
  };

  const runHeadwinds = async () => {
    if (symbols.length < 2) {
      setError("Add at least one compare-with company.");
      return;
    }
    if (!allReady) {
      setError("Wait until all selected companies are prepared.");
      return;
    }
    setHwLoading(true);
    setError("");
    try {
      const data = await fetchHeadwindsTailwinds(symbols);
      setHwData(data);
    } catch (e: any) {
      setError(e?.response?.data?.detail || e?.message || "Analysis failed");
    } finally {
      setHwLoading(false);
    }
  };

  return (
    <Box>
      <Paper sx={{ p: 2.5, mb: 2, borderRadius: 4 }}>
        <Typography
          variant="h6"
          sx={{ fontFamily: '"Outfit", sans-serif', fontWeight: 800, color: nx.violet, mb: 1 }}
        >
          <CompareArrowsIcon sx={{ mr: 1, verticalAlign: "middle" }} />
          Multi-company Compare
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2, fontWeight: 600 }}>
          Primary: <strong>{primarySymbol}</strong>
          {primaryName ? ` — ${primaryName}` : ""}. Add peers, prepare data (ETA shown), then chat or
          run headwinds/tailwinds.
        </Typography>

        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, mb: 1.5 }}>
          <Chip label={`${primarySymbol} (primary)`} color="primary" />
          {peers.map((p) => (
            <Chip
              key={p.symbol}
              label={p.symbol}
              onDelete={() => setPeers((xs) => xs.filter((x) => x.symbol !== p.symbol))}
            />
          ))}
        </Box>

        <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap", alignItems: "center", mb: 2 }}>
          <Autocomplete
            sx={{ minWidth: 280, flex: 1 }}
            freeSolo
            options={options}
            filterOptions={(x) => x}
            getOptionLabel={(o) => (typeof o === "string" ? o : `${o.symbol} — ${o.name || ""}`)}
            inputValue={peerInput}
            onInputChange={(_, v) => searchPeers(v)}
            onChange={(_, v) => {
              if (!v) return;
              if (typeof v === "string") void addPeer(v);
              else void addPeer(v.symbol);
            }}
            renderInput={(params) => (
              <TextField {...params} size="small" label="Compare with (company name / symbol)" />
            )}
          />
          <Button variant="outlined" onClick={() => void addPeer(peerInput)} disabled={!peerInput.trim()}>
            Add
          </Button>
          <Button variant="contained" onClick={() => void prepareAll()}>
            Prepare all
          </Button>
        </Box>

        <Box sx={{ display: "grid", gap: 1 }}>
          {symbols.map((s) => {
            const st = prep[s] || { status: "idle", message: "Not prepared yet — click Prepare all" };
            return (
              <Box key={s} sx={{ bgcolor: nx.bgElevated, borderRadius: 1.5, p: 1.25, border: `1px solid ${nx.border}` }}>
                <Box sx={{ display: "flex", justifyContent: "space-between", gap: 1, mb: 0.5 }}>
                  <Typography variant="body2" sx={{ fontWeight: 700 }}>
                    {s}
                  </Typography>
                  <Chip
                    size="small"
                    label={st.status}
                    color={
                      st.status === "ready" ? "success" : st.status === "failed" ? "error" : "default"
                    }
                  />
                </Box>
                <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600 }}>
                  {st.message}
                  {st.eta_human ? ` · ETA ${st.eta_human}` : ""}
                </Typography>
                {st.status === "running" && (
                  <LinearProgress
                    variant={st.percent ? "determinate" : "indeterminate"}
                    value={st.percent || 0}
                    sx={{ mt: 1, borderRadius: 1 }}
                  />
                )}
              </Box>
            );
          })}
        </Box>
        {error && (
          <Alert severity="error" sx={{ mt: 2 }} onClose={() => setError("")}>
            {error}
          </Alert>
        )}
      </Paper>

      <Paper sx={{ p: 1 }}>
        <Tabs value={tab} onChange={(_, v) => setTab(v)} sx={{ mb: 1 }}>
          <Tab label="Compare chat" />
          <Tab label="Headwinds / Tailwinds" />
        </Tabs>
        <Divider />

        {tab === 0 && (
          <Box sx={{ p: 2, display: "flex", flexDirection: "column", minHeight: 420 }}>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1, fontWeight: 600 }}>
              Ask across {symbols.join(", ")}. Answers use formatted tables; the chart above compares PAT/Sales.
            </Typography>

            {symbols.length >= 2 && (
              <Box sx={{ mb: 2 }}>
                <CompareMetricsChart symbols={symbols} defaultMetric="pat" />
              </Box>
            )}

            <List sx={{ flex: 1, overflow: "auto", bgcolor: nx.bgElevated, borderRadius: 2, mb: 1, maxHeight: "42vh" }}>
              {messages.map((m, i) => (
                <ListItem key={i} alignItems="flex-start" sx={{ flexDirection: "column", alignItems: "stretch" }}>
                  <Typography
                    variant="caption"
                    sx={{
                      fontWeight: 800,
                      color: m.role === "user" ? nx.violet : nx.gold,
                      mb: 0.5,
                    }}
                  >
                    {m.role === "user" ? "You" : "Analyst"}
                  </Typography>
                  <Box
                    sx={{
                      p: 1.75,
                      borderRadius: 2,
                      bgcolor: m.role === "user" ? nx.violetDeep : nx.card,
                      border: m.role === "user" ? "none" : `1px solid ${nx.border}`,
                      color: m.role === "user" ? "#fff" : "inherit",
                      width: "100%",
                    }}
                  >
                    {m.role === "user" ? (
                      <Typography variant="body2" sx={{ whiteSpace: "pre-wrap" }}>
                        {m.text}
                      </Typography>
                    ) : (
                      <ChatMarkdown content={m.text} />
                    )}
                  </Box>
                </ListItem>
              ))}
              {chatLoading && (
                <ListItem>
                  <CircularProgress size={22} />
                </ListItem>
              )}
            </List>
            <Box sx={{ display: "flex", gap: 1 }}>
              <TextField
                fullWidth
                size="small"
                placeholder="e.g. Compare PAT / net profit for both companies"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && void sendChat()}
              />
              <Button variant="contained" endIcon={<SendIcon />} onClick={() => void sendChat()} disabled={chatLoading}>
                Ask
              </Button>
            </Box>
          </Box>
        )}

        {tab === 1 && (
          <Box sx={{ p: 2 }}>
            <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", mb: 2 }}>
              <Typography variant="body2" color="text.secondary" sx={{ fontWeight: 600 }}>
                Tabular headwinds / tailwinds plus a scenario-aware conclusion.
              </Typography>
              <Button variant="contained" onClick={() => void runHeadwinds()} disabled={hwLoading}>
                {hwLoading ? "Analyzing…" : "Generate comparison"}
              </Button>
            </Box>
            {hwLoading && <LinearProgress sx={{ mb: 2 }} />}
            {hwData && (
              <>
                <Table size="small" sx={{ mb: 3 }}>
                  <TableHead>
                    <TableRow>
                      <TableCell sx={{ fontWeight: 800 }}>Company</TableCell>
                      <TableCell sx={{ fontWeight: 800 }}>Score</TableCell>
                      <TableCell sx={{ fontWeight: 800 }}>Tailwinds</TableCell>
                      <TableCell sx={{ fontWeight: 800 }}>Headwinds</TableCell>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {hwData.companies.map((c) => (
                      <TableRow key={c.symbol} hover>
                        <TableCell sx={{ fontWeight: 700, verticalAlign: "top" }}>
                          {c.symbol}
                          <Typography variant="caption" display="block" color="text.secondary">
                            {c.name}
                          </Typography>
                        </TableCell>
                        <TableCell sx={{ verticalAlign: "top" }}>{c.score ?? "—"}</TableCell>
                        <TableCell sx={{ verticalAlign: "top", color: "#047857" }}>
                          <ul style={{ margin: 0, paddingLeft: 18 }}>
                            {(c.tailwinds || []).map((t, i) => (
                              <li key={i}>{t}</li>
                            ))}
                          </ul>
                        </TableCell>
                        <TableCell sx={{ verticalAlign: "top", color: "#B91C1C" }}>
                          <ul style={{ margin: 0, paddingLeft: 18 }}>
                            {(c.headwinds || []).map((t, i) => (
                              <li key={i}>{t}</li>
                            ))}
                          </ul>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>

                <Paper variant="outlined" sx={{ p: 2, bgcolor: "#FFFBEB", borderColor: "#F59E0B" }}>
                  <Typography variant="subtitle1" sx={{ fontWeight: 800, mb: 1 }}>
                    Conclusion
                    {hwData.conclusion?.winner ? ` — preferred: ${hwData.conclusion.winner}` : ""}
                  </Typography>
                  <Typography variant="body2" sx={{ mb: 1.5, whiteSpace: "pre-wrap" }}>
                    {hwData.conclusion?.summary || "—"}
                  </Typography>
                  {(hwData.conclusion?.rationale || []).length > 0 && (
                    <>
                      <Typography variant="caption" sx={{ fontWeight: 800 }}>
                        Why
                      </Typography>
                      <ul>
                        {hwData.conclusion.rationale!.map((r, i) => (
                          <li key={i}>
                            <Typography variant="body2">{r}</Typography>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                  {hwData.conclusion?.scenarios && (
                    <Box sx={{ display: "grid", gap: 1, mt: 1 }}>
                      <Typography variant="body2">
                        <strong>Bull:</strong> {hwData.conclusion.scenarios.bull}
                      </Typography>
                      <Typography variant="body2">
                        <strong>Base:</strong> {hwData.conclusion.scenarios.base}
                      </Typography>
                      <Typography variant="body2">
                        <strong>Bear:</strong> {hwData.conclusion.scenarios.bear}
                      </Typography>
                    </Box>
                  )}
                  {(hwData.conclusion?.caveats || []).length > 0 && (
                    <Alert severity="info" sx={{ mt: 2 }}>
                      {(hwData.conclusion.caveats || []).join(" · ")}
                    </Alert>
                  )}
                </Paper>
              </>
            )}
          </Box>
        )}
      </Paper>
    </Box>
  );
}
