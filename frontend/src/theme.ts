import { createTheme } from "@mui/material/styles";

/**
 * AlphaIntelAI — cool slate desk (logo blue + teal).
 * Soft blue-gray canvas, white cards, high-contrast ink.
 */
export const nx = {
  bg: "#E8EEF5",
  bgElevated: "#F1F5FA",
  card: "#FFFFFF",
  cardHover: "#F8FAFC",
  border: "rgba(15, 40, 70, 0.10)",
  borderStrong: "rgba(15, 40, 70, 0.18)",
  text: "#0F1B2D",
  muted: "#5A6B7D",
  violet: "#2B7DE9",
  violetDeep: "#1565C0",
  teal: "#2EC4B6",
  tealDeep: "#1FA89C",
  gold: "#D4A017",
  mint: "#1FA89C",
  rose: "#E04B4B",
  pill: "rgba(43, 125, 233, 0.08)",
  pillActive: "rgba(43, 125, 233, 0.14)",
  headerBg: "#0A2342",
  headerText: "#F7FBFF",
  headerMuted: "rgba(247,251,255,0.72)",
  factStrip: "#F0F4F8",
  washBlue: "rgba(43, 125, 233, 0.06)",
  washGold: "rgba(212, 160, 23, 0.07)",
  washMint: "rgba(46, 196, 182, 0.08)",
  washRose: "rgba(224, 75, 75, 0.06)",
  washTeal: "rgba(46, 196, 182, 0.07)",
  chartGrid: "rgba(15, 27, 45, 0.10)",
  chartTick: "#445566",
};

export const BRAND = {
  name: "AlphaIntelAI",
  tagline: "AI-powered financial due diligence",
  short:
    "Live quotes, financials, peers, news, IPO desk, and AI verdicts — research Indian companies in one place.",
  logoSrc: "/alphaintel-logo.png?v=3",
};

