import { Box, Typography, Skeleton, Chip } from "@mui/material";
import { nx } from "../theme";

type Props = {
  label: string;
  value: string | number | null | undefined;
  sub?: string;
  loading?: boolean;
  live?: boolean;
  accent?: "up" | "down" | "flat" | null;
  tone?: "violet" | "gold" | "mint" | "rose";
};

const TONES = {
  violet: { bar: nx.violetDeep },
  gold: { bar: nx.gold },
  mint: { bar: nx.mint },
  rose: { bar: nx.rose },
};

export default function KpiCard({
  label,
  value,
  sub,
  loading,
  live,
  accent,
  tone = "violet",
}: Props) {
  const accentColor =
    accent === "up" ? nx.mint : accent === "down" ? nx.rose : nx.text;
  const t = TONES[tone];

  return (
    <Box
      sx={{
        p: 2,
        borderRadius: 2,
        border: `1px solid ${nx.border}`,
        background: nx.card,
        boxShadow: "0 1px 2px rgba(15,40,80,0.04)",
        position: "relative",
        overflow: "hidden",
        "&::before": {
          content: '""',
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          height: 3,
          background: t.bar,
        },
      }}
    >
      <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 1 }}>
        <Typography
          variant="caption"
          sx={{ color: nx.muted, textTransform: "uppercase", letterSpacing: 1.2, fontWeight: 700 }}
        >
          {label}
        </Typography>
        {live && (
          <Chip
            size="small"
            label="LIVE"
            sx={{
              height: 22,
              fontSize: 10,
              fontWeight: 800,
              bgcolor: "rgba(15,138,95,0.12)",
              color: nx.mint,
              border: "1px solid rgba(15,138,95,0.3)",
            }}
          />
        )}
      </Box>
      {loading ? (
        <Skeleton width="60%" height={36} sx={{ mt: 1 }} />
      ) : (
        <Typography
          sx={{
            mt: 0.75,
            fontFamily: '"Sora", sans-serif',
            fontWeight: 700,
            fontSize: 26,
            letterSpacing: "-0.03em",
            color: accentColor,
          }}
        >
          {value ?? "—"}
        </Typography>
      )}
      {sub && (
        <Typography variant="caption" sx={{ color: nx.muted, mt: 0.5, display: "block" }}>
          {sub}
        </Typography>
      )}
    </Box>
  );
}
