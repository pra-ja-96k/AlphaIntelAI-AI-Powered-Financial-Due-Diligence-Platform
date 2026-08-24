import { useEffect, useState } from "react";
import {
  Box,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  Typography,
  Skeleton,
  Alert,
} from "@mui/material";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import { fetchPeers } from "../api";
import { chartTooltipStyle, nx } from "../theme";

type Props = { symbol: string; compact?: boolean };

export default function PeerComparison({ symbol, compact }: Props) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!symbol) return;
    setLoading(true);
    setError("");
    fetchPeers(symbol)
      .then(setData)
      .catch((e) => setError(e?.response?.data?.detail || "Failed to load peers"))
      .finally(() => setLoading(false));
  }, [symbol]);

  if (!symbol) return <Typography color="text.secondary">Select a company</Typography>;
  if (loading) return <Skeleton height={compact ? 160 : 300} sx={{ bgcolor: nx.washBlue, borderRadius: 2 }} />;
  if (error) return <Alert severity="error">{error}</Alert>;
  if (!data?.peers?.length) return <Typography color="text.secondary">No peer data</Typography>;

  const peers = compact ? data.peers.slice(0, 6) : data.peers;
  const chartData = peers.map((p: any) => ({
    name: p.symbol,
    mcap: p.market_cap_cr,
    pe: p.pe,
  }));

  return (
    <Box>
      {!compact && (
        <Typography variant="h6" gutterBottom sx={{ fontWeight: 700 }}>
          Peer Comparison — {data.company_name}
        </Typography>
      )}
      {!compact && (
        <Box sx={{ height: 280, mb: 3 }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid stroke={nx.chartGrid} strokeDasharray="3 3" />
              <XAxis dataKey="name" stroke={nx.muted} tick={{ fill: nx.muted, fontSize: 11 }} />
              <YAxis stroke={nx.muted} tick={{ fill: nx.muted, fontSize: 11 }} />
              <Tooltip contentStyle={chartTooltipStyle} />
              <Bar dataKey="mcap" fill={nx.violet} name="Market Cap (Cr)" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </Box>
      )}
      <Table size="small">
        <TableHead>
          <TableRow>
            {(compact
              ? ["Symbol", "CMP", "P/E", "MCap"]
              : ["Symbol", "Name", "CMP", "P/E", "MCap Cr", "Div Yld", "Sales Qtr", "ROCE"]
            ).map((h) => (
              <TableCell key={h} sx={{ color: nx.muted, fontWeight: 700 }}>
                {h}
              </TableCell>
            ))}
          </TableRow>
        </TableHead>
        <TableBody>
          {peers.map((p: any) => (
            <TableRow key={p.symbol} sx={{ "&:hover": { bgcolor: nx.washBlue } }}>
              <TableCell
                sx={{
                  fontWeight: p.symbol === symbol || p.is_subject ? 800 : 500,
                  color: p.symbol === symbol || p.is_subject ? nx.violetDeep : "inherit",
                }}
              >
                {p.symbol}
              </TableCell>
              {!compact && <TableCell>{p.name}</TableCell>}
              <TableCell>{p.cmp ?? "—"}</TableCell>
              <TableCell>{p.pe ?? "—"}</TableCell>
              <TableCell>{p.market_cap_cr ?? "—"}</TableCell>
              {!compact && (
                <>
                  <TableCell>{p.dividend_yield ?? "—"}</TableCell>
                  <TableCell>{p.sales_qtr ?? p.latest_quarter_sales ?? "—"}</TableCell>
                  <TableCell>{p.roce ?? "—"}</TableCell>
                </>
              )}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {!compact && data.industry_averages && (
        <Typography variant="caption" color="text.secondary" sx={{ mt: 2, display: "block", fontWeight: 600 }}>
          Industry median — P/E: {data.industry_averages.pe ?? "—"}
          {" | "}CMP: {data.industry_averages.cmp ?? "—"}
          {" | "}MCap: {data.industry_averages.market_cap_cr ?? "—"} Cr
          {data.industry_averages.peer_count != null ? ` | n=${data.industry_averages.peer_count}` : ""}
        </Typography>
      )}
    </Box>
  );
}
