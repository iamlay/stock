import type { ReactNode } from "react";

import { SectionShell } from "@/components/section-shell";

export default function StrategiesLayout({ children }: { children: ReactNode }) {
  return <SectionShell section="strategies">{children}</SectionShell>;
}
