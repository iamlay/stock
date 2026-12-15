"use client";

import { useState } from "react";

import { IOS_APP_META, IOS_SCREENSHOTS } from "@/lib/ios-app";

export function IosAppGallery() {
  const [activeKey, setActiveKey] = useState<string>(IOS_SCREENSHOTS[0].key);
  const activeIndex = Math.max(
    0,
    IOS_SCREENSHOTS.findIndex((item) => item.key === activeKey),
  );
  const current = IOS_SCREENSHOTS[activeIndex] ?? IOS_SCREENSHOTS[0];

  function step(delta: number) {
    const next = (activeIndex + delta + IOS_SCREENSHOTS.length) % IOS_SCREENSHOTS.length;
    setActiveKey(IOS_SCREENSHOTS[next].key);
  }

  return (
    <div className="grid gap-8 lg:grid-cols-[0.95fr_1.05fr] lg:items-center">
      {/* Left: Feature Selector List */}
      <div className="space-y-2.5">
        {IOS_SCREENSHOTS.map((shot, idx) => {
          const selected = shot.key === current.key;
          return (
            <button
              key={shot.key}
              type="button"
              onClick={() => setActiveKey(shot.key)}
              aria-pressed={selected}
              className={[
                "focus-ring flex w-full cursor-pointer items-start gap-4 rounded-sm border p-4 text-left transition-all",
                selected
                  ? "border-jade bg-jade-soft/55 shadow-[0_8px_24px_-18px_rgba(11,122,92,0.45)]"
                  : "border-line bg-surface hover:border-ink/30",
              ].join(" ")}
            >
              <span
                className={[
                  "tnum mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-sm text-xs font-medium",
                  selected ? "bg-jade-deep text-paper" : "bg-paper text-muted",
                ].join(" ")}
              >
                0{idx + 1}
              </span>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-semibold text-ink">{shot.tab}</span>
                  <span className="text-xs text-muted">· {shot.title}</span>
                </div>
                <p className="mt-1 text-xs leading-5 text-ink-soft">{shot.caption}</p>
              </div>
            </button>
          );
        })}
      </div>

      {/* Right: Large Crisp Real Preview Stage */}
      <div className="relative overflow-hidden rounded-sm border border-[#144a3a] bg-gradient-to-b from-[#0e4133] to-[#06221a] px-6 py-8 text-paper">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 opacity-[0.1]"
          style={{
            backgroundImage:
              "linear-gradient(to right, rgba(226,195,139,0.3) 1px, transparent 1px), linear-gradient(to bottom, rgba(226,195,139,0.3) 1px, transparent 1px)",
            backgroundSize: "32px 32px",
          }}
        />
        <div className="relative flex flex-col items-center">
          <div className="flex w-full items-center justify-between text-xs text-paper/70">
            <span className="tnum">
              0{activeIndex + 1} / 0{IOS_SCREENSHOTS.length} · {current.tab}
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => step(-1)}
                aria-label="上一张截图"
                className="focus-ring cursor-pointer rounded-sm border border-white/15 bg-white/[0.06] px-2.5 py-1 text-paper/85 transition-colors hover:border-[#E2C38B]/60 hover:text-paper"
              >
                ←
              </button>
              <button
                type="button"
                onClick={() => step(1)}
                aria-label="下一张截图"
                className="focus-ring cursor-pointer rounded-sm border border-white/15 bg-white/[0.06] px-2.5 py-1 text-paper/85 transition-colors hover:border-[#E2C38B]/60 hover:text-paper"
              >
                →
              </button>
            </div>
          </div>

          <div className="mt-5 w-full max-w-[290px] overflow-hidden rounded-xl border border-[#E2C38B]/30 bg-[#07261e] shadow-[0_28px_60px_-20px_rgba(0,0,0,0.85)]">
            <img
              src={current.src}
              alt={`${IOS_APP_META.name} iOS 实机画面：${current.title}`}
              width={640}
              height={1391}
              className="block h-auto w-full object-cover"
            />
          </div>

          <p className="mt-4 text-center text-xs leading-5 text-paper/75">
            {current.caption}
          </p>
        </div>
      </div>
    </div>
  );
}
