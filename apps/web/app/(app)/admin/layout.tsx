import type { ReactNode } from "react";

import { SectionShell } from "@/components/section-shell";

export default function AdminSectionLayout({ children }: { children: ReactNode }) {
  return <SectionShell section="admin">{children}</SectionShell>;
}
