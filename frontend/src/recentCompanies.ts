/** Recently visited companies — browser-local cache for instant re-open. */

export type RecentCompany = {
  symbol: string;
  name: string;
  visitedAt: number;
  readyForChat?: boolean;
};

const KEY = "dd_recent_companies";
const MAX = 12;

export function loadRecentCompanies(): RecentCompany[] {
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as RecentCompany[];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

export function rememberCompany(entry: Omit<RecentCompany, "visitedAt"> & { visitedAt?: number }) {
  const next: RecentCompany = {
    symbol: entry.symbol.toUpperCase(),
    name: entry.name || entry.symbol,
    readyForChat: entry.readyForChat,
    visitedAt: entry.visitedAt ?? Date.now(),
  };
  const rest = loadRecentCompanies().filter((c) => c.symbol !== next.symbol);
  const list = [next, ...rest].slice(0, MAX);
  localStorage.setItem(KEY, JSON.stringify(list));
  return list;
}

export function markCompanyReady(symbol: string, ready: boolean) {
  const list = loadRecentCompanies().map((c) =>
    c.symbol === symbol.toUpperCase() ? { ...c, readyForChat: ready } : c,
  );
  localStorage.setItem(KEY, JSON.stringify(list));
  return list;
}
