import { useCallback, useEffect, useRef, useState } from "react";
import {
  Box,
  Typography,
  Button,
  Alert,
  Snackbar,
  AppBar,
  Toolbar,
  Chip,
  IconButton,
  Menu,
  MenuItem,
  ListItemIcon,
  ListItemText,
} from "@mui/material";
import ChatIcon from "@mui/icons-material/Chat";
import CloudDownloadIcon from "@mui/icons-material/CloudDownload";
import PlayArrowIcon from "@mui/icons-material/PlayArrow";
import CompareArrowsIcon from "@mui/icons-material/CompareArrows";
import HubIcon from "@mui/icons-material/Hub";
import RocketLaunchIcon from "@mui/icons-material/RocketLaunch";
import MoreVertIcon from "@mui/icons-material/MoreVert";
import CloseIcon from "@mui/icons-material/Close";
import Dashboard from "./components/Dashboard";
import ChatPanel from "./components/ChatPanel";
import ReportPanel from "./components/ReportPanel";
import VerdictPage from "./components/VerdictPage";
import ComparePage from "./components/ComparePage";
import ChartsPage from "./components/ChartsPage";
import IpoPage from "./components/IpoPage";
import CompanyProfileShell from "./components/CompanyProfileShell";
import BrandIntro from "./components/BrandIntro";
import { PeersExplore, NewsExplore } from "./components/ExplorePanels";
import CompanyPicker from "./components/CompanyPicker";
import PipelineProgress from "./components/PipelineProgress";
import {
  ingestCompany,
  downloadDocuments,
  startPipeline,
  fetchPipelineJob,
  fetchPipelineStatus,
  cancelPipelineJob,
  cancelCompanyPipeline,
  type PipelineJob,
} from "./api";
import { DEMO_SYMBOL, DEMO_COMPANY_NAME } from "./config";
import {
  loadRecentCompanies,
  rememberCompany,
  markCompanyReady,
} from "./recentCompanies";
import { BRAND, nx } from "./theme";

const GLOBAL_NAV = [
  { id: "ipo", label: "IPO", icon: <RocketLaunchIcon fontSize="small" /> },
  { id: "compare", label: "Compare", icon: <CompareArrowsIcon fontSize="small" /> },
  { id: "chat", label: "Assistant", icon: <ChatIcon fontSize="small" /> },
];

