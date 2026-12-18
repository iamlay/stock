import type { Etf, EtfCategory } from "@/lib/mock";

const API_BASE = process.env.API_BASE_URL ?? "http://127.0.0.1:8000";

export type ApiEtf = {
  code: string;
  name: string;
  category: string;
  tracked_index: string | null;
  trade_date: string | null;
  price: number;
  change_pct: number;
  ma5: number | null;
  ma20: number | null;
  ma60: number | null;
  volatility_20d: number | null;
  max_drawdown_1y: number | null;
  high_52w: number | null;
  low_52w: number | null;
  aum: number | null;
  shares: number | null;
  turnover: number | null;
  pe: number | null;
  pb: number | null;
  pe_percentile: number | null;
  dividend_yield: number | null;
  quote_time: string | null;
  group_name?: string;
  market?: string;
  currency?: string;
  exchange?: string;
  lot_size?: number;
  dividend_freq?: string | null;
};

export type ApiEtfDetail = ApiEtf & {
  fee_rate: number | null;
  return_1m: number | null;
  return_3m: number | null;
  return_1y: number | null;
  bars: { date: string; close: number }[];
};

export type ComparePoint = {
  date: string;
  value: number;
};

export type CompareItem = {
  code: string;
  name: string;
  category: string;
  total_return: number;
  max_drawdown: number;
  volatility: number;
  series: ComparePoint[];
};

export type CompareResponse = {
  start: string;
  end: string;
  days: number;
  items: CompareItem[];
};

export type ApiIndustry = {
  name: string;
  change_pct: number;
  count: number;
  advancing: number;
  declining: number;
};

export type ApiIndustryList = {
  items: ApiIndustry[];
  total: number;
  note: string;
};

export type ApiOverview = {
  trade_date: string | null;
  quote_time: string | null;
  demo: boolean;
  etf_count: number;
  avg_change_pct: number | null;
  advancing: number;
  declining: number;
  turnover_billion: number | null;
  top_gainers: { code: string; name: string; change_pct: number }[];
  top_losers: { code: string; name: string; change_pct: number }[];
  note: string;
};

export type BacktestMetrics = {
  total_return: number;
  annualized_return: number;
  max_drawdown: number;
  volatility: number;
  sharpe: number;
  exposure: number;
  trades: number;
  win_rate: number | null;
  benchmark_return: number;
  final_equity: number;
};

export type BacktestTrade = {
  date: string;
  side: string;
  price: number;
  shares: number;
  amount: number;
  fee: number;
  reason: string;
  realized_pnl: number | null;
};

export type BacktestResult = {
  code: string;
  strategy: string;
  params: Record<string, number>;
  start: string | null;
  end: string | null;
  metrics: BacktestMetrics;
  equity: { date: string; equity: number; benchmark: number; shares: number }[];
  trades: BacktestTrade[];
  warnings: string[];
  run_id: number | null;
  saved: boolean;
  quota: Quota | null;
};

export type Quota = {
  plan: string;
  used: number;
  limit: number | null;
  remaining: number | null;
};

export type BacktestOutcome =
  | { ok: true; result: BacktestResult; quota: Quota | null }
  | { ok: false; status: number; error: string; quota?: Quota };

export type StrategyParam = {
  type: "integer" | "number";
  min?: number;
  max?: number;
  default?: number;
};

export type StrategyInfo = {
  slug: string;
  name: string;
  description: string;
  defaults: Record<string, number>;
  params: Record<string, StrategyParam>;
};

export type StrategySummaryItem = {
  slug: string;
  name: string;
  description: string;
  total_return: number;
  annualized_return: number;
  max_drawdown: number;
  sharpe: number;
  trades: number;
  benchmark_return: number;
  curve: number[];
};

export type StrategySummaryResponse = {
  code: string;
  name: string;
  start: string;
  end: string;
  items: StrategySummaryItem[];
};

const MARKET_REVALIDATE_SECONDS = 1800;

