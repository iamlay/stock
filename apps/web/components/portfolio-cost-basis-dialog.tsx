"use client";

import { useEffect, useRef } from "react";

export function PortfolioCostBasisDialog({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const el = dialogRef.current;
    if (!el) return;
    if (open) {
      if (!el.open) el.showModal();
    } else if (el.open) {
      el.close();
    }
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      onCancel={onClose}
      aria-label="成本计算方式说明"
      className="m-auto max-h-[90vh] w-[calc(100%-1.5rem)] max-w-xl overflow-y-auto rounded-2xl border border-line bg-surface p-0 text-ink shadow-xl backdrop:bg-black/45"
    >
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-surface/95 px-5 py-4 backdrop-blur">
        <h3 className="flex items-center gap-2 font-serif text-lg font-medium text-ink">
          <svg
            aria-hidden="true"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            className="h-5 w-5 text-jade-deep"
          >
            <circle cx="12" cy="12" r="9" />
            <path d="M9 8.5 12 12l3-3.5M8.5 12h7M8.5 14.75h7M12 12v4.75" />
          </svg>
          <span>成本计算方式说明</span>
        </h3>
        <button
          type="button"
          onClick={onClose}
          aria-label="关闭成本说明"
          className="rounded-lg px-2 py-1 text-lg leading-none text-muted hover:bg-paper hover:text-ink"
        >
          ×
        </button>
      </div>

      <div className="space-y-5 p-5 text-sm leading-6">
        <section className="space-y-2">
          <h4 className="text-base font-semibold text-ink">分红摊薄</h4>
          <p className="text-ink-soft">
            在摊薄成本基础上，累计已到账的现金分红也一并扣减总成本。和大多数券商
            App 默认展示的持仓成本一致。
          </p>
          <div className="tnum space-y-1 rounded-xl bg-paper p-3.5 text-xs leading-6 text-ink-soft">
            <p>例：买入 1000 股，成本 ¥5/股，总成本 ¥5000。</p>
            <p>卖出 500 股 × ¥8 = 收回 ¥4000。</p>
            <p>累计收到分红 ¥500。</p>
            <p>剩余总成本 = ¥5000 − ¥4000 − ¥500 = ¥500</p>
            <p className="font-semibold text-ink">
              分红摊薄成本 = ¥500 ÷ 500 = ¥1.00/股
            </p>
          </div>
        </section>

        <section className="space-y-2">
          <h4 className="text-base font-semibold text-ink">摊薄成本</h4>
          <p className="text-ink-soft">
            卖出时按实际卖出净收入扣减总成本。如果高价卖出部分持仓，剩余持仓的成本会降低，甚至可以变成零或负数。注意：现金分红不会减少摊薄成本，只有买卖操作才会影响。
          </p>
          <div className="tnum space-y-1 rounded-xl bg-paper p-3.5 text-xs leading-6 text-ink-soft">
            <p>同样的例子：买入 1000 股 × ¥5，卖出 500 股 × ¥8。</p>
            <p>剩余总成本 = ¥5000 − ¥4000 = ¥1000</p>
            <p className="font-semibold text-ink">
              摊薄成本 = ¥1000 ÷ 500 = ¥2.00/股
            </p>
          </div>
        </section>

        <section className="space-y-2">
          <h4 className="text-base font-semibold text-ink">买入均价（加权平均）</h4>
          <p className="text-ink-soft">
            卖出时按当前持仓均价结转出库，卖出价格高低与现金分红均不影响剩余每股成本。成本永远
            ≥ 0。
          </p>
          <div className="tnum space-y-1 rounded-xl bg-paper p-3.5 text-xs leading-6 text-ink-soft">
            <p>同样的例子：买入 1000 股 × ¥5。</p>
            <p>卖出 500 股，按均价 ¥5 出库。</p>
            <p>剩余总成本 = ¥5000 − 500 × ¥5 = ¥2500</p>
            <p className="font-semibold text-ink">
              买入均价 = ¥2500 ÷ 500 = ¥5.00/股
            </p>
          </div>
        </section>

        <section className="rounded-xl border-l-4 border-jade bg-jade-soft/45 p-4 text-xs leading-6 text-ink-soft">
          <h4 className="mb-1.5 text-sm font-semibold text-jade-deep">选哪个好？</h4>
          <p>想和券商 App 一致 → 选「分红摊薄」</p>
          <p>想看高抛低吸后的真实成本，但不让分红影响 → 选「摊薄成本」</p>
          <p>只关心每次买入的平均单价 → 选「买入均价」</p>
        </section>

        <p className="text-xs leading-5 text-muted">
          注：录入已有持仓快照时仅保存所选口径金额，缺少完整历史流水时不会互相猜算其他口径；负成本表示净投入已全部收回，不等于没有市场波动风险。
        </p>

        <div className="flex justify-end pt-1">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-line px-5 py-2 text-sm hover:border-jade"
          >
            知道了
          </button>
        </div>
      </div>
    </dialog>
  );
}
