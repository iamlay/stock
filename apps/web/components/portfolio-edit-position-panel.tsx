"use client";

import { useEffect, useState, type FormEvent } from "react";

import { PortfolioCostBasisDialog } from "@/components/portfolio-cost-basis-dialog";
import {
  PortfolioMetricHelpDialog,
  type MetricHelpTopic,
} from "@/components/portfolio-metric-help-dialog";
import { portfolioRequest } from "@/lib/portfolio";
import { displayNumber } from "@/lib/portfolio-display";
import {
  fetchDividendReferencesWithFallback,
  syncDividendReferenceWithFallback,
} from "@/lib/portfolio-xiji-fallback";
import {
  amount,
  shanghaiToday,
  type Basis,
  type Forecast,
  type Holdings,
  type Position,
  type PositionInput,
  type Preferences,
  type Preview,
} from "@/lib/portfolio-positions";

type DividendReferencesOut = {
  code: string;
  name: string;
  quantity: string;
  windows: Record<"12" | "36" | "60", Forecast>;
};

const EDIT_BASES: { key: Exclude<Basis, "unknown">; label: string }[] = [
  { key: "dividend", label: "分红摊薄" },
  { key: "net", label: "摊薄成本" },
  { key: "weighted", label: "加权平均" },
];

const FORECAST_TABS: {
  key: Preferences["forecast"];
  label: string;
}[] = [
  { key: "12", label: "近1年" },
  { key: "36", label: "近3年" },
  { key: "60", label: "近5年" },
  { key: "custom", label: "自定义" },
];

function cleanPositiveInput(raw: string | null | undefined): string {
  if (!raw) return "";
  const num = Number(raw);
  if (!Number.isFinite(num)) return "";
  return Math.abs(num)
    .toFixed(4)
    .replace(/(\.\d*?[1-9])0+$|\.0+$/, "$1");
}

