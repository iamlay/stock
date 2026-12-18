import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { PortfolioDividendRecords } from "@/components/portfolio-dividend-records";
import { isValidInstrumentCode } from "@/lib/markets";

export const metadata: Metadata = {
  title: "到账分红",
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};
export const dynamic = "force-dynamic";

export default async function DividendRecordsPage({
  params,
}: {
  params: Promise<{ code: string }>;
}) {
  const { code } = await params;
  if (!isValidInstrumentCode(code)) notFound();
  return <PortfolioDividendRecords code={code} />;
}
