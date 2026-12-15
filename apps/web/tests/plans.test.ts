import assert from "node:assert/strict";
import test from "node:test";

import {
  formatYuan,
  parseMembershipPlans,
  planMonthlyEquivalent,
  planPrice,
  type MembershipPlan,
} from "../lib/plans";
import { loadMembershipPlans, PLANS_REVALIDATE_SECONDS } from "../lib/server-plans";

const offer: MembershipPlan = {
  id: "member-example", name: "示例会员", price_cny: 17.25, duration_days: 45,
  features: ["服务端提供的权益"], purchasable: true, purchase_channel: "ezfpy",
  billing_note: "一次购买 45 天，不自动扣费",
};

test("formats the returned price and duration without a local monthly offer", () => {
  assert.equal(planPrice(offer), "¥17.25/45 天");
  assert.deepEqual(parseMembershipPlans([offer]), [offer]);
});

test("supports monthly, quarterly, and yearly tiers with monthly equivalents", () => {
  const tiers: MembershipPlan[] = [
    { ...offer, id: "standard-monthly", name: "月度会员", price_cny: 10, duration_days: 30, billing_period: "monthly" },
    { ...offer, id: "standard-quarterly", name: "季度会员", price_cny: 25, duration_days: 90, billing_period: "quarterly", badge: "省 17%" },
    { ...offer, id: "standard-yearly", name: "年度会员", price_cny: 90, duration_days: 365, billing_period: "yearly", badge: "最划算 · 省 25%" },
  ];
  assert.deepEqual(parseMembershipPlans(tiers), tiers);
  assert.equal(formatYuan(10), "¥10");
  assert.equal(formatYuan(17.25), "¥17.25");
  assert.equal(planMonthlyEquivalent(tiers[0]), null);
  assert.equal(planMonthlyEquivalent(tiers[1]), "折合 ¥8.33/月");
  assert.equal(planMonthlyEquivalent(tiers[2]), "折合 ¥7.50/月");
});

test("does not accept partial, outdated or invalid catalogue data", () => {
  const { billing_note: _, ...oldOffer } = offer;
  for (const value of [null, {}, [], [oldOffer], [offer, offer],
    [{ ...offer, price_cny: -1 }], [{ ...offer, price_cny: "9.99" }],
    [{ ...offer, duration_days: 0 }], [{ ...offer, features: [42] }]]) {
    assert.equal(parseMembershipPlans(value), null);
  }
});

test("loads the upstream catalogue with hourly revalidation and fails closed on errors", async (t) => {
  const mock = t.mock.method(globalThis, "fetch", async (_url: string, options: RequestInit & { next?: { revalidate?: number } }) => {
    assert.equal(options.next?.revalidate, PLANS_REVALIDATE_SECONDS);
    return Response.json([offer]);
  });
  assert.deepEqual(await loadMembershipPlans(), [offer]);
  mock.mock.mockImplementation(async () => new Response("offline", { status: 503 }));
  assert.equal(await loadMembershipPlans(), null);
  mock.mock.mockImplementation(async () => { throw new Error("network unavailable"); });
  assert.equal(await loadMembershipPlans(), null);
  mock.mock.mockImplementation(async () => Response.json([{ ...offer, billing_note: undefined }]));
  assert.equal(await loadMembershipPlans(), null);
});