export function PortfolioEditPositionPanel({
  accountId,
  version,
  position,
  positions,
  onSaved,
  onCancel,
  onError,
}: {
  accountId: string;
  version: number;
  position: Position;
  positions: Position[];
  onSaved: (holdings: Holdings, notice?: string) => void;
  onCancel: () => void;
  onError: (err: unknown) => void;
}) {
  const initialBasis: Exclude<Basis, "unknown"> =
    position.preferences.basis === "unknown"
      ? "dividend"
      : position.preferences.basis;
  const initialPerShare = position.costs[initialBasis]?.per_share;
  const initialQty = String(Math.round(Number(position.quantity) || 0));

  const [quantity, setQuantity] = useState(initialQty);
  const [basis, setBasis] = useState<Exclude<Basis, "unknown">>(initialBasis);
  const [isNegativeCost, setIsNegativeCost] = useState(
    initialPerShare != null && Number(initialPerShare) < 0,
  );
  const [costInput, setCostInput] = useState(
    cleanPositiveInput(initialPerShare) || "0",
  );
  const [forecastWindow, setForecastWindow] = useState<Preferences["forecast"]>(
    position.preferences.forecast === "skip"
      ? "12"
      : position.preferences.forecast,
  );
  const [customDps, setCustomDps] = useState(
    position.preferences.custom ? amount(position.preferences.custom) : "",
  );
  const [group, setGroup] = useState(position.preferences.group || "");
  const [note, setNote] = useState("");
  const [detailsOpen, setDetailsOpen] = useState(true);
  const [refsData, setRefsData] = useState<DividendReferencesOut | null>(null);
  const [refsLoading, setRefsLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [syncBusy, setSyncBusy] = useState(false);
  const [syncNotice, setSyncNotice] = useState("");
  const [error, setError] = useState("");
  const [costHelpOpen, setCostHelpOpen] = useState(false);
  const [metricHelp, setMetricHelp] = useState<MetricHelpTopic | null>(null);
  const [currentVersion, setCurrentVersion] = useState(version);

  useEffect(() => {
    let active = true;
    setRefsLoading(true);
    fetchDividendReferencesWithFallback(
      accountId,
      position.code,
      position.quantity,
    )
      .then((res) => {
        if (active && res) setRefsData(res);
      })
      .catch(() => undefined)
      .finally(() => {
        if (active) setRefsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [accountId, position.code, position.quantity]);

  function handleBasisSwitch(next: Exclude<Basis, "unknown">) {
    setBasis(next);
    if (next === "weighted") {
      setIsNegativeCost(false);
    }
    const existing = position.costs[next]?.per_share;
    if (existing != null) {
      setIsNegativeCost(next !== "weighted" && Number(existing) < 0);
      setCostInput(cleanPositiveInput(existing) || "0");
    }
  }

  const signedCostString = (() => {
    const trimmed = costInput.trim().replace(/^-/, "");
    if (!trimmed) return "";
    if (isNegativeCost && basis !== "weighted" && Number(trimmed) > 0) {
      return `-${trimmed}`;
    }
    return trimmed;
  })();

  const existingSelectedPerShare = position.costs[basis]?.per_share;
  const qtyChanged = quantity.trim() !== initialQty;
  const costChanged =
    existingSelectedPerShare == null ||
    Math.abs(Number(signedCostString) - Number(existingSelectedPerShare)) >
      0.00005;
  const willCreateAdjustment = qtyChanged || costChanged;

  const activeForecastObj: Forecast | null =
    forecastWindow === "12" || forecastWindow === "36" || forecastWindow === "60"
      ? (refsData?.windows[forecastWindow] ??
        (position.forecast.window === forecastWindow ? position.forecast : null))
      : null;

  const includedRows = (activeForecastObj?.details ?? []).filter(
    (d) => d.included,
  );

  async function handleSyncOtherHoldings() {
    if (forecastWindow === "custom" || forecastWindow === "skip") return;
    const otherCount = Math.max(0, positions.length - 1);
    const labelMap: Record<string, string> = {
      "12": "近1年",
      "36": "近3年",
      "60": "近5年",
    };
    if (
      !window.confirm(
        `确认将「${labelMap[forecastWindow]}」分红参考口径同步应用到账本内全部持仓（共 ${positions.length} 只）？`,
      )
    ) {
      return;
    }
    setSyncBusy(true);
    setSyncNotice("");
    setError("");
    try {
      const res = await syncDividendReferenceWithFallback(
        accountId,
        currentVersion,
        forecastWindow,
      );
      setCurrentVersion(res.holdings.account_version);
      setSyncNotice(
        otherCount > 0
          ? `已将「${labelMap[forecastWindow]}」口径同步至账本全部持仓（更新 ${res.updated_count} 只）`
          : `已更新当前持仓分红参考口径为「${labelMap[forecastWindow]}」`,
      );
    } catch (err) {
      onError(err);
      setError(err instanceof Error ? err.message : "同步其他持仓失败");
    } finally {
      setSyncBusy(false);
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setError("");

    if (!/^\d+$/.test(quantity.trim()) || Number(quantity.trim()) <= 0) {
      setError("请输入大于 0 的整数持仓股数");
      return;
    }
    if (
      willCreateAdjustment &&
      (!signedCostString || !Number.isFinite(Number(signedCostString)))
    ) {
      setError("请输入有效的当前每股成本");
      return;
    }
    if (forecastWindow === "custom" && !customDps.trim()) {
      setError("自定义分红口径需填写预估年度每股分红（允许填 0）");
      return;
    }

    setBusy(true);
    try {
      const kind = willCreateAdjustment ? "rebase" : "preference";
      const payload: PositionInput = {
        expected_version: currentVersion,
        request_id: crypto.randomUUID(),
        code: position.code,
        kind,
        event_date: shanghaiToday(),
        quantity: kind === "rebase" ? quantity.trim() : "0",
        cost: kind === "rebase" ? signedCostString : "0",
        input_mode: "per_share",
        basis,
        fees: null,
        preferences: {
          basis,
          group: group.trim(),
          forecast: forecastWindow,
          custom: forecastWindow === "custom" ? customDps.trim() : null,
        },
        day_order: null,
        note:
          note.trim() ||
          (kind === "rebase" ? "编辑持仓校准数量与成本" : "更新持仓展示与分红参考口径"),
        evidence: kind === "rebase" ? "用户手动校准持仓" : "",
        reverses_id: null,
      };

      const preview = await portfolioRequest<Preview>(
        `/accounts/${accountId}/position-preview`,
        {
          method: "POST",
          body: JSON.stringify(payload),
        },
      );
      const saved = await portfolioRequest<Holdings>(
        `/accounts/${accountId}/position-confirm`,
        {
          method: "POST",
          body: JSON.stringify({
            entry: payload,
            preview_token: preview.preview_token,
          }),
        },
      );
      onSaved(
        saved,
        willCreateAdjustment
          ? "持仓数量与成本已更新，并已自动生成一笔调整记录。"
          : "分红参考口径与成本展示设置已更新。",
      );
    } catch (err) {
      onError(err);
      setError(err instanceof Error ? err.message : "保存持仓设置失败");
    } finally {
      setBusy(false);
    }
  }

  const existingGroups = Array.from(
    new Set(positions.map((p) => p.preferences.group).filter(Boolean)),
  );

  return (
    <div className="mx-auto max-w-2xl space-y-4" data-portfolio-draft="true">
      <div className="flex items-center justify-between">
        <button
          type="button"
          onClick={onCancel}
          className="text-sm text-jade-deep hover:underline"
        >
          ← 返回持仓详情
        </button>
        <h2 className="font-serif text-xl font-medium">编辑持仓</h2>
        <span className="w-20" />
      </div>

      {/* Top Dark Stock Header Card (Screenshot 7) */}
      <section className="flex items-center gap-3.5 rounded-2xl bg-ink p-4 text-paper">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-paper/15 font-serif text-lg font-semibold">
          {position.name.slice(0, 1)}
        </div>
        <div className="min-w-0">
          <p className="truncate text-base font-semibold">{position.name}</p>
          <p className="mt-1 flex items-center gap-2 text-xs text-paper/70">
            <span className="rounded bg-amber px-1.5 py-0.5 text-[11px] font-medium text-white">
              {position.instrument_type === "etf" ? "ETF" : "A股"}
            </span>
            <span className="tnum">{position.code}</span>
          </p>
        </div>
      </section>

      <form onSubmit={handleSubmit} className="space-y-4">
        {/* Section 1: 持仓信息 */}
        <section className="space-y-4 rounded-2xl border border-line/60 bg-surface p-5">
          <h3 className="flex items-center gap-2 font-medium">
            <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-amber text-xs text-white">
              ✎
            </span>
            <span>持仓信息</span>
          </h3>

          <label className="block space-y-1.5 text-sm">
            <span className="text-xs text-muted">
              <strong className="text-loss">*</strong> 持仓数量
            </span>
            <div className="flex items-center gap-2 border-b border-line pb-2 focus-within:border-jade">
              <input
                type="text"
                inputMode="numeric"
                value={quantity}
                onChange={(e) => setQuantity(e.target.value)}
                className="tnum w-full bg-transparent text-lg font-semibold outline-none"
                placeholder="例如 800"
                required
              />
              <span className="shrink-0 text-xs text-muted">股</span>
            </div>
          </label>

          <div className="space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="text-xs text-muted">
                <strong className="text-loss">*</strong> 当前成本
              </span>
              <button
                type="button"
                onClick={() => setCostHelpOpen(true)}
                className="inline-flex items-center gap-1 text-xs text-jade-deep hover:underline"
              >
                <span>三种口径区别</span>
                <span className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-line text-[10px]">
                  ?
                </span>
              </button>
            </div>

            <div className="grid grid-cols-3 gap-1 rounded-xl bg-paper p-1 text-xs">
              {EDIT_BASES.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  onClick={() => handleBasisSwitch(item.key)}
                  className={`rounded-lg py-2 font-medium transition ${
                    basis === item.key
                      ? "bg-surface text-ink shadow-sm"
                      : "text-muted hover:text-ink"
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-2 border-b border-line pb-2 pt-1 focus-within:border-jade">
              {isNegativeCost && basis !== "weighted" ? (
                <span className="tnum text-lg font-semibold text-jade-deep">
                  −
                </span>
              ) : null}
              <input
                type="text"
                inputMode="decimal"
                value={costInput}
                onChange={(e) => {
                  const raw = e.target.value;
                  if (raw.startsWith("-") && basis !== "weighted") {
                    setIsNegativeCost(true);
                    setCostInput(raw.slice(1));
                  } else {
                    setCostInput(raw);
                  }
                }}
                className="tnum w-full bg-transparent text-lg font-semibold outline-none"
                placeholder="0.0000"
                required
              />
              <span className="shrink-0 text-xs text-muted">人民币/股</span>
            </div>

            {basis !== "weighted" ? (
              <label className="flex items-center gap-2 pt-1 text-xs text-muted">
                <input
                  type="checkbox"
                  checked={isNegativeCost}
                  onChange={(e) => setIsNegativeCost(e.target.checked)}
                  className="rounded border-line"
                />
                <span>标记为负成本（成本已通过卖出或分红全部收回）</span>
              </label>
            ) : null}
          </div>

          <div
            className={`rounded-xl px-3.5 py-2.5 text-xs leading-5 ${
              willCreateAdjustment
                ? "bg-amber-soft/50 text-amber"
                : "bg-jade-soft/50 text-jade-deep"
            }`}
          >
            {willCreateAdjustment
              ? "ℹ️ 修改数量或成本将自动生成一笔调整记录，不影响此前历史流水审计。"
              : "ℹ️ 未改动数量与成本数值，保存仅切换主展示口径，不会生成调整流水。"}
          </div>
        </section>

        {/* Section 2: 分红参考口径 + 同步其他持仓 */}
        <section className="space-y-4 rounded-2xl border border-line/60 bg-surface p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <span className="inline-flex h-5 w-5 items-center justify-center rounded-full bg-amber text-xs text-white">
                📊
              </span>
              <h3 className="font-medium">分红参考口径</h3>
              <button
                type="button"
                onClick={() => setMetricHelp("dividend_reference")}
                aria-label="分红参考口径说明"
                className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-line text-[10px] text-muted hover:border-jade"
              >
                ?
              </button>
            </div>
            {forecastWindow !== "custom" && forecastWindow !== "skip" ? (
              <button
                type="button"
                disabled={syncBusy || busy}
                onClick={() => void handleSyncOtherHoldings()}
                className="text-xs font-medium text-amber underline underline-offset-4 disabled:opacity-50"
              >
                {syncBusy ? "正在同步…" : "同步其他持仓"}
              </button>
            ) : null}
          </div>

          <div className="grid grid-cols-4 gap-2 text-xs">
            {FORECAST_TABS.map((tab) => {
              const active = forecastWindow === tab.key;
              return (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setForecastWindow(tab.key)}
                  className={`rounded-xl border py-2.5 font-medium transition ${
                    active
                      ? "border-amber bg-amber-soft/35 text-amber"
                      : "border-line bg-paper/60 text-ink-soft hover:border-amber/50"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>

          {syncNotice ? (
            <p className="rounded-xl bg-jade-soft/50 px-3.5 py-2 text-xs text-jade-deep">
              ✓ {syncNotice}
            </p>
          ) : null}

          {forecastWindow === "custom" ? (
            <label className="block space-y-1.5 text-sm">
              <span className="text-xs text-muted">
                自定义年均每股分红（税前，元/股）
              </span>
              <input
                type="text"
                inputMode="decimal"
                value={customDps}
                onChange={(e) => setCustomDps(e.target.value)}
                placeholder="例如 0.3200"
                className="tnum w-full rounded-xl border border-line bg-paper px-3.5 py-2.5 text-sm outline-none focus:border-jade"
                required
              />
            </label>
          ) : (
            <div className="space-y-3">
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted">年均每股分红</span>
                <strong className="tnum text-base font-semibold">
                  {refsLoading && !activeForecastObj
                    ? "计算中…"
                    : activeForecastObj?.annual_per_share != null
                      ? `${displayNumber(activeForecastObj.annual_per_share, 4)} 人民币/股`
                      : activeForecastObj?.reason_label || "暂无可用历史记录"}
                </strong>
              </div>

              <div className="text-center">
                <button
                  type="button"
                  onClick={() => setDetailsOpen((v) => !v)}
                  className="text-xs text-muted hover:text-ink"
                >
                  {detailsOpen ? "收起明细 ▴" : "展开明细 ▾"}
                </button>
              </div>

              {detailsOpen ? (
                includedRows.length > 0 ? (
                  <div className="overflow-x-auto rounded-xl bg-paper p-3.5">
                    <table className="w-full text-xs">
                      <thead>
                        <tr className="border-b border-line/60 text-muted">
                          <th className="pb-2 text-left font-normal">报告期</th>
                          <th className="pb-2 text-center font-normal">除权日</th>
                          <th className="pb-2 text-right font-normal">每股分红</th>
                        </tr>
                      </thead>
                      <tbody className="tnum divide-y divide-line/40">
                        {includedRows.map((row) => (
                          <tr key={row.event_id}>
                            <td className="py-2 font-medium">
                              {row.report_date || "—"}
                            </td>
                            <td className="py-2 text-center text-muted">
                              {row.ex_date || "—"}
                            </td>
                            <td className="py-2 text-right font-medium text-amber">
                              ¥{displayNumber(row.cash_per_share, 4)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                      <tfoot>
                        <tr className="border-t border-line/70 font-semibold">
                          <td className="pt-2.5 text-muted">
                            {forecastWindow === "12"
                              ? "合计"
                              : `${Number(forecastWindow) / 12}年合计（年均 ÷${Number(forecastWindow) / 12}）`}
                          </td>
                          <td />
                          <td className="tnum pt-2.5 text-right text-amber">
                            ¥
                            {displayNumber(
                              activeForecastObj?.recorded_total ??
                                activeForecastObj?.annual_per_share,
                              4,
                            )}{" "}
                            / 股
                          </td>
                        </tr>
                      </tfoot>
                    </table>
                  </div>
                ) : (
                  <p className="rounded-xl bg-paper p-3.5 text-xs text-muted">
                    {activeForecastObj?.note ||
                      "该窗口内暂无已确认实施的普通现金分红明细，可切换其他年限或使用自定义分红。"}
                  </p>
                )
              ) : null}

              <p className="rounded-xl bg-paper/70 px-3.5 py-2.5 text-xs text-muted">
                ℹ️ 取最近{" "}
                {forecastWindow === "12"
                  ? "1"
                  : forecastWindow === "36"
                    ? "3"
                    : "5"}{" "}
                年的普通现金分红记录，按固定年限折算每股派息。
              </p>
            </div>
          )}
        </section>

        {/* Section 3: 所属分组 & 备注 */}
        <section className="space-y-3 rounded-2xl border border-line/60 bg-surface p-5">
          <h3 className="flex items-center gap-2 font-medium">
            <span aria-hidden="true">🗂️</span>
            <span>所属分组与备注</span>
          </h3>
          <label className="block space-y-1.5 text-sm">
            <span className="text-xs text-muted">所属分组（选填）</span>
            <input
              type="text"
              value={group}
              maxLength={40}
              onChange={(e) => setGroup(e.target.value)}
              placeholder="例如：红利底仓 / 银行收息 / 未分组"
              className="w-full rounded-xl border border-line bg-paper px-3.5 py-2.5 text-sm outline-none focus:border-jade"
            />
          </label>
          {existingGroups.length > 0 ? (
            <div className="flex flex-wrap gap-1.5">
              {existingGroups.map((g) => (
                <button
                  key={g}
                  type="button"
                  onClick={() => setGroup(g)}
                  className={`rounded-full border px-2.5 py-1 text-xs ${
                    group === g
                      ? "border-jade bg-jade-soft text-jade-deep"
                      : "border-line text-muted hover:border-jade/50"
                  }`}
                >
                  {g}
                </button>
              ))}
            </div>
          ) : null}

          {willCreateAdjustment ? (
            <label className="block space-y-1.5 pt-1 text-sm">
              <span className="text-xs text-muted">调整备注（选填）</span>
              <input
                type="text"
                value={note}
                maxLength={200}
                onChange={(e) => setNote(e.target.value)}
                placeholder="默认记录为“编辑持仓校准数量与成本”"
                className="w-full rounded-xl border border-line bg-paper px-3.5 py-2.5 text-sm outline-none focus:border-jade"
              />
            </label>
          ) : null}
        </section>

        {error ? (
          <p role="alert" className="rounded-xl border border-loss/30 bg-loss/5 p-3 text-sm text-loss">
            {error}
          </p>
        ) : null}

        <div className="sticky bottom-0 z-10 flex gap-3 bg-paper py-3">
          <button
            type="button"
            onClick={onCancel}
            disabled={busy}
            className="rounded-xl border border-line bg-surface px-5 py-3 text-sm hover:border-jade disabled:opacity-50"
          >
            取消
          </button>
          <button
            type="submit"
            disabled={busy}
            className="flex-1 rounded-xl bg-ink px-6 py-3 text-sm font-medium text-paper disabled:opacity-50"
          >
            {busy ? "正在保存…" : "保存持仓设置"}
          </button>
        </div>
      </form>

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