export const theme = createTheme({
  palette: {
    mode: "light",
    primary: {
      main: nx.violetDeep,
      light: nx.violet,
      dark: "#0D47A1",
      contrastText: "#FFFFFF",
    },
    secondary: {
      main: nx.teal,
      light: "#5ED4C9",
      dark: nx.tealDeep,
      contrastText: "#0A2342",
    },
    success: { main: nx.mint, light: "rgba(46,196,182,0.14)" },
    warning: { main: nx.gold, light: "rgba(212,160,23,0.14)" },
    error: { main: nx.rose, light: "rgba(224,75,75,0.12)" },
    info: { main: nx.violet, light: "rgba(43,125,233,0.12)" },
    background: {
      default: nx.bg,
      paper: nx.card,
    },
    text: {
      primary: nx.text,
      secondary: nx.muted,
    },
    divider: nx.border,
  },
  typography: {
    fontFamily: '"Source Sans 3", "Segoe UI", system-ui, sans-serif',
    h4: { fontFamily: '"Sora", sans-serif', fontWeight: 700, letterSpacing: "-0.03em" },
    h5: { fontFamily: '"Sora", sans-serif', fontWeight: 700, letterSpacing: "-0.02em" },
    h6: { fontFamily: '"Sora", sans-serif', fontWeight: 700, letterSpacing: "-0.02em" },
    subtitle1: { fontFamily: '"Sora", sans-serif', fontWeight: 600 },
    button: { fontFamily: '"Sora", sans-serif', fontWeight: 600, textTransform: "none" },
  },
  shape: { borderRadius: 12 },
  components: {
    MuiCssBaseline: {
      styleOverrides: {
        body: {
          backgroundColor: nx.bg,
          backgroundImage:
            "radial-gradient(ellipse at 0% 0%, rgba(43,125,233,0.12), transparent 42%)," +
            "radial-gradient(ellipse at 100% 0%, rgba(46,196,182,0.10), transparent 40%)," +
            "linear-gradient(180deg, #DCE6F2 0%, #E8EEF5 120px, #E8EEF5 100%)",
          backgroundAttachment: "fixed",
          minHeight: "100vh",
          color: nx.text,
        },
        "*::-webkit-scrollbar": { width: 8, height: 8 },
        "*::-webkit-scrollbar-thumb": {
          background: "rgba(15,40,70,0.22)",
          borderRadius: 8,
        },
      },
    },
    MuiPaper: {
      styleOverrides: {
        root: {
          backgroundImage: "none",
          backgroundColor: nx.card,
          border: `1px solid ${nx.border}`,
          boxShadow: "0 1px 2px rgba(15,40,70,0.04), 0 8px 20px rgba(15,40,70,0.05)",
        },
      },
    },
    MuiButton: {
      styleOverrides: {
        root: { borderRadius: 8, boxShadow: "none" },
        containedPrimary: {
          background: `linear-gradient(135deg, ${nx.violetDeep} 0%, ${nx.teal} 130%)`,
          color: "#fff",
          "&:hover": {
            background: `linear-gradient(135deg, #0D47A1 0%, ${nx.tealDeep} 130%)`,
          },
        },
        containedSecondary: {
          background: nx.teal,
          color: "#0A2342",
          "&:hover": { background: nx.tealDeep, color: "#fff" },
        },
        outlined: {
          borderColor: nx.borderStrong,
          color: nx.text,
          bgcolor: "#fff",
          "&:hover": { borderColor: nx.violet, bgcolor: nx.washBlue },
        },
      },
    },
    MuiChip: {
      styleOverrides: {
        root: { fontWeight: 600 },
      },
    },
    MuiAppBar: {
      styleOverrides: {
        root: {
          backgroundColor: "rgba(241, 245, 250, 0.94)",
          backdropFilter: "blur(12px)",
          color: nx.text,
          borderBottom: `1px solid ${nx.border}`,
          boxShadow: "none",
        },
      },
    },
    MuiDrawer: {
      styleOverrides: {
        paper: {
          backgroundColor: nx.bgElevated,
          borderRight: `1px solid ${nx.border}`,
        },
      },
    },
    MuiLinearProgress: {
      styleOverrides: {
        root: {
          borderRadius: 999,
          height: 8,
          backgroundColor: "rgba(43,125,233,0.12)",
        },
        bar: {
          borderRadius: 999,
          background: `linear-gradient(90deg, ${nx.violetDeep}, ${nx.teal})`,
        },
      },
    },
    MuiTextField: {
      styleOverrides: {
        root: {
          "& .MuiOutlinedInput-root": {
            bgcolor: "#fff",
            "& fieldset": { borderColor: nx.border },
            "&:hover fieldset": { borderColor: nx.borderStrong },
            "&.Mui-focused fieldset": { borderColor: nx.violet },
          },
        },
      },
    },
    MuiTableCell: {
      styleOverrides: {
        root: { borderColor: nx.border, color: nx.text },
        head: { color: nx.muted, fontWeight: 700 },
      },
    },
    MuiAlert: {
      styleOverrides: {
        root: { borderRadius: 10 },
        standardSuccess: {
          bgcolor: "rgba(46,196,182,0.12)",
          color: nx.tealDeep,
          border: "1px solid rgba(46,196,182,0.28)",
        },
        standardError: {
          bgcolor: "rgba(224,75,75,0.10)",
          color: nx.rose,
          border: "1px solid rgba(224,75,75,0.28)",
        },
        standardInfo: {
          bgcolor: "rgba(43,125,233,0.10)",
          color: nx.violetDeep,
          border: "1px solid rgba(43,125,233,0.28)",
        },
      },
    },
  },
});

export const navAccent: Record<string, string> = {
  dashboard: nx.violetDeep,
  charts: nx.violet,
  peers: nx.teal,
  news: nx.gold,
  ipo: nx.teal,
  verdict: nx.violetDeep,
  compare: nx.violet,
  chat: nx.tealDeep,
  report: nx.gold,
};

export const chartTooltipStyle = {
  background: "#FFFFFF",
  border: `1px solid ${nx.borderStrong}`,
  borderRadius: 8,
  color: nx.text,
  boxShadow: "0 8px 20px rgba(15,40,70,0.10)",
};
