"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import {
  SIDEBAR_CONFIGS,
  isSidebarItemActive,
  shouldHideSidebar,
  type SidebarSectionKey,
} from "@/lib/navigation";

export function SectionShell({
  section,
  children,
}: {
  section: SidebarSectionKey;
  children: ReactNode;
}) {
  const pathname = usePathname() ?? "/";
  if (shouldHideSidebar(section, pathname)) {
    return <>{children}</>;
  }

  const config = SIDEBAR_CONFIGS[section];
  const flatItems = config.groups.flatMap((group) => group.items);

  return (
    <div className="space-y-5 lg:flex lg:items-start lg:gap-7 lg:space-y-0">
      {/* Mobile & Tablet (< lg): horizontal scrollable sub-navigation */}
      <nav
        aria-label={`${config.title}子导航`}
        className="no-scrollbar -mx-4 flex items-center gap-1.5 overflow-x-auto border-b border-line px-4 pb-3 sm:-mx-6 sm:px-6 lg:hidden"
      >
        {flatItems.map((item) => {
          const active = isSidebarItemActive(item, pathname);
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={[
                "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-sm border px-3 py-1.5 text-sm transition-colors",
                active
                  ? "border-ink bg-ink font-medium text-paper"
                  : "border-line bg-surface text-ink-soft hover:border-ink/40 hover:text-ink",
              ].join(" ")}
            >
              <span>{item.short ?? item.label}</span>
              {item.badge ? (
                <span
                  className={[
                    "rounded-sm px-1 py-0.5 text-[10px] leading-none",
                    active
                      ? "bg-paper/20 text-paper"
                      : "bg-amber-soft text-amber",
                  ].join(" ")}
                >
                  {item.badge}
                </span>
              ) : null}
            </Link>
          );
        })}
      </nav>

      {/* Desktop (>= lg): sticky left sidebar */}
      <aside
        aria-label={`${config.title}菜单`}
        className="hidden lg:sticky lg:top-20 lg:block lg:w-52 lg:shrink-0"
      >
        <div className="rounded-sm border border-line bg-surface/90 p-3">
          <div className="border-b border-line/80 px-2 pb-2.5">
            <p className="text-sm font-semibold text-ink">{config.title}</p>
            <p className="mt-0.5 text-[11px] leading-4 text-muted">{config.description}</p>
          </div>

          <div className="mt-3 space-y-4">
            {config.groups.map((group, idx) => (
              <div key={group.title ?? idx}>
                {group.title ? (
                  <p className="mb-1.5 px-2 text-[11px] font-medium tracking-wide text-muted">
                    {group.title}
                  </p>
                ) : null}
                <ul className="space-y-1">
                  {group.items.map((item) => {
                    const active = isSidebarItemActive(item, pathname);
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          aria-current={active ? "page" : undefined}
                          className={[
                            "group relative flex items-center justify-between rounded-sm px-2.5 py-2 text-sm transition-colors",
                            active
                              ? "bg-jade-soft font-medium text-jade-deep"
                              : "text-ink-soft hover:bg-black/[0.04] hover:text-ink",
                          ].join(" ")}
                        >
                          {active ? (
                            <span
                              aria-hidden="true"
                              className="absolute bottom-1.5 left-0 top-1.5 w-0.5 rounded-full bg-jade"
                            />
                          ) : null}
                          <span className="truncate">{item.label}</span>
                          {item.badge ? (
                            <span
                              className={[
                                "ml-2 shrink-0 rounded-sm px-1.5 py-0.5 text-[10px] leading-none",
                                active
                                  ? "bg-jade/15 text-jade-deep"
                                  : "bg-amber-soft text-amber",
                              ].join(" ")}
                            >
                              {item.badge}
                            </span>
                          ) : null}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </div>
        </div>
      </aside>

      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}
