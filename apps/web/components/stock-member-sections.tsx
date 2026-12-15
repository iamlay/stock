"use client";

import { useEffect, useState } from "react";

import { getToken } from "@/lib/auth";
import {
  fetchClientStockDetail,
  fetchClientStockGrid,
  type StockFinancialReport,
  type StockGrid,
} from "@/lib/stocks";

const PERIOD_LABELS: Record<string, string> = {
  Q1: "一季报",
  H1: "中报",
  Q3: "三季报",
  FY: "年报",
};

function pct(value: number | null): string {
  return value == null ? "—" : `${value.toFixed(2)}%`;
}

function metric(value: number | null, digits = 2): string {
  return value == null ? "—" : value.toFixed(digits);
}

function yi(value: number | null): string {
  return value == null ? "—" : (value / 100_000_000).toFixed(1);
}

export function StockMemberGrid({
  code,
  price,
  dividendYieldTtm,
}: {
  code: string;
  price: number | null;
  dividendYieldTtm: number | null;
}) {
  const [grid, setGrid] = useState<StockGrid | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = getToken();
    if (!token) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    fetchClientStockGrid(code, token, controller.signal)
      .then((item) => {
        if (!controller.signal.aborted) setGrid(item);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [code]);

  return (
    <section className="card p-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-medium text-ink">股息网格</h2>
          <p className="mt-0.5 text-xs text-muted">
            按目标股息率倒推价格 · 基于近 12 个月现金分红
          </p>
        </div>
        <div className="flex gap-4 text-xs text-muted">
          <span>
            现价 <span className="tnum text-ink">{metric(price)}</span>
          </span>
          <span>
            TTM <span className="tnum text-jade-deep">{pct(dividendYieldTtm)}</span>
          </span>
        </div>
      </div>

      {loading ? (
        <p className="mt-6 text-sm text-muted">正在加载股息网格…</p>
      ) : !grid ? (
        <p className="mt-6 text-sm text-muted">
          暂无可计算网格的股息数据。需要最新价和近 12 个月现金分红。
        </p>
      ) : (
        <>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[620px] text-left text-sm">
              <thead className="border-b border-line text-xs text-muted">
                <tr>
                  <th className="py-2 font-normal">目标股息率</th>
                  <th className="py-2 text-right font-normal">目标价</th>
                  <th className="py-2 text-right font-normal">距现价</th>
                  <th className="py-2 text-right font-normal">对应年现金</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {grid.grid_targets.map((target) => (
                  <tr key={target.target_yield}>
                    <td className="tnum py-3 text-ink">{target.target_yield}%</td>
                    <td
                      className={`tnum py-3 text-right ${
                        price != null && target.target_price <= price
                          ? "text-jade-deep"
                          : "text-ink"
                      }`}
                    >
                      {target.target_price.toFixed(2)}
                    </td>
                    <td
                      className={`tnum py-3 text-right text-xs ${
                        target.distance_pct <= 0 ? "text-jade" : "text-muted"
                      }`}
                    >
                      {target.distance_pct > 0 ? "+" : ""}
                      {target.distance_pct.toFixed(1)}%
                    </td>
                    <td className="tnum py-3 text-right text-xs text-muted">
                      {grid.annual_cash.toFixed(3)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-4 text-xs leading-6 text-muted">
            目标价 = 近 12 个月每股现金分红 ÷ 目标股息率。当前股息率已达到的档位用绿色标记。
            分红下降、特别分红或股价变化都会让目标价失真，不构成投资建议。
          </p>
        </>
      )}
    </section>
  );
}

export function StockMemberFinancials({ code }: { code: string }) {
  const [financials, setFinancials] = useState<StockFinancialReport[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = getToken();
    if (!token) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    fetchClientStockDetail(code, token, controller.signal)
      .then((detail) => {
        if (!controller.signal.aborted && detail) {
          setFinancials(detail.financials);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [code]);

  return (
    <section className="card p-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-medium text-ink">财务概览</h2>
          <p className="mt-0.5 text-xs text-muted">
            归母净利润与同比 · 单位亿元 · 公开财报
          </p>
        </div>
        <span className="text-xs text-muted">
          {loading ? "加载中…" : `${financials.length} 期`}
        </span>
      </div>

      {loading ? (
        <p className="mt-6 text-sm text-muted">正在加载财务数据…</p>
      ) : financials.length === 0 ? (
        <p className="mt-6 text-sm text-muted">
          暂无财务数据。需要在 API 环境执行 `stock-financials`。
        </p>
      ) : (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[1250px] text-left text-sm">
            <thead className="border-b border-line text-xs text-muted">
              <tr>
                <th className="py-2 font-normal">报告期</th>
                <th className="py-2 font-normal">类型</th>
                <th className="py-2 text-right font-normal">营收</th>
                <th className="py-2 text-right font-normal">营收同比</th>
                <th className="py-2 text-right font-normal">归母净利</th>
                <th className="py-2 text-right font-normal">净利同比</th>
                <th className="py-2 text-right font-normal">ROE</th>
                <th className="py-2 text-right font-normal">毛利率</th>
                <th className="py-2 text-right font-normal">净利率</th>
                <th className="py-2 text-right font-normal">ROA</th>
                <th className="py-2 text-right font-normal">资产负债率</th>
                <th className="py-2 text-right font-normal">总资产</th>
                <th className="py-2 text-right font-normal">经营现金流</th>
                <th className="py-2 text-right font-normal">披露日</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {financials.map((item) => (
                <tr key={item.report_date}>
                  <td className="tnum py-3 text-xs text-muted">
                    {item.report_date}
                  </td>
                  <td className="py-3 text-xs text-ink-soft">
                    {PERIOD_LABELS[item.period] ?? item.period}
                    {item.period === "FY" ? (
                      <span className="ml-2 rounded-sm bg-jade-soft px-1.5 py-0.5 text-[10px] text-jade-deep">
                        年度
                      </span>
                    ) : null}
                  </td>
                  <td className="tnum py-3 text-right text-ink-soft">
                    {yi(item.revenue)}
                  </td>
                  <td
                    className={`tnum py-3 text-right text-xs ${
                      item.revenue_yoy == null
                        ? "text-muted"
                        : item.revenue_yoy >= 0
                          ? "text-loss"
                          : "text-jade"
                    }`}
                  >
                    {item.revenue_yoy == null
                      ? "—"
                      : `${item.revenue_yoy > 0 ? "+" : ""}${item.revenue_yoy.toFixed(1)}%`}
                  </td>
                  <td className="tnum py-3 text-right text-ink">
                    {yi(item.net_profit)}
                  </td>
                  <td
                    className={`tnum py-3 text-right text-xs ${
                      item.net_profit_yoy == null
                        ? "text-muted"
                        : item.net_profit_yoy >= 0
                          ? "text-loss"
                          : "text-jade"
                    }`}
                  >
                    {item.net_profit_yoy == null
                      ? "—"
                      : `${item.net_profit_yoy > 0 ? "+" : ""}${item.net_profit_yoy.toFixed(1)}%`}
                  </td>
                  <td className="tnum py-3 text-right text-xs text-ink-soft">
                    {item.roe == null ? "—" : `${item.roe.toFixed(1)}%`}
                  </td>
                  <td className="tnum py-3 text-right text-xs text-ink-soft">
                    {item.gross_margin == null
                      ? "—"
                      : `${item.gross_margin.toFixed(1)}%`}
                  </td>
                  <td className="tnum py-3 text-right text-xs text-ink-soft">
                    {item.net_margin == null
                      ? "—"
                      : `${item.net_margin.toFixed(1)}%`}
                  </td>
                  <td className="tnum py-3 text-right text-xs text-ink-soft">
                    {item.roa == null ? "—" : `${item.roa.toFixed(1)}%`}
                  </td>
                  <td className="tnum py-3 text-right text-xs text-ink-soft">
                    {item.debt_asset_ratio == null
                      ? "—"
                      : `${item.debt_asset_ratio.toFixed(1)}%`}
                  </td>
                  <td className="tnum py-3 text-right text-xs text-ink-soft">
                    {yi(item.total_assets)}
                  </td>
                  <td className="tnum py-3 text-right text-xs text-ink-soft">
                    {yi(item.operating_cash_flow)}
                  </td>
                  <td className="tnum py-3 text-right text-xs text-muted">
                    {item.disclosure_date ?? "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
