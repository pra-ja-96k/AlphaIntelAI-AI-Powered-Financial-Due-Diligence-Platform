import axios from "axios";

const API = import.meta.env.VITE_API_URL || "";

export const api = axios.create({ baseURL: API });

export type Company = {
  symbol: string;
  name: string;
  cmp?: number;
  pe?: number;
  market_cap_cr?: number;
  scrape_status?: string;
};

export async function fetchHealth() {
  const { data } = await api.get("/api/health");
  return data;
}

export async function fetchCompanies(params?: { symbol?: string; limit?: number }) {
  const { data } = await api.get<Company[]>("/api/companies", {
    params: { limit: params?.limit ?? 200, symbol: params?.symbol },
  });
  return data;
}

export async function fetchCompany(symbol: string) {
  const { data } = await api.get(`/api/companies/${symbol}`);
  return data;
}

export async function fetchLiveQuote(symbol: string) {
  const { data } = await api.get<{
    symbol: string;
    cmp: number;
    change: number | null;
    change_pct: number | null;
    currency: string;
    source: "yahoo" | "screener" | "cache";
    yahoo_ticker?: string | null;
    as_of: string;
    market_state?: string | null;
    cached_cmp?: number | null;
    warning?: string;
  }>(`/api/companies/${symbol}/quote/live`);
  return data;
}

export async function fetchFinancials(symbol: string, section?: string) {
  const { data } = await api.get(`/api/companies/${symbol}/financials`, { params: { section } });
  return data;
}

export type YearlyFinancial = {
  year: number;
  period: string;
  sales: number | null;
  pat: number | null;
};

export async function fetchYearlyFinancials(symbol: string) {
  const { data } = await api.get<{
    symbol: string;
    basis: string;
    count: number;
    data: YearlyFinancial[];
  }>(`/api/companies/${symbol}/financials/yearly`);
  return data;
}

export async function fetchNews(symbol: string, params?: { category?: string; sentiment?: string }) {
  const { data } = await api.get(`/api/companies/${symbol}/news`, { params });
  return data;
}

export async function fetchPeers(symbol: string) {
  const { data } = await api.get(`/api/companies/${symbol}/peers`);
  return data;
}

export async function ingestCompany(symbol: string) {
  const { data } = await api.post(`/api/companies/${symbol}/ingest`);
  return data;
}

export async function downloadDocuments(symbol: string) {
  const { data } = await api.post(`/api/companies/${symbol}/download-documents`);
  return data;
}

export async function analyzeCompany(symbol: string) {
  const { data } = await api.post(`/api/companies/${symbol}/analyze`);
  return data;
}

export async function chat(symbol: string, question: string) {
  const { data } = await api.post("/api/chat", { symbol, question });
  return data;
}

export async function chatCompare(symbols: string[], question: string) {
  const { data } = await api.post("/api/chat/compare", { symbols, question });
  return data;
}

export async function fetchHeadwindsTailwinds(symbols: string[]) {
  const { data } = await api.post("/api/compare/headwinds-tailwinds", { symbols });
  return data as {
    symbols: string[];
    companies: Array<{
      symbol: string;
      name?: string;
      tailwinds: string[];
      headwinds: string[];
      score?: number | null;
    }>;
    conclusion: {
      winner?: string;
      summary?: string;
      rationale?: string[];
      scenarios?: { bull?: string; base?: string; bear?: string };
      caveats?: string[];
    };
  };
}

export async function fetchOhlcv(
  symbol: string,
  params?: { interval?: string; range?: string },
) {
  const { data } = await api.get(`/api/companies/${symbol}/ohlcv`, {
    params: {
      interval: params?.interval ?? "1d",
      range: params?.range ?? "1y",
    },
  });
  return data as {
    symbol: string;
    yahoo_ticker: string;
    interval: string;
    range: string;
    currency: string;
    exchange?: string;
    count: number;
    bars: Array<{
      time: number;
      iso: string;
      open: number;
      high: number;
      low: number;
      close: number;
      volume: number;
    }>;
    as_of: string;
  };
}

export async function fetchGraph(symbol: string) {
  const { data } = await api.get(`/api/companies/${symbol}/graph`);
  return data;
}

export async function fetchReport(symbol: string) {
  const { data } = await api.get(`/api/companies/${symbol}/report`);
  return data;
}

