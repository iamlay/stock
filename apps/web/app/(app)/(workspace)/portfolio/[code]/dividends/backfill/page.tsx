import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PortfolioDividendBackfill } from "@/components/portfolio-dividend-backfill";
import { isValidInstrumentCode } from "@/lib/markets";

export const metadata: Metadata = {
  title: "历史分红补录",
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
  if (!isValidInstrumentCode(code)) notFound();
  return <PortfolioDividendBackfill code={code} />;
}
