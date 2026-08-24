import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Autocomplete,
  Box,
  Button,
  Chip,
  CircularProgress,
  Divider,
  List,
  ListItem,
  ListItemText,
  Paper,
  TextField,
  Typography,
} from "@mui/material";
import SendIcon from "@mui/icons-material/Send";
import CompareArrowsIcon from "@mui/icons-material/CompareArrows";
import ChatMarkdown from "./ChatMarkdown";
import CompareMetricsChart from "./CompareMetricsChart";
import {
  chat,
  chatCompare,
  resolveCompany,
  searchCompanies,
  type Company,
} from "../api";
import { loadRecentCompanies } from "../recentCompanies";
import { nx } from "../theme";

type Props = {
  symbol: string;
  onOpenCompare?: () => void;
};

type Message = {
  role: "user" | "assistant";
  text: string;
  sources?: string[];
  chartSymbols?: string[];
  chartMetric?: "pat" | "sales";
};

const COMPARE_HINT_RE =
  /\b(compare|vs\.?|versus|both|between|peer|against|other compan|these companies|the two|all of them)\b/i;

const CASUAL_RE =
  /^(hi+|hii+|hello|hey|thanks|thank\s*you|ok|okay|bye|good\s*(morning|evening|night)|namaste|hola)\b/i;

async function resolveSym(raw: string): Promise<{ symbol: string; name: string } | null> {
  const q = raw.trim();
  if (!q) return null;
  try {
    const r = await resolveCompany(q);
    return { symbol: r.symbol.toUpperCase(), name: r.name || r.symbol };
  } catch {
    const rows = await searchCompanies(q).catch(() => [] as Company[]);
    if (!rows[0]) return null;
    return { symbol: rows[0].symbol.toUpperCase(), name: rows[0].name || rows[0].symbol };
  }
}

/** Pull tickers mentioned like TCS, vs WIPRO, and RELIANCE */
function extractMentionedSymbols(text: string, primary: string): string[] {
  const upper = text.toUpperCase();
  const found = new Set<string>();
  // Explicit tickers (2–12 alnum)
  for (const m of upper.matchAll(/\b([A-Z][A-Z0-9]{1,11})\b/g)) {
    const sym = m[1];
    if (sym === primary) continue;
    if (["PAT", "ROE", "ROCE", "EPS", "CAGR", "YOY", "QOQ", "INR", "CR", "THE", "AND", "FOR", "BOTH"].includes(sym)) {
      continue;
    }
    found.add(sym);
  }
  return [...found].slice(0, 4);
}

