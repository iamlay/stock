"use client";

import { useState } from "react";

import { IOS_APP_META, IOS_APP_STORE_URL } from "@/lib/ios-app";

export function AppleLogoIcon({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
      <path d="M16.365 12.66c-.022-2.208 1.805-3.274 1.887-3.326-1.033-1.51-2.637-1.711-3.204-1.734-1.351-.141-2.656.809-3.344.809-.7 0-1.76-.793-2.902-.771-1.483.022-2.861.872-3.622 2.2-1.558 2.7-.397 6.687 1.106 8.875.736 1.069 1.61 2.264 2.757 2.222 1.11-.044 1.53-.711 2.875-.711 1.338 0 1.724.711 2.888.688 1.201-.022 1.958-1.084 2.687-2.16.854-1.24 1.203-2.448 1.221-2.51-.027-.011-2.326-.893-2.348-3.582ZM14.17 6.135c.611-.746 1.025-1.773.911-2.811-.882.037-1.964.594-2.596 1.335-.558.647-1.052 1.696-.921 2.707.984.076 1.995-.491 2.606-1.231Z" />
    </svg>
  );
}

export function GlobeNoticeIcon({ className = "h-4 w-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 20 20" fill="none" className={className} aria-hidden="true">
      <circle cx="10" cy="10" r="7.25" stroke="currentColor" strokeWidth="1.5" />
      <path
        d="M2.9 10h14.2M10 2.75c2.05 2.05 3.15 4.47 3.15 7.25S12.05 15.2 10 17.25C7.95 15.2 6.85 12.78 6.85 10S7.95 4.8 10 2.75Z"
        stroke="currentColor"
        strokeWidth="1.4"
      />
    </svg>
  );
}

export function AppStoreDownloadButton({
  variant = "gold",
  size = "md",
  className = "",
}: {
  variant?: "gold" | "ink" | "paper";
  size?: "sm" | "md";
  className?: string;
}) {
  const styles = {
    gold: "bg-[#E9CF98] text-[#082920] hover:bg-[#f2ddb0] shadow-[0_12px_30px_-14px_rgba(233,207,152,0.55)]",
    ink: "bg-ink text-paper hover:bg-jade-deep shadow-[0_14px_30px_-18px_rgba(18,24,31,0.65)]",
    paper: "bg-paper text-[#082920] hover:bg-white shadow-[0_12px_28px_-14px_rgba(0,0,0,0.45)]",
  }[variant];

  const padding = size === "sm" ? "px-3.5 py-2" : "px-5 py-3";

  return (
    <a
      href={IOS_APP_STORE_URL}
      target="_blank"
      rel="noopener noreferrer"
      className={[
        "focus-ring group inline-flex items-center gap-3 rounded-sm font-medium transition-all",
        styles,
        padding,
        className,
      ].join(" ")}
    >
      <AppleLogoIcon className={size === "sm" ? "h-4 w-4 shrink-0" : "h-5 w-5 shrink-0"} />
      <span className="flex flex-col text-left leading-tight">
        <span className="text-[10px] font-normal tracking-wide opacity-75">
          App Store · 非中国大陆区
        </span>
        <span className={size === "sm" ? "text-xs font-semibold" : "text-sm font-semibold"}>
          前往下载「{IOS_APP_META.name}」iOS 版
        </span>
      </span>
      <span
        aria-hidden="true"
        className="ml-0.5 text-sm transition-transform group-hover:translate-x-0.5"
      >
        ↗
      </span>
    </a>
  );
}

export function CopyAppStoreLinkButton({
  tone = "dark",
  className = "",
}: {
  tone?: "dark" | "light";
  className?: string;
}) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(IOS_APP_STORE_URL);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2200);
    } catch {
      // Fallback for restricted clipboard contexts
      const textarea = document.createElement("textarea");
      textarea.value = IOS_APP_STORE_URL;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      try {
        document.execCommand("copy");
        setCopied(true);
        window.setTimeout(() => setCopied(false), 2200);
      } finally {
        document.body.removeChild(textarea);
      }
    }
  }

  const toneClass =
    tone === "dark"
      ? "border-white/20 bg-white/[0.06] text-paper/85 hover:border-[#E2C38B]/60 hover:bg-white/[0.11] hover:text-paper"
      : "border-line bg-surface text-ink-soft hover:border-ink hover:text-ink";

  return (
    <button
      type="button"
      onClick={handleCopy}
      className={[
        "focus-ring inline-flex cursor-pointer items-center gap-1.5 rounded-sm border px-3.5 py-2.5 text-xs font-medium transition-colors",
        toneClass,
        className,
      ].join(" ")}
    >
      {copied ? (
        <>
          <svg viewBox="0 0 16 16" fill="none" className="h-3.5 w-3.5 text-[#5fd3ac]" aria-hidden="true">
            <path
              d="M3.2 8.4 6.5 11.7 13 4.8"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          <span>已复制 App Store 链接</span>
        </>
      ) : (
        <>
          <svg viewBox="0 0 16 16" fill="none" className="h-3.5 w-3.5" aria-hidden="true">
            <rect x="5.5" y="5.5" width="7.5" height="7.5" rx="1.2" stroke="currentColor" strokeWidth="1.35" />
            <path
              d="M10.5 5.5V3.8A1.3 1.3 0 0 0 9.2 2.5H3.8A1.3 1.3 0 0 0 2.5 3.8v5.4a1.3 1.3 0 0 0 1.3 1.3h1.7"
              stroke="currentColor"
              strokeWidth="1.35"
            />
          </svg>
          <span>复制链接发到手机</span>
        </>
      )}
    </button>
  );
}

export function IosRegionCallout({
  tone = "dark",
  compact = false,
}: {
  tone?: "dark" | "light";
  compact?: boolean;
}) {
  const boxClass =
    tone === "dark"
      ? "border-[#E2C38B]/35 bg-[#E2C38B]/[0.09] text-paper/90"
      : "border-amber/35 bg-amber-soft/75 text-ink";

  const titleClass = tone === "dark" ? "text-[#F2D9A2]" : "text-amber";
  const bodyClass = tone === "dark" ? "text-paper/75" : "text-ink-soft";

  return (
    <div className={`rounded-sm border ${compact ? "p-3.5" : "p-4"} ${boxClass}`}>
      <div className="flex items-start gap-2.5">
        <span className={`mt-0.5 shrink-0 ${titleClass}`}>
          <GlobeNoticeIcon className="h-4 w-4" />
        </span>
        <div className="min-w-0 text-xs leading-5">
          <p className={`font-semibold ${titleClass}`}>
            上架地区说明：仅限非中国大陆区 App Store
          </p>
          <p className={`mt-1 ${bodyClass}`}>
            {compact
              ? "支持美区、港区、日区、台区、新加坡区等海外 Apple ID 搜索「守息」或直接下载；中国大陆区 Apple ID 暂不可见。下载后切回原账号仍可正常使用。"
              : IOS_APP_META.regionDetailedNote}
          </p>
        </div>
      </div>
    </div>
  );
}
