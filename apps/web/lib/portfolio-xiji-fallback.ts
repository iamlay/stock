import { portfolioRequest, PortfolioRequestError } from "./portfolio";
import {
  shanghaiToday,
  type Entry,
  type Forecast,
  type Holdings,
  type PositionInput,
  type Preferences,
  type Preview,
} from "./portfolio-positions";
import type {
  StockDcaBacktestResult,
  StockDcaBacktestSeriesPoint,
  StockDetail,
} from "./stocks";

export type BackfillItemData = {
  event_id: string;
  report_date: string | null;
  ex_date: string;
  record_date: string;
  payment_date: string;
  plan: string;
  cash_per_share: string;
  is_special: boolean;
  has_bonus_shares: boolean;
  status: "missing" | "before_history" | "recorded" | "no_holding";
  reason: string | null;
  inferred_quantity: string | null;
  suggested_quantity: string | null;
  gross_amount: string | null;
  tax_amount: string;
  net_amount: string | null;
  existing_receipt_id: string | null;
  existing_net_amount: string | null;
  existing_received_date: string | null;
};

export type BackfillPreviewData = {
  code: string;
  name: string;
  instrument_type: string;
  years: number;
  from_date: string;
  to_date: string;
  known_since: string;
  missing_count: number;
  before_history_count: number;
  recorded_count: number;
  no_holding_count: number;
  estimated_missing_net: string;
  items: BackfillItemData[];
};

function subtractOneDay(isoDate: string): string {
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d - 1));
  return dt.toISOString().slice(0, 10);
}

function dayDiffAbs(a: string, b: string): number {
  const [y1, m1, d1] = a.slice(0, 10).split("-").map(Number);
  const [y2, m2, d2] = b.slice(0, 10).split("-").map(Number);
  const ms1 = Date.UTC(y1, m1 - 1, d1);
  const ms2 = Date.UTC(y2, m2 - 1, d2);
  return Math.round(Math.abs(ms1 - ms2) / 86_400_000);
}

function yearBeforeIso(isoDate: string, years: number): string {
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number);
  const targetYear = y - years;
  const maxDay = new Date(Date.UTC(targetYear, m, 0)).getUTCDate();
  const dt = new Date(Date.UTC(targetYear, m - 1, Math.min(d, maxDay)));
  return dt.toISOString().slice(0, 10);
}

function inferQuantityAt(
  entries: Entry[],
  code: string,
  atDate: string,
): { qty: number | null; knownSince: string | null; reason: string | null } {
  const relevant = entries
    .filter(
      (r) =>
        r.active &&
        r.code === code &&
        r.kind !== "preference" &&
        r.kind !== "reversal",
    )
    .sort((a, b) =>
      a.event_date === b.event_date
        ? a.day_order - b.day_order
        : a.event_date.localeCompare(b.event_date),
    );
  if (relevant.length === 0) {
    return { qty: 0, knownSince: null, reason: "no_position_history" };
  }
  const knownSince = relevant[0].event_date;
  if (knownSince > atDate) {
    return { qty: null, knownSince, reason: "record_date_before_history" };
  }
  let qty = 0;
  for (const row of relevant) {
    if (row.event_date > atDate) break;
    const rowQty = Number(row.quantity) || 0;
    if (["opening", "snapshot", "rebase", "adjustment"].includes(row.kind)) {
      qty = rowQty;
    } else if (["buy", "bonus", "reinvest"].includes(row.kind)) {
      qty += rowQty;
    } else if (row.kind === "sell") {
      qty -= rowQty;
    }
  }
  return { qty: Math.max(0, Math.round(qty)), knownSince, reason: null };
}

async function fetchPublicStockDetailClient(
  code: string,
): Promise<StockDetail | null> {
  const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
  try {
    const res = await fetch(`${base}/api/v1/stocks/${encodeURIComponent(code)}`, {
      cache: "no-store",
    });
    if (!res.ok) return null;
    return (await res.json()) as StockDetail;
  } catch {
    return null;
  }
}

