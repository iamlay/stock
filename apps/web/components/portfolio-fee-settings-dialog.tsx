"use client";

import { useEffect, useRef, useState } from "react";
import { portfolioRequest } from "@/lib/portfolio";
import {
  defaultFeeSettings,
  defaultMarketFeeConfig,
  FEE_MARKETS,
  isMarketFeeEnabled,
  marketLabel,
  normalizeFeeSettings,
  type FeeSettings,
  type MarketFeeConfig,
  type MarketKey,
} from "@/lib/portfolio-fees";

type DraftMarket = {
  buy_fee_rate: string;
  sell_fee_rate: string;
  sell_tax_rate: string;
  min_fee: string;
  dividend_tax_rate: string;
  auto_fill_fee: boolean;
  auto_calc_dividend_tax: boolean;
};

type DraftState = Record<MarketKey, DraftMarket>;

function toDraft(settings: FeeSettings): DraftState {
  const norm = normalizeFeeSettings(settings);
  const convert = (cfg: MarketFeeConfig): DraftMarket => ({
    buy_fee_rate: cfg.buy_fee_rate ?? "",
    sell_fee_rate: cfg.sell_fee_rate ?? "",
    sell_tax_rate: cfg.sell_tax_rate ?? "",
    min_fee: cfg.min_fee ?? "",
    dividend_tax_rate: cfg.dividend_tax_rate ?? "",
    auto_fill_fee: cfg.auto_fill_fee,
    auto_calc_dividend_tax: cfg.auto_calc_dividend_tax,
  });
  return {
    a_share: convert(norm.a_share),
    etf: convert(norm.etf),
    tw_stock: convert(norm.tw_stock),
    tw_etf: convert(norm.tw_etf),
  };
}

function emptyDraftMarket(): DraftMarket {
  return {
    buy_fee_rate: "",
    sell_fee_rate: "",
    sell_tax_rate: "",
    min_fee: "",
    dividend_tax_rate: "",
    auto_fill_fee: false,
    auto_calc_dividend_tax: false,
  };
}

function toPayload(draft: DraftState): FeeSettings {
  const pack = (market: MarketKey, item: DraftMarket): MarketFeeConfig => ({
    buy_fee_rate: item.buy_fee_rate.trim() || null,
    sell_fee_rate: item.sell_fee_rate.trim() || null,
    sell_tax_rate: market === "etf" ? null : item.sell_tax_rate.trim() || null,
    min_fee: item.min_fee.trim() || null,
    dividend_tax_rate: item.dividend_tax_rate.trim() || null,
    auto_fill_fee: item.auto_fill_fee,
    auto_calc_dividend_tax: item.auto_calc_dividend_tax,
  });
  return {
    a_share: pack("a_share", draft.a_share),
    etf: pack("etf", draft.etf),
    tw_stock: pack("tw_stock", draft.tw_stock),
    tw_etf: pack("tw_etf", draft.tw_etf),
  };
}

