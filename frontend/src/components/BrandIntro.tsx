import { Box, Typography } from "@mui/material";
import { BRAND, nx } from "../theme";

/** Compact brand strip — what AlphaIntelAI is. */
export default function BrandIntro() {
  return (
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: { xs: "auto 1fr", md: "auto 1fr" },
        alignItems: "center",
        gap: { xs: 1.5, md: 2 },
        px: { xs: 1.75, md: 2.25 },
        py: { xs: 1.25, md: 1.5 },
        borderRadius: 2.5,
        border: `1px solid ${nx.border}`,
        background: `linear-gradient(105deg, ${nx.headerBg} 0%, #123A66 55%, #0E6B6A 140%)`,
        color: nx.headerText,
        boxShadow: "0 8px 22px rgba(10,35,66,0.18)",
        mb: 2,
      }}
    >
      <Box
        component="img"
        src={BRAND.logoSrc}
        alt={BRAND.name}
        sx={{
          width: { xs: 56, md: 64 },
          height: "auto",
          flexShrink: 0,
        }}
      />
      <Box sx={{ minWidth: 0 }}>
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "baseline",
            gap: { xs: 0.75, md: 1.25 },
          }}
        >
          <Typography
            sx={{
              fontFamily: '"Sora", sans-serif',
              fontWeight: 800,
              fontSize: { xs: 16, md: 18 },
              letterSpacing: "-0.03em",
              lineHeight: 1.2,
            }}
          >
            <Box component="span" sx={{ color: "#fff" }}>
              Alpha
            </Box>
            <Box component="span" sx={{ color: "#7EB6F5" }}>
              Intel
            </Box>
            <Box component="span" sx={{ color: nx.teal }}>
              AI
            </Box>
          </Typography>
          <Typography
            sx={{
              fontSize: 11,
              fontWeight: 700,
              letterSpacing: "0.1em",
              textTransform: "uppercase",
              color: nx.teal,
            }}
          >
            {BRAND.tagline}
          </Typography>
        </Box>
        <Typography
          sx={{
            mt: 0.45,
            fontSize: { xs: 12.5, md: 13.5 },
            lineHeight: 1.45,
            color: nx.headerMuted,
          }}
        >
          {BRAND.short}
        </Typography>
      </Box>
    </Box>
  );
}