async function fetchJson<T>(
  path: string,
  revalidateSeconds = MARKET_REVALIDATE_SECONDS,
): Promise<T | null> {
  try {
    const response = await fetch(`${API_BASE}${path}`, {
      next: { revalidate: revalidateSeconds },
      signal: AbortSignal.timeout(4000),
    });
    if (!response.ok) return null;
    return (await response.json()) as T;
  } catch {
    return null;
  }
}

export function toEtf(item: ApiEtf): Etf {
  return {
    code: item.code,
    name: item.name,
    category: item.category as EtfCategory,
    price: item.price,
    change: item.change_pct,
    aum: item.aum,
    dividendYield: item.dividend_yield,
    pePercentile: item.pe_percentile,
    ma20: item.ma20,
    maxDrawdown: item.max_drawdown_1y,
    turnover: item.turnover,
    market: item.market,
    currency: item.currency,
    dividendFreq: item.dividend_freq,
  };
}

export async function fetchEtfs(market: "CN" | "TW" | "ALL" = "CN"): Promise<ApiEtf[] | null> {
  const qs = market === "CN" ? "" : `?market=${market}`;
  return fetchJson<ApiEtf[]>(`/api/v1/etfs${qs}`);
}

export async function fetchEtf(code: string): Promise<ApiEtfDetail | null> {
  return fetchJson<ApiEtfDetail>(`/api/v1/etfs/${code}`);
}

export async function fetchCompare(
  codes: string[],
  days = 250,
): Promise<CompareResponse | null> {
  return fetchJson<CompareResponse>(
    `/api/v1/etfs/compare?codes=${encodeURIComponent(codes.join(","))}&days=${days}`,
  );
}

export async function fetchStrategySummaries(
  code = "510300",
): Promise<StrategySummaryResponse | null> {
  try {
    const response = await fetch(
      `${API_BASE}/api/v1/backtests/summary?code=${code}`,
      {
        next: { revalidate: MARKET_REVALIDATE_SECONDS },
        signal: AbortSignal.timeout(15000),
      },
    );
    if (!response.ok) return null;
    return (await response.json()) as StrategySummaryResponse;
  } catch {
    return null;
  }
}

export async function fetchOverview(market: "CN" | "TW" | "ALL" = "CN"): Promise<ApiOverview | null> {
  const qs = market === "CN" ? "" : `?market=${market}`;
  return fetchJson<ApiOverview>(`/api/v1/market/overview${qs}`);
}

export async function fetchIndustries(
  revalidateSeconds = MARKET_REVALIDATE_SECONDS,
  market: "CN" | "TW" | "ALL" = "CN",
): Promise<ApiIndustry[] | null> {
  const qs = market === "CN" ? "" : `?market=${market}`;
  const data = await fetchJson<ApiIndustryList>(
    `/api/v1/market/industries${qs}`,
    revalidateSeconds,
  );
  return data?.items ?? null;
}

export async function runBacktest(
  body: {
    code: string;
    strategy: string;
    start?: string;
    end?: string;
    params?: Record<string, number>;
  },
  options?: { forwardedFor?: string },
): Promise<BacktestOutcome> {
  try {
    const response = await fetch(`${API_BASE}/api/v1/backtests`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(options?.forwardedFor ? { "x-forwarded-for": options.forwardedFor } : {}),
      },
      body: JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    });
    if (response.ok) {
      const result = (await response.json()) as BacktestResult;
      return { ok: true, result, quota: result.quota ?? null };
    }

    let error = "回测失败，请稍后重试";
    let quota: Quota | undefined;
    try {
      const payload = (await response.json()) as {
        detail?: string | { message?: string; quota?: Quota };
      };
      if (typeof payload.detail === "string") {
        error = payload.detail;
      } else if (payload.detail?.message) {
        error = payload.detail.message;
        quota = payload.detail.quota;
      }
    } catch {
      // keep default message
    }
    return { ok: false, status: response.status, error, quota };
  } catch {
    return { ok: false, status: 0, error: "回测服务不可用，请稍后重试" };
  }
}

export async function fetchStrategies(): Promise<StrategyInfo[] | null> {
  return fetchJson<StrategyInfo[]>("/api/v1/backtests/strategies");
}