export function PortfolioFeeSettingsDialog({
  open,
  accountId,
  initialSettings,
  defaultExpandedMarket = "a_share",
  onClose,
  onSaved,
}: {
  open: boolean;
  accountId: string;
  initialSettings?: FeeSettings | null;
  defaultExpandedMarket?: MarketKey;
  onClose: () => void;
  onSaved: (settings: FeeSettings) => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [draft, setDraft] = useState<DraftState>(() =>
    toDraft(initialSettings ?? defaultFeeSettings()),
  );
  const [expanded, setExpanded] = useState<Record<MarketKey, boolean>>({
    a_share: defaultExpandedMarket === "a_share",
    etf: defaultExpandedMarket === "etf",
    tw_stock: defaultExpandedMarket === "tw_stock",
    tw_etf: defaultExpandedMarket === "tw_etf",
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open) {
      setDraft(toDraft(initialSettings ?? defaultFeeSettings()));
      setExpanded({
        a_share: defaultExpandedMarket === "a_share",
        etf: defaultExpandedMarket === "etf",
        tw_stock: defaultExpandedMarket === "tw_stock",
        tw_etf: defaultExpandedMarket === "tw_etf",
      });
      setError("");
      if (!el.open) el.showModal();
    } else if (el.open) {
      el.close();
    }
  }, [open, initialSettings, defaultExpandedMarket]);

  function updateMarket(market: MarketKey, patch: Partial<DraftMarket>) {
    setDraft((prev) => ({
      ...prev,
      [market]: { ...prev[market], ...patch },
    }));
  }

  function clearMarket(market: MarketKey) {
    setDraft((prev) => ({
      ...prev,
      [market]: emptyDraftMarket(),
    }));
  }

  function clearAll() {
    setDraft({
      a_share: emptyDraftMarket(),
      etf: emptyDraftMarket(),
      tw_stock: emptyDraftMarket(),
      tw_etf: emptyDraftMarket(),
    });
  }

  async function save() {
    if (busy || !accountId) return;
    setBusy(true);
    setError("");
    try {
      const payload = toPayload(draft);
      const saved = await portfolioRequest<FeeSettings>(
        `/accounts/${accountId}/fee-settings`,
        {
          method: "PUT",
          body: JSON.stringify(payload),
        },
      );
      const normalized = normalizeFeeSettings(saved);
      onSaved(normalized);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存费率设置失败，请检查输入格式");
    } finally {
      setBusy(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      onCancel={(e) => {
        if (busy) {
          e.preventDefault();
          return;
        }
        onClose();
      }}
      aria-label="费率与税率"
      className="m-auto max-h-[92vh] w-[calc(100%-1.5rem)] max-w-xl overflow-y-auto rounded-2xl border border-line bg-paper p-0 text-ink shadow-xl backdrop:bg-black/45"
    >
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-paper/95 px-5 py-4 backdrop-blur">
        <button
          type="button"
          disabled={busy}
          onClick={onClose}
          className="rounded-lg px-2 py-1 text-sm text-ink-soft hover:bg-surface disabled:opacity-50"
          aria-label="关闭费率与税率设置"
        >
          ← 返回
        </button>
        <h2 className="font-serif text-lg font-medium">费率与税率</h2>
        <span className="w-12" aria-hidden="true" />
      </div>

      <div className="space-y-4 p-5">
        <div className="rounded-xl border border-amber/25 bg-amber-soft/35 p-3.5 text-xs leading-6 text-ink-soft">
          💡 按市场预设交易费用与分红税率。开关开启后，新增持仓、交易和分红将自动填入对应数值，单笔仍可修改；关闭时保持手动录入，已有记录不受影响。
        </div>

        <div className="flex items-center justify-between px-1">
          <h3 className="text-sm font-medium text-ink">各市场配置</h3>
          <button
            type="button"
            disabled={busy}
            onClick={clearAll}
            className="text-xs font-medium text-amber hover:underline disabled:opacity-50"
          >
            全部清空
          </button>
        </div>

        <div className="space-y-3">
          {FEE_MARKETS.map((market) => {
            const item = draft[market];
            const enabled = isMarketFeeEnabled({
              ...defaultMarketFeeConfig(),
              auto_fill_fee: item.auto_fill_fee,
              auto_calc_dividend_tax: item.auto_calc_dividend_tax,
            });
            const isOpen = expanded[market];

            return (
              <section
                key={market}
                className="rounded-xl border border-line bg-surface transition-colors"
              >
                <button
                  type="button"
                  onClick={() =>
                    setExpanded((prev) => ({ ...prev, [market]: !prev[market] }))
                  }
                  aria-expanded={isOpen}
                  className="flex w-full items-center justify-between px-4 py-3.5 text-left"
                >
                  <span className="text-base font-medium text-ink">
                    {marketLabel(market)}
                  </span>
                  <span className="flex items-center gap-2">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-xs ${
                        enabled
                          ? "bg-jade/15 font-medium text-jade-deep"
                          : "bg-paper text-muted"
                      }`}
                    >
                      {enabled ? "已启用" : "未启用"}
                    </span>
                    <span className="text-xs text-muted" aria-hidden="true">
                      {isOpen ? "⌃" : "⌄"}
                    </span>
                  </span>
                </button>

                {isOpen ? (
                  <div className="divide-y divide-line/70 border-t border-line/70 px-4 pb-3">
                    <FeeFieldRow
                      label="买入费率"
                      unit="%"
                      placeholder="如 0.025"
                      value={item.buy_fee_rate}
                      disabled={busy}
                      ariaLabel={`${marketLabel(market)}买入费率`}
                      onChange={(val) => updateMarket(market, { buy_fee_rate: val })}
                    />
                    <FeeFieldRow
                      label="卖出费率"
                      unit="%"
                      placeholder="如 0.025"
                      value={item.sell_fee_rate}
                      disabled={busy}
                      ariaLabel={`${marketLabel(market)}卖出费率`}
                      onChange={(val) => updateMarket(market, { sell_fee_rate: val })}
                    />
                    {market !== "etf" ? (
                      <FeeFieldRow
                        label="卖出税费率"
                        subtitle={
                          market === "tw_etf"
                            ? "台股 ETF 证交税（通常 0.1%）"
                            : market === "tw_stock"
                              ? "台股个股证交税（通常 0.3%）"
                              : "印花税等纯比例，无最低"
                        }
                        unit="%"
                        placeholder={
                          market === "tw_etf"
                            ? "如 0.1"
                            : market === "tw_stock"
                              ? "如 0.3"
                              : "如 0.05"
                        }
                        value={item.sell_tax_rate}
                        disabled={busy}
                        ariaLabel={`${marketLabel(market)}卖出税费率`}
                        onChange={(val) =>
                          updateMarket(market, { sell_tax_rate: val })
                        }
                      />
                    ) : null}
                    <FeeFieldRow
                      label="最低收费"
                      subtitle="免五留空"
                      unit="元"
                      placeholder="免五留空"
                      value={item.min_fee}
                      disabled={busy}
                      ariaLabel={`${marketLabel(market)}最低收费`}
                      onChange={(val) => updateMarket(market, { min_fee: val })}
                    />
                    <FeeFieldRow
                      label="分红税率"
                      unit="%"
                      placeholder="如 0 / 10 / 20"
                      value={item.dividend_tax_rate}
                      disabled={busy}
                      ariaLabel={`${marketLabel(market)}分红税率`}
                      onChange={(val) =>
                        updateMarket(market, { dividend_tax_rate: val })
                      }
                    />

                    <FeeToggleRow
                      title="交易费用自动填入"
                      subtitle="添加持仓/买入/卖出时按上面的费率算出费用"
                      checked={item.auto_fill_fee}
                      disabled={busy}
                      ariaLabel={`${marketLabel(market)}交易费用自动填入`}
                      onChange={(checked) =>
                        updateMarket(market, { auto_fill_fee: checked })
                      }
                    />
                    <FeeToggleRow
                      title="分红税自动计算"
                      subtitle="记分红时按上面的税率扣税"
                      checked={item.auto_calc_dividend_tax}
                      disabled={busy}
                      ariaLabel={`${marketLabel(market)}分红税自动计算`}
                      onChange={(checked) =>
                        updateMarket(market, { auto_calc_dividend_tax: checked })
                      }
                    />

                    <div className="flex justify-end pt-3">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => clearMarket(market)}
                        className="text-xs text-muted hover:text-ink disabled:opacity-50"
                      >
                        清空这个市场
                      </button>
                    </div>
                  </div>
                ) : null}
              </section>
            );
          })}
        </div>

        <section className="rounded-xl border border-line bg-surface p-4 text-xs leading-6 text-muted">
          <h4 className="mb-1.5 text-sm font-medium text-ink">费用怎么算</h4>
          <p>
            买入 1 万元、费率 0.025%、最低收费 5 元 → 费用 5 元（不足最低收费按 5 元计）
          </p>
          <p>买入 3 万元、同样费率 → 费用 7.5 元（按比例计算）</p>
          <p>卖出另加税费（A 股）：1 万元卖出、税费率 0.05% → 另加 5 元</p>
          <p>场内 ETF 无卖出印花税；单笔录入时仍可随时手动修改或清空</p>
        </section>

        {error ? (
          <p role="alert" className="text-sm text-loss">
            {error}
          </p>
        ) : null}
      </div>

      <div className="sticky bottom-0 border-t border-line bg-paper/95 p-4 backdrop-blur">
        <button
          type="button"
          disabled={busy}
          onClick={() => void save()}
          className="w-full rounded-xl bg-ink py-3 text-sm font-medium text-paper transition-opacity hover:opacity-90 disabled:opacity-50"
        >
          {busy ? "保存中…" : "保存"}
        </button>
      </div>
    </dialog>
  );
}

function FeeFieldRow({
  label,
  subtitle,
  unit,
  placeholder,
  value,
  disabled,
  ariaLabel,
  onChange,
}: {
  label: string;
  subtitle?: string;
  unit: string;
  placeholder: string;
  value: string;
  disabled: boolean;
  ariaLabel: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-3">
      <div>
        <p className="text-sm text-ink">{label}</p>
        {subtitle ? <p className="mt-0.5 text-xs text-muted">{subtitle}</p> : null}
      </div>
      <div className="flex items-center gap-2">
        <input
          aria-label={ariaLabel}
          inputMode="decimal"
          maxLength={16}
          disabled={disabled}
          value={value}
          placeholder={placeholder}
          onChange={(e) => onChange(e.target.value)}
          className="w-28 border-b border-line bg-transparent px-2 py-1 text-right text-sm text-ink outline-none focus:border-jade"
        />
        <span className="w-4 text-xs text-muted">{unit}</span>
      </div>
    </div>
  );
}

function FeeToggleRow({
  title,
  subtitle,
  checked,
  disabled,
  ariaLabel,
  onChange,
}: {
  title: string;
  subtitle: string;
  checked: boolean;
  disabled: boolean;
  ariaLabel: string;
  onChange: (checked: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-3">
      <div>
        <p className="text-sm font-medium text-ink">{title}</p>
        <p className="mt-0.5 text-xs text-muted">{subtitle}</p>
      </div>
      <button
        type="button"
        role="switch"
        aria-label={ariaLabel}
        aria-checked={checked}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={`relative inline-flex h-7 w-12 shrink-0 items-center rounded-full border transition-colors disabled:opacity-50 ${
          checked ? "border-jade bg-jade" : "border-line bg-paper"
        }`}
      >
        <span
          className={`inline-block h-5 w-5 transform rounded-full bg-white shadow transition-transform ${
            checked ? "translate-x-6" : "translate-x-1"
          }`}
        />
      </button>
    </div>
  );
}
