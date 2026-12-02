"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { EquityCurve } from "@/components/equity-curve";
import { UpgradePrompt } from "@/components/upgrade-prompt";
import type { BacktestResult } from "@/lib/api";
import {
  fetchHistory,
  fetchHistoryDetail,
  type HistoryItem,
  type Me,
} from "@/lib/auth";
import { getStrategy } from "@/lib/mock";

export function BacktestHistoryPanel({
  profile,
  returnPath = "/strategies/history",
  id,
}: {
  profile: Me;
  returnPath?: string;
  id?: string;
}) {
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [detail, setDetail] = useState<BacktestResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canView = Boolean(profile.entitlements?.capabilities.history);

  useEffect(() => {
    let live = true;
    if (!canView) {
      setHistory([]);
      setDetail(null);
      return;
    }
    setLoading(true);
    setError(null);
    fetchHistory()
      .then((items) => {
        if (live) setHistory(items);
      })
      .catch(() => {
        if (live) setError("回测历史暂不可用，请稍后重试。");
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [canView]);

  async function onView(runId: number) {
    setError(null);
    try {
      setDetail(await fetchHistoryDetail(runId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    }
  }

  return (
    <div className="space-y-4">
      <section id={id} className="card scroll-mt-24 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-medium text-ink">回测历史</h2>
            <p className="mt-1 text-xs text-muted">
              {canView ? "最近 50 次保存的结果" : "开通会员后可查看已保存的回测"}
            </p>
          </div>
          <Link
            href="/strategies"
            className="text-xs text-jade-deep hover:underline"
          >
            去策略实验室 →
          </Link>
        </div>

        {!canView ? (
          <UpgradePrompt scene="history" profile={profile} returnPath={returnPath} />
        ) : null}

        {error ? <p className="mt-3 text-xs text-loss">{error}</p> : null}

        {canView ? (
          loading ? (
            <p className="mt-4 text-sm text-muted">正在加载回测记录…</p>
          ) : history.length > 0 ? (
            <div className="mt-4 overflow-x-auto">
              <table className="w-full min-w-[520px] text-sm">
                <thead>
                  <tr className="border-b border-line text-left text-xs text-muted">
                    <th className="py-2 font-medium">时间</th>
                    <th className="py-2 font-medium">标的</th>
                    <th className="py-2 font-medium">策略</th>
                    <th className="py-2 text-right font-medium">累计收益</th>
                    <th className="py-2 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((item) => (
                    <tr key={item.id} className="border-b border-line/60">
                      <td className="py-2 text-ink-soft">
                        {item.created_at.slice(0, 16).replace("T", " ")}
                      </td>
                      <td className="tnum py-2">{item.code}</td>
                      <td className="py-2">
                        {getStrategy(item.strategy)?.name ?? item.strategy}
                      </td>
                      <td
                        className={`tnum py-2 text-right ${
                          item.total_return >= 0 ? "text-loss" : "text-jade"
                        }`}
                      >
                        {item.total_return > 0 ? "+" : ""}
                        {item.total_return}%
                      </td>
                      <td className="py-2 text-right">
                        <button
                          type="button"
                          onClick={() => onView(item.id)}
                          className="text-xs text-jade-deep hover:underline"
                        >
                          查看
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="mt-4 text-sm text-muted">
              还没有保存的回测，去策略实验室跑一次吧。
            </p>
          )
        ) : null}
      </section>

      {detail ? (
        <section className="card p-5">
          <div className="flex items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-medium text-ink">
                历史快照 · {getStrategy(detail.strategy)?.name ?? detail.strategy}
              </h3>
              <p className="mt-1 text-xs text-muted">
                {detail.code} · {detail.start} → {detail.end}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setDetail(null)}
              className="text-xs text-muted hover:text-ink"
            >
              收起
            </button>
          </div>

          <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[
              ["累计收益", `${detail.metrics.total_return}%`],
              ["最大回撤", `${detail.metrics.max_drawdown}%`],
              ["夏普", detail.metrics.sharpe.toFixed(2)],
              ["交易次数", String(detail.metrics.trades)],
            ].map(([label, value]) => (
              <div key={label}>
                <dt className="text-xs text-muted">{label}</dt>
                <dd className="tnum mt-1 text-sm font-medium text-ink">{value}</dd>
              </div>
            ))}
          </dl>

          <div className="mt-4">
            <EquityCurve
              id={`history-${detail.run_id ?? "run"}`}
              points={detail.equity.map((point) => point.equity)}
              benchmark={detail.equity.map((point) => point.benchmark)}
              height={200}
            />
          </div>
        </section>
      ) : null}
    </div>
  );
}
