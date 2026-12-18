import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PortfolioPanel } from "@/components/portfolio-panel";
import { isValidInstrumentCode } from "@/lib/markets";

export const metadata: Metadata = {
  title: "买卖记录",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};
export const dynamic = "force-dynamic";

export default async function PortfolioTransactionsPage({
  params,
}: {
  params: Promise<{ code: string }>;
}) {
  const { code } = await params;
  if (!isValidInstrumentCode(code)) notFound();
  return <PortfolioPanel selectedCode={code} initialView="transactions" />;
}
