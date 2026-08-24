import { Box, Paper, Typography } from "@mui/material";
import PeerComparison from "./PeerComparison";
import NewsPanel from "./NewsPanel";
import { nx } from "../theme";

export function PeersExplore({ symbol }: { symbol: string }) {
  return (
    <Paper sx={{ p: 2.5, borderRadius: 4 }}>
      <Typography
        variant="h6"
        sx={{ fontFamily: '"Outfit", sans-serif', fontWeight: 800, color: nx.violet, mb: 2 }}
      >
        Peer Comparison
      </Typography>
      <PeerComparison symbol={symbol} />
    </Paper>
  );
}

export function NewsExplore({ symbol }: { symbol: string }) {
  return (
    <Paper sx={{ p: 2.5, borderRadius: 4 }}>
      <Typography
        variant="h6"
        sx={{ fontFamily: '"Outfit", sans-serif', fontWeight: 800, color: nx.violet, mb: 2 }}
      >
        News & Sentiment
      </Typography>
      <NewsPanel symbol={symbol} />
    </Paper>
  );
}