export async function fetchDividendBackfillWithFallback(
  accountId: string,
  code: string,
  years: number,
): Promise<BackfillPreviewData> {
  try {
    return await portfolioRequest<BackfillPreviewData>(
      `/accounts/${accountId}/holdings/${code}/dividend-backfill?years=${years}`,
    );
  } catch (err) {
    if (!(err instanceof PortfolioRequestError && err.status === 404)) {
      throw err;
    }
  }

  // Fallback against older backend without /dividend-backfill route
  const [holdings, income, stock] = await Promise.all([
    portfolioRequest<Holdings>(`/accounts/${accountId}/holdings`),
    portfolioRequest<{
      receipts: {
        id: string;
        code: string;
        received_date: string;
        quantity: string | null;
        cash_per_share: string | null;
        net_amount: string;
        status: string;
      }[];
    }>(`/accounts/${accountId}/income`),
    fetchPublicStockDetailClient(code),
  ]);

  const pos = holdings.positions.find((p) => p.code === code);
  if (!pos) {
    throw new Error("当前账本暂无该标的持仓记录");
  }
  const today = shanghaiToday();
  const startDay = yearBeforeIso(today, years);
  const activeReceipts = income.receipts.filter(
    (r) => r.code === code && r.status === "active",
  );
  const consumedIds = new Set<string>();

  const rawDivs = (stock?.dividends ?? [])
    .filter(
      (d) =>
        d.ex_date != null &&
        d.ex_date > startDay &&
        d.ex_date <= today &&
        d.cash_per_share > 0,
    )
    .sort((a, b) => (b.ex_date ?? "").localeCompare(a.ex_date ?? ""));

  const items: BackfillItemData[] = [];
  let sumMissing = 0;

  for (let idx = 0; idx < rawDivs.length; idx += 1) {
    const div = rawDivs[idx];
    const exDate = div.ex_date as string;
    const recDate = subtractOneDay(exDate);
    const dps = div.cash_per_share;

    let matched: (typeof activeReceipts)[number] | null = null;
    let bestDiff = 9999;
    for (const r of activeReceipts) {
      if (consumedIds.has(r.id)) continue;
      const diff = dayDiffAbs(r.received_date, exDate);
      const sameDps =
        r.cash_per_share != null && Math.abs(Number(r.cash_per_share) - dps) <= 0.001;
      if ((sameDps && diff <= 45) || diff <= 20) {
        if (diff < bestDiff) {
          bestDiff = diff;
          matched = r;
        }
      }
    }
    if (matched) consumedIds.add(matched.id);

    const { qty, reason } = inferQuantityAt(holdings.entries, code, recDate);
    let status: BackfillItemData["status"] = "no_holding";
    let suggestedQty = 0;
    if (matched) {
      status = "recorded";
      suggestedQty = Number(matched.quantity) || qty || 0;
    } else if (reason === "record_date_before_history") {
      status = "before_history";
    } else if (qty != null && qty > 0) {
      status = "missing";
      suggestedQty = qty;
    }

    const gross = suggestedQty > 0 ? Number((suggestedQty * dps).toFixed(2)) : 0;
    if (status === "missing") sumMissing += gross;

    items.push({
      event_id: `fallback:${code}:${exDate}:${idx}`,
      report_date: `${div.fiscal_year}-12-31`,
      ex_date: exDate,
      record_date: recDate,
      payment_date: exDate,
      plan: div.plan,
      cash_per_share: dps.toFixed(6),
      is_special: div.is_special || div.is_one_off,
      has_bonus_shares: /(?:送|转增|转)(?:股)?\s*[1-9]/.test(div.plan),
      status,
      reason,
      inferred_quantity: qty != null ? String(qty) : null,
      suggested_quantity: suggestedQty > 0 ? String(suggestedQty) : null,
      gross_amount: suggestedQty > 0 ? gross.toFixed(2) : null,
      tax_amount: "0.00",
      net_amount: suggestedQty > 0 ? gross.toFixed(2) : null,
      existing_receipt_id: matched?.id ?? null,
      existing_net_amount: matched?.net_amount ?? null,
      existing_received_date: matched?.received_date ?? null,
    });
  }

  return {
    code,
    name: pos.name,
    instrument_type: pos.instrument_type ?? "stock",
    years,
    from_date: startDay,
    to_date: today,
    known_since: pos.known_since,
    missing_count: items.filter((i) => i.status === "missing").length,
    before_history_count: items.filter((i) => i.status === "before_history").length,
    recorded_count: items.filter((i) => i.status === "recorded").length,
    no_holding_count: items.filter((i) => i.status === "no_holding").length,
    estimated_missing_net: sumMissing.toFixed(2),
    items,
  };
}

