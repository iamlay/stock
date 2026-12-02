"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { BacktestHistoryPanel } from "@/components/backtest-history-panel";
import { ContextLink } from "@/components/context-link";
import { fetchMe, getToken, type Me } from "@/lib/auth";

export default function StrategyHistoryPage() {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let live = true;
    if (!getToken()) {
      setLoading(false);
      return;
    }
    fetchMe()
      .then((profile) => {
        if (live) setMe(profile);
      })
      .catch(() => {
        if (live) setMe(null);
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-serif text-3xl text-ink">回测历史</h1>
          <p className="mt-1 text-sm text-muted">
            复查近期策略回测记录、净值曲线与交易次数快照
          </p>
        </div>
        <Link
          href="/strategies"
          className="rounded-sm border border-line bg-surface px-3 py-1.5 text-xs text-ink-soft hover:border-ink hover:text-ink"
        >
          返回策略实验室
        </Link>
      </div>

      {loading ? (
        <div className="card p-6 text-sm text-muted">正在加载账号与回测历史…</div>
      ) : !me ? (
        <div className="card space-y-3 p-6">
          <h2 className="text-base font-medium text-ink">登录后查看回测历史</h2>
          <p className="text-sm text-muted">
            登录后可记录每日回测配额；开通会员后自动保存最近 50 次策略参数与净值快照。
          </p>
          <div className="flex flex-wrap gap-2 pt-1">
            <ContextLink
              href="/login"
              returnPath="/strategies/history"
              className="rounded-sm bg-ink px-4 py-2 text-sm font-medium text-paper hover:bg-jade-deep"
            >
              立即登录
            </ContextLink>
            <ContextLink
              href="/pricing"
              returnPath="/strategies/history"
              className="rounded-sm border border-line bg-surface px-4 py-2 text-sm text-ink-soft hover:border-ink hover:text-ink"
            >
              了解会员权益
            </ContextLink>
          </div>
        </div>
      ) : (
        <BacktestHistoryPanel profile={me} returnPath="/strategies/history" />
      )}
    </div>
  );
}
