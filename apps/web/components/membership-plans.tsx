"use client";

import Link from "next/link";
import { useState } from "react";

import { CheckoutButtons } from "@/components/checkout-buttons";
import {
  formatYuan,
  planMonthlyEquivalent,
  planPrice,
  type MembershipPlan,
} from "@/lib/plans";

export function MembershipPlans({ plans, checkout = false, nextPath, selectedPlan, preferredPayment }: {
  plans: MembershipPlan[] | null;
  checkout?: boolean;
  nextPath?: string;
  selectedPlan?: string;
  preferredPayment?: "alipay" | "wxpay";
}) {
  const purchasablePlans = plans?.filter((plan) => plan.purchasable) ?? [];
  const initialPlanId =
    (selectedPlan && purchasablePlans.some((p) => p.id === selectedPlan) ? selectedPlan : undefined) ??
    purchasablePlans[0]?.id;
  const [activeId, setActiveId] = useState<string | undefined>(initialPlanId);

  if (!plans) {
    return <div className="card p-6 text-sm text-muted" role="status">
      套餐信息暂不可用，请稍后刷新。你仍可浏览基础数据。
    </div>;
  }

  const freePlans = plans.filter((plan) => !plan.purchasable);
  const activeMemberPlan =
    purchasablePlans.find((plan) => plan.id === activeId) ?? purchasablePlans[0];

  return <div className="grid gap-4 md:grid-cols-2">
    {freePlans.map((plan) => <div
      key={plan.id}
      className="card flex flex-col p-6"
    >
      <h2 className="text-lg font-medium text-ink">{plan.name}</h2>
      <p className="tnum mt-4 text-3xl font-semibold text-ink">{planPrice(plan)}</p>
      <p className="mt-2 text-xs leading-6 text-muted">{plan.billing_note}</p>
      <ul className="mt-5 flex-1 space-y-2.5 text-sm text-ink-soft">
        {plan.features.map((feature) => <li key={feature} className="flex gap-2">
          <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-jade" />{feature}
        </li>)}
      </ul>
      <Link
        href="/login"
        className="mt-6 block rounded-sm border border-line bg-surface px-4 py-2.5 text-center text-sm text-ink hover:border-ink"
      >注册 / 登录免费账号</Link>
    </div>)}

    {activeMemberPlan ? <div className="card flex flex-col border-jade/50 bg-jade-soft/30 p-6">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-lg font-medium text-ink">标准会员</h2>
        {activeMemberPlan.badge ? (
          <span className="rounded-sm bg-jade px-2 py-0.5 text-[11px] font-medium text-paper">
            {activeMemberPlan.badge}
          </span>
        ) : null}
      </div>

      {purchasablePlans.length > 1 ? (
        <div
          className="mt-4 grid grid-cols-3 gap-2"
          role="radiogroup"
          aria-label="选择会员周期"
        >
          {purchasablePlans.map((tier) => {
            const selected = tier.id === activeMemberPlan.id;
            const eq = planMonthlyEquivalent(tier);
            return (
              <button
                key={tier.id}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => setActiveId(tier.id)}
                className={`rounded-sm border p-3 text-left transition-colors ${
                  selected
                    ? "border-jade bg-surface shadow-xs"
                    : "border-line bg-surface/60 hover:border-ink/40"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="text-xs font-medium text-ink">{tier.name}</span>
                </div>
                <p className="tnum mt-1 text-lg font-semibold text-ink">
                  {formatYuan(tier.price_cny)}
                </p>
                <p className="tnum mt-0.5 text-[11px] text-muted">
                  {eq ?? `${tier.duration_days} 天`}
                </p>
                {tier.badge ? (
                  <span className="mt-1 inline-block rounded-sm bg-jade-soft px-1.5 py-0.5 text-[10px] font-medium text-jade-deep">
                    {tier.badge}
                  </span>
                ) : null}
              </button>
            );
          })}
        </div>
      ) : null}

      <div className="mt-4 flex items-baseline gap-2">
        <p className="tnum text-3xl font-semibold text-ink">{planPrice(activeMemberPlan)}</p>
        {planMonthlyEquivalent(activeMemberPlan) ? (
          <span className="tnum text-xs text-jade-deep">
            {planMonthlyEquivalent(activeMemberPlan)}
          </span>
        ) : null}
      </div>
      <p className="mt-2 text-xs leading-6 text-muted">{activeMemberPlan.billing_note}</p>

      <ul className="mt-5 flex-1 space-y-2.5 text-sm text-ink-soft">
        {activeMemberPlan.features.map((feature) => <li key={feature} className="flex gap-2">
          <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-jade" />{feature}
        </li>)}
      </ul>

      {checkout ? (
        <CheckoutButtons
          plan={activeMemberPlan}
          nextPath={nextPath}
          preferredPayment={selectedPlan === activeMemberPlan.id ? preferredPayment : undefined}
        />
      ) : (
        <Link
          href={`/pricing?plan=${activeMemberPlan.id}#checkout`}
          className="mt-6 block rounded-sm border border-line bg-surface px-4 py-2.5 text-center text-sm text-ink hover:border-ink"
        >查看开通方式</Link>
      )}
    </div> : null}
  </div>;
}