export async function commitDividendBackfillWithFallback(
  accountId: string,
  code: string,
  expectedVersion: number,
  items: {
    event_id: string;
    received_date: string;
    quantity: string;
    cash_per_share: string;
    net_amount: string;
    note: string;
  }[],
): Promise<{
  created_count: number;
  total_net_amount: string;
  account_version: number;
}> {
  try {
    return await portfolioRequest<{
      created_count: number;
      total_net_amount: string;
      account_version: number;
    }>(`/accounts/${accountId}/holdings/${code}/dividend-backfill`, {
      method: "POST",
      body: JSON.stringify({
        expected_version: expectedVersion,
        request_id: crypto.randomUUID(),
        items,
      }),
    });
  } catch (err) {
    if (!(err instanceof PortfolioRequestError && err.status === 404)) {
      throw err;
    }
  }

  // Fallback: record each dividend receipt sequentially via deployed POST /receipts
  let curVer = expectedVersion;
  let totalNet = 0;
  for (const item of items) {
    await portfolioRequest(`/accounts/${accountId}/receipts`, {
      method: "POST",
      body: JSON.stringify({
        expected_version: curVer,
        request_id: crypto.randomUUID(),
        code,
        received_date: item.received_date,
        quantity: item.quantity,
        cash_per_share: item.cash_per_share,
        net_amount: item.net_amount,
        note: item.note,
      }),
    });
    curVer += 1;
    totalNet += Number(item.net_amount) || 0;
  }
  return {
    created_count: items.length,
    total_net_amount: totalNet.toFixed(2),
    account_version: curVer,
  };
}

export async function fetchDividendReferencesWithFallback(
  accountId: string,
  code: string,
  quantity: string,
): Promise<{
  code: string;
  name: string;
  quantity: string;
  windows: Record<"12" | "36" | "60", Forecast>;
} | null> {
  try {
    return await portfolioRequest(
      `/accounts/${accountId}/holdings/${code}/dividend-references`,
    );
  } catch (err) {
    if (!(err instanceof PortfolioRequestError && err.status === 404)) {
      return null;
    }
  }

  const stock = await fetchPublicStockDetailClient(code);
  if (!stock) return null;
  const today = shanghaiToday();
  const qty = Number(quantity) || 0;
  const makeWindow = (w: "12" | "36" | "60"): Forecast => {
    const yrs = Number(w) / 12;
    const start = yearBeforeIso(today, yrs);
    const matched = stock.dividends.filter(
      (d) =>
        d.ex_date != null &&
        d.ex_date > start &&
        d.ex_date <= today &&
        d.cash_per_share > 0 &&
        !d.is_special &&
        !d.is_one_off,
    );
    const total = matched.reduce((s, d) => s + d.cash_per_share, 0);
    const annualPs = total > 0 ? total / yrs : null;
    return {
      window: w,
      status: annualPs != null ? "historical_reference" : "insufficient",
      note:
        annualPs != null
          ? `过去 ${yrs} 年累计派息 ¥${total.toFixed(4)} ÷ ${yrs} 年`
          : "所选期间暂无可用普通分红记录",
      reason_label: annualPs != null ? "按历史普通分红计算" : "暂无记录",
      annual_per_share: annualPs != null ? annualPs.toFixed(6) : null,
      annual_amount: annualPs != null ? (annualPs * qty).toFixed(6) : null,
      recorded_total: total.toFixed(6),
      divisor_years: yrs,
      from_date: start,
      to_date: today,
      details: matched.map((d, idx) => ({
        included: true,
        exclusion_reason: null,
        event_id: `client:${code}:${d.ex_date}:${idx}`,
        revision: 0,
        report_date: `${d.fiscal_year}-12-31`,
        ex_date: d.ex_date,
        cash_per_share: d.cash_per_share.toFixed(6),
        stage: "historical",
        evidence_status: "legacy_reference",
        source: "public",
        source_url: null,
      })),
    };
  };

  return {
    code,
    name: stock.name,
    quantity,
    windows: {
      "12": makeWindow("12"),
      "36": makeWindow("36"),
      "60": makeWindow("60"),
    },
  };
}

