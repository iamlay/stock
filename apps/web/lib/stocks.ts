import { isTaiwanCode, type MarketCode } from "@/lib/markets";

const API_BASE =
  process.env.API_BASE_URL ??
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  "https://stock-production-c535.up.railway.app";
const PUBLIC_API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ??
  (typeof window !== "undefined" ? "" : API_BASE);

export type Stock = {
  code: string;
  name: string;
  industry: string | null;
  industry_path: string | null;
  market: string | null;
  is_st: boolean;
  price: number | null;
  change_pct: number | null;
  market_cap: number | null;
  pe_ttm: number | null;
  pb: number | null;
  dividend_yield_ttm: number | null;
  dividend_yield_fy: number | null;
  dividend_yield_ly: number | null;
  yield_percentile: number | null;
  sustainability: string | null;
  last_ex_date: string | null;
  updated_at: string | null;
  market_code?: string;
  currency?: string;
  exchange?: string;
  lot_size?: number;
};

export type StockList = {
  items: Stock[];
  total: number;
  page: number;
  page_size: number;
  sort: string;
  order: string;
};

export type StockDividend = {
  ex_date: string | null;
  fiscal_year: number;
  cash_per_share: number;
  plan: string;
  is_special: boolean;
  is_one_off: boolean;
};

export type StockDetail = Stock & {
  dividends: StockDividend[];
  bars: { date: string; close: number }[];
  financials: StockFinancialReport[];
};

export type StockFinancialReport = {
  report_date: string;
  period: string;
  revenue: number | null;
  net_profit: number | null;
  revenue_yoy: number | null;
  net_profit_yoy: number | null;
  roe: number | null;
  operating_cash_flow_per_share: number | null;
  operating_cash_flow: number | null;
  gross_margin: number | null;
  net_margin: number | null;
  total_assets: number | null;
  total_liabilities: number | null;
  debt_asset_ratio: number | null;
  roa: number | null;
  disclosure_date: string | null;
};

export type AnnualFinancial = {
  year: number;
  net_profit: number | null;
  net_profit_yoy: number | null;
};

export type StockFinancialSummary = Stock & {
  annuals: AnnualFinancial[];
  latest_period: string | null;
  latest_report_date: string | null;
  latest_net_profit: number | null;
  latest_net_profit_yoy: number | null;
  latest_revenue_yoy: number | null;
  latest_roe: number | null;
  latest_operating_cash_flow_per_share: number | null;
  latest_operating_cash_flow: number | null;
  latest_gross_margin: number | null;
  latest_net_margin: number | null;
  latest_roa: number | null;
  latest_debt_asset_ratio: number | null;
  disclosure_date: string | null;
};

export type StockFinancialList = {
  items: StockFinancialSummary[];
  total: number;
  page: number;
  page_size: number;
};

export type GridTarget = {
  target_yield: number;
  target_price: number;
  distance_pct: number;
};

export type StockGrid = Stock & {
  annual_cash: number;
  grid_targets: GridTarget[];
};

export type StockGridList = {
  items: StockGrid[];
  total: number;
  page: number;
  page_size: number;
};

export type StockBand = {
  position: string;
  close: number;
  mid: number;
  upper: number;
  lower: number;
  percent_b: number;
  periods: number;
};

export type StockBollinger = Stock & {
  daily: StockBand | null;
  weekly: StockBand | null;
  monthly: StockBand | null;
  rating: string;
};

export type StockBollingerList = {
  items: StockBollinger[];
  total: number;
  page: number;
  page_size: number;
};

export type StockQuery = {
  sort?: string;
  order?: "asc" | "desc";
  q?: string;
  industry?: string;
  min_yield?: number;
  include_st?: boolean;
  market?: "CN" | "TW" | "ALL";
  page?: number;
  page_size?: number;
};

function queryString(params: StockQuery): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === "" || value === false) continue;
    search.set(key, String(value));
  }
  return search.toString();
}

const MARKET_REVALIDATE_SECONDS = 1800;

export async function fetchStocks(params: StockQuery = {}): Promise<StockList | null> {
  try {
    const response = await fetch(`${API_BASE}/api/v1/stocks?${queryString(params)}`, {
      next: { revalidate: MARKET_REVALIDATE_SECONDS },
      signal: AbortSignal.timeout(8000),
    });
    if (!response.ok) return null;
    return (await response.json()) as StockList;
  } catch {
    return null;
  }
}

export async function fetchStock(
  code: string,
  token?: string | null,
): Promise<StockDetail | null> {
  try {
    const response = await fetch(`${API_BASE}/api/v1/stocks/${code}`, {
      ...(token
        ? { cache: "no-store" as const, headers: { Authorization: `Bearer ${token}` } }
        : { next: { revalidate: MARKET_REVALIDATE_SECONDS } }),
      signal: AbortSignal.timeout(8000),
    });
    if (!response.ok) return null;
    return (await response.json()) as StockDetail;
  } catch {
    return null;
  }
}

export async function fetchClientStockDetail(
  code: string,
  token: string,
  signal?: AbortSignal,
): Promise<StockDetail | null> {
  try {
    const response = await fetch(
      `${PUBLIC_API_BASE}/api/v1/stocks/${encodeURIComponent(code)}`,
      {
        cache: "no-store",
        headers: { Authorization: `Bearer ${token}` },
        signal: signal ?? AbortSignal.timeout(8000),
      },
    );
    if (!response.ok) return null;
    return (await response.json()) as StockDetail;
  } catch {
    return null;
  }
}