export default function App() {
  const [view, setView] = useState("dashboard");
  const [symbol, setSymbol] = useState(DEMO_SYMBOL);
  const [companyName, setCompanyName] = useState(DEMO_COMPANY_NAME);
  const [busy, setBusy] = useState(false);
  const [job, setJob] = useState<PipelineJob | null>(null);
  const [cached, setCached] = useState(false);
  const [msg, setMsg] = useState("");
  const [msgSeverity, setMsgSeverity] = useState<"success" | "error" | "info">("info");
  const [pipeAnchor, setPipeAnchor] = useState<null | HTMLElement>(null);
  const prepareGen = useRef(0);
  const activeJobId = useRef<string | null>(null);

  const notify = (text: string, severity: "success" | "error" | "info" = "info") => {
    setMsg(text);
    setMsgSeverity(severity);
  };

  const pollJob = useCallback(async (jobId: string, gen: number) => {
    for (;;) {
      if (prepareGen.current !== gen) {
        return null;
      }
      const latest = await fetchPipelineJob(jobId);
      if (prepareGen.current !== gen) {
        return null;
      }
      setJob(latest);
      if (
        latest.status === "completed" ||
        latest.status === "failed" ||
        latest.status === "cached" ||
        latest.status === "cancelled"
      ) {
        return latest;
      }
      await new Promise((r) => setTimeout(r, 1500));
    }
  }, []);

  const clearCompany = useCallback(() => {
    prepareGen.current += 1;
    activeJobId.current = null;
    setBusy(false);
    setJob(null);
    setCached(false);
    setSymbol("");
    setCompanyName("");
    setView("dashboard");
  }, []);

  const cancelPrepare = useCallback(async () => {
    const jobId = activeJobId.current;
    const sym = symbol;
    prepareGen.current += 1;
    activeJobId.current = null;
    setBusy(false);
    setCached(false);
    setJob({
      job_id: jobId || "cancelled",
      symbol: sym || "",
      status: "cancelled",
      stage: "cancelled",
      percent: 0,
      message: "Cancelled by user",
      eta_seconds: null,
      eta_human: null,
      error: null,
    });
    try {
      if (jobId && jobId !== "starting" && jobId !== "cached") {
        await cancelPipelineJob(jobId);
      } else if (sym) {
        await cancelCompanyPipeline(sym);
      }
    } catch {
      /* UI already cleared prepare state */
    }
    setSymbol("");
    setCompanyName("");
    setView("dashboard");
    notify("Search cancelled", "info");
    window.setTimeout(() => setJob(null), 2500);
  }, [symbol]);

  const prepareCompany = useCallback(
    async (sym: string, name: string, opts?: { force?: boolean; withAnalyze?: boolean }) => {
      const upper = sym.split("—")[0].trim().toUpperCase();
      const gen = ++prepareGen.current;
      activeJobId.current = null;
      setBusy(true);
      setCached(false);
      setJob({
        job_id: "starting",
        symbol: upper,
        status: "running",
        stage: "starting",
        percent: 0,
        message: `Preparing ${upper}…`,
        eta_seconds: null,
        eta_human: null,
        error: null,
      });
      try {
        rememberCompany({ symbol: upper, name });
        const status = await fetchPipelineStatus(upper);
        if (prepareGen.current !== gen) return;
        if (status.name) setCompanyName(status.name);
        else setCompanyName(name);

        if (status.ready_for_chat && !opts?.force && !opts?.withAnalyze) {
          setCached(true);
          markCompanyReady(upper, true);
          setJob({
            job_id: "cached",
            symbol: upper,
            status: "cached",
            stage: "ready",
            percent: 100,
            message: "Ready — company data loaded",
            eta_seconds: 0,
            eta_human: "done",
            error: null,
          });
          notify(`${upper} already prepared`, "success");
          return;
        }

        const started = await startPipeline(upper, {
          force: opts?.force,
          skip_analyze: !opts?.withAnalyze,
        });
        if (prepareGen.current !== gen) {
          void cancelPipelineJob(started.job_id).catch(() => undefined);
          return;
        }
        activeJobId.current = started.job_id;
        const final = await pollJob(started.job_id, gen);
        if (prepareGen.current !== gen || !final) return;
        if (final.status === "failed") {
          notify(final.error || "Pipeline failed", "error");
        } else if (final.status === "cancelled") {
          notify("Search cancelled", "info");
        } else {
          setCached(true);
          markCompanyReady(upper, true);
          notify(`${upper} ready`, "success");
        }
      } catch (e: any) {
        if (prepareGen.current !== gen) return;
        notify(e?.response?.data?.detail || e?.message || "Prepare failed", "error");
        setJob(null);
      } finally {
        if (prepareGen.current === gen) {
          setBusy(false);
          activeJobId.current = null;
        }
      }
    },
    [pollJob]
  );

  useEffect(() => {
    const recent = loadRecentCompanies();
    if (recent[0] && !DEMO_SYMBOL) {
      setSymbol(recent[0].symbol);
      setCompanyName(recent[0].name);
    }
  }, []);

  const onSelectCompany = (sym: string, name: string) => {
    setSymbol(sym);
    setCompanyName(name);
    setView("dashboard");
    void prepareCompany(sym, name);
  };

  const runDownload = async () => {
    setPipeAnchor(null);
    if (!symbol) return;
    setBusy(true);
    try {
      await downloadDocuments(symbol);
      notify(`Download started for ${symbol}`, "info");
    } catch (e: any) {
      notify(e?.response?.data?.detail || e?.message || "Download failed", "error");
    } finally {
      setBusy(false);
    }
  };

  const runIngest = async () => {
    setPipeAnchor(null);
    if (!symbol) return;
    setBusy(true);
    try {
      await ingestCompany(symbol);
      notify(`Ingest queued for ${symbol}`, "info");
    } catch (e: any) {
      notify(e?.response?.data?.detail || e?.message || "Ingest failed", "error");
    } finally {
      setBusy(false);
    }
  };

  const runPipeline = async () => {
    setPipeAnchor(null);
    if (!symbol) return;
    await prepareCompany(symbol, companyName, { withAnalyze: true, force: false });
  };

  const showCompanyShell = Boolean(symbol);

  const mainBody = (
    <>
      {view === "dashboard" && (
        <Dashboard
          symbol={symbol}
          companyName={companyName}
          busy={busy}
          onNavigate={setView}
        />
      )}
      {view === "charts" && symbol && <ChartsPage symbol={symbol} companyName={companyName} />}
      {view === "peers" && symbol && <PeersExplore symbol={symbol} />}
      {view === "news" && symbol && <NewsExplore symbol={symbol} />}
      {view === "verdict" && symbol && (
        <VerdictPage symbol={symbol} companyName={companyName} />
      )}
      {view === "report" && symbol && <ReportPanel symbol={symbol} />}
      {view === "ipo" && <IpoPage />}
      {view === "compare" && (
        <ComparePage primarySymbol={symbol} primaryName={companyName} />
      )}
      {view === "chat" && (
        <ChatPanel symbol={symbol} onOpenCompare={() => setView("compare")} />
      )}
    </>
  );

  return (
    <Box sx={{ display: "flex", flexDirection: "column", minHeight: "100vh" }}>
      <AppBar position="fixed" elevation={0}>
        <Toolbar
          sx={{
            gap: 1.5,
            minHeight: 64,
            px: { xs: 1.5, md: 3 },
          }}
        >
          <Box
            component="button"
            type="button"
            onClick={() => {
              clearCompany();
            }}
            sx={{
              display: "flex",
              alignItems: "center",
              gap: 1,
              flexShrink: 0,
              border: "none",
              background: "transparent",
              cursor: "pointer",
              p: 0,
              textAlign: "left",
            }}
          >
            <Box
              component="img"
              src={BRAND.logoSrc}
              alt={BRAND.name}
              sx={{
                height: 40,
                width: "auto",
                display: "block",
                borderRadius: 1,
              }}
            />
            <Box sx={{ display: { xs: "none", md: "block" }, lineHeight: 1.15 }}>
              <Typography
                sx={{
                  fontFamily: '"Sora", sans-serif',
                  fontWeight: 800,
                  fontSize: 15,
                  letterSpacing: "-0.03em",
                }}
              >
                <Box component="span" sx={{ color: nx.text }}>
                  Alpha
                </Box>
                <Box component="span" sx={{ color: nx.violetDeep }}>
                  Intel
                </Box>
                <Box component="span" sx={{ color: nx.teal }}>
                  AI
                </Box>
              </Typography>
              <Typography
                sx={{
                  fontSize: 10,
                  fontWeight: 700,
                  letterSpacing: "0.06em",
                  textTransform: "uppercase",
                  color: nx.muted,
                }}
              >
                {BRAND.tagline}
              </Typography>
            </Box>
          </Box>

          <Box sx={{ flexGrow: 1, maxWidth: 420, minWidth: 160 }}>
            <CompanyPicker
              variant="compact"
              symbol={symbol}
              companyName={companyName}
              disabled={busy}
              onSelect={onSelectCompany}
            />
          </Box>

          {symbol && (
            <Chip
              size="small"
              label={cached ? "Ready" : busy ? "Preparing…" : symbol}
              sx={{
                fontWeight: 700,
                bgcolor: cached ? "rgba(15,138,95,0.12)" : nx.pill,
                color: cached ? nx.mint : nx.violetDeep,
                border: cached
                  ? "1px solid rgba(15,138,95,0.3)"
                  : `1px solid ${nx.borderStrong}`,
              }}
            />
          )}

          {(busy || symbol) && (
            <Button
              size="small"
              startIcon={<CloseIcon fontSize="small" />}
              onClick={() => void (busy ? cancelPrepare() : clearCompany())}
              sx={{
                flexShrink: 0,
                borderRadius: 1.5,
                px: 1.25,
                fontWeight: 700,
                textTransform: "none",
                color: nx.muted,
                border: `1px solid ${nx.border}`,
                bgcolor: "transparent",
                "&:hover": { bgcolor: nx.pill, color: nx.violetDeep },
              }}
            >
              {busy ? "Cancel" : "Clear"}
            </Button>
          )}

          <Box
            sx={{
              display: { xs: "none", md: "flex" },
              alignItems: "center",
              gap: 0.5,
              ml: "auto",
            }}
          >
            {GLOBAL_NAV.map((item) => {
              const selected = view === item.id;
              return (
                <Button
                  key={item.id}
                  size="small"
                  startIcon={item.icon}
                  onClick={() => setView(item.id)}
                  sx={{
                    borderRadius: 1.5,
                    px: 1.5,
                    fontWeight: selected ? 700 : 600,
                    color: selected ? nx.violetDeep : nx.muted,
                    bgcolor: selected ? nx.pillActive : "transparent",
                    border: selected ? `1px solid ${nx.borderStrong}` : "1px solid transparent",
                  }}
                >
                  {item.label}
                </Button>
              );
            })}
          </Box>

          <IconButton
            size="small"
            onClick={(e) => setPipeAnchor(e.currentTarget)}
            sx={{ color: nx.muted, border: `1px solid ${nx.border}`, borderRadius: 1.5 }}
          >
            <MoreVertIcon fontSize="small" />
          </IconButton>
          <Menu
            anchorEl={pipeAnchor}
            open={Boolean(pipeAnchor)}
            onClose={() => setPipeAnchor(null)}
            PaperProps={{ sx: { minWidth: 200 } }}
          >
            <MenuItem disabled={!symbol || busy} onClick={runDownload}>
              <ListItemIcon>
                <CloudDownloadIcon fontSize="small" />
              </ListItemIcon>
              <ListItemText>Download PDFs</ListItemText>
            </MenuItem>
            <MenuItem disabled={!symbol || busy} onClick={runIngest}>
              <ListItemIcon>
                <HubIcon fontSize="small" />
              </ListItemIcon>
              <ListItemText>Ingest</ListItemText>
            </MenuItem>
            <MenuItem disabled={!symbol || busy} onClick={runPipeline}>
              <ListItemIcon>
                <PlayArrowIcon fontSize="small" sx={{ color: nx.gold }} />
              </ListItemIcon>
              <ListItemText>Full Pipeline</ListItemText>
            </MenuItem>
            {(busy || symbol) && (
              <MenuItem
                onClick={() => {
                  setPipeAnchor(null);
                  void (busy ? cancelPrepare() : clearCompany());
                }}
              >
                <ListItemIcon>
                  <CloseIcon fontSize="small" />
                </ListItemIcon>
                <ListItemText>{busy ? "Cancel prepare" : "Clear company"}</ListItemText>
              </MenuItem>
            )}
            {GLOBAL_NAV.map((item) => (
              <MenuItem
                key={`m-${item.id}`}
                onClick={() => {
                  setPipeAnchor(null);
                  setView(item.id);
                }}
                sx={{ display: { md: "none" } }}
              >
                <ListItemIcon>{item.icon}</ListItemIcon>
                <ListItemText>{item.label}</ListItemText>
              </MenuItem>
            ))}
          </Menu>
        </Toolbar>
      </AppBar>

      <Box
        component="main"
        sx={{
          flexGrow: 1,
          p: { xs: 2, md: 3 },
          pt: { xs: 11, md: 11 },
          maxWidth: 1360,
          mx: "auto",
          width: "100%",
        }}
      >
        <Box sx={{ mb: 2 }}>
          <PipelineProgress
            job={job}
            busy={busy}
            symbol={symbol}
            onCancel={() => void cancelPrepare()}
          />
        </Box>

        {view === "dashboard" && <BrandIntro />}

        {showCompanyShell ? (
          <CompanyProfileShell
            symbol={symbol}
            companyName={companyName}
            activeTab={view}
            onTabChange={setView}
            busy={busy}
            onCancel={() => void cancelPrepare()}
          >
            {mainBody}
          </CompanyProfileShell>
        ) : (
          mainBody
        )}
      </Box>

      <Snackbar
        open={!!msg}
        autoHideDuration={6000}
        onClose={() => setMsg("")}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
      >
        <Alert severity={msgSeverity} onClose={() => setMsg("")} sx={{ width: "100%" }}>
          {msg}
        </Alert>
      </Snackbar>
    </Box>
  );
}
