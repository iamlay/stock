import type { ReactNode } from "react";

import { SectionShell } from "@/components/section-shell";

export default function StocksSectionLayout({ children }: { children: ReactNode }) {
  return <SectionShell section="stocks">{children}</SectionShell>;
}