export async function syncDividendReferenceWithFallback(
  accountId: string,
  expectedVersion: number,
  forecast: Exclude<Preferences["forecast"], "custom">,
): Promise<{ updated_count: number; holdings: Holdings }> {
  try {
    return await portfolioRequest<{ updated_count: number; holdings: Holdings }>(
      `/accounts/${accountId}/sync-dividend-reference`,
      {
        method: "POST",
        body: JSON.stringify({
          expected_version: expectedVersion,
          request_id: crypto.randomUUID(),
          forecast,
        }),
      },
    );
  } catch (err) {
    if (!(err instanceof PortfolioRequestError && err.status === 404)) {
      throw err;
    }
  }

  let current = await portfolioRequest<Holdings>(`/accounts/${accountId}/holdings`);
  let updatedCount = 0;
  for (const pos of current.positions) {
    if (pos.preferences.forecast === forecast && pos.preferences.custom == null) {
      continue;
    }
    const payload: PositionInput = {
      expected_version: current.account_version,
      request_id: crypto.randomUUID(),
      code: pos.code,
      kind: "preference",
      event_date: shanghaiToday(),
      quantity: "0",
      cost: "0",
      input_mode: "per_share",
      basis: pos.preferences.basis,
      fees: null,
      preferences: {
        ...pos.preferences,
        forecast,
        custom: null,
      },
      day_order: null,
      note: "批量同步分红参考口径",
      evidence: "",
      reverses_id: null,
    };
    const prev = await portfolioRequest<Preview>(
      `/accounts/${accountId}/position-preview`,
      { method: "POST", body: JSON.stringify(payload) },
    );
    current = await portfolioRequest<Holdings>(
      `/accounts/${accountId}/position-confirm`,
      {
        method: "POST",
        body: JSON.stringify({
          entry: payload,
          preview_token: prev.preview_token,
        }),
      },
    );
    updatedCount += 1;
  }
  return { updated_count: updatedCount, holdings: current };
}

function solveXirrPct(flows: { date: string; amount: number }[]): number | null {
  if (flows.length < 2) return null;
  const parseMs = (s: string) => new Date(`${s.slice(0, 10)}T00:00:00Z`).getTime();
  const t0 = parseMs(flows[0].date);
  const dated = flows.map((f) => ({
    yrs: (parseMs(f.date) - t0) / (365.25 * 86_400_000),
    amt: f.amount,
  }));
  if (dated[dated.length - 1].yrs <= 0.02) return null;

  const npv = (r: number) => {
    let sum = 0;
    for (const pt of dated) {
      sum += pt.amt / Math.pow(1 + r, pt.yrs);
    }
    return sum;
  };
  let low = -0.9;
  let high = 5.0;
  let fLow = npv(low);
  const fHigh = npv(high);
  if (fLow * fHigh > 0) return null;
  for (let i = 0; i < 65; i += 1) {
    const mid = (low + high) / 2;
    const fMid = npv(mid);
    if (Math.abs(fMid) < 1e-4) return Number((mid * 100).toFixed(2));
    if (fLow * fMid <= 0) {
      high = mid;
    } else {
      low = mid;
      fLow = fMid;
    }
  }
  return Number((((low + high) / 2) * 100).toFixed(2));
}

