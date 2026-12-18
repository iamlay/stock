"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { getToken } from "@/lib/auth";
import {
  portfolioRequest,
  type PortfolioAccount,
  type PortfolioList,
} from "@/lib/portfolio";
import { displayNumber } from "@/lib/portfolio-display";
import {
  commitDividendBackfillWithFallback,
  fetchDividendBackfillWithFallback,
} from "@/lib/portfolio-xiji-fallback";

type BackfillItem = {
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

type BackfillPreview = {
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
  items: BackfillItem[];
};

type EditableRow = {
  selected: boolean;
  quantity: string;
  netAmount: string;
  receivedDate: string;
};

export function PortfolioDividendBackfill({ code }: { code: string }) {
  const [account, setAccount] = useState<PortfolioAccount | null>(null);
  const [name, setName] = useState(code);
  const [years, setYears] = useState(5);
  const [started, setStarted] = useState(false);
  const [preview, setPreview] = useState<BackfillPreview | null>(null);
  const [edits, setEdits] = useState<Record<string, EditableRow>>({});
  const [loadingAccount, setLoadingAccount] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [commitResult, setCommitResult] = useState<{
    count: number;
    totalNet: string;
  } | null>(null);

  const loadAccount = useCallback(async () => {
    setLoadingAccount(true);
    setError("");
    if (!getToken()) {
      window.location.href = `/login?next=/portfolio/${code}/dividends/backfill`;
      return;
    }
    try {
      const accounts = await portfolioRequest<PortfolioList>("/accounts");
      const first = accounts.items[0] ?? null;
      setAccount(first);
      if (first) {
        const holdings = await portfolioRequest<{
          positions: { code: string; name: string }[];
        }>(`/accounts/${first.id}/holdings`);
        const found = holdings.positions.find((p) => p.code === code);
        if (found) setName(found.name);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载账户失败");
    } finally {
      setLoadingAccount(false);
    }
  }, [code]);

  useEffect(() => {
    void loadAccount();
  }, [loadAccount]);

  async function runScan(targetYears = years) {
    if (!account) return;
    setScanning(true);
    setError("");
    setCommitResult(null);
    try {
      const res = await fetchDividendBackfillWithFallback(
        account.id,
        code,
        targetYears,
      );
      setPreview(res);
      setName(res.name);
      setStarted(true);
      const nextEdits: Record<string, EditableRow> = {};
      for (const item of res.items) {
        nextEdits[item.event_id] = {
          selected: item.status === "missing",
          quantity: item.suggested_quantity ?? "",
          netAmount: item.net_amount ?? "",
          receivedDate: item.payment_date,
        };
      }
      setEdits(nextEdits);
    } catch (err) {
      setError(err instanceof Error ? err.message : "历史分红回溯核对失败");
    } finally {
      setScanning(false);
    }
  }

  function updateQuantity(item: BackfillItem, qtyStr: string) {
    const cleaned = qtyStr.replace(/[^\d]/g, "");
    const qtyNum = Number(cleaned);
    const dps = Number(item.cash_per_share);
    const computedNet =
      cleaned && Number.isFinite(qtyNum) && qtyNum > 0 && Number.isFinite(dps)
        ? (qtyNum * dps).toFixed(2)
        : "";
    setEdits((prev) => {
      const cur = prev[item.event_id] ?? {
        selected: false,
        quantity: "",
        netAmount: "",
        receivedDate: item.payment_date,
      };
      return {
        ...prev,
        [item.event_id]: {
          ...cur,
          quantity: cleaned,
          netAmount: computedNet,
          selected: qtyNum > 0 ? true : cur.selected,
        },
      };
    });
  }

  const selectedItems = (preview?.items ?? []).filter((item) => {
    if (item.status === "recorded") return false;
    const row = edits[item.event_id];
    return (
      row?.selected &&
      Number(row.quantity) > 0 &&
      Number(row.netAmount) > 0
    );
  });

  const selectedTotalNet = selectedItems.reduce(
    (sum, item) => sum + Number(edits[item.event_id]?.netAmount || 0),
    0,
  );

  async function handleCommit() {
    if (!account || selectedItems.length === 0 || submitting) return;
    setSubmitting(true);
    setError("");
    try {
      const accounts = await portfolioRequest<PortfolioList>("/accounts");
      const latestAcc =
        accounts.items.find((a) => a.id === account.id) ?? account;

      const payloadItems = selectedItems.map((item) => {
        const row = edits[item.event_id];
        return {
          event_id: item.event_id,
          received_date: row.receivedDate,
          quantity: row.quantity,
          cash_per_share: item.cash_per_share,
          net_amount: Number(row.netAmount).toFixed(2),
          note: `历史分红回溯补录（${item.report_date ?? item.ex_date}）`,
        };
      });

      const res = await commitDividendBackfillWithFallback(
        account.id,
        code,
        latestAcc.version,
        payloadItems,
      );
      setAccount({ ...latestAcc, version: res.account_version });
      setCommitResult({
        count: res.created_count,
        totalNet: res.total_net_amount,
      });
      await runScan(years);
    } catch (err) {
      setError(err instanceof Error ? err.message : "批量补录失败，请核对金额后重试");
    } finally {
      setSubmitting(false);
    }
  }

  if (loadingAccount) {
    return <p className="py-20 text-center text-sm text-muted">正在读取持仓账本…</p>;
  }

  if (!account) {
    return (
      <div className="card p-8 text-center">
        <p className="text-sm">尚未创建私人收息账本</p>
        <Link href="/portfolio" className="mt-3 inline-block text-sm text-jade-deep">
          去创建持仓 →
        </Link>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <Link
        href={`/portfolio/${code}`}
        className="inline-block text-sm text-jade-deep hover:underline"
      >
        ← 返回持仓详情
      </Link>

      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-serif text-2xl font-semibold">历史分红补录</h1>
          <p className="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
            <span className="rounded bg-jade-soft px-2 py-0.5 font-medium text-jade-deep">
              A股
            </span>
            <span className="tnum font-medium text-ink-soft">
              {code} {name}
            </span>
            <span className="rounded bg-paper px-2 py-0.5 text-ink-soft">
              近 {years} 年
            </span>
          </p>
        </div>

        <div className="flex gap-1.5 rounded-xl bg-surface p-1 text-xs">
          {[3, 5, 10].map((yr) => (
            <button
              key={yr}
              type="button"
              onClick={() => {
                setYears(yr);
                if (started) void runScan(yr);
              }}
              className={`rounded-lg px-3 py-1.5 font-medium ${
                years === yr
                  ? "bg-ink text-paper"
                  : "text-muted hover:text-ink"
              }`}
            >
              近{yr}年
            </button>
          ))}
        </div>
      </header>

      <div className="rounded-xl border-l-4 border-jade bg-jade-soft/45 p-4 text-xs leading-6 text-jade-deep">
        系统会根据你的<strong>买卖记录</strong>自动算出每次分红除权前你持有多少股，找出近{" "}
        {years} 年<strong>漏记的分红</strong>，核对金额后可一键批量补录。
      </div>

      {error ? (
        <p role="alert" className="rounded-xl border border-loss/30 bg-loss/5 p-3 text-sm text-loss">
          {error}
        </p>
      ) : null}

      {commitResult ? (
        <div className="rounded-2xl border border-jade/30 bg-jade-soft/60 p-4 text-sm text-jade-deep">
          <p className="font-semibold">
            ✓ 已成功补录 {commitResult.count} 笔历史分红，合计到账 ¥{commitResult.totalNet}！
          </p>
          <p className="mt-1 text-xs">
            累计已获分红、分红回本进度及分红摊薄成本已自动同步更新。
          </p>
          <div className="mt-3 flex gap-4 text-xs font-medium">
            <Link href={`/portfolio/${code}`} className="underline">
              查看最新持仓详情 →
            </Link>
            <Link href={`/portfolio/${code}/dividends`} className="underline">
              查看分红记录列表 →
            </Link>
          </div>
        </div>
      ) : null}

      {!started ? (
        <section className="rounded-xl border border-line bg-surface px-6 py-12 text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-jade-soft text-jade-deep">
            <svg viewBox="0 0 20 20" fill="none" className="h-6 w-6" aria-hidden="true">
              <path
                d="M3.5 10a6.5 6.5 0 1 0 1.9-4.6M3.5 3.5v2.8h2.8M10 6.5v3.8l2.5 1.5"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </div>
          <h2 className="mt-4 text-lg font-semibold">
            查找 {code} 近 {years} 年漏记的分红
          </h2>
          <p className="mx-auto mt-2 max-w-sm text-xs leading-6 text-muted">
            逐次比对除权日的持股数与已登记的分红记录，自动列出遗漏项。
          </p>
          <button
            type="button"
            disabled={scanning || account.is_archived}
            onClick={() => void runScan(years)}
            className="mt-6 rounded-xl bg-ink px-8 py-3 text-sm font-medium text-paper disabled:opacity-50"
          >
            {scanning ? "正在查找漏记分红…" : "开始查找漏记分红"}
          </button>
        </section>
      ) : preview ? (
        <div className="space-y-4">
          <section className="grid grid-cols-3 gap-3 rounded-2xl border border-line/60 bg-surface p-4 text-center text-xs">
            <div>
              <p className="text-muted">自动检出漏记</p>
              <p className="tnum mt-1 text-lg font-semibold text-amber">
                {preview.missing_count} 笔
              </p>
            </div>
            <div>
              <p className="text-muted">早于记账起点</p>
              <p className="tnum mt-1 text-lg font-semibold text-ink">
                {preview.before_history_count} 笔
              </p>
            </div>
            <div>
              <p className="text-muted">账本已记录</p>
              <p className="tnum mt-1 text-lg font-semibold text-jade-deep">
                {preview.recorded_count} 笔
              </p>
            </div>
          </section>

          {preview.items.length === 0 ? (
            <div className="rounded-2xl border border-line/60 bg-surface p-10 text-center text-sm text-muted">
              近 {years} 年内该标的暂无已实施的现金分红记录。
            </div>
          ) : (
            <div className="space-y-3">
              {preview.items.map((item) => {
                const row = edits[item.event_id];
                const isRecorded = item.status === "recorded";
                return (
                  <div
                    key={item.event_id}
                    className={`rounded-2xl border p-4 transition ${
                      isRecorded
                        ? "border-line/40 bg-surface/60 opacity-75"
                        : row?.selected
                          ? "border-amber/60 bg-surface shadow-sm"
                          : "border-line/60 bg-surface"
                    }`}
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <label className="flex items-start gap-2.5">
                        {!isRecorded ? (
                          <input
                            type="checkbox"
                            checked={Boolean(row?.selected)}
                            onChange={(e) =>
                              setEdits((prev) => ({
                                ...prev,
                                [item.event_id]: {
                                  ...(prev[item.event_id] ?? {
                                    quantity: "",
                                    netAmount: "",
                                    receivedDate: item.payment_date,
                                  }),
                                  selected: e.target.checked,
                                },
                              }))
                            }
                            className="mt-1 h-4 w-4 rounded border-line"
                          />
                        ) : null}
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="tnum text-sm font-semibold">
                              除权日 {item.ex_date}
                            </span>
                            {item.status === "missing" ? (
                              <span className="rounded-full bg-amber-soft px-2 py-0.5 text-[11px] font-medium text-amber">
                                遗漏待补录
                              </span>
                            ) : item.status === "before_history" ? (
                              <span className="rounded-full bg-paper px-2 py-0.5 text-[11px] text-muted">
                                早于记账起点 ({preview.known_since})
                              </span>
                            ) : item.status === "recorded" ? (
                              <span className="rounded-full bg-jade-soft px-2 py-0.5 text-[11px] font-medium text-jade-deep">
                                已记录 ¥{item.existing_net_amount}
                              </span>
                            ) : (
                              <span className="rounded-full bg-paper px-2 py-0.5 text-[11px] text-muted">
                                当时未持仓
                              </span>
                            )}
                          </div>
                          <p className="tnum mt-1 text-xs text-muted">
                            每股派息 ¥{displayNumber(item.cash_per_share, 4)}
                            {item.plan ? ` · ${item.plan}` : ""}
                            {item.report_date ? `（报告期 ${item.report_date}）` : ""}
                          </p>
                          {item.has_bonus_shares ? (
                            <p className="mt-1 text-[11px] text-amber">
                              提示：该次分配含送转股，请核对除权前实际持股数。
                            </p>
                          ) : null}
                        </div>
                      </label>
                    </div>

                    {!isRecorded ? (
                      <div className="mt-3 grid grid-cols-1 gap-2.5 border-t border-line/40 pt-3 text-xs sm:grid-cols-3">
                        <label className="space-y-1">
                          <span className="text-muted">当时持股数量（股）</span>
                          <input
                            type="text"
                            inputMode="numeric"
                            value={row?.quantity ?? ""}
                            onChange={(e) =>
                              updateQuantity(item, e.target.value)
                            }
                            placeholder={
                              item.status === "before_history"
                                ? "填入当时持股数"
                                : "0"
                            }
                            className="tnum w-full rounded-lg border border-line bg-paper px-2.5 py-1.5 text-sm outline-none focus:border-jade"
                          />
                        </label>
                        <label className="space-y-1">
                          <span className="text-muted">实际到账净额（¥）</span>
                          <input
                            type="text"
                            inputMode="decimal"
                            value={row?.netAmount ?? ""}
                            onChange={(e) =>
                              setEdits((prev) => ({
                                ...prev,
                                [item.event_id]: {
                                  ...(prev[item.event_id] ?? {
                                    selected: true,
                                    quantity: "",
                                    receivedDate: item.payment_date,
                                  }),
                                  netAmount: e.target.value,
                                },
                              }))
                            }
                            placeholder="0.00"
                            className="tnum w-full rounded-lg border border-line bg-paper px-2.5 py-1.5 text-sm font-medium text-amber outline-none focus:border-jade"
                          />
                        </label>
                        <label className="space-y-1">
                          <span className="text-muted">入账日期</span>
                          <input
                            type="date"
                            value={row?.receivedDate ?? item.payment_date}
                            onChange={(e) =>
                              setEdits((prev) => ({
                                ...prev,
                                [item.event_id]: {
                                  ...(prev[item.event_id] ?? {
                                    selected: true,
                                    quantity: "",
                                    netAmount: "",
                                  }),
                                  receivedDate: e.target.value,
                                },
                              }))
                            }
                            className="tnum w-full rounded-lg border border-line bg-paper px-2.5 py-1.5 text-sm outline-none focus:border-jade"
                          />
                        </label>
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )}

          <div className="sticky bottom-0 z-10 rounded-2xl border border-line bg-surface/95 p-4 shadow-lg backdrop-blur">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="text-xs">
                <p className="text-muted">
                  已勾选 <strong>{selectedItems.length}</strong> 笔待补录分红
                </p>
                <p className="tnum mt-0.5 text-base font-semibold text-amber">
                  合计 ¥{selectedTotalNet.toFixed(2)}
                </p>
              </div>
              <button
                type="button"
                disabled={
                  selectedItems.length === 0 || submitting || account.is_archived
                }
                onClick={() => void handleCommit()}
                className="rounded-xl bg-ink px-6 py-3 text-sm font-medium text-paper disabled:opacity-45"
              >
                {submitting
                  ? "正在补录…"
                  : `一键补录（${selectedItems.length} 笔）`}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
