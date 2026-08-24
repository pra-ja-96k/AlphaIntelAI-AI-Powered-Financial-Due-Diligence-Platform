import { useEffect, useRef, useState } from "react";
import {
  Alert,
  Box,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
  CircularProgress,
} from "@mui/material";
import {
  createChart,
  type IChartApi,
  type ISeriesApi,
  type CandlestickData,
  type LineData,
  type UTCTimestamp,
} from "lightweight-charts";
import { fetchOhlcv } from "../api";
import { nx } from "../theme";

type Props = { symbol: string; companyName?: string };

const RANGES = [
  { value: "5d", label: "5D" },
  { value: "1mo", label: "1M" },
  { value: "3mo", label: "3M" },
  { value: "6mo", label: "6M" },
  { value: "1y", label: "1Y" },
  { value: "5y", label: "5Y" },
  { value: "max", label: "Max" },
];

const INTERVALS = [
  { value: "1d", label: "Daily" },
  { value: "1wk", label: "Weekly" },
  { value: "1mo", label: "Monthly" },
];

export default function ChartsPage({ symbol, companyName }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | ISeriesApi<"Line"> | null>(null);

  const [chartType, setChartType] = useState<"candle" | "line">("candle");
  const [range, setRange] = useState("1y");
  const [interval, setInterval] = useState("1d");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [meta, setMeta] = useState("");

  useEffect(() => {
    if (!containerRef.current) return;
    const chart = createChart(containerRef.current, {
      layout: {
        background: { color: nx.card },
        textColor: nx.chartTick,
      },
      grid: {
        vertLines: { color: nx.chartGrid },
        horzLines: { color: nx.chartGrid },
      },
      rightPriceScale: { borderColor: nx.borderStrong },
      timeScale: { borderColor: nx.borderStrong, timeVisible: true },
      height: 460,
      width: containerRef.current.clientWidth,
    });
    chartRef.current = chart;

    const onResize = () => {
      if (containerRef.current && chartRef.current) {
        chartRef.current.applyOptions({ width: containerRef.current.clientWidth });
      }
    };
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!symbol || !chartRef.current) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    fetchOhlcv(symbol, { interval, range })
      .then((data) => {
        if (cancelled || !chartRef.current) return;
        if (seriesRef.current) {
          chartRef.current.removeSeries(seriesRef.current);
          seriesRef.current = null;
        }
        if (chartType === "candle") {
          const series = chartRef.current.addCandlestickSeries({
            upColor: nx.mint,
            downColor: nx.rose,
            borderVisible: false,
            wickUpColor: nx.mint,
            wickDownColor: nx.rose,
          });
          const bars: CandlestickData[] = data.bars.map((b) => ({
            time: b.time as UTCTimestamp,
            open: b.open,
            high: b.high,
            low: b.low,
            close: b.close,
          }));
          series.setData(bars);
          seriesRef.current = series;
        } else {
          const series = chartRef.current.addLineSeries({
            color: nx.violet,
            lineWidth: 2,
          });
          const bars: LineData[] = data.bars.map((b) => ({
            time: b.time as UTCTimestamp,
            value: b.close,
          }));
          series.setData(bars);
          seriesRef.current = series;
        }
        chartRef.current.timeScale().fitContent();
        setMeta(
          `${data.yahoo_ticker} · ${data.count} bars · ${data.exchange || ""} · ${data.currency}`,
        );
      })
      .catch((e: any) => {
        if (!cancelled) {
          setError(e?.response?.data?.detail || e?.message || "Failed to load chart");
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, interval, range, chartType]);

  return (
    <Paper sx={{ p: 2.5, borderRadius: 4 }}>
      <Typography
        variant="h6"
        sx={{ fontFamily: '"Sora", sans-serif', fontWeight: 800, color: nx.violetDeep, mb: 0.5 }}
      >
        Charts — {symbol}
        {companyName ? ` (${companyName})` : ""}
      </Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 2, fontWeight: 600 }}>
        Candlestick / line with interval and range. Data via Yahoo Finance (.NS / .BO).
      </Typography>

      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1.5, mb: 2, alignItems: "center" }}>
        <ToggleButtonGroup
          exclusive
          size="small"
          value={chartType}
          onChange={(_, v) => v && setChartType(v)}
        >
          <ToggleButton value="candle">Candle</ToggleButton>
          <ToggleButton value="line">Line</ToggleButton>
        </ToggleButtonGroup>

        <FormControl size="small" sx={{ minWidth: 120 }}>
          <InputLabel>Interval</InputLabel>
          <Select label="Interval" value={interval} onChange={(e) => setInterval(e.target.value)}>
            {INTERVALS.map((i) => (
              <MenuItem key={i.value} value={i.value}>
                {i.label}
              </MenuItem>
            ))}
          </Select>
        </FormControl>

        <ToggleButtonGroup
          exclusive
          size="small"
          value={range}
          onChange={(_, v) => v && setRange(v)}
        >
          {RANGES.map((r) => (
            <ToggleButton key={r.value} value={r.value}>
              {r.label}
            </ToggleButton>
          ))}
        </ToggleButtonGroup>

        {loading && <CircularProgress size={22} />}
      </Box>

      {error && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {error}
        </Alert>
      )}
      {meta && (
        <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 1, fontWeight: 600 }}>
          {meta}
        </Typography>
      )}
      <Box
        ref={containerRef}
        sx={{
          width: "100%",
          height: 460,
          borderRadius: 2,
          border: `1px solid ${nx.border}`,
          overflow: "hidden",
          bgcolor: nx.card,
        }}
      />
    </Paper>
  );
}
