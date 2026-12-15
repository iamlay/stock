import { loadMembershipPlans, PLANS_REVALIDATE_SECONDS } from "@/lib/server-plans";

export const revalidate = 3600;

export async function GET() {
  const plans = await loadMembershipPlans();
  return Response.json(plans ?? { error: "套餐信息暂不可用" }, {
    status: plans ? 200 : 503,
    headers: {
      "Cache-Control": plans
        ? `public, max-age=300, s-maxage=${PLANS_REVALIDATE_SECONDS}, stale-while-revalidate=86400`
        : "no-store",
    },
  });
}
