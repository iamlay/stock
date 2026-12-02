import type { ReactNode } from "react";

import { SectionShell } from "@/components/section-shell";

export default function EtfSectionLayout({ children }: { children: ReactNode }) {
  return <SectionShell section="etf">{children}</SectionShell>;
}
