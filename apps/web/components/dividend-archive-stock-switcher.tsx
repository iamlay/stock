"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { searchStocks, type Stock } from "@/lib/stocks";

export function DividendArchiveStockSwitcher({
  currentCode,
}: {
  currentCode: string;
}) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Stock[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const trimmed = query.trim();
    if (!trimmed) {
      setResults([]);
      return;
    }
    let active = true;
    setLoading(true);
    const timer = window.setTimeout(() => {
      searchStocks(trimmed)
        .then((items) => {
          if (active) setResults(items.slice(0, 8));
        })
        .finally(() => {
          if (active) setLoading(false);
        });
    }, 220);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query]);

  return (
    <div className="relative">
      <div className="flex items-center gap-2">
        <div className="relative flex-1">
          <svg
            viewBox="0 0 20 20"
            fill="none"
            aria-hidden="true"
            className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
          >
            <circle cx="9" cy="9" r="5.5" stroke="currentColor" strokeWidth="1.5" />
            <path d="M13.2 13.2L17 17" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索其他股票名称或代码对比分红档案…"
            aria-label="搜索股票分红档案"
            className="w-full rounded-xl border border-line bg-surface py-2.5 pl-9 pr-3 text-sm outline-none focus:border-jade"
          />
        </div>
        <span className="shrink-0 rounded-xl bg-amber px-3.5 py-2.5 text-xs font-medium text-white">
          A股
        </span>
      </div>

      {query.trim() ? (
        <div className="absolute left-0 right-0 top-full z-20 mt-1.5 max-h-72 overflow-y-auto rounded-2xl border border-line bg-surface p-1.5 shadow-xl">
          {loading ? (
            <p className="px-3 py-3 text-xs text-muted">正在搜索…</p>
          ) : results.length === 0 ? (
            <p className="px-3 py-3 text-xs text-muted">未找到匹配的 A 股标的</p>
          ) : (
            results.map((item) => (
              <button
                key={item.code}
                type="button"
                onClick={() => {
                  setQuery("");
                  setResults([]);
                  if (item.code !== currentCode) {
                    router.push(`/portfolio/${item.code}/dividends/archive`);
                  }
                }}
                className="flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-left text-sm hover:bg-paper"
              >
                <span>
                  <strong className="font-medium">{item.name}</strong>
                  <span className="tnum ml-2 text-xs text-muted">
                    {item.code}
                  </span>
                </span>
                <span className="tnum text-xs text-amber">
                  {item.dividend_yield_ttm != null
                    ? `股息率 ${item.dividend_yield_ttm.toFixed(2)}%`
                    : item.industry || "查看档案"}
                </span>
              </button>
            ))
          )}
        </div>
      ) : null}
    </div>
  );
}