export async function fetchClientStockGrid(
  code: string,
  token: string,
  signal?: AbortSignal,
): Promise<StockGrid | null> {
  try {
    const search = new URLSearchParams({ q: code, page_size: "1" });
    if (isTaiwanCode(code)) search.set("market", "TW");
    const response = await fetch(
      `${PUBLIC_API_BASE}/api/v1/stocks/grid?${search.toString()}`,
      {
        cache: "no-store",
        headers: { Authorization: `Bearer ${token}` },
        signal: signal ?? AbortSignal.timeout(15000),
      },
    );
    if (!response.ok) return null;
    const data = (await response.json()) as StockGridList;
    return data.items.find((item) => item.code === code) ?? null;
  } catch {
    return null;
  }
}

export async function fetchStockBollinger(
  params: { q?: string; industry?: string; market?: MarketCode; page?: number; page_size?: number } = {},
  token?: string | null,
): Promise<StockBollingerList | null> {
  try {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value === undefined || value === "") continue;
      search.set(key, String(value));
    }
    const response = await fetch(
      `${API_BASE}/api/v1/stocks/bollinger?${search.toString()}`,
      {
        cache: "no-store",
        signal: AbortSignal.timeout(20000),
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      },
    );
    if (!response.ok) return null;
    return (await response.json()) as StockBollingerList;
  } catch {
    return null;
  }
}

export async function fetchStockGrid(
  params: {
    q?: string;
    industry?: string;
    min_yield?: number;
    market?: MarketCode;
    page?: number;
    page_size?: number;
  } = {},
  token?: string | null,
): Promise<StockGridList | null> {
  try {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value === undefined || value === "") continue;
      search.set(key, String(value));
    }
    const response = await fetch(
      `${API_BASE}/api/v1/stocks/grid?${search.toString()}`,
      {
        cache: "no-store",
        signal: AbortSignal.timeout(20000),
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      },
    );
    if (!response.ok) return null;
    return (await response.json()) as StockGridList;
  } catch {
    return null;
  }
}

export async function fetchStockFinancials(
  params: { q?: string; industry?: string; market?: MarketCode; page?: number; page_size?: number } = {},
  token?: string | null,
): Promise<StockFinancialList | null> {
  try {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value === undefined || value === "") continue;
      search.set(key, String(value));
    }
    const response = await fetch(
      `${API_BASE}/api/v1/stocks/financials?${search.toString()}`,
      {
        cache: "no-store",
        signal: AbortSignal.timeout(20000),
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      },
    );
    if (!response.ok) return null;
    return (await response.json()) as StockFinancialList;
  } catch {
    return null;
  }
}

export async function searchStocks(query: string, market: MarketCode = "CN"): Promise<Stock[]> {
  const text = query.trim();
  if (!text) return [];
  try {
    const search = new URLSearchParams({ q: text });
    if (market !== "CN") search.set("market", market);
    const response = await fetch(
      `${PUBLIC_API_BASE}/api/v1/stocks/search?${search.toString()}`,
      { signal: AbortSignal.timeout(5000) },
    );
    if (!response.ok) return [];
    return (await response.json()) as Stock[];
  } catch {
    return [];
  }
}

export type StockDcaBacktestSeriesPoint = {
  date: string;
  total_invested: number;
  market_value: number;
  total_value: number;
  cumulative_dividends: number;
  shares: number;
};

export type StockDcaBacktestResult = {
  code: string;
  name: string;
  requested_years: number;
  actual_years: number;
  start_date: string;
  end_date: string;
  is_truncated: boolean;
  coverage_note: string;
  annual_amount: number;
  monthly_amount: number;
  drip_ratio: number;
  ttm_dividend_per_share: number;
  projected_annual_dividend: number;
  projected_yield_on_cost_pct: number | null;
  extra_shares_from_drip: number;
  extra_value_from_drip: number;
  total_invested: number;
  months_invested: number;
  final_shares: number;
  dca_shares: number;
  drip_shares: number;
  final_price: number;
  average_cost_per_share: number | null;
  net_diluted_cost_per_share: number | null;
  final_market_value: number;
  uninvested_cash: number;
  total_dividends: number;
  reinvested_dividends: number;
  pocketed_dividends: number;
  dividend_events_hit: number;
  final_total_value: number;
  total_return_amount: number;
  total_return_pct: number;
  annualized_irr_pct: number | null;
  series: StockDcaBacktestSeriesPoint[];
};

export async function runStockDcaBacktest(
  code: string,
  params: { years: number; annual_amount: number; drip_ratio: number },
): Promise<StockDcaBacktestResult> {
  try {
    const response = await fetch(
      `${PUBLIC_API_BASE}/api/v1/stocks/${encodeURIComponent(code)}/dca-backtest`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(params),
        cache: "no-store",
        signal: AbortSignal.timeout(15000),
      },
    );
    if (response.ok) {
      return (await response.json()) as StockDcaBacktestResult;
    }
    if (response.status !== 404 && response.status !== 422) {
      let message = "定投回测请求失败";
      try {
        const data = await response.json();
        if (typeof data?.detail === "string") message = data.detail;
      } catch {
        /* ignore */
      }
      throw new Error(message);
    }
  } catch (err) {
    // Fall through to client + Tencent K-line fallback on 404/network mismatch
    if (
      err instanceof Error &&
      !err.message.includes("Failed to fetch") &&
      !err.message.includes("Load failed") &&
      !err.message.includes("aborted")
    ) {
      throw err;
    }
  }
  const { clientFallbackDcaBacktest } = await import("./portfolio-xiji-fallback");
  return clientFallbackDcaBacktest(code, params);
}
