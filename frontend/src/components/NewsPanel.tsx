import { useCallback, useEffect, useState } from "react";
import {
  Box,
  Chip,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  Typography,
  Link,
  Skeleton,
  Alert,
} from "@mui/material";
import { fetchNews } from "../api";
import { nx } from "../theme";

type Props = { symbol: string };

export default function NewsPanel({ symbol }: Props) {
  const [items, setItems] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [category, setCategory] = useState("");
  const [sentiment, setSentiment] = useState("");

  const load = useCallback(async () => {
    if (!symbol) return;
    setLoading(true);
    setError("");
    try {
      const data = await fetchNews(symbol, {
        category: category || undefined,
        sentiment: sentiment || undefined,
      });
      setItems(data);
    } catch (e: any) {
      setError(e?.response?.data?.detail || "Failed to load news");
      setItems([]);
    } finally {
      setLoading(false);
    }
  }, [symbol, category, sentiment]);

  useEffect(() => {
    load();
  }, [load]);

  if (!symbol) return <Typography color="text.secondary">Select a company</Typography>;

  return (
    <Box>
      <Box sx={{ display: "flex", gap: 2, mb: 2, flexWrap: "wrap" }}>
        <FormControl size="small" sx={{ minWidth: 140 }}>
          <InputLabel>Category</InputLabel>
          <Select label="Category" value={category} onChange={(e) => setCategory(e.target.value)}>
            <MenuItem value="">All</MenuItem>
            <MenuItem value="market_news">Market News</MenuItem>
            <MenuItem value="announcement">Announcements</MenuItem>
            <MenuItem value="concall">Concalls</MenuItem>
          </Select>
        </FormControl>
        <FormControl size="small" sx={{ minWidth: 140 }}>
          <InputLabel>Sentiment</InputLabel>
          <Select label="Sentiment" value={sentiment} onChange={(e) => setSentiment(e.target.value)}>
            <MenuItem value="">All</MenuItem>
            <MenuItem value="positive">Positive</MenuItem>
            <MenuItem value="neutral">Neutral</MenuItem>
            <MenuItem value="negative">Negative</MenuItem>
          </Select>
        </FormControl>
      </Box>
      {error && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {error}
        </Alert>
      )}
      {loading &&
        [1, 2, 3].map((i) => <Skeleton key={i} height={72} sx={{ mb: 1, bgcolor: "rgba(255,255,255,0.06)", borderRadius: 2 }} />)}
      {!loading && items.length === 0 && (
        <Typography color="text.secondary">No news. Run Ingest to fetch.</Typography>
      )}
      {items.map((n) => (
        <Box
          key={n.id}
          sx={{
            p: 2,
            mb: 1.25,
            border: `1px solid ${nx.border}`,
            borderRadius: 2.5,
            bgcolor: nx.card,
            boxShadow: "0 4px 12px rgba(0,0,0,0.2)",
            "&:hover": { borderColor: nx.violet },
          }}
        >
          <Box sx={{ display: "flex", gap: 1, mb: 0.75, flexWrap: "wrap", alignItems: "center" }}>
            <Chip
              label={n.category}
              size="small"
              sx={{ bgcolor: "rgba(167,139,250,0.15)", color: nx.violet, fontWeight: 700 }}
            />
            <Chip
              label={n.sentiment}
              size="small"
              sx={{
                fontWeight: 700,
                bgcolor:
                  n.sentiment === "positive"
                    ? "rgba(52,211,153,0.15)"
                    : n.sentiment === "negative"
                      ? "rgba(248,113,113,0.15)"
                      : nx.pill,
                color:
                  n.sentiment === "positive"
                    ? nx.mint
                    : n.sentiment === "negative"
                      ? nx.rose
                      : nx.muted,
              }}
            />
            <Typography variant="caption" color="text.secondary" fontWeight={600}>
              {n.source}
            </Typography>
          </Box>
          <Link href={n.url} target="_blank" rel="noopener" underline="hover" color="inherit">
            <Typography variant="body2" fontWeight={700}>
              {n.title}
            </Typography>
          </Link>
          {n.summary && (
            <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.5 }}>
              {n.summary}
            </Typography>
          )}
        </Box>
      ))}
    </Box>
  );
}
