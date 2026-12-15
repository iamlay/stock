"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { AppleLogoIcon } from "@/components/ios-app-actions";
import { IOS_APP_META } from "@/lib/ios-app";

const STORAGE_KEY = "stocklab.ios_promo_dismissed.v1";

export function IosAppPromoBanner() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    try {
      const dismissed = window.localStorage.getItem(STORAGE_KEY);
      if (!dismissed) {
        setVisible(true);
      }
    } catch {
      setVisible(true);
    }
  }, []);

  function dismiss() {
    setVisible(false);
    try {
      window.localStorage.setItem(STORAGE_KEY, "1");
    } catch {
      // ignore storage failures
    }
  }

  if (!visible) return null;

  return (
    <div className="border-b border-line bg-[#0a362a] text-paper">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-2 text-xs sm:px-6">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 font-medium text-paper">
            <AppleLogoIcon className="h-3.5 w-3.5 text-[#E9CF98]" />
            <span>「{IOS_APP_META.name}」iOS 客户端已上架</span>
          </span>
          <span className="rounded-sm border border-[#E2C38B]/40 bg-[#E2C38B]/15 px-1.5 py-0.5 text-[11px] font-medium text-[#F2D9A2]">
            {IOS_APP_META.regionBadge}
          </span>
          <span className="hidden text-paper/70 lg:inline">
            支持 Face ID 私密持仓锁、分红日历提醒与桌面小组件，账号实时同步
          </span>
        </div>

        <div className="flex shrink-0 items-center gap-3">
          <Link
            href="/app"
            className="focus-ring rounded-sm bg-[#E9CF98] px-2.5 py-1 text-[11px] font-semibold text-[#082920] transition-colors hover:bg-[#f2ddb0]"
          >
            扫码与下载指引 →
          </Link>
          <button
            type="button"
            onClick={dismiss}
            aria-label="关闭 iOS 客户端提示"
            className="focus-ring cursor-pointer rounded-sm p-1 text-paper/60 transition-colors hover:bg-white/10 hover:text-paper"
          >
            <svg viewBox="0 0 16 16" fill="none" className="h-3.5 w-3.5" aria-hidden="true">
              <path
                d="M4 4l8 8M12 4l-8 8"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinecap="round"
              />
            </svg>
          </button>
        </div>
      </div>
    </div>
  );
}
