import { Box, Button, LinearProgress, Typography, Alert } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import type { PipelineJob } from "../api";
import { nx } from "../theme";

type Props = {
  job: PipelineJob | null;
  busy?: boolean;
  symbol?: string;
  onCancel?: () => void;
};

const STAGE_LABELS: Record<string, string> = {
  queued: "Queued",
  scrape: "Scraping company data",
  download: "Downloading PDFs",
  ingest: "Embedding & indexing documents",
  analyze: "Multi-agent analysis",
  done: "Complete",
  starting: "Starting pipeline",
  cancelled: "Cancelled",
};

const panelSx = {
  p: 2,
  borderRadius: 3,
  border: `1px solid ${nx.border}`,
  background: `linear-gradient(135deg, ${nx.cardHover} 0%, ${nx.card} 100%)`,
  boxShadow: "0 8px 24px rgba(0,0,0,0.3)",
};

export default function PipelineProgress({ job, busy, symbol, onCancel }: Props) {
  const showCancel =
    Boolean(onCancel) &&
    (busy ||
      job?.status === "queued" ||
      job?.status === "running" ||
      job?.stage === "starting");

  if (!job && busy) {
    return (
      <Box sx={panelSx}>
        <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", mb: 1, gap: 1 }}>
          <Typography variant="body2" fontWeight={700}>
            Starting pipeline{symbol ? ` · ${symbol}` : ""}
          </Typography>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
            <Typography variant="body2" color="text.secondary" fontWeight={600}>
              …
            </Typography>
            {showCancel && (
              <Button
                size="small"
                color="inherit"
                startIcon={<CloseIcon fontSize="small" />}
                onClick={onCancel}
                sx={{ fontWeight: 700, textTransform: "none" }}
              >
                Cancel
              </Button>
            )}
          </Box>
        </Box>
        <LinearProgress sx={{ mb: 1 }} />
        <Typography variant="caption" color="text.secondary" fontWeight={600}>
          Connecting to API and checking cache…
        </Typography>
      </Box>
    );
  }

  if (!job) return null;

  if (job.status === "cancelled") {
    return (
      <Alert severity="info" sx={{ py: 0.5, "& .MuiAlert-message": { fontWeight: 600 } }}>
        Cancelled — you can search another company anytime.
      </Alert>
    );
  }

  if (job.status === "cached" || (job.status === "completed" && job.percent >= 100)) {
    return (
      <Alert
        severity="success"
        sx={{
          py: 0.5,
          "& .MuiAlert-message": { fontWeight: 600 },
        }}
      >
        {job.message?.includes("chunk")
          ? "Ready — company data loaded"
          : job.message || "Ready"}
      </Alert>
    );
  }
  if (job.status === "failed") {
    return (
      <Alert severity="error">
        {job.error || job.message || "Pipeline failed"}
        {busy ? "" : " — Click the company again or run Full Pipeline to retry."}
      </Alert>
    );
  }

  const label = STAGE_LABELS[job.stage] || job.stage;
  const indeterminate = job.status === "queued" || job.percent < 1;

  return (
    <Box sx={panelSx}>
      <Box sx={{ display: "flex", justifyContent: "space-between", alignItems: "center", mb: 1, gap: 1 }}>
        <Typography variant="body2" fontWeight={700} sx={{ color: nx.violet }}>
          {label}
          {job.symbol ? ` · ${job.symbol}` : ""}
        </Typography>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
          <Typography variant="body2" color="text.secondary" fontWeight={700}>
            {indeterminate ? "…" : `${job.percent.toFixed(0)}%`}
            {job.eta_human ? ` · ETA ${job.eta_human}` : ""}
          </Typography>
          {showCancel && (
            <Button
              size="small"
              variant="outlined"
              color="inherit"
              startIcon={<CloseIcon fontSize="small" />}
              onClick={onCancel}
              sx={{
                fontWeight: 700,
                textTransform: "none",
                borderColor: nx.borderStrong,
                color: nx.muted,
              }}
            >
              Cancel
            </Button>
          )}
        </Box>
      </Box>
      <LinearProgress
        variant={indeterminate ? "indeterminate" : "determinate"}
        value={indeterminate ? undefined : Math.min(100, Math.max(0, job.percent))}
        sx={{ mb: 1 }}
      />
      <Typography variant="caption" color="text.secondary" fontWeight={600}>
        {job.message}
      </Typography>
    </Box>
  );
}
