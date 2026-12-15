import { parseMembershipPlans, type MembershipPlan } from "./plans";

type NextFetchInit = RequestInit & { next?: { revalidate?: number } };

export const PLANS_REVALIDATE_SECONDS = 3600;

export async function loadMembershipPlans(): Promise<MembershipPlan[] | null> {
  const base = process.env.API_BASE_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
  try {
    const init: NextFetchInit = {
      next: { revalidate: PLANS_REVALIDATE_SECONDS },
      signal: AbortSignal.timeout(4000),
    };
    const response = await fetch(`${base}/api/v1/plans`, init);
    if (!response.ok) return null;
    return parseMembershipPlans(await response.json());
  } catch {
    return null;
  }
}
