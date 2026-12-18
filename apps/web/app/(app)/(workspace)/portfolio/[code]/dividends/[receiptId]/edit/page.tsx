import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PortfolioDividendAdd } from "@/components/portfolio-dividend-add";
import { isValidInstrumentCode } from "@/lib/markets";

export const metadata: Metadata = {
  title: "修改到账分红",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};
export const dynamic = "force-dynamic";

export default async function DividendEditPage({
  params,
}: {
  params: Promise<{ code: string; receiptId: string }>;
}) {
  const { code, receiptId } = await params;
  if (!isValidInstrumentCode(code) || !/^[0-9a-f-]{36}$/i.test(receiptId)) notFound();
  return <PortfolioDividendAdd code={code} receiptId={receiptId} />;
}
