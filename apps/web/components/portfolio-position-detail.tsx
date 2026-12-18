"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { PortfolioCostBasisDialog } from "@/components/portfolio-cost-basis-dialog";
import {
  PortfolioMetricHelpDialog,
  type MetricHelpTopic,
} from "@/components/portfolio-metric-help-dialog";
import { PortfolioPositionEvidence } from "@/components/portfolio-position-evidence";
import { portfolioRequest } from "@/lib/portfolio";
import {
  displayMoney,
  displayNumber,
  displayPercent,
  displayQuantity,
} from "@/lib/portfolio-display";
import { currencyName, isTaiwanCode } from "@/lib/markets";
import { computeFifoDividendTaxQuota } from "@/lib/portfolio-fifo-tax";
import {
  amount,
  type Basis,
  type Entry,
  type Kind,
  type Position,
} from "@/lib/portfolio-positions";

type IncomeSnapshot = {
  receipts: {
    code: string;
    net_amount: string;
    status: string;
  }[];
};

type PreviewBasis = Exclude<Basis, "unknown">;

const BASIS_TABS: { key: PreviewBasis; label: string }[] = [
  { key: "dividend", label: "分红摊薄" },
  { key: "net", label: "摊薄成本" },
  { key: "weighted", label: "买入均价" },
];

const card = "min-w-0 rounded-xl border border-line bg-surface p-5 sm:p-6";
const helpBtnClass =
  "inline-flex h-4 w-4 items-center justify-center rounded-full border border-line text-[10px] text-muted hover:border-jade hover:text-jade-deep";

function formatHoldingSpan(days: number): string {
  if (days < 30) return days <= 0 ? "今日建仓" : "不足 1 个月";
  if (days >= 365) {
    const yrs = (days / 365).toFixed(1).replace(/\.0$/, "");
    return `约 ${yrs} 年`;
  }
  return `约 ${Math.max(1, Math.round(days / 30))} 个月`;
}

function forecastPillLabel(window: string, status: string): string {
  if (status === "user_estimate" || window === "custom") return "自定义算法";
  if (status === "etf_index_yield_reference") return "按指数息率算";
  if (window === "12") return "按近1年算";
  if (window === "36") return "按近3年算";
  if (window === "60") return "按近5年算";
  return "设置分红算法";
}

function IconEdit() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-4 w-4" aria-hidden="true">
      <path
        d="M13.5 3.5l3 3L7 16H4v-3l9.5-9.5z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function IconTrades() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-5 w-5" aria-hidden="true">
      <path
        d="M4 6h11M12 3l3 3-3 3M16 14H5M8 11l-3 3 3 3"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function IconDividend() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-5 w-5" aria-hidden="true">
      <circle cx="10" cy="10" r="7" stroke="currentColor" strokeWidth="1.5" />
      <path
        d="M7.5 6.5L10 10l2.5-3.5M7.5 10.5h5M7.5 12.8h5M10 10v5"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function IconBackfill() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-5 w-5" aria-hidden="true">
      <path
        d="M3.5 10a6.5 6.5 0 1 0 1.9-4.6M3.5 3.5v2.8h2.8M10 6.5v3.8l2.5 1.5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function IconResearch() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-5 w-5" aria-hidden="true">
      <path
        d="M3.5 15.5h13M5.5 13V9.5M9.5 13V6.5M13.5 13V4.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

