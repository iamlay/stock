import type { ReactNode } from "react";

import { SectionShell } from "@/components/section-shell";

export default function WorkspaceLayout({ children }: { children: ReactNode }) {
  return <SectionShell section="workspace">{children}</SectionShell>;
}
