"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import {
  isMarketListPathname,
  isWorkspacePathname,
  MARKET_STORAGE_KEY,
  marketLabel,
  parseMarket,
  type MarketCode,
} from "@/lib/markets";

export function MarketSwitcher() {
  const pathname = usePathname();
  const router = useRouter();
  const searchParams = useSearchParams();
  const [open, setOpen] = useState(false);
  const [market, setMarket] = useState<MarketCode>(() =>
    parseMarket(searchParams.get("market")),
  );
  const ref = useRef<HTMLDivElement>(null);

  const hidden = isWorkspacePathname(pathname);

  useEffect(() => {
    const fromUrl = searchParams.get("market");
    if (fromUrl) {
      const next = parseMarket(fromUrl);
      setMarket(next);
      try {
        window.localStorage.setItem(MARKET_STORAGE_KEY, next);
      } catch {
        /* ignore storage errors */
      }
      return;
    }
    try {
      const saved = window.localStorage.getItem(MARKET_STORAGE_KEY);
      if (saved === "TW" && !hidden) {
        setMarket("TW");
        if (isMarketListPathname(pathname)) {
          const params = new URLSearchParams(searchParams.toString());
          params.set("market", "TW");
          router.replace(`${pathname}?${params.toString()}`);
        }
      } else {
        setMarket("CN");
      }
    } catch {
      setMarket("CN");
    }
  }, [pathname, router, searchParams, hidden]);

  useEffect(() => {
    function onDocClick(event: MouseEvent) {
      if (ref.current && !ref.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    if (open) {
      document.addEventListener("mousedown", onDocClick);
      return () => document.removeEventListener("mousedown", onDocClick);
    }
  }, [open]);

  if (hidden) return null;

  function selectMarket(next: MarketCode) {
    setOpen(false);
    setMarket(next);
    try {
      window.localStorage.setItem(MARKET_STORAGE_KEY, next);
    } catch {
      /* ignore storage errors */
    }
    const params = new URLSearchParams(searchParams.toString());
    if (next === "CN") {
      params.delete("market");
    } else {
      params.set("market", next);
    }
    // Reset pagination / market-specific filters when switching markets
    params.delete("page");
    params.delete("category");
    params.delete("industry");
    params.delete("code");
    const qs = params.toString();
    router.push(qs ? `${pathname}?${qs}` : pathname);
  }

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="listbox"
        aria-expanded={open}
        title="切换研究市场"
        className="focus-ring inline-flex h-8 items-center gap-1 whitespace-nowrap rounded-full border border-jade/30 bg-jade-soft/70 px-2.5 text-xs font-medium text-jade-deep transition-colors hover:bg-jade-soft"
      >
        <span>{marketLabel(market)}</span>
        <span aria-hidden="true" className="text-[10px] leading-none">
          ▾
        </span>
      </button>

      {open ? (
        <div
          role="listbox"
          aria-label="选择市场"
          className="absolute right-0 top-10 z-50 w-44 rounded-lg border border-line bg-surface p-1 text-xs shadow-lg"
        >
          {(
            [
              ["CN", "A股（CNY）"],
              ["TW", "台股（TWD）"],
            ] as const
          ).map(([code, label]) => (
            <button
              key={code}
              type="button"
              role="option"
              aria-selected={market === code}
              onClick={() => selectMarket(code)}
              className={`flex w-full items-center justify-between rounded-md px-2.5 py-2 text-left transition-colors ${
                market === code
                  ? "bg-jade-soft/70 font-semibold text-jade-deep"
                  : "text-ink-soft hover:bg-paper"
              }`}
            >
              <span>{label}</span>
              <span>{market === code ? "✓" : ""}</span>
            </button>
          ))}
          <div className="my-1 border-t border-line" />
          <div className="flex items-center justify-between px-2.5 py-1.5 text-muted opacity-65">
            <span>港股（HKD）</span>
            <span>规划中</span>
          </div>
          <div className="flex items-center justify-between px-2.5 py-1.5 text-muted opacity-65">
            <span>美股（USD）</span>
            <span>规划中</span>
          </div>
        </div>
      ) : null}
    </div>
  );
}