export async function clientFallbackDcaBacktest(
  code: string,
  params: { years: number; annual_amount: number; drip_ratio: number },
): Promise<StockDcaBacktestResult> {
  const isTw = /^\d{4,6}[A-Z]?\.(?:TW|TWO)$/i.test(code.trim());
  const [stock, klineRes] = await Promise.all([
    fetchPublicStockDetailClient(code),
    isTw
      ? Promise.resolve(null)
      : fetch(`/api/stock-kline?code=${encodeURIComponent(code)}&years=${params.years}`, {
          cache: "no-store",
        })
          .then((r) =>
            r.ok ? (r.json() as Promise<{ bars: { date: string; close: number }[] }>) : null,
          )
          .catch(() => null),
  ]);

  const barMap = new Map<string, number>();
  for (const b of stock?.bars ?? []) {
    if (b.close > 0) barMap.set(b.date.slice(0, 10), b.close);
  }
  for (const b of klineRes?.bars ?? []) {
    if (b.close > 0) barMap.set(b.date.slice(0, 10), b.close);
  }

  const allBars = [...barMap.entries()]
    .sort((a, b) => a[0].localeCompare(b[0]))
    .map(([date, close]) => ({ date, close }));

  if (allBars.length < 2) {
    throw new Error("暂无足够的历史日线行情用于定投回测");
  }

  const endDay = allBars[allBars.length - 1].date;
  const reqStart = yearBeforeIso(endDay, params.years);
  const bars = allBars.filter((b) => b.date >= reqStart && b.date <= endDay);
  if (bars.length < 2) {
    throw new Error("所选回测区间行情样本不足");
  }

  const actualStart = bars[0].date;
  const actualEnd = bars[bars.length - 1].date;
  const actualYears = Number(
    Math.max(0.08, dayDiffAbs(actualEnd, actualStart) / 365.25).toFixed(2),
  );
  const isTruncated = dayDiffAbs(actualStart, reqStart) > 45;

  const divByIdx = new Map<number, number>();
  for (const d of stock?.dividends ?? []) {
    if (!d.ex_date || d.cash_per_share <= 0) continue;
    if (d.ex_date < actualStart || d.ex_date > actualEnd) continue;
    const idx = bars.findIndex((b) => b.date >= (d.ex_date as string));
    if (idx >= 0) {
      divByIdx.set(idx, (divByIdx.get(idx) ?? 0) + d.cash_per_share);
    }
  }

  const ttmStart = yearBeforeIso(actualEnd, 1);
  const ttmDps = (stock?.dividends ?? [])
    .filter(
      (d) =>
        d.ex_date != null &&
        d.ex_date > ttmStart &&
        d.ex_date <= actualEnd &&
        d.cash_per_share > 0 &&
        !d.is_special &&
        !d.is_one_off,
    )
    .reduce((s, d) => s + d.cash_per_share, 0);

  const monthlyBudget = params.annual_amount / 12;

  const simulate = (dripPct: number, keepSeries: boolean) => {
    let investCash = 0;
    let dripCash = 0;
    let totalInvested = 0;
    let dcaShares = 0;
    let dripShares = 0;
    let shares = 0;
    let totalDividends = 0;
    let reinvestedDividends = 0;
    let pocketedDividends = 0;
    let monthsInvested = 0;
    let divHits = 0;
    let curYm = "";
    let lastQuarter = "";
    const flows: { date: string; amount: number }[] = [];
    const series: StockDcaBacktestSeriesPoint[] = [];
    const ratio = Math.max(0, Math.min(100, dripPct)) / 100;

    bars.forEach((bar, idx) => {
      const dps = divByIdx.get(idx);
      if (dps && shares > 0) {
        const divCash = shares * dps;
        totalDividends += divCash;
        divHits += 1;
        const reinvestPart = divCash * ratio;
        const pocketPart = divCash - reinvestPart;
        pocketedDividends += pocketPart;
        if (pocketPart > 0) flows.push({ date: bar.date, amount: pocketPart });
        dripCash += reinvestPart;
        if (dripCash >= bar.close) {
          const bought = Math.floor(dripCash / bar.close);
          dripShares += bought;
          shares += bought;
          const spent = bought * bar.close;
          dripCash -= spent;
          reinvestedDividends += spent;
        }
      }

      const ym = bar.date.slice(0, 7);
      if (ym !== curYm) {
        curYm = ym;
        monthsInvested += 1;
        investCash += monthlyBudget;
        totalInvested += monthlyBudget;
        flows.push({ date: bar.date, amount: -monthlyBudget });
        if (investCash >= bar.close) {
          const bought = Math.floor(investCash / bar.close);
          dcaShares += bought;
          shares += bought;
          investCash -= bought * bar.close;
        }
      }

      if (keepSeries) {
        const monthNum = Number(bar.date.slice(5, 7));
        const qKey = `${bar.date.slice(0, 4)}-Q${Math.floor((monthNum - 1) / 3)}`;
        if (idx === 0 || idx === bars.length - 1 || qKey !== lastQuarter) {
          lastQuarter = qKey;
          const mv = shares * bar.close;
          series.push({
            date: bar.date,
            total_invested: Number(totalInvested.toFixed(2)),
            market_value: Number(mv.toFixed(2)),
            total_value: Number((mv + pocketedDividends + investCash + dripCash).toFixed(2)),
            cumulative_dividends: Number(totalDividends.toFixed(2)),
            shares,
          });
        }
      }
    });

    const lastClose = bars[bars.length - 1].close;
    const finalMv = shares * lastClose;
    const uninvested = investCash + dripCash;
    const finalTotal = finalMv + pocketedDividends + uninvested;
    if (finalMv + uninvested > 0) {
      flows.push({ date: actualEnd, amount: finalMv + uninvested });
    }
    const ret = finalTotal - totalInvested;
    return {
      total_invested: Number(totalInvested.toFixed(2)),
      months_invested: monthsInvested,
      final_shares: shares,
      dca_shares: dcaShares,
      drip_shares: dripShares,
      final_price: Number(lastClose.toFixed(4)),
      average_cost_per_share:
        shares > 0 ? Number((totalInvested / shares).toFixed(4)) : null,
      net_diluted_cost_per_share:
        shares > 0
          ? Number(((totalInvested - pocketedDividends) / shares).toFixed(4))
          : null,
      final_market_value: Number(finalMv.toFixed(2)),
      uninvested_cash: Number(uninvested.toFixed(2)),
      total_dividends: Number(totalDividends.toFixed(2)),
      reinvested_dividends: Number(reinvestedDividends.toFixed(2)),
      pocketed_dividends: Number(pocketedDividends.toFixed(2)),
      dividend_events_hit: divHits,
      final_total_value: Number(finalTotal.toFixed(2)),
      total_return_amount: Number(ret.toFixed(2)),
      total_return_pct:
        totalInvested > 0 ? Number(((ret / totalInvested) * 100).toFixed(2)) : 0,
      annualized_irr_pct: solveXirrPct(flows),
      series,
    };
  };

  const mainRes = simulate(params.drip_ratio, true);
  const noDrip = simulate(0, false);
  const projDiv = Number((mainRes.final_shares * ttmDps).toFixed(2));

  return {
    code,
    name: stock?.name ?? code,
    requested_years: params.years,
    actual_years: actualYears,
    start_date: actualStart,
    end_date: actualEnd,
    is_truncated: isTruncated,
    coverage_note: isTruncated
      ? `历史收录行情始于 ${actualStart}（实际回测 ${actualYears.toFixed(1)} 年）`
      : `完整覆盖 ${actualStart} 至 ${actualEnd}（${actualYears.toFixed(1)} 年）`,
    annual_amount: Number(params.annual_amount.toFixed(2)),
    monthly_amount: Number(monthlyBudget.toFixed(2)),
    drip_ratio: params.drip_ratio,
    ttm_dividend_per_share: Number(ttmDps.toFixed(4)),
    projected_annual_dividend: projDiv,
    projected_yield_on_cost_pct:
      mainRes.total_invested > 0 && ttmDps > 0
        ? Number(((projDiv / mainRes.total_invested) * 100).toFixed(2))
        : null,
    extra_shares_from_drip: mainRes.final_shares - noDrip.final_shares,
    extra_value_from_drip: Number(
      (mainRes.final_total_value - noDrip.final_total_value).toFixed(2),
    ),
    ...mainRes,
  };
}