function IconShield() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-4 w-4" aria-hidden="true">
      <path
        d="M10 2.8l6 2.4v4.6c0 4-2.6 6.6-6 7.8-3.4-1.2-6-3.8-6-7.8V5.2l6-2.4z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function IconThermometer() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-4 w-4" aria-hidden="true">
      <path
        d="M10 11.5V4.5m0 0a1.8 1.8 0 1 1 0 3.6m0 3.4a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function PortfolioPositionDetail({
  position: p,
  entries,
  canWrite,
  onEdit,
  accountId,
  onDelete,
}: {
  position: Position;
  entries: Entry[];
  canWrite: boolean;
  onEdit: (kind: Kind, p: Position, entry?: Entry) => void;
  accountId: string;
  onDelete: (p: Position) => void;
}) {
  const savedBasis: PreviewBasis =
    p.preferences.basis === "unknown" ? "dividend" : p.preferences.basis;
  const [previewBasis, setPreviewBasis] = useState<PreviewBasis>(savedBasis);
  const [income, setIncome] = useState<IncomeSnapshot | null>(null);
  const [fallbackYieldPct, setFallbackYieldPct] = useState<number | null>(null);
  const [moreMenuOpen, setMoreMenuOpen] = useState(false);
  const [costHelpOpen, setCostHelpOpen] = useState(false);
  const [metricHelp, setMetricHelp] = useState<MetricHelpTopic | null>(null);

  useEffect(() => {
    setPreviewBasis(
      p.preferences.basis === "unknown" ? "dividend" : p.preferences.basis,
    );
  }, [p.preferences.basis]);

  useEffect(() => {
    let active = true;
    portfolioRequest<IncomeSnapshot>(`/accounts/${accountId}/income`)
      .then((value) => {
        if (active) setIncome(value);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [accountId]);

  useEffect(() => {
    if (p.yield_percentile != null || p.instrument_type === "etf") return;
    let active = true;
    const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";
    fetch(`${base}/api/v1/stocks/${encodeURIComponent(p.code)}`, {
      cache: "no-store",
    })
      .then((r) =>
        r.ok
          ? (r.json() as Promise<{ yield_percentile?: number | null }>)
          : null,
      )
      .then((detail) => {
        if (active && detail?.yield_percentile != null) {
          setFallbackYieldPct(detail.yield_percentile);
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [p.code, p.instrument_type, p.yield_percentile]);

  const received =
    income != null
      ? income.receipts
          .filter((row) => row.code === p.code && row.status === "active")
          .reduce((sum, row) => sum + Number(row.net_amount), 0)
      : p.dividends_received != null
        ? Number(p.dividends_received)
        : null;

  const rawSelectedCost = p.costs[previewBasis];
  const cost =
    rawSelectedCost?.per_share == null &&
    previewBasis === "dividend" &&
    received === 0 &&
    p.costs.net.per_share != null
      ? p.costs.net
      : rawSelectedCost;

  const closed = /^0(?:\.0+)?$/.test(p.quantity);
  const quoteTime = p.quote
    ? new Date(p.quote.at).toLocaleString("zh-CN", {
        timeZone: "Asia/Shanghai",
      })
    : null;

  const activeCostYield =
    p.cost_yields?.[previewBasis] ??
    (cost?.per_share != null &&
    Number(cost.per_share) > 0 &&
    p.forecast.annual_per_share != null
      ? String(
          (Number(p.forecast.annual_per_share) / Number(cost.per_share)) * 100,
        )
      : previewBasis === savedBasis
        ? (p.active_cost_yield ?? p.cost_yield)
        : null);

  // Total Return (Price P&L + Received Dividends) without double counting
  const marketValNum = p.market_value != null ? Number(p.market_value) : null;
  const totalReturnSummary = (() => {
    if (marketValNum == null) return null;
    const divReceived = received ?? 0;
    if (p.costs.net.total != null) {
      const netOutlay = Number(p.costs.net.total);
      const pricePnl = marketValNum - netOutlay;
      const totalPnl = pricePnl + divReceived;
      const pct = netOutlay > 0 ? (totalPnl / netOutlay) * 100 : null;
      return { totalPnl, pricePnl, divReceived, pct, exactSplit: true };
    }
    if (p.costs.dividend.total != null) {
      // costs.dividend already subtracted received dividends
      const divCostTotal = Number(p.costs.dividend.total);
      const totalPnl = marketValNum - divCostTotal;
      const impliedBase = divCostTotal + divReceived;
      const pct = impliedBase > 0 ? (totalPnl / impliedBase) * 100 : null;
      return {
        totalPnl,
        pricePnl: received != null ? totalPnl - divReceived : null,
        divReceived,
        pct,
        exactSplit: received != null,
      };
    }
    if (p.costs.weighted.total != null) {
      const wTotal = Number(p.costs.weighted.total);
      const realized = p.realized_pnl != null ? Number(p.realized_pnl) : 0;
      const pricePnl = marketValNum - wTotal + realized;
      const totalPnl = pricePnl + divReceived;
      const pct = wTotal > 0 ? (totalPnl / wTotal) * 100 : null;
      return { totalPnl, pricePnl, divReceived, pct, exactSplit: true };
    }
    return null;
  })();

  const netInvested =
    p.costs.net.total != null
      ? Number(p.costs.net.total)
      : p.costs.dividend.total != null && received != null
        ? Number(p.costs.dividend.total) + received
        : null;
  const payback =
    received != null && netInvested != null
      ? netInvested <= 0
        ? 100
        : Math.min(100, Math.max(0, (received / netInvested) * 100))
      : null;
  const remaining =
    received != null && netInvested != null
      ? Math.max(netInvested - received, 0)
      : null;
  const annual =
    p.forecast.annual_amount == null ? null : Number(p.forecast.annual_amount);
  const staticPaybackYears =
    remaining != null && remaining > 0 && annual != null && annual > 0
      ? remaining / annual
      : null;

  // Compound DRIP payback years: T = ln(1 + remaining / marketValue) / ln(1 + priceYield)
  const dripPaybackYears = (() => {
    if (
      remaining == null ||
      remaining <= 0 ||
      marketValNum == null ||
      marketValNum <= 0 ||
      p.price_yield == null
    ) {
      return null;
    }
    const y = Number(p.price_yield) / 100;
    if (!Number.isFinite(y) || y <= 0.001) return null;
    const yrs = Math.log(1 + remaining / marketValNum) / Math.log(1 + y);
    return Number.isFinite(yrs) && yrs > 0 ? yrs : null;
  })();

  const holdingDays =
    p.holding_days ??
    Math.max(
      0,
      Math.floor(
        (Date.now() -
          new Date(
            `${p.holding_since ?? p.known_since}T00:00:00+08:00`,
          ).getTime()) /
          86_400_000,
      ),
    );

  const isTw = isTaiwanCode(p.code);
  const fifoTax = isTw ? null : computeFifoDividendTaxQuota(p, entries);
  const tradeCount = entries.filter(
    (e) => e.active && e.code === p.code && e.kind !== "preference" && e.kind !== "reversal",
  ).length;
  const yieldPercentile = p.yield_percentile ?? fallbackYieldPct;
  const quotePriceNum = p.quote ? Number(p.quote.price) : null;
  const costPerShareNum = cost?.per_share != null ? Number(cost.per_share) : null;

  return (
    <div className="space-y-4" data-testid="position-detail">
      {/* Top Bar: Identity + Top-Right Edit & More Menu */}
      <header className="flex flex-wrap items-start justify-between gap-3 py-1">
        <div>
          <div className="flex flex-wrap items-baseline gap-2.5">
            <h1 className="font-serif text-2xl font-semibold sm:text-3xl">
              {p.name}
            </h1>
            <span className="tnum text-sm text-muted">{p.code}</span>
          </div>
          <p className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted">
            <span className="rounded border border-jade/25 bg-jade-soft px-2 py-0.5 font-medium text-jade-deep">
              {isTw
                ? p.instrument_type === "etf"
                  ? "台股ETF"
                  : "台股"
                : p.instrument_type === "etf"
                  ? "场内ETF"
                  : "A股"}
            </span>
            <span className="rounded border border-line bg-surface px-2 py-0.5">
              {currencyName(isTw ? "TWD" : "CNY")}
            </span>
            {p.industry ? (
              <span className="rounded border border-line bg-surface px-2 py-0.5">
                {p.industry}
              </span>
            ) : null}
            <span className="rounded border border-line bg-surface px-2 py-0.5">
              {p.preferences.group || "未分组"}
              {closed ? " · 已清仓" : ""}
            </span>
          </p>
        </div>

        <div className="relative flex items-center gap-2">
          <button
            type="button"
            disabled={!canWrite}
            onClick={() => onEdit("rebase", p)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3.5 py-2 text-xs font-medium text-ink hover:border-jade disabled:opacity-50"
          >
            <IconEdit />
            <span>修改持仓</span>
          </button>

          <button
            type="button"
            disabled={!canWrite}
            aria-label="更多持仓操作"
            onClick={() => setMoreMenuOpen((v) => !v)}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line bg-surface text-sm font-bold text-muted hover:border-jade hover:text-ink disabled:opacity-50"
          >
            ···
          </button>

          {moreMenuOpen ? (
            <div className="absolute right-0 top-10 z-20 w-44 rounded-xl border border-line bg-surface p-1.5 shadow-lg">
              <button
                type="button"
                onClick={() => {
                  setMoreMenuOpen(false);
                  onDelete(p);
                }}
                className="flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs font-medium text-loss hover:bg-loss/10"
              >
                <span>删除这只持仓</span>
                <span>不可恢复</span>
              </button>
            </div>
          ) : null}
        </div>
      </header>

      {/* Dual Cockpit Card: Projected Dividend Income + Total Return Including Dividends */}
      <section className="grid-paper overflow-hidden rounded-xl border border-jade/25 bg-surface">
        <div className="grid divide-y divide-line/70 sm:grid-cols-2 sm:divide-x sm:divide-y-0">
          {/* Left: Annual Projected Dividend */}
          <div className="bg-jade-soft/40 p-5 sm:p-6">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-medium text-jade-deep">预计年分红</h2>
              <button
                type="button"
                disabled={!canWrite}
                onClick={() => onEdit("preference", p)}
                className="rounded-full border border-jade/30 bg-surface px-2.5 py-0.5 text-xs font-medium text-jade-deep hover:border-jade disabled:opacity-50"
              >
                {forecastPillLabel(p.forecast.window, p.forecast.status)} ▾
              </button>
            </div>
            <p
              data-testid="position-annual-reference"
              className="mt-3 break-all text-3xl font-semibold tabular-nums text-jade-deep sm:text-4xl"
            >
              {displayMoney(p.forecast.annual_amount)}
            </p>
            <p className="tnum mt-2 text-xs text-ink-soft">
              {p.forecast.annual_per_share == null
                ? p.forecast.reason_label || "点右上角设置分红算法"
                : `每股 ¥${displayNumber(p.forecast.annual_per_share, 4)} × ${displayQuantity(p.quantity)} 股`}
            </p>
          </div>

          {/* Right: Market Value & Total P&L (Including Dividends) */}
          <div className="flex flex-col justify-between p-5 sm:p-6">
            <div className="flex items-baseline justify-between gap-3">
              <div>
                <h2 className="text-xs text-muted">当前市值</h2>
                <p
                  data-testid="position-market-value"
                  className="mt-1 break-all text-2xl font-semibold tabular-nums"
                >
                  {displayMoney(p.market_value)}
                </p>
              </div>
              <div className="text-right text-xs text-muted">
                <p className="tnum font-medium text-ink">
                  {p.quote ? `现价 ${displayMoney(p.quote.price)}` : "暂无报价"}
                </p>
                <p className="mt-0.5">
                  {quoteTime ? quoteTime.slice(5, 16) : "待更新"}
                </p>
              </div>
            </div>

            <div className="mt-4 border-t border-line/60 pt-3">
              <div className="flex items-baseline justify-between gap-2">
                <span className="text-xs text-muted">总盈亏（含分红）</span>
                {totalReturnSummary ? (
                  <strong
                    className={`tnum text-base font-semibold ${
                      totalReturnSummary.totalPnl >= 0
                        ? "text-loss"
                        : "text-jade-deep"
                    }`}
                  >
                    {totalReturnSummary.totalPnl >= 0 ? "+" : ""}
                    {displayMoney(String(totalReturnSummary.totalPnl))}
                    {totalReturnSummary.pct != null
                      ? ` (${totalReturnSummary.totalPnl >= 0 ? "+" : ""}${totalReturnSummary.pct.toFixed(2)}%)`
                      : ""}
                  </strong>
                ) : (
                  <span className="text-sm text-muted">—</span>
                )}
              </div>
              <p className="tnum mt-1 text-[11px] text-muted">
                {totalReturnSummary
                  ? totalReturnSummary.exactSplit &&
                    totalReturnSummary.pricePnl != null
                    ? `股价盈亏 ${totalReturnSummary.pricePnl >= 0 ? "+" : ""}${displayMoney(String(totalReturnSummary.pricePnl))} · 已收分红 +${displayMoney(String(totalReturnSummary.divReceived))}`
                    : `已按分红摊薄口径计入落袋分红`
                  : "补齐成本与行情后自动核算总账"}
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Quick Action Bar: Top High-Frequency Buttons */}
      <div className="grid grid-cols-2 gap-3">
        <Link
          href={`/portfolio/${p.code}/transactions`}
          className="flex items-center justify-center gap-2 rounded-xl bg-ink px-4 py-3 text-xs font-medium text-paper hover:opacity-95 sm:text-sm"
        >
          <span>+ 记一笔买卖</span>
        </Link>
        <Link
          href={`/portfolio/${p.code}/dividends/add`}
          className="flex items-center justify-center gap-2 rounded-xl border border-jade bg-jade-soft/50 px-4 py-3 text-xs font-medium text-jade-deep hover:bg-jade-soft sm:text-sm"
        >
          <span>+ 记一笔分红</span>
        </Link>
      </div>

      {/* Inline 3-Basis Switcher + Core 4-Metric Ledger Card */}
      <section className={card}>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line/60 pb-3.5">
          <div className="flex items-center gap-1.5 text-xs text-muted">
            <span>成本查看方式</span>
            <button
              type="button"
              onClick={() => setCostHelpOpen(true)}
              aria-label="成本计算方式说明"
              className={helpBtnClass}
            >
              ?
            </button>
          </div>
          <div className="inline-flex rounded-lg bg-paper p-0.5 text-xs">
            {BASIS_TABS.map((tab) => (
              <button
                key={tab.key}
                type="button"
                onClick={() => setPreviewBasis(tab.key)}
                className={`rounded-md px-2.5 py-1 font-medium transition ${
                  previewBasis === tab.key
                    ? "bg-surface text-ink shadow-xs"
                    : "text-muted hover:text-ink"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
          <div>
            <p className="text-xs text-muted">当前成本</p>
            <p className="tnum mt-1.5 text-xl font-semibold">
              {cost?.per_share == null
                ? "—"
                : `¥${displayNumber(cost.per_share, 4)}`}
            </p>
            <p className="mt-1 text-[11px] text-muted">
              持仓 {displayQuantity(p.quantity)} 股
            </p>
          </div>

          <div>
            <div className="flex items-center gap-1">
              <p className="text-xs text-muted">成本息率</p>
              <button
                type="button"
                onClick={() => setMetricHelp("cost_yield")}
                aria-label="成本息率说明"
                className={helpBtnClass}
              >
                ?
              </button>
            </div>
            <p className="tnum mt-1.5 text-xl font-semibold text-jade-deep">
              {cost?.total != null && Number(cost.total) <= 0
                ? "已回本"
                : displayPercent(activeCostYield)}
            </p>
            <p className="mt-1 text-[11px] text-muted">
              {cost?.total != null && Number(cost.total) <= 0
                ? "零/负成本纯收息"
                : `按${BASIS_TABS.find((b) => b.key === previewBasis)?.label}算`}
            </p>
          </div>

          <div>
            <div className="flex items-center gap-1">
              <p className="text-xs text-muted">股价息率</p>
              <button
                type="button"
                onClick={() => setMetricHelp("price_yield")}
                aria-label="股价息率说明"
                className={helpBtnClass}
              >
                ?
              </button>
            </div>
            <p
              data-testid="position-price-yield"
              className="tnum mt-1.5 text-xl font-semibold"
            >
              {displayPercent(p.price_yield)}
            </p>
            <p className="mt-1 text-[11px] text-muted">
              {p.quote ? `按现价 ${displayMoney(p.quote.price)}` : "待获取现价"}
            </p>
          </div>

          <div>
            <div className="flex items-center gap-1">
              <p className="text-xs text-muted">持股天数</p>
              <button
                type="button"
                onClick={() => setMetricHelp("holding_days")}
                aria-label="持股天数说明"
                className={helpBtnClass}
              >
                ?
              </button>
            </div>
            <p className="tnum mt-1.5 text-xl font-semibold">
              {closed ? "已清仓" : `${holdingDays} 天`}
            </p>
            <p className="mt-1 text-[11px] text-muted">
              {closed ? `起于 ${p.known_since}` : formatHoldingSpan(holdingDays)}
            </p>
          </div>
        </div>
      </section>

      {/* Differentiated Research Link Card: 估值温度与击球区 */}
      {!closed && (yieldPercentile != null || (quotePriceNum && costPerShareNum)) ? (
        <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 text-sm font-medium">
              <span className="text-jade-deep">
                <IconThermometer />
              </span>
              <span>估值温度与击球区</span>
            </h2>
            {yieldPercentile != null ? (
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                  yieldPercentile >= 80
                    ? "bg-jade-soft text-jade-deep"
                    : yieldPercentile >= 50
                      ? "bg-amber-soft text-amber"
                      : "bg-loss/10 text-loss"
                }`}
              >
                {yieldPercentile >= 80
                  ? "高息击球区"
                  : yieldPercentile >= 50
                    ? "合理持有区"
                    : "低息偏贵区"}{" "}
                · 分位 {Math.round(yieldPercentile)}%
              </span>
            ) : null}
          </div>

          {yieldPercentile != null ? (
            <div className="mt-3.5">
              <div className="relative h-2 w-full rounded-full bg-gradient-to-r from-loss/70 via-amber/75 to-jade">
                <span
                  className="absolute top-1/2 h-3.5 w-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-ink bg-surface shadow"
                  style={{
                    left: `${Math.min(97, Math.max(3, yieldPercentile))}%`,
                  }}
                />
              </div>
              <div className="mt-1.5 flex justify-between text-[11px] text-muted">
                <span>低息偏贵 (0%)</span>
                <span>
                  当前股息率高于过去5年 {Math.round(yieldPercentile)}% 的时间
                </span>
                <span>高息击球区 (100%)</span>
              </div>
            </div>
          ) : null}

          {quotePriceNum != null && costPerShareNum != null ? (
            <p className="mt-3 rounded-lg bg-paper px-3.5 py-2.5 text-xs leading-5 text-ink-soft">
              {costPerShareNum <= 0
                ? "你的持仓成本已降至零/负值，处于零成本收息状态；可根据上方分位温度决定是否将到账分红继续买股。"
                : quotePriceNum < costPerShareNum
                  ? `现价 ¥${quotePriceNum.toFixed(2)} 比你的持仓成本低 ${(((costPerShareNum - quotePriceNum) / costPerShareNum) * 100).toFixed(1)}%，此时加仓或分红再买可顺带拉低均价、提高成本息率。`
                  : `现价 ¥${quotePriceNum.toFixed(2)} 比你的持仓成本高 ${(((quotePriceNum - costPerShareNum) / costPerShareNum) * 100).toFixed(1)}%，底仓安全垫充足，适合安心拿分红，不必急于追高加仓。`}
            </p>
          ) : null}
        </section>
      ) : null}

      {/* Payback Progress + Cash vs DRIP Speedup Comparison */}
      <section className={card}>
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-1.5">
            <h2 className="text-sm font-medium">分红回本进度</h2>
            <button
              type="button"
              onClick={() => setMetricHelp("payback")}
              aria-label="分红回本进度说明"
              className={helpBtnClass}
            >
              ?
            </button>
          </div>
          <span className="tnum text-lg font-semibold text-jade-deep">
            {payback == null ? "—" : `${payback.toFixed(2)}%`}
          </span>
        </div>

        {/* 10-Segment Ledger Progress Bar */}
        <div className="mt-3 grid grid-cols-10 gap-1">
          {Array.from({ length: 10 }).map((_, idx) => {
            const pct = payback ?? 0;
            const segFill = Math.min(100, Math.max(0, (pct - idx * 10) * 10));
            return (
              <div
                key={idx}
                className="h-2 overflow-hidden rounded-xs bg-line/50"
              >
                <div
                  className="h-full bg-jade transition-all"
                  style={{ width: `${segFill}%` }}
                />
              </div>
            );
          })}
        </div>

        <div className="mt-4 grid grid-cols-3 gap-2 rounded-lg bg-paper p-3 text-xs">
          <div>
            <p className="text-muted">净投入本金</p>
            <p className="tnum mt-1 font-semibold">
              {netInvested == null ? "—" : displayMoney(String(netInvested))}
            </p>
          </div>
          <div>
            <p className="text-muted">累计已收分红</p>
            <p className="tnum mt-1 font-semibold text-amber">
              {received == null ? "—" : displayMoney(String(received))}
            </p>
          </div>
          <div>
            <p className="text-muted">还差多少回本</p>
            <p className="tnum mt-1 font-semibold">
              {remaining == null ? "—" : displayMoney(String(remaining))}
            </p>
          </div>
        </div>

        <p className="tnum mt-3 text-xs leading-5 text-ink-soft">
          {remaining === 0
            ? "累计分红与卖出已将投入本金全部收回，后续分红均为纯收益。"
            : staticPaybackYears != null && dripPaybackYears != null
              ? `拿现金约 ${staticPaybackYears.toFixed(1)} 年回本 · 分红再买约 ${dripPaybackYears.toFixed(1)} 年回本（可少等 ${Math.max(0.1, staticPaybackYears - dripPaybackYears).toFixed(1)} 年）`
              : staticPaybackYears != null
                ? `按当前年分红测算，拿现金约 ${staticPaybackYears.toFixed(1)} 年收回剩余本金`
                : "设置分红算法后可测算预计回本年限"}
        </p>
      </section>

      {/* A-Share FIFO Dividend Tax-Free Sellable Shares (or TW guidance) */}
      {!closed && isTw ? (
        <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 text-sm font-medium">
              <span className="text-amber">
                <IconShield />
              </span>
              <span>台股股利税费参考</span>
            </h2>
            <span className="text-xs text-muted">仅供参考</span>
          </div>
          <p className="mt-3 rounded-lg bg-amber-soft/35 px-3.5 py-2.5 text-xs leading-5 text-ink-soft">
            台股不适用 A 股 FIFO 差异化红利税。单笔现金股利达 NT$20,000（含）以上时，请留意 2.11% 二代健保补充保费，可在登记收息时手动填写实际扣税金额。
          </p>
        </section>
      ) : null}
      {!closed && fifoTax ? (
        <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 text-sm font-medium">
              <span className="text-jade-deep">
                <IconShield />
              </span>
              <span>免红利税可卖股数</span>
            </h2>
            <span className="text-xs text-muted">
              {fifoTax.isEtfExempt ? "场内 ETF 免红利税" : "按先进先出计算"}
            </span>
          </div>
          {fifoTax.isEtfExempt ? (
            <p className="mt-3 rounded-lg bg-jade-soft/50 px-3.5 py-2.5 text-xs text-jade-deep">
              场内 ETF 现金分红与卖出均免收红利个人所得税（0%）。
            </p>
          ) : (
            <>
              <div className="mt-3 grid grid-cols-3 gap-2.5 text-center text-xs">
                <div className="rounded-lg bg-jade-soft/45 p-2.5">
                  <p className="text-muted">满1年免税</p>
                  <p className="tnum mt-1 text-base font-semibold text-jade-deep">
                    {fifoTax.taxFreeShares} 股
                  </p>
                </div>
                <div className="rounded-lg bg-amber-soft/35 p-2.5">
                  <p className="text-muted">1月~1年(扣10%)</p>
                  <p className="tnum mt-1 text-base font-semibold text-amber">
                    {fifoTax.tenPercentTaxShares} 股
                  </p>
                </div>
                <div className="rounded-lg bg-paper p-2.5">
                  <p className="text-muted">1月内(扣20%)</p>
                  <p className="tnum mt-1 text-base font-semibold text-ink-soft">
                    {fifoTax.twentyPercentTaxShares} 股
                  </p>
                </div>
              </div>
              <p className="mt-2.5 text-xs leading-5 text-muted">
                {fifoTax.daysUntilNextTaxFree != null
                  ? `最早一批未满 1 年的股票再拿 ${fifoTax.daysUntilNextTaxFree} 天即可免交红利税。`
                  : "当前全部持仓均已满 1 年，卖出不会补扣红利税。"}
              </p>
            </>
          )}
        </section>
      ) : null}

      {/* 2x2 Bento Grid Secondary Workspace (Replaces 6-row WeChat-style list) */}
      <section className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Link
          href={`/portfolio/${p.code}/transactions`}
          className="group flex items-start gap-3.5 rounded-xl border border-line bg-surface p-4 transition hover:border-jade"
        >
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-paper text-ink group-hover:bg-jade-soft group-hover:text-jade-deep">
            <IconTrades />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium">买卖记录</p>
              <span className="tnum text-xs text-muted">共 {tradeCount} 笔 ›</span>
            </div>
            <p className="mt-1 text-xs text-muted">
              查看或修改买入、卖出、送股与分红复投
            </p>
          </div>
        </Link>

        <Link
          href={`/portfolio/${p.code}/dividends`}
          className="group flex items-start gap-3.5 rounded-xl border border-line bg-surface p-4 transition hover:border-jade"
        >
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-amber-soft/50 text-amber">
            <IconDividend />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium">到账分红</p>
              <span className="tnum text-xs font-medium text-amber">
                {received == null ? "查看" : displayMoney(String(received))} ›
              </span>
            </div>
            <p className="mt-1 text-xs text-muted">
              派息日自动登记，也可手动增改实收金额
            </p>
          </div>
        </Link>

        <Link
          href={`/portfolio/${p.code}/dividends/backfill`}
          className="group flex items-start gap-3.5 rounded-xl border border-line bg-surface p-4 transition hover:border-jade"
        >
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-jade-soft text-jade-deep">
            <IconBackfill />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium">历史分红补录</p>
              <span className="text-xs text-jade-deep">一键查漏 ›</span>
            </div>
            <p className="mt-1 text-xs text-muted">
              按买卖记录自动找出近 5 年漏记的分红
            </p>
          </div>
        </Link>

        <Link
          href={`/portfolio/${p.code}/dividends/archive`}
          className="group flex items-start gap-3.5 rounded-xl border border-line bg-surface p-4 transition hover:border-jade"
        >
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-paper text-ink group-hover:bg-jade-soft group-hover:text-jade-deep">
            <IconResearch />
          </div>
          <div className="min-w-0 flex-1">
            <div className="flex items-center justify-between">
              <p className="text-sm font-medium">历年分红与定投试算</p>
              <span className="text-xs text-muted">查看 ›</span>
            </div>
            <p className="mt-1 text-xs text-muted">
              看连续分红记录，算过去定投 N 年能赚多少
            </p>
          </div>
        </Link>
      </section>

      <section className={card}>
        <PortfolioPositionEvidence position={p} />
      </section>

      <p className="text-center text-xs leading-6 text-muted">
        记账起点：{p.known_since}
        {p.estimated ? " · 含估算手续费" : ""} · 行情每 5 分钟自动刷新
      </p>

      {p.reference != null ? (
        <p className="text-xs text-muted">
          原始未知口径参考总额 {amount(p.reference)} 元，不作为盈亏依据。
        </p>
      ) : null}

      <PortfolioCostBasisDialog
        open={costHelpOpen}
        onClose={() => setCostHelpOpen(false)}
      />
      <PortfolioMetricHelpDialog
        topic={metricHelp}
        onClose={() => setMetricHelp(null)}
      />
    </div>
  );
}
