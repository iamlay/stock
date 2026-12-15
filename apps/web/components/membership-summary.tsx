"use client";

import { useEffect, useState } from "react";
import { formatYuan, parseMembershipPlans, type MembershipPlan } from "@/lib/plans";

let cachedPlans: MembershipPlan[] | null = null;
let inFlightPlans: Promise<MembershipPlan[] | null> | null = null;

function fetchSharedPlans(): Promise<MembershipPlan[] | null> {
  if (cachedPlans) return Promise.resolve(cachedPlans);
  if (!inFlightPlans) {
    inFlightPlans = fetch("/api/plans")
      .then(async (response) => (response.ok ? parseMembershipPlans(await response.json()) : null))
      .then((value) => {
        if (value) cachedPlans = value;
        return value;
      })
      .catch(() => null)
      .finally(() => {
        inFlightPlans = null;
      });
  }
  return inFlightPlans;
}

/** Use the same server catalogue as pricing; never keep a local price/benefit fallback. */
export function MembershipSummary({ compact = false }: { compact?: boolean }) {
  const [plans, setPlans] = useState<MembershipPlan[] | null>(cachedPlans);
  const [loading, setLoading] = useState(cachedPlans === null);
  useEffect(() => {
    if (cachedPlans) {
      setPlans(cachedPlans);
      setLoading(false);
      return;
    }
    let cancelled = false;
    fetchSharedPlans()
      .then((value) => { if (!cancelled) setPlans(value); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);
  const members = plans?.filter((plan) => plan.purchasable) ?? [];
  const primary = members[0];
  if (!primary) return <p className="mt-3 text-xs leading-6 text-muted" role="status">
    {loading ? "正在加载会员权益…" : "套餐信息暂不可用，请稍后前往会员页查看。"}
  </p>;
  return <div className="mt-3 space-y-2 text-sm leading-6 text-ink-soft">
    <p className="tnum">
      {members.map((item, idx) => (
        <span key={item.id}>
          {idx > 0 ? " · " : ""}
          {item.name} <span className="font-medium">{formatYuan(item.price_cny)}/{item.duration_days}天</span>
        </span>
      ))}
    </p>
    <p className="text-xs text-muted">网页端按需单次购买不自动扣费；支持支付宝 / 微信，也可使用会员兑换码。</p>
    {!compact ? <p className="text-xs text-muted">{primary.features.join("；")}。</p> : null}
  </div>;
}