export default function ChatPanel({ symbol, onOpenCompare }: Props) {
  const primary = (symbol || "").toUpperCase();
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [compareWith, setCompareWith] = useState<Array<{ symbol: string; name: string }>>([]);
  const [peerInput, setPeerInput] = useState("");
  const [options, setOptions] = useState<Company[]>([]);
  const [banner, setBanner] = useState("");

  useEffect(() => {
    setMessages([]);
    setCompareWith([]);
    setBanner("");
  }, [primary]);

  const recentPeers = useMemo(
    () =>
      loadRecentCompanies()
        .filter((c) => c.symbol.toUpperCase() !== primary)
        .slice(0, 6),
    [primary],
  );

  const activeSymbols = useMemo(
    () => [primary, ...compareWith.map((c) => c.symbol)].filter(Boolean),
    [primary, compareWith],
  );

  const addPeer = async (raw: string) => {
    const resolved = await resolveSym(raw);
    if (!resolved) return;
    if (resolved.symbol === primary) return;
    setCompareWith((prev) =>
      prev.some((p) => p.symbol === resolved.symbol) ? prev : [...prev, resolved].slice(0, 4),
    );
    setPeerInput("");
    setBanner("");
  };

  const send = async () => {
    if (!input.trim() || !primary) return;
    const q = input.trim();
    setInput("");
    setMessages((m) => [...m, { role: "user", text: q }]);
    setLoading(true);
    setBanner("");

    try {
      let symbols = [...activeSymbols];

      // If user asks to compare but no peer chips yet, try to parse tickers from the question
      if (COMPARE_HINT_RE.test(q) && symbols.length < 2) {
        const mentioned = extractMentionedSymbols(q, primary);
        for (const cand of mentioned) {
          const resolved = await resolveSym(cand);
          if (resolved && resolved.symbol !== primary) {
            symbols.push(resolved.symbol);
            setCompareWith((prev) =>
              prev.some((p) => p.symbol === resolved.symbol)
                ? prev
                : [...prev, resolved].slice(0, 4),
            );
          }
        }
        symbols = [...new Set(symbols)];
      }

      if (COMPARE_HINT_RE.test(q) && symbols.length < 2) {
        const tip =
          "To compare two companies, add a peer below (or open the Compare tab), then ask again — e.g. add TCS and ask “compare PAT”.";
        setBanner(tip);
        setMessages((m) => [
          ...m,
          {
            role: "assistant",
            text:
              `I only have **${primary}** loaded in this chat right now.\n\n` +
              `“Compare both” needs a second company. Add one in **Compare with** (chips below) ` +
              `or switch to the **Compare** tab, then ask again.\n\n` +
              `Example: add TCS → ask “compare PAT for the last 5 years”.`,
          },
        ]);
        return;
      }

      const metricHint: "pat" | "sales" = /\b(sales|revenue)\b/i.test(q)
        ? "sales"
        : "pat";

      // Peers loaded ≠ every message is a compare. Only multi-chat when user
      // clearly asks to compare / mentions another loaded ticker.
      const mentioned = extractMentionedSymbols(q, primary);
      const mentionsLoadedPeer = mentioned.some((s) =>
        symbols.map((x) => x.toUpperCase()).includes(s),
      );
      const wantsCompare =
        symbols.length >= 2 &&
        !CASUAL_RE.test(q.trim()) &&
        (COMPARE_HINT_RE.test(q) || mentionsLoadedPeer);

      const res = wantsCompare
        ? await chatCompare(symbols, q)
        : await chat(primary, q);

      setMessages((m) => [
        ...m,
        {
          role: "assistant",
          text: res.answer,
          sources: [
            ...(res.sources?.documents || []),
            ...(res.sources?.news || []),
          ],
          chartSymbols: wantsCompare ? symbols : undefined,
          chartMetric: wantsCompare ? metricHint : undefined,
        },
      ]);
    } catch (e: any) {
      const detail =
        e?.response?.data?.detail ||
        e?.message ||
        "Chat request failed. Check Groq API key / rate limits and try again.";
      setMessages((m) => [...m, { role: "assistant", text: String(detail) }]);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Paper
      sx={{
        p: 2.5,
        height: "calc(100vh - 150px)",
        display: "flex",
        flexDirection: "column",
        borderRadius: 4,
      }}
    >
      <Typography
        variant="subtitle1"
        gutterBottom
        sx={{ fontFamily: '"Outfit", sans-serif', fontWeight: 800, color: nx.violet }}
      >
        Analyst Chat
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1, fontWeight: 600 }}>
        Primary: <strong>{primary}</strong>
        {activeSymbols.length > 1
          ? ` · comparing with ${activeSymbols.slice(1).join(", ")}`
          : " · single company (add peers below to compare)"}
      </Typography>

      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, mb: 1.5, alignItems: "center" }}>
        <Chip size="small" color="primary" label={primary} />
        {compareWith.map((p) => (
          <Chip
            key={p.symbol}
            size="small"
            label={p.symbol}
            onDelete={() => setCompareWith((xs) => xs.filter((x) => x.symbol !== p.symbol))}
          />
        ))}
        <Autocomplete
          sx={{ minWidth: 220, flex: 1 }}
          size="small"
          freeSolo
          options={options}
          filterOptions={(x) => x}
          getOptionLabel={(o) => (typeof o === "string" ? o : `${o.symbol} — ${o.name || ""}`)}
          inputValue={peerInput}
          onInputChange={(_, v) => {
            setPeerInput(v);
            if (v.trim().length >= 1) {
              void searchCompanies(v.trim())
                .then(setOptions)
                .catch(() => setOptions([]));
            } else setOptions([]);
          }}
          onChange={(_, v) => {
            if (!v) return;
            void addPeer(typeof v === "string" ? v : v.symbol);
          }}
          renderInput={(params) => (
            <TextField {...params} label="Compare with…" placeholder="TCS / TIPSMUSIC…" />
          )}
        />
        {onOpenCompare && (
          <Button size="small" startIcon={<CompareArrowsIcon />} onClick={onOpenCompare}>
            Compare tab
          </Button>
        )}
      </Box>

      {recentPeers.length > 0 && (
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, mb: 1.5 }}>
          <Typography variant="caption" sx={{ fontWeight: 700, color: nx.muted, mr: 0.5, alignSelf: "center" }}>
            Quick add:
          </Typography>
          {recentPeers.map((r) => (
            <Chip
              key={r.symbol}
              size="small"
              variant="outlined"
              label={r.symbol}
              onClick={() => void addPeer(r.symbol)}
            />
          ))}
        </Box>
      )}

      {banner && (
        <Alert severity="info" sx={{ mb: 1.5 }} onClose={() => setBanner("")}>
          {banner}
        </Alert>
      )}

      <List
        sx={{
          flex: 1,
          overflow: "auto",
          bgcolor: nx.bgElevated,
          borderRadius: 2,
          mb: 1.5,
          border: `1px solid ${nx.border}`,
        }}
      >
        {messages.length === 0 && (
          <ListItem>
            <ListItemText
              secondary={
                'Single: "What drove revenue this quarter?" · Multi: add TCS then "compare PAT for last 5 years"'
              }
            />
          </ListItem>
        )}
        {messages.map((m, i) => (
          <ListItem
            key={i}
            alignItems="flex-start"
            sx={{
              flexDirection: "column",
              alignItems: m.role === "user" ? "flex-end" : "flex-start",
            }}
          >
            <Box
              sx={{
                maxWidth: "85%",
                p: 1.5,
                borderRadius: 2.5,
                bgcolor: m.role === "user" ? nx.violetDeep : nx.card,
                color: m.role === "user" ? "#FFFFFF" : nx.text,
                border: m.role === "user" ? "none" : `1px solid ${nx.border}`,
                boxShadow: "0 4px 12px rgba(0,0,0,0.25)",
              }}
            >
              <Typography variant="caption" display="block" sx={{ opacity: 0.75, mb: 0.5, fontWeight: 700 }}>
                {m.role === "user" ? "You" : "Analyst AI"}
              </Typography>
              {m.role === "user" ? (
                <Typography variant="body2" sx={{ whiteSpace: "pre-wrap", color: "inherit" }}>
                  {m.text}
                </Typography>
              ) : (
                <ChatMarkdown content={m.text} />
              )}
              {m.chartSymbols && m.chartSymbols.length >= 2 && (
                <CompareMetricsChart
                  symbols={m.chartSymbols}
                  defaultMetric={m.chartMetric || "pat"}
                />
              )}
              {m.sources && m.sources.length > 0 && (
                <Typography variant="caption" display="block" sx={{ mt: 1, opacity: 0.8 }}>
                  Sources: {m.sources.filter(Boolean).slice(0, 5).join(", ")}
                </Typography>
              )}
            </Box>
          </ListItem>
        ))}
        {loading && (
          <ListItem>
            <CircularProgress size={20} sx={{ color: nx.violet }} />
          </ListItem>
        )}
      </List>
      <Divider sx={{ mb: 1.5 }} />
      <Box sx={{ display: "flex", gap: 1 }}>
        <TextField
          fullWidth
          size="small"
          placeholder={
            activeSymbols.length > 1
              ? `Ask about ${activeSymbols.join(" vs ")}…`
              : "Ask about financials, or add a peer to compare…"
          }
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && void send()}
          disabled={!symbol || loading}
        />
        <Button
          variant="contained"
          onClick={() => void send()}
          disabled={!symbol || loading}
          endIcon={<SendIcon />}
        >
          Send
        </Button>
      </Box>
    </Paper>
  );
}