export async function fetchIpoList(kind: "recent" | "upcoming" | "all" = "recent", limit = 40) {
  const { data } = await api.get("/api/ipo/list", { params: { kind, limit } });
  return data as {
    kind: string;
    count: number;
    ipos: Array<{
      name: string;
      symbol?: string | null;
      listing_date?: string | null;
      ipo_mcap_cr?: number | null;
      ipo_price?: number | null;
      current_price?: number | null;
      listing_gain_pct?: number | null;
      list_type?: string;
    }>;
  };
}

export async function analyzeIpo(params: {
  query: string;
  capital_inr?: number;
  risk?: "conservative" | "moderate" | "aggressive";
}) {
  const { data } = await api.post("/api/ipo/analyze", {
    query: params.query,
    capital_inr: params.capital_inr ?? 100000,
    risk: params.risk ?? "moderate",
  });
  return data as {
    query: string;
    ipo: any;
    company: any;
    news: Array<{ title: string; url?: string; source?: string }>;
    analysis: {
      action: "SUBSCRIBE" | "AVOID" | "WAIT";
      confidence: number;
      one_liner: string;
      company_situation: string;
      news_takeaways: string[];
      bull_case: string[];
      bear_case: string[];
      quantity_rationale: string;
      suggested_allocation_pct: number;
      caveats: string[];
    };
    sizing: {
      capital_inr: number;
      risk: string;
      allocation_pct: number;
      deploy_inr: number;
      ref_price?: number | null;
      suggested_shares: number;
      suggestion_text: string;
    };
    disclaimer: string;
  };
}

export function reportPdfUrl(symbol: string) {
  const base = API || "";
  return `${base}/api/companies/${symbol}/report/pdf`;
}

export function externalUrl(path: string) {
  if (path.startsWith("http")) return path;
  return `${API}${path}`;
}

export async function runFullPipeline(symbol: string) {
  const { data } = await api.post("/api/pipeline/full", { symbol });
  return data;
}

export type PipelineStatus = {
  symbol: string;
  name?: string;
  exists: boolean;
  ready_for_chat: boolean;
  cached: boolean;
  stages: {
    scraped: boolean;
    documents_downloaded: boolean;
    ingested: boolean;
    report: boolean;
  };
  counts: Record<string, number>;
  remaining_stages?: string[];
  estimated_remaining_seconds?: number;
  estimated_remaining_human?: string;
  estimated_full_pipeline_human?: string;
};

export type PipelineJob = {
  job_id: string;
  symbol: string;
  status: "queued" | "running" | "completed" | "failed" | "cached" | "cancelled";
  stage: string;
  percent: number;
  message: string;
  eta_seconds: number | null;
  eta_human: string | null;
  error: string | null;
  result?: Record<string, unknown>;
};

export async function searchCompanies(q: string, limit = 20) {
  const { data } = await api.get<Company[]>("/api/companies/search", {
    params: { q, limit },
  });
  return data;
}

export async function resolveCompany(q: string) {
  const { data } = await api.get<{
    query: string;
    symbol: string;
    name: string;
    resolved_from?: string;
    scrape_status?: string;
    in_database?: boolean;
  }>("/api/companies/resolve", { params: { q } });
  return data;
}

export async function fetchPipelineStatus(symbol: string) {
  const { data } = await api.get<PipelineStatus>(
    `/api/companies/${symbol}/pipeline/status`,
  );
  return data;
}

export async function startPipeline(
  symbol: string,
  opts?: { skip_analyze?: boolean; force?: boolean },
) {
  const { data } = await api.post<PipelineJob>(
    `/api/companies/${symbol}/pipeline/run`,
    null,
    {
      params: {
        skip_analyze: opts?.skip_analyze ?? true,
        force: opts?.force ?? false,
      },
    },
  );
  return data;
}

export async function fetchPipelineJob(jobId: string) {
  const { data } = await api.get<PipelineJob>(`/api/pipeline/jobs/${jobId}`);
  return data;
}

export async function cancelPipelineJob(jobId: string) {
  const { data } = await api.post<PipelineJob>(
    `/api/pipeline/jobs/${jobId}/cancel`,
  );
  return data;
}

export async function cancelCompanyPipeline(symbol: string) {
  const { data } = await api.post<{
    symbol: string;
    cancelled_job_ids: string[];
    count: number;
  }>(`/api/companies/${symbol}/pipeline/cancel`);
  return data;
}
