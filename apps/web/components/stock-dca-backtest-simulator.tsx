"use client";

import { useState } from "react";

import {
  runStockDcaBacktest,
  type StockDcaBacktestResult,
} from "@/lib/stocks";

const YEAR_OPTIONS = [5, 10, 15] as const;

function formatCny(val: number): string {
  return new Intl.NumberFormat("zh-CN", {
    style: "currency",
    currency: "CNY",
    maximumFractionDigits: 0,
  }).format(val);
}

export function StockDcaBacktestSimulator({
  code,
  stockName,
}: {
  code: string;
  stockName: string;
}) {
  const [years, setYears] = useState<number>(10);
  const [annualAmount, setAnnualAmount] = useState<number>(60000);
  const [dripRatio, setDripRatio] = useState<number>(100);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<StockDcaBacktestResult | null>(null);

  async function handleRun() {
    setLoading(true);
    setError("");
    try {
      const data = await runStockDcaBacktest(code, {
        years,
        annual_amount: annualAmount,
        drip_ratio: dripRatio,
      });
      setResult(data);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "定投回测暂时不可用，请稍后重试",
      );
    } finally {
      setLoading(false);
    }
  }

  // Inline SVG chart coordinates
  const chartSvg = (() => {
    if (!result || result.series.length < 2) return null;
    const pts = result.series;
    const width = 560;
    const height = 180;
    const padX = 10;
    const padY = 14;
    const maxVal = Math.max(
      1,
      ...pts.map((p) => Math.max(p.total_value, p.total_invested)),
    );
    const toX = (i: number) =>
      padX + (i / (pts.length - 1)) * (width - padX * 2);
    const toY = (v: number) =>
      height - padY - (v / maxVal) * (height - padY * 2);

    const wealthPath = pts
      .map((p, i) => `${i === 0 ? "M" : "L"}${toX(i).toFixed(1)},${toY(p.total_value).toFixed(1)}`)
      .join(" ");
    const wealthArea = `${wealthPath} L${toX(pts.length - 1).toFixed(1)},${(height - padY).toFixed(1)} L${padX},${(height - padY).toFixed(1)} Z`;
    const investedPath = pts
      .map((p, i) => `${i === 0 ? "M" : "L"}${toX(i).toFixed(1)},${toY(p.total_invested).toFixed(1)}`)
      .join(" ");

    return (
      <div className="mt-4 rounded-xl bg-paper p-3.5">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
          <span>资产滚雪球曲线（{result.start_date} 至 {result.end_date}）</span>
          <span className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-2 w-2 rounded-full bg-amber" />
              期末总资产
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="inline-block h-0.5 w-3 bg-muted" />
              累计投入本金
            </span>
          </span>
        </div>
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="h-40 w-full overflow-visible"
          role="img"
          aria-label={`${stockName}定投回测曲线`}
        >
          <path d={wealthArea} fill="rgba(217, 119, 6, 0.14)" />
          <path
            d={investedPath}
            fill="none"
            stroke="currentColor"
            strokeOpacity="0.4"
            strokeWidth="2"
            strokeDasharray="5 4"
          />
          <path
            d={wealthPath}
            fill="none"
            stroke="#d97706"
            strokeWidth="2.5"
            strokeLinecap="round"
          />
        </svg>
      </div>
    );
  })();

  return (
    <section className="card space-y-5 p-5">
      <div>
        <h2 className="flex items-center gap-2 font-medium">
          <svg viewBox="0 0 20 20" fill="none" className="h-5 w-5 text-jade-deep" aria-hidden="true">
            <path
              d="M3 15.5h14M4.5 13l3.5-3.5 2.8 2.2 4.7-5.2"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          <span>历史定投试算</span>
        </h2>
        <p className="mt-1 text-xs text-muted">
          按 {stockName} 真实历史股价与历年分红，算算过去每月坚持定投能攒多少股、赚多少钱
        </p>
      </div>

      {/* Years Selector (Screenshot 9) */}
      <div className="space-y-2">
        <p className="text-xs text-muted">回测年限</p>
        <div className="grid grid-cols-3 gap-2.5 text-sm">
          {YEAR_OPTIONS.map((yr) => (
            <button
              key={yr}
              type="button"
              onClick={() => setYears(yr)}
              className={`rounded-xl py-2.5 font-medium transition ${
                years === yr
                  ? "bg-amber text-white shadow-sm"
                  : "bg-paper text-ink-soft hover:bg-amber-soft/40"
              }`}
            >
              {yr}年
            </button>
          ))}
        </div>
      </div>

      {/* Annual Investment Slider (Screenshot 9) */}
      <div className="space-y-2">
        <div className="flex items-baseline justify-between text-sm">
          <span className="text-xs text-muted">
            每年定投金额（折合每月 ¥{Math.round(annualAmount / 12).toLocaleString("zh-CN")}）
          </span>
          <strong className="tnum text-base font-semibold text-amber">
            ¥{annualAmount.toLocaleString("zh-CN")}
          </strong>
        </div>
        <input
          type="range"
          min={12000}
          max={240000}
          step={6000}
          value={annualAmount}
          onChange={(e) => setAnnualAmount(Number(e.target.value))}
          aria-label="每年定投金额"
          className="w-full accent-amber"
        />
      </div>

      {/* DRIP Ratio Slider (Screenshot 9) */}
      <div className="space-y-2">
        <div className="flex items-baseline justify-between text-sm">
          <span className="text-xs text-muted">分红再投比例（DRIP 复投买股）</span>
          <strong className="tnum text-base font-semibold text-amber">
            {dripRatio}%
          </strong>
        </div>
        <input
          type="range"
          min={0}
          max={100}
          step={10}
          value={dripRatio}
          onChange={(e) => setDripRatio(Number(e.target.value))}
          aria-label="分红再投比例"
          className="w-full accent-amber"
        />
      </div>

      <button
        type="button"
        disabled={loading}
        onClick={() => void handleRun()}
        className="w-full rounded-xl bg-ink py-3.5 text-sm font-medium text-paper hover:opacity-95 disabled:opacity-50"
      >
        {loading ? "正在按真实历史行情与派息回测…" : "开始回测"}
      </button>

      {error ? (
        <p role="alert" className="rounded-xl bg-loss/10 p-3 text-xs text-loss">
          {error}
        </p>
      ) : null}

      {result ? (
        <div className="space-y-4 border-t border-line/60 pt-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-xl bg-paper p-3.5">
              <p className="text-xs text-muted">期末总资产</p>
              <p className="tnum mt-1 text-lg font-semibold text-amber">
                {formatCny(result.final_total_value)}
              </p>
              <p className="tnum mt-0.5 text-[11px] text-muted">
                累计投入 {formatCny(result.total_invested)}
              </p>
            </div>

            <div className="rounded-xl bg-paper p-3.5">
              <p className="text-xs text-muted">累计总收益</p>
              <p
                className={`tnum mt-1 text-lg font-semibold ${
                  result.total_return_amount >= 0 ? "text-jade-deep" : "text-loss"
                }`}
              >
                {result.total_return_amount >= 0 ? "+" : ""}
                {result.total_return_pct.toFixed(2)}%
              </p>
              <p className="tnum mt-0.5 text-[11px] text-muted">
                {result.annualized_irr_pct != null
                  ? `资金年化(IRR) ${result.annualized_irr_pct >= 0 ? "+" : ""}${result.annualized_irr_pct.toFixed(2)}%`
                  : `${formatCny(result.total_return_amount)}`}
              </p>
            </div>

            <div className="rounded-xl bg-paper p-3.5">
              <p className="text-xs text-muted">期末累计攒股</p>
              <p className="tnum mt-1 text-lg font-semibold">
                {result.final_shares.toLocaleString("zh-CN")} 股
              </p>
              <p className="tnum mt-0.5 text-[11px] text-jade-deep">
                其中分红复投 +{result.drip_shares.toLocaleString("zh-CN")} 股
              </p>
            </div>

            <div className="rounded-xl bg-paper p-3.5">
              <p className="text-xs text-muted">累计获得分红</p>
              <p className="tnum mt-1 text-lg font-semibold text-amber">
                {formatCny(result.total_dividends)}
              </p>
              <p className="tnum mt-0.5 text-[11px] text-muted">
                历经 {result.dividend_events_hit} 次除权派息
              </p>
            </div>
          </div>

          {result.drip_ratio > 0 && result.extra_shares_from_drip > 0 ? (
            <div className="rounded-xl border border-jade/25 bg-jade-soft/45 p-3.5 text-xs leading-6 text-jade-deep">
              <strong>分红再买多赚了多少：</strong>相比分红全拿现金不复投（0%），把{" "}
              <strong>{result.drip_ratio}% 分红继续买股</strong>让你多攒了{" "}
              <strong>{result.extra_shares_from_drip.toLocaleString("zh-CN")} 股</strong>
              {result.extra_value_from_drip >= 0
                ? `，期末总资产多出 ${formatCny(result.extra_value_from_drip)}`
                : ""}
              。
              {result.projected_annual_dividend > 0 ? (
                <>
                  {" "}
                  按近 12 个月派息测算，这笔持仓现在每年可产生被动分红约{" "}
                  <strong>{formatCny(result.projected_annual_dividend)}</strong>
                  {result.projected_yield_on_cost_pct != null
                    ? `（相对投入本金息率 ${result.projected_yield_on_cost_pct.toFixed(2)}%）`
                    : ""}
                  ！
                </>
              ) : null}
            </div>
          ) : null}

          {chartSvg}

          <p className="text-[11px] leading-5 text-muted">
            {result.coverage_note}。按每月首个交易日收盘价定投、除权除息日收盘价复投模拟（未扣交易佣金与红利税），历史回测结果仅供复利研究，不代表未来收益。
          </p>
        </div>
      ) : null}
    </section>
  );
}
