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
  shortBasis,
} from "@/lib/portfolio-display";
import { computeFifoDividendTaxQuota } from "@/lib/portfolio-fifo-tax";
import {
  amount,
  basisLabels,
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

const card = "min-w-0 rounded-2xl border border-line/50 bg-surface p-5 sm:p-6";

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
  const [income, setIncome] = useState<IncomeSnapshot | null>(null);
  const [costHelpOpen, setCostHelpOpen] = useState(false);
  const [metricHelp, setMetricHelp] = useState<MetricHelpTopic | null>(null);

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

  const received =
    income != null
      ? income.receipts
          .filter((row) => row.code === p.code && row.status === "active")
          .reduce((sum, row) => sum + Number(row.net_amount), 0)
      : p.dividends_received != null
        ? Number(p.dividends_received)
        : null;

  const rawSelectedCost =
    p.preferences.basis === "unknown" ? null : p.costs[p.preferences.basis];
  // When user selects 'dividend' basis on a buy cycle with 0 received dividends so far, net == dividend cost.
  const cost =
    rawSelectedCost?.per_share == null &&
    p.preferences.basis === "dividend" &&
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
    p.active_cost_yield ??
    (p.preferences.basis !== "unknown"
      ? p.cost_yields?.[p.preferences.basis]
      : null) ??
    (cost?.per_share != null &&
    Number(cost.per_share) > 0 &&
    p.forecast.annual_per_share != null
      ? String(
          (Number(p.forecast.annual_per_share) / Number(cost.per_share)) * 100,
        )
      : p.cost_yield);

  const netInvested =
    p.costs.net.total == null ? null : Number(p.costs.net.total);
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
  const paybackYears =
    remaining != null && annual != null && annual > 0
      ? remaining / annual
      : null;

  const holdingDays =
    p.holding_days ??
    Math.max(
      0,
      Math.floor(
        (Date.now() -
          new Date(`${p.holding_since ?? p.known_since}T00:00:00+08:00`).getTime()) /
          86_400_000,
      ),
    );
  const fifoTax = computeFifoDividendTaxQuota(p, entries);

  return (
    <div className="space-y-4" data-testid="position-detail">
      <header className="flex flex-wrap items-center justify-between gap-4 py-2">
        <div>
          <h1 className="text-2xl font-semibold sm:text-3xl">
            <span className="mr-2 text-lg text-muted">{p.code}</span>
            {p.name}
          </h1>
          <p className="mt-3 flex flex-wrap gap-2 text-xs text-muted">
            <span className="rounded bg-amber-soft px-2 py-1 font-medium text-amber">
              {p.instrument_type === "etf" ? "ETF" : "A股"}
            </span>
            <span className="rounded bg-surface px-2 py-1">人民币资产</span>
            {p.industry ? (
              <span className="rounded bg-surface px-2 py-1">{p.industry}</span>
            ) : null}
            <span className="px-2 py-1">
              {p.preferences.group || "未分组"}
              {closed ? " · 已清仓" : ""}
            </span>
          </p>
        </div>
        <div className="text-right text-xs text-muted">
          <p>{displayQuantity(p.quantity)} 股</p>
          <p className="mt-1">{closed ? "已清仓" : "持仓中"}</p>
        </div>
      </header>

      {/* Hero Annual Dividend Reference Card (Screenshot 1) */}
      <section className="rounded-2xl border border-amber/25 bg-gradient-to-br from-amber-soft/70 via-amber-soft/35 to-surface p-5 sm:p-7">
        <div className="flex items-center justify-between gap-3">
          <h2 className="font-medium text-amber">参考年分红</h2>
          <button
            type="button"
            className="text-xs text-ink-soft underline underline-offset-4 hover:text-amber disabled:opacity-50"
            disabled={!canWrite}
            onClick={() => onEdit("preference", p)}
          >
            觉得不准？
          </button>
        </div>
        <p
          data-testid="position-annual-reference"
          className="mt-4 break-all text-4xl font-semibold tabular-nums text-amber"
        >
          {displayMoney(p.forecast.annual_amount)}
        </p>
        <p className="mt-3 text-sm text-ink-soft">
          {p.forecast.annual_per_share == null
            ? p.forecast.reason_label || "分红参考待补齐"
            : `每股 ¥${displayNumber(p.forecast.annual_per_share, 4)} × ${displayQuantity(p.quantity)}股`}
        </p>
        <p className="mt-2 text-xs leading-6 text-muted">
          {p.forecast.status === "user_estimate"
            ? "自定义年度分红参考"
            : p.forecast.status === "historical_reference"
              ? `基于近${Number(p.forecast.window) / 12}年已收录派息年均测算`
              : p.forecast.status === "etf_index_yield_reference"
                ? "按跟踪指数最新股息率折算（ETF分红免征红利税）"
                : "可在编辑持仓中切换近1/3/5年或自定义口径"}
          ，不代表未来实际到账。
        </p>
      </section>

      {/* Current Market Value Card */}
      <section
        className={`${card} flex flex-wrap items-center justify-between gap-3`}
      >
        <div>
          <h2 className="text-sm text-muted">当前市值</h2>
          <p
            data-testid="position-market-value"
            className="mt-2 break-all text-3xl font-semibold tabular-nums"
          >
            {displayMoney(p.market_value)}
          </p>
        </div>
        <div className="text-sm sm:text-right">
          <p className="text-xs text-muted">
            {p.quote
              ? `${p.quote.time_label || "报价时间"} · ${quoteTime}`
              : "暂无有效报价"}
          </p>
          <p className="tnum mt-2 font-medium">
            {p.quote
              ? `${displayMoney(p.quote.price)} × ${displayQuantity(p.quantity)}股`
              : "有有效报价后计算市值"}
          </p>
        </div>
      </section>

      {/* Holding Days Card (Screenshot 1) */}
      {!closed ? (
        <section
          className={`${card} flex items-center justify-between gap-3 py-4`}
        >
          <div className="flex items-center gap-2">
            <span aria-hidden="true" className="text-base">
              📅
            </span>
            <h2 className="text-sm text-ink-soft">持股天数</h2>
            <button
              type="button"
              onClick={() => setMetricHelp("holding_days")}
              aria-label="持股天数说明"
              className={helpBtnClass}
            >
              ?
            </button>
          </div>
          <p className="tnum text-right">
            <strong className="text-xl font-semibold">{holdingDays}</strong>
            <span className="ml-1 text-xs text-muted">天</span>
            <span className="ml-2 text-xs text-muted">
              {formatHoldingSpan(holdingDays)}
            </span>
          </p>
        </section>
      ) : null}

      {/* 2x2 Metrics Grid (Screenshot 1) */}
      <div className="grid grid-cols-2 gap-3 sm:gap-4">
        <section className={card}>
          <div className="flex items-center gap-1.5">
            <h2 className="text-sm text-muted">成本息率</h2>
            <button
              type="button"
              onClick={() => setMetricHelp("cost_yield")}
              aria-label="成本息率说明"
              className={helpBtnClass}
            >
              ?
            </button>
          </div>
          <p className="mt-3 break-all text-2xl font-semibold tabular-nums">
            {cost?.total != null && Number(cost.total) <= 0
              ? "已回本"
              : displayPercent(activeCostYield)}
          </p>
          <p className="mt-2 text-xs leading-5 text-muted">
            {cost?.total != null && Number(cost.total) <= 0
              ? "零/负成本持仓，纯享分红"
              : cost?.per_share != null
                ? `成本 ¥${displayNumber(cost.per_share, 4)}`
                : "补充对应口径成本后计算"}
          </p>
        </section>

        <section className={card}>
          <div className="flex items-center gap-1.5">
            <h2 className="text-sm text-muted">股价息率</h2>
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
            className="mt-3 break-all text-2xl font-semibold tabular-nums text-jade-deep"
          >
            {displayPercent(p.price_yield)}
          </p>
          <p className="mt-2 text-xs leading-5 text-muted">
            {p.price_yield == null
              ? p.price_yield_issues?.join("；") || "分红参考或报价待补齐"
              : p.quote
                ? `基于最新价 ${displayMoney(p.quote.price)}`
                : "年度每股分红参考 ÷ 当前报价"}
          </p>
        </section>

        <section className={card}>
          <h2 className="text-sm text-muted">持仓数量</h2>
          <p className="mt-3 break-all text-2xl font-semibold tabular-nums">
            {displayQuantity(p.quantity)}
            <span className="ml-1 text-sm font-normal text-muted">股</span>
          </p>
        </section>

        <section className={card}>
          <div className="flex items-center gap-1.5">
            <h2 className="text-sm text-muted">当前成本</h2>
            <button
              type="button"
              onClick={() => setCostHelpOpen(true)}
              aria-label="成本计算方式说明"
              className={helpBtnClass}
            >
              ?
            </button>
          </div>
          <div className="mt-3 flex flex-wrap items-baseline gap-2">
            <p className="break-all text-2xl font-semibold tabular-nums">
              {cost?.per_share == null
                ? "—"
                : `¥${displayNumber(cost.per_share, 4)}`}
            </p>
            <span className="rounded bg-jade-soft px-1.5 py-0.5 text-[11px] font-medium text-jade-deep">
              {shortBasis[p.preferences.basis]}
            </span>
          </div>
        </section>
      </div>

      {/* Cumulative Dividends Received Card */}
      <section className={`${card} flex items-center justify-between gap-3`}>
        <h2 className="text-sm text-muted">累计已获分红</h2>
        <strong className="tnum text-2xl font-semibold text-amber">
          {received == null ? "—" : displayMoney(String(received))}
        </strong>
      </section>

      {/* Dividend Payback Progress Card (Screenshot 1, 2, 3) */}
      <section className={card}>
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-1.5">
            <h2 className="font-medium">分红回本进度</h2>
            <button
              type="button"
              onClick={() => setMetricHelp("payback")}
              aria-label="分红回本进度说明"
              className={helpBtnClass}
            >
              ?
            </button>
          </div>
          <span className="tnum text-xl font-semibold text-amber">
            {payback == null ? "—" : `${payback.toFixed(2)}%`}
          </span>
        </div>
        <div className="mt-3 h-2.5 overflow-hidden rounded-full bg-line/40">
          <div
            className="h-full rounded-full bg-amber transition-all"
            style={{ width: `${payback ?? 0}%` }}
          />
        </div>
        <dl className="mt-4 space-y-2.5 text-sm">
          <div className="flex justify-between gap-3">
            <dt className="text-muted">净投入</dt>
            <dd className="tnum font-medium">
              {netInvested == null ? "—" : displayMoney(String(netInvested))}
            </dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-muted">已收回分红</dt>
            <dd className="tnum font-medium text-amber">
              {received == null ? "—" : displayMoney(String(received))}
            </dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-muted">剩余待回收</dt>
            <dd className="tnum font-medium">
              {remaining == null ? "—" : displayMoney(String(remaining))}
            </dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-muted">参考回本</dt>
            <dd className="tnum font-medium">
              {remaining === 0
                ? "已完全回本"
                : paybackYears == null
                  ? "—"
                  : `${paybackYears.toFixed(1)}年`}
            </dd>
          </div>
        </dl>
        <p className="mt-4 rounded-xl bg-amber-soft/35 px-3.5 py-2.5 text-xs text-amber">
          每一次分红，都在缩短回本的距离 🌱
        </p>
      </section>

      {/* A-Share FIFO Dividend Tax-Free Sellable Quota Card (Cross-pollinated from StockApp iOS!) */}
      {!closed ? (
        <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-1.5 text-sm font-medium">
              <span aria-hidden="true">🛡️</span>
              <span>A 股红利税免税卖出额度（FIFO 先进先出）</span>
            </h2>
            <span className="text-xs text-muted">
              {fifoTax.isEtfExempt ? "场内 ETF 免税" : "按持有批次推算"}
            </span>
          </div>
          {fifoTax.isEtfExempt ? (
            <p className="mt-3 rounded-xl bg-jade-soft/50 px-3.5 py-2.5 text-xs text-jade-deep">
              场内 ETF 现金分红及二级市场卖出均免征股息红利个人所得税（0%）。
            </p>
          ) : (
            <>
              <div className="mt-3 grid grid-cols-3 gap-2.5 text-center text-xs">
                <div className="rounded-xl bg-jade-soft/45 p-3">
                  <p className="text-muted">满1年免税 (0%)</p>
                  <p className="tnum mt-1 text-base font-semibold text-jade-deep">
                    {fifoTax.taxFreeShares} 股
                  </p>
                </div>
                <div className="rounded-xl bg-amber-soft/35 p-3">
                  <p className="text-muted">1月~1年 (10%)</p>
                  <p className="tnum mt-1 text-base font-semibold text-amber">
                    {fifoTax.tenPercentTaxShares} 股
                  </p>
                </div>
                <div className="rounded-xl bg-paper p-3">
                  <p className="text-muted">1月内 (20%)</p>
                  <p className="tnum mt-1 text-base font-semibold text-ink-soft">
                    {fifoTax.twentyPercentTaxShares} 股
                  </p>
                </div>
              </div>
              <p className="mt-2.5 text-xs leading-5 text-muted">
                {fifoTax.daysUntilNextTaxFree != null
                  ? `提示：最早一批未满 1 年持仓再持有 ${fifoTax.daysUntilNextTaxFree} 天即可转为免红利税可卖额度。`
                  : "当前全部持仓均已满 1 年，卖出无需补缴股息红利税。"}
                {fifoTax.hasSnapshotBaseline
                  ? "（含快照/调整基准，按记账日起保守估算）"
                  : ""}
              </p>
            </>
          )}
        </section>
      ) : null}

      {/* 6-Item Secondary Navigation Menu (Screenshot 2) */}
      <section className="overflow-hidden rounded-2xl border border-line/50 bg-surface">
        <div className="flex items-center justify-between gap-3 border-b border-line/50 p-5">
          <Link href={`/portfolio/${p.code}/transactions`} className="min-w-0 flex-1">
            <span className="flex items-center gap-2.5 font-medium">
              <span aria-hidden="true">📋</span>
              <span>交易明细</span>
            </span>
            <span className="mt-1 block pl-7 text-xs text-muted">
              支持记录买入、卖出、送股、分红复投等记录
            </span>
          </Link>
          <Link
            href={`/portfolio/${p.code}/transactions`}
            className="shrink-0 rounded-full bg-ink px-3.5 py-1.5 text-xs font-medium text-paper"
          >
            + 添加
          </Link>
        </div>

        <div className="flex items-center justify-between gap-3 border-b border-line/50 p-5">
          <Link href={`/portfolio/${p.code}/dividends`} className="min-w-0 flex-1">
            <span className="flex items-center gap-2.5 font-medium">
              <span aria-hidden="true">💰</span>
              <span>分红记录</span>
            </span>
            <span className="mt-1 block pl-7 text-xs text-muted">
              累计已获 {received == null ? "—" : displayMoney(String(received))}
            </span>
          </Link>
          <Link
            href={`/portfolio/${p.code}/dividends/add`}
            className="shrink-0 rounded-full bg-ink px-3.5 py-1.5 text-xs font-medium text-paper"
          >
            + 添加
          </Link>
        </div>

        <Link
          href={`/portfolio/${p.code}/dividends/backfill`}
          className="flex items-center justify-between gap-3 border-b border-line/50 p-5 hover:bg-paper/50"
        >
          <div>
            <span className="flex items-center gap-2.5 font-medium">
              <span aria-hidden="true">🕰️</span>
              <span>历史分红回溯</span>
            </span>
            <span className="mt-1 block pl-7 text-xs text-muted">
              根据交易记录回溯近五年未记录分红并一键补录
            </span>
          </div>
          <span aria-hidden="true" className="text-muted">
            ›
          </span>
        </Link>

        <button
          type="button"
          className="flex w-full items-center justify-between gap-3 border-b border-line/50 p-5 text-left hover:bg-paper/50 disabled:opacity-50"
          disabled={!canWrite}
          onClick={() => onEdit("rebase", p)}
        >
          <div>
            <span className="flex items-center gap-2.5 font-medium">
              <span aria-hidden="true">⚙️</span>
              <span>编辑持仓</span>
            </span>
            <span className="mt-1 block pl-7 text-xs text-muted">
              修改数量与{basisLabels[p.preferences.basis]}、切换分红口径或同步其他持仓
            </span>
          </div>
          <span aria-hidden="true" className="text-muted">
            ›
          </span>
        </button>

        <Link
          href={`/portfolio/${p.code}/dividends/archive`}
          className="flex items-center justify-between gap-3 border-b border-line/50 p-5 hover:bg-paper/50"
        >
          <div>
            <span className="flex items-center gap-2.5 font-medium">
              <span aria-hidden="true">📊</span>
              <span>分红档案</span>
            </span>
            <span className="mt-1 block pl-7 text-xs text-muted">
              连续分红稳定性、历史派息时间轴与定投回测模拟器
            </span>
          </div>
          <span aria-hidden="true" className="text-muted">
            ›
          </span>
        </Link>

        <button
          type="button"
          onClick={() => onDelete(p)}
          disabled={!canWrite}
          className="flex w-full items-center justify-between gap-3 p-5 text-left text-loss hover:bg-loss/5 disabled:opacity-50"
        >
          <div>
            <span className="flex items-center gap-2.5 font-medium">
              <span aria-hidden="true">🗑️</span>
              <span>删除持仓</span>
            </span>
            <span className="mt-1 block pl-7 text-xs text-muted">
              删除该股票的交易、分红和应收记录，不可恢复
            </span>
          </div>
          <span className="text-xs">删除</span>
        </button>
      </section>

      <section className={card}>
        <PortfolioPositionEvidence position={p} />
      </section>

      <p className="text-center text-xs leading-6 text-muted">
        记账起点：{p.known_since}
        {p.estimated ? " · 含估算手续费" : ""} · 每5分钟自动刷新行情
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
