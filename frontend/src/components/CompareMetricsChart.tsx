import { useEffect, useMemo, useState } from "react";
import {
  Box,
  CircularProgress,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  Typography,
  Alert,
} from "@mui/material";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from "recharts";
import { fetchYearlyFinancials, type YearlyFinancial } from "../api";
import { chartTooltipStyle, nx } from "../theme";

type Props = {
  symbols: string[];
  /** Prefer pat when question mentions profit/pat */
  defaultMetric?: "pat" | "sales";
};

const COLORS = [nx.violet, nx.gold, nx.mint, "#60A5FA", nx.rose];

export default function CompareMetricsChart({ symbols, defaultMetric = "pat" }: Props) {
  const [metric, setMetric] = useState<"pat" | "sales">(defaultMetric);
  const [chartType, setChartType] = useState<"bar" | "line">("bar");
  const [bySymbol, setBySymbol] = useState<Record<string, YearlyFinancial[]>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const uniq = [...new Set(symbols.map((s) => s.toUpperCase()).filter(Boolean))].slice(0, 5);
    if (uniq.length < 2) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    Promise.all(
      uniq.map(async (sym) => {
        const res = await fetchYearlyFinancials(sym);
        return [sym, res.data || []] as const;
      }),
    )
      .then((rows) => {
        if (cancelled) return;
        const map: Record<string, YearlyFinancial[]> = {};
        for (const [sym, data] of rows) map[sym] = data;
        setBySymbol(map);
      })
      .catch((e: any) => {
        if (!cancelled) setError(e?.response?.data?.detail || e?.message || "Chart data failed");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbols.join("|")]);

  const chartData = useMemo(() => {
    const uniq = Object.keys(bySymbol);
    if (uniq.length < 2) return [];
    const years = new Set<number>();
    for (const sym of uniq) {
      for (const row of bySymbol[sym] || []) years.add(row.year);
    }
    return [...years]
      .sort((a, b) => a - b)
      .map((year) => {
        const point: Record<string, number | string | null> = { year: String(year) };
        for (const sym of uniq) {
          const row = (bySymbol[sym] || []).find((r) => r.year === year);
          const val = metric === "pat" ? row?.pat ?? null : row?.sales ?? null;
          point[sym] = val;
        }
        return point;
      });
  }, [bySymbol, metric]);

  const series = Object.keys(bySymbol);

  if (series.length < 2) return null;

  return (
    <Box
      sx={{
        mt: 1.5,
        p: 1.5,
        borderRadius: 2,
        border: `1px solid ${nx.border}`,
        bgcolor: nx.bgElevated,
      }}
    >
      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, alignItems: "center", mb: 1 }}>
        <Typography variant="subtitle2" sx={{ fontWeight: 800, color: nx.violet, flex: 1 }}>
          Graphical comparison — {metric === "pat" ? "PAT (Rs Cr)" : "Sales (Rs Cr)"}
        </Typography>
        <FormControl size="small" sx={{ minWidth: 110 }}>
          <InputLabel>Metric</InputLabel>
          <Select
            label="Metric"
            value={metric}
            onChange={(e) => setMetric(e.target.value as "pat" | "sales")}
          >
            <MenuItem value="pat">PAT</MenuItem>
            <MenuItem value="sales">Sales</MenuItem>
          </Select>
        </FormControl>
        <FormControl size="small" sx={{ minWidth: 100 }}>
          <InputLabel>Chart</InputLabel>
          <Select
            label="Chart"
            value={chartType}
            onChange={(e) => setChartType(e.target.value as "bar" | "line")}
          >
            <MenuItem value="bar">Bar</MenuItem>
            <MenuItem value="line">Line</MenuItem>
          </Select>
        </FormControl>
      </Box>

      {loading && (
        <Box sx={{ display: "flex", justifyContent: "center", py: 3 }}>
          <CircularProgress size={24} />
        </Box>
      )}
      {error && (
        <Alert severity="warning" sx={{ mb: 1 }}>
          {error}
        </Alert>
      )}
      {!loading && chartData.length > 0 && (
        <Box sx={{ width: "100%", height: 280 }}>
          <ResponsiveContainer>
            {chartType === "bar" ? (
              <BarChart data={chartData}>
                <CartesianGrid stroke="rgba(255,255,255,0.06)" strokeDasharray="3 3" />
                <XAxis dataKey="year" stroke={nx.muted} tick={{ fill: nx.muted }} />
                <YAxis stroke={nx.muted} tick={{ fill: nx.muted }} />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Legend />
                {series.map((sym, i) => (
                  <Bar
                    key={sym}
                    dataKey={sym}
                    fill={COLORS[i % COLORS.length]}
                    name={sym}
                    radius={[4, 4, 0, 0]}
                  />
                ))}
              </BarChart>
            ) : (
              <LineChart data={chartData}>
                <CartesianGrid stroke="rgba(255,255,255,0.06)" strokeDasharray="3 3" />
                <XAxis dataKey="year" stroke={nx.muted} tick={{ fill: nx.muted }} />
                <YAxis stroke={nx.muted} tick={{ fill: nx.muted }} />
                <Tooltip contentStyle={chartTooltipStyle} />
                <Legend />
                {series.map((sym, i) => (
                  <Line
                    key={sym}
                    type="monotone"
                    dataKey={sym}
                    stroke={COLORS[i % COLORS.length]}
                    strokeWidth={2.5}
                    dot={{ r: 3 }}
                    name={sym}
                  />
                ))}
              </LineChart>
            )}
          </ResponsiveContainer>
        </Box>
      )}
    </Box>
  );
}
