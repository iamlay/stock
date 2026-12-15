import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PortfolioDividendBackfill } from "@/components/portfolio-dividend-backfill";

export const metadata: Metadata = {
  title: "历史分红回溯",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

export const dynamic = "force-dynamic";

export default async function PortfolioDividendBackfillPage({
  params,
}: {
  params: Promise<{ code: string }>;
}) {
  const { code } = await params;
  if (!/^\d{6}$/.test(code)) notFound();
  return <PortfolioDividendBackfill code={code} />;
}
