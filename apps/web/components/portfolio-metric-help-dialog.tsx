"use client";

import { useEffect, useRef } from "react";

export type MetricHelpTopic =
  | "payback"
  | "cost_yield"
  | "price_yield"
  | "holding_days"
  | "dividend_reference";

export function PortfolioMetricHelpDialog({
  topic,
  onClose,
}: {
  topic: MetricHelpTopic | null;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (topic) {
      if (!el.open) el.showModal();
    } else if (el.open) {
      el.close();
    }
  }, [topic]);

  return (
    <dialog
      ref={dialogRef}
      onCancel={onClose}
      aria-label="指标计算说明"
      className="m-auto max-h-[90vh] w-[calc(100%-1.5rem)] max-w-lg overflow-y-auto rounded-2xl border border-line bg-surface p-0 text-ink shadow-xl backdrop:bg-black/45"
    >
      {topic === "payback" ? (
        <div>
          <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface/95 px-5 py-4 backdrop-blur">
            <h3 className="flex items-center gap-2 font-serif text-lg font-medium">
              <span aria-hidden="true">📈</span>
              <span>分红回本进度</span>
            </h3>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭说明"
              className="rounded-lg px-2 py-1 text-lg leading-none text-muted hover:bg-paper hover:text-ink"
            >
              ×
            </button>
          </div>
          <div className="space-y-5 p-5 text-sm leading-6">
            <section className="space-y-2">
              <h4 className="font-semibold text-ink">计算公式</h4>
              <p className="text-ink-soft">
                回本进度 = 累计已收分红 ÷ 净投入 × 100%
              </p>
              <p className="text-ink-soft">
                净投入 = 所有买入花的钱 − 所有卖出收回的钱（即不含分红的摊薄成本总额）
              </p>
            </section>
            <section className="space-y-2">
              <h4 className="font-semibold text-ink">举例</h4>
              <div className="tnum space-y-1.5 rounded-xl bg-paper p-4 text-xs leading-6 text-ink-soft">
                <p>买入 1,000 股 × ¥10 = ¥10,000</p>
                <p>卖出 500 股收回 ¥5,000</p>
                <p className="font-medium text-ink">→ 净投入 = ¥5,000</p>
                <p className="pt-2">累计收到现金分红 ¥2,000</p>
                <p className="font-semibold text-amber">
                  → 回本进度 = 2,000 ÷ 5,000 = 40%
                </p>
              </div>
            </section>
            <section className="space-y-2">
              <h4 className="font-semibold text-ink">和成本算法的关系</h4>
              <p className="text-ink-soft">
                回本进度只看「靠现金分红收回了多少净投入」，和你选的展示成本算法无关。无论你切换加权平均、摊薄成本还是分红摊薄，回本进度都保持一致。当高抛低吸已将净投入全部收回（净投入 ≤ 0）时，意味着持仓本金已提前回本。
              </p>
            </section>
          </div>
        </div>
      ) : null}

      {topic === "cost_yield" ? (
        <div>
          <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface/95 px-5 py-4 backdrop-blur">
            <h3 className="flex items-center gap-2 font-serif text-lg font-medium">
              <span aria-hidden="true">🌱</span>
              <span>成本息率</span>
            </h3>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭说明"
              className="rounded-lg px-2 py-1 text-lg leading-none text-muted hover:bg-paper hover:text-ink"
            >
              ×
            </button>
          </div>
          <div className="space-y-4 p-5 text-sm leading-6">
            <p className="text-ink-soft">
              <strong>计算公式：</strong>成本息率 = 年度每股分红参考 ÷ 当前成本（元/股）× 100%
            </p>
            <div className="tnum space-y-1 rounded-xl bg-paper p-4 text-xs leading-6 text-ink-soft">
              <p>例：参考年均每股分红 ¥0.3200，当前成本 ¥7.0005/股</p>
              <p className="font-semibold text-jade-deep">
                → 成本息率 = 0.3200 ÷ 7.0005 = 4.57%
              </p>
            </div>
            <p className="text-ink-soft">
              成本息率随你选择的成本口径（分红摊薄 / 摊薄成本 / 加权平均）动态联动。随着每次收到分红摊薄成本，你的个人成本息率会逐年爬升；当成本降至 0 或负值时，代表持仓已实现零成本收息。
            </p>
          </div>
        </div>
      ) : null}

      {topic === "price_yield" ? (
        <div>
          <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface/95 px-5 py-4 backdrop-blur">
            <h3 className="flex items-center gap-2 font-serif text-lg font-medium">
              <span aria-hidden="true">💹</span>
              <span>股价息率</span>
            </h3>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭说明"
              className="rounded-lg px-2 py-1 text-lg leading-none text-muted hover:bg-paper hover:text-ink"
            >
              ×
            </button>
          </div>
          <div className="space-y-4 p-5 text-sm leading-6">
            <p className="text-ink-soft">
              <strong>计算公式：</strong>股价息率 = 年度每股分红参考 ÷ 最新股价 × 100%
            </p>
            <div className="tnum space-y-1 rounded-xl bg-paper p-4 text-xs leading-6 text-ink-soft">
              <p>例：参考年均每股分红 ¥0.3200，最新股价 ¥8.93</p>
              <p className="font-semibold text-jade-deep">
                → 股价息率 = 0.3200 ÷ 8.93 = 3.58%
              </p>
            </div>
            <p className="text-ink-soft">
              股价息率反映「此时此刻新投入资金购买该股票的静态分红回报率」，可用于评估当前继续加仓或复投的性价比。
            </p>
          </div>
        </div>
      ) : null}

      {topic === "holding_days" ? (
        <div>
          <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface/95 px-5 py-4 backdrop-blur">
            <h3 className="flex items-center gap-2 font-serif text-lg font-medium">
              <span aria-hidden="true">📅</span>
              <span>持股天数</span>
            </h3>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭说明"
              className="rounded-lg px-2 py-1 text-lg leading-none text-muted hover:bg-paper hover:text-ink"
            >
              ×
            </button>
          </div>
          <div className="space-y-4 p-5 text-sm leading-6">
            <p className="text-ink-soft">
              持股天数从当前持仓周期的第一笔记录日起连续累计：
            </p>
            <ul className="list-disc space-y-1.5 pl-5 text-xs leading-6 text-ink-soft">
              <li>中途加仓、部分减仓或手动调整持仓数量/成本，持股天数持续累积不中断；</li>
              <li>全部清仓（股数归零）后再次买入，将开启新一轮持股天数计算；</li>
              <li>若通过「已有持仓快照」中途建账，则按快照记账日起算。</li>
            </ul>
            <p className="rounded-xl bg-jade-soft/50 p-3.5 text-xs leading-5 text-jade-deep">
              A 股红利税小贴士：单批买入持有超过 1 年（365 天）后卖出，免征 10%/20% 股息红利个人所得税。
            </p>
          </div>
        </div>
      ) : null}

      {topic === "dividend_reference" ? (
        <div>
          <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface/95 px-5 py-4 backdrop-blur">
            <h3 className="flex items-center gap-2 font-serif text-lg font-medium">
              <span aria-hidden="true">📊</span>
              <span>分红参考口径说明</span>
            </h3>
            <button
              type="button"
              onClick={onClose}
              aria-label="关闭说明"
              className="rounded-lg px-2 py-1 text-lg leading-none text-muted hover:bg-paper hover:text-ink"
            >
              ×
            </button>
          </div>
          <div className="space-y-3 p-5 text-sm leading-6 text-ink-soft">
            <p>
              <strong>近 1 年 / 近 3 年 / 近 5 年：</strong>按除权除息日统计过去对应窗口内已实施的普通现金分红总额，分别固定除以 1、3、5 年得出年均每股派息。
            </p>
            <p>
              <strong>自定义：</strong>对于分红刚上调或业绩变化的公司，你可以手动指定预估的税前年度每股分红。
            </p>
            <p className="text-xs text-muted">
              注：预案、未实施记录及一次性特别分红不自动混入历史年均口径；参考分红仅用于现金流估算，不自动生成实际到账记录。
            </p>
          </div>
        </div>
      ) : null}

      <div className="flex justify-end border-t border-line px-5 py-3.5">
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg border border-line px-5 py-2 text-sm hover:border-jade"
        >
          知道了
        </button>
      </div>
    </dialog>
  );
}
