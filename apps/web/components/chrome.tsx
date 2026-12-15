"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { AuthNavActions } from "@/components/auth-nav";
import { ContextLink } from "@/components/context-link";
import { AppleLogoIcon } from "@/components/ios-app-actions";
import { IOS_APP_META, IOS_APP_STORE_URL } from "@/lib/ios-app";
import {
  PRIMARY_NAV,
  isPrimaryNavActive,
  type PrimaryNavKey,
} from "@/lib/navigation";

function NavIcon({ name, active }: { name: PrimaryNavKey; active: boolean }) {
  const stroke = active ? "currentColor" : "currentColor";
  const strokeWidth = active ? 2 : 1.7;
  switch (name) {
    case "dashboard":
      return (
        <svg viewBox="0 0 20 20" fill="none" className="h-[18px] w-[18px]" aria-hidden="true">
          <rect x="2.75" y="2.75" width="6" height="6" rx="1" stroke={stroke} strokeWidth={strokeWidth} />
          <rect x="11.25" y="2.75" width="6" height="6" rx="1" stroke={stroke} strokeWidth={strokeWidth} />
          <rect x="2.75" y="11.25" width="6" height="6" rx="1" stroke={stroke} strokeWidth={strokeWidth} />
          <rect x="11.25" y="11.25" width="6" height="6" rx="1" stroke={stroke} strokeWidth={strokeWidth} />
        </svg>
      );
    case "etf":
      return (
        <svg viewBox="0 0 20 20" fill="none" className="h-[18px] w-[18px]" aria-hidden="true">
          <path d="M3 15.5h14" stroke={stroke} strokeWidth={strokeWidth} strokeLinecap="round" />
          <path d="M5.5 15.5V10.5M10 15.5V6.5M14.5 15.5V4.5" stroke={stroke} strokeWidth={strokeWidth} strokeLinecap="round" />
        </svg>
      );
    case "stocks":
      return (
        <svg viewBox="0 0 20 20" fill="none" className="h-[18px] w-[18px]" aria-hidden="true">
          <path
            d="M3 13.5 7.2 9.3l3.1 2.8L17 5.5"
            stroke={stroke}
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <path d="M13.5 5.5H17V9" stroke={stroke} strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      );
    case "strategies":
      return (
        <svg viewBox="0 0 20 20" fill="none" className="h-[18px] w-[18px]" aria-hidden="true">
          <path d="M7.5 3.5h5M8.5 3.5v4.2L4.7 14a1.5 1.5 0 0 0 1.3 2.25h8A1.5 1.5 0 0 0 15.3 14l-3.8-6.3V3.5" stroke={stroke} strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      );
    case "workspace":
      return (
        <svg viewBox="0 0 20 20" fill="none" className="h-[18px] w-[18px]" aria-hidden="true">
          <rect x="2.75" y="4.75" width="14.5" height="11" rx="1.5" stroke={stroke} strokeWidth={strokeWidth} />
          <path d="M7 4.75V3.5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v1.25M2.75 9.25h14.5" stroke={stroke} strokeWidth={strokeWidth} />
        </svg>
      );
  }
}

export function AppNav() {
  const pathname = usePathname() ?? "/";

  return (
    <nav aria-label="主导航" className="hidden min-w-0 items-center gap-1 md:flex">
      {PRIMARY_NAV.map((item) => {
        const active = isPrimaryNavActive(item, pathname);
        return (
          <Link
            key={item.key}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={[
              "whitespace-nowrap rounded-sm px-3 py-2 text-sm transition-colors",
              active
                ? "bg-jade-soft font-medium text-jade-deep"
                : "text-ink-soft hover:bg-black/[0.04] hover:text-ink",
            ].join(" ")}
          >
            {item.label}
          </Link>
        );
      })}
    </nav>
  );
}

