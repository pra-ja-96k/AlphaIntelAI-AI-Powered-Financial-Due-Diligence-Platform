import { useEffect, useMemo, useState } from "react";
import {
  Autocomplete,
  Box,
  Chip,
  CircularProgress,
  TextField,
  Typography,
} from "@mui/material";
import HistoryIcon from "@mui/icons-material/History";
import { searchCompanies, resolveCompany, type Company } from "../api";
import { loadRecentCompanies, type RecentCompany } from "../recentCompanies";

type Props = {
  symbol: string;
  companyName?: string;
  disabled?: boolean;
  /** compact = AppBar single-line search (no helper / recent chips) */
  variant?: "full" | "compact";
  onSelect: (symbol: string, name: string) => void;
};

async function pickBestMatch(raw: string): Promise<{ symbol: string; name: string }> {
  const q = raw.trim();
  if (!q) return { symbol: "", name: "" };
  try {
    const resolved = await resolveCompany(q);
    return { symbol: resolved.symbol, name: resolved.name || resolved.symbol };
  } catch {
    const rows = await searchCompanies(q).catch(() => [] as Company[]);
    const best =
      rows.find((r) => r.scrape_status === "success") ||
      rows.find((r) => r.name && !String(r.name).startsWith("Scrape ")) ||
      rows[0];
    if (best) return { symbol: best.symbol, name: best.name || best.symbol };
    return { symbol: q.toUpperCase(), name: q };
  }
}

export default function CompanyPicker({
  symbol,
  companyName,
  disabled,
  variant = "full",
  onSelect,
}: Props) {
  const compact = variant === "compact";
  const [input, setInput] = useState(symbol || "");
  const [options, setOptions] = useState<Company[]>([]);
  const [loading, setLoading] = useState(false);
  const [recent, setRecent] = useState<RecentCompany[]>(() => loadRecentCompanies());

  useEffect(() => {
    setInput(symbol || "");
  }, [symbol]);

  useEffect(() => {
    const q = input.trim();
    if (q.length < 1) {
      setOptions([]);
      return;
    }
    let cancelled = false;
    const timer = setTimeout(() => {
      setLoading(true);
      searchCompanies(q)
        .then((rows) => {
          if (!cancelled) setOptions(rows);
        })
        .catch(() => {
          if (!cancelled) setOptions([]);
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [input]);

  const recentChips = useMemo(() => recent.slice(0, 6), [recent]);

  const commit = async (raw: string) => {
    const best = await pickBestMatch(raw);
    if (!best.symbol) return;
    onSelect(best.symbol, best.name);
    setInput(best.symbol);
    setRecent(loadRecentCompanies());
  };

  return (
    <Box>
      <Autocomplete
        freeSolo
        disabled={disabled}
        options={options}
        loading={loading}
        inputValue={input}
        onInputChange={(_, value, reason) => {
          // MUI resets the input to the option label ("INFY — Infosys Ltd") on select;
          // keep only the ticker in the box.
          if (reason === "reset" && value.includes("—")) {
            setInput(value.split("—")[0].trim());
            return;
          }
          setInput(value);
        }}
        getOptionLabel={(opt) =>
          typeof opt === "string" ? opt : `${opt.symbol}${opt.name ? ` — ${opt.name}` : ""}`
        }
        isOptionEqualToValue={(a, b) => a.symbol === b.symbol}
        filterOptions={(x) => x}
        onChange={(_, value) => {
          if (!value) return;
          if (typeof value === "string") {
            void commit(value);
            return;
          }
          // Skip bogus "Scrape INFOSYS" if a real Infosys hit exists in options
          if (String(value.name || "").startsWith("Scrape ")) {
            void commit(value.symbol);
            return;
          }
          onSelect(value.symbol, value.name || value.symbol);
          setRecent(loadRecentCompanies());
        }}
        renderInput={(params) => (
          <TextField
            {...params}
            size="small"
            label={compact ? undefined : "Search company"}
            placeholder="Infosys, RELIANCE, TCS…"
            helperText={compact ? undefined : "Name or ticker — Infosys resolves to INFY"}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                void commit(input);
              }
            }}
            InputProps={{
              ...params.InputProps,
              endAdornment: (
                <>
                  {loading ? <CircularProgress color="inherit" size={16} /> : null}
                  {params.InputProps.endAdornment}
                </>
              ),
            }}
            sx={
              compact
                ? {
                    "& .MuiOutlinedInput-root": {
                      bgcolor: "rgba(255,255,255,0.04)",
                      borderRadius: 2,
                    },
                  }
                : undefined
            }
          />
        )}
      />

      {!compact && recentChips.length > 0 && (
        <Box sx={{ mt: 1.5 }}>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ display: "flex", alignItems: "center", gap: 0.5, mb: 0.75 }}
          >
            <HistoryIcon sx={{ fontSize: 14 }} /> Recently visited
          </Typography>
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>
            {recentChips.map((c) => (
              <Chip
                key={c.symbol}
                size="small"
                label={c.symbol}
                color={c.readyForChat ? "success" : "default"}
                variant={c.symbol === symbol ? "filled" : "outlined"}
                disabled={disabled}
                onClick={() => onSelect(c.symbol, c.name)}
              />
            ))}
          </Box>
        </Box>
      )}
    </Box>
  );
}