export function MobileBottomNav() {
  const pathname = usePathname() ?? "/";

  return (
    <nav
      aria-label="底部主导航"
      className="fixed inset-x-0 bottom-0 z-40 border-t border-line bg-paper/95 backdrop-blur md:hidden"
      style={{ paddingBottom: "env(safe-area-inset-bottom, 0px)" }}
    >
      <div className="mx-auto grid h-14 max-w-lg grid-cols-5">
        {PRIMARY_NAV.map((item) => {
          const active = isPrimaryNavActive(item, pathname);
          return (
            <Link
              key={item.key}
              href={item.href}
              aria-current={active ? "page" : undefined}
              className={[
                "relative flex flex-col items-center justify-center gap-0.5 text-[11px] transition-colors",
                active ? "font-medium text-jade-deep" : "text-muted hover:text-ink",
              ].join(" ")}
            >
              {active ? (
                <span
                  aria-hidden="true"
                  className="absolute top-0 h-0.5 w-8 rounded-full bg-jade"
                />
              ) : null}
              <NavIcon name={item.key} active={active} />
              <span className="leading-none">{item.short}</span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}

export function Logo({ compact = false }: { compact?: boolean }) {
  return (
    <Link href="/" aria-label="StockLab 首页" className="flex items-center gap-2 focus-ring sm:gap-2.5">
      <img src="/icon.svg" alt="" width={30} height={30} className="h-7 w-7 shrink-0 sm:h-8 sm:w-8" />
      {!compact ? (
        <span className="text-[15px] font-semibold tracking-tight text-ink">
          Stock<span className="text-jade">Lab</span>
        </span>
      ) : null}
    </Link>
  );
}

export function SiteHeader() {
  return (
    <header className="sticky top-0 z-40 border-b border-line bg-paper/90 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-6 px-4 sm:px-6">
        <Logo />
        <nav className="hidden items-center gap-7 text-sm text-ink-soft md:flex">
          <Link href="/dashboard" className="hover:text-ink">
            市场概览
          </Link>
          <Link href="/etf" className="hover:text-ink">
            ETF 投研
          </Link>
          <Link href="/stocks" className="hover:text-ink">
            股票投研
          </Link>
          <Link href="/strategies" className="hover:text-ink">
            策略回测
          </Link>
          <ContextLink href="/pricing" className="hover:text-ink">
            会员
          </ContextLink>
          <Link
            href="/app"
            className="inline-flex items-center gap-1.5 font-medium text-jade-deep transition-colors hover:text-ink"
          >
            <AppleLogoIcon className="h-3.5 w-3.5" />
            <span>iOS App</span>
            <span className="rounded-sm bg-amber-soft px-1.5 py-0.5 text-[10px] font-semibold leading-none text-amber">
              新
            </span>
          </Link>
        </nav>
        <div className="flex items-center gap-2 sm:gap-3">
          <Link
            href="/app"
            className="focus-ring inline-flex items-center gap-1 rounded-sm border border-jade/35 bg-jade-soft/75 px-2.5 py-2 text-xs font-medium text-jade-deep transition-colors hover:border-jade md:hidden"
          >
            <AppleLogoIcon className="h-3.5 w-3.5" />
            <span>iOS App</span>
          </Link>
          <AuthNavActions variant="site" />
          <Link
            href="/dashboard"
            className="rounded-sm bg-ink px-3 py-2 text-xs font-medium text-paper transition-colors hover:bg-jade-deep sm:px-3.5 sm:text-sm"
          >
            进入工作台
          </Link>
        </div>
      </div>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="border-t border-line bg-paper">
      <div className="mx-auto max-w-6xl px-6 py-10">
        <div className="flex flex-col gap-6 md:flex-row md:items-start md:justify-between">
          <div className="max-w-md">
            <Logo />
            <p className="mt-3 text-sm leading-6 text-muted">
              面向稳健型投资者的 A 股 ETF 与红利个股投研工具。数据、估值与策略规则全部公开口径，不构成投资建议。
            </p>
          </div>
          <div className="flex flex-wrap gap-10 text-sm">
            <div className="space-y-2">
              <p className="font-medium text-ink">产品</p>
              <Link href="/dashboard" className="block text-muted hover:text-ink">
                市场概览
              </Link>
              <Link href="/etf" className="block text-muted hover:text-ink">
                ETF 投研
              </Link>
              <Link href="/stocks" className="block text-muted hover:text-ink">
                股票投研
              </Link>
              <Link href="/strategies" className="block text-muted hover:text-ink">
                策略回测
              </Link>
            </div>
            <div className="space-y-2">
              <p className="font-medium text-ink">客户端</p>
              <Link href="/app" className="block text-jade-deep hover:underline">
                守息 iOS 端下载指引
              </Link>
              <a
                href={IOS_APP_STORE_URL}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-muted hover:text-ink"
              >
                <AppleLogoIcon className="h-3.5 w-3.5" />
                <span>App Store 直达 ↗</span>
              </a>
              <p className="max-w-[180px] text-[11px] leading-4 text-amber">
                {IOS_APP_META.regionBadge}
              </p>
            </div>
            <div className="space-y-2">
              <p className="font-medium text-ink">关于</p>
              <ContextLink href="/pricing" className="block text-muted hover:text-ink">
                会员与支付
              </ContextLink>
              <ContextLink href="/login" className="block text-muted hover:text-ink">
                登录
              </ContextLink>
              <a href="mailto:1187074543@qq.com" className="block text-muted hover:text-ink">
                联系我们
              </a>
            </div>
            <div className="space-y-2">
              <p className="font-medium text-ink">法律</p>
              <Link href="/legal/terms" className="block text-muted hover:text-ink">
                用户协议
              </Link>
              <Link href="/legal/privacy" className="block text-muted hover:text-ink">
                隐私政策
              </Link>
              <Link href="/legal/disclaimer" className="block text-muted hover:text-ink">
                免责声明
              </Link>
            </div>
          </div>
        </div>
        <div className="mt-8 border-t border-line pt-5 text-xs leading-6 text-muted">
          <p>市场有风险，投资需谨慎。所有回测均为历史规则推演，不代表未来收益，不构成任何投资建议。</p>
          <p className="mt-1">© {new Date().getFullYear()} StockLab · 历史回测不代表未来收益。</p>
        </div>
      </div>
    </footer>
  );
}
