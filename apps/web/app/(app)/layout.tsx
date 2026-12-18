import { Suspense, type ReactNode } from "react";
import Link from "next/link";

import { AuthNavActions } from "@/components/auth-nav";
import { AppNav, Logo, MobileBottomNav } from "@/components/chrome";
import { AppleLogoIcon } from "@/components/ios-app-actions";
import { IosAppPromoBanner } from "@/components/ios-app-promo-banner";
import { MarketSwitcher } from "@/components/market-switcher";
import { IOS_APP_META } from "@/lib/ios-app";

export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen bg-paper">
      <IosAppPromoBanner />

      <header className="sticky top-0 z-40 border-b border-line bg-paper/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-3 px-4 sm:gap-4 sm:px-6">
          <div className="shrink-0">
            <Logo />
          </div>
          <div className="ml-1 hidden h-5 w-px shrink-0 bg-line md:block" />
          <AppNav />
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <Suspense fallback={null}>
              <MarketSwitcher />
            </Suspense>
            <Link
              href="/app"
              title={`下载「${IOS_APP_META.name}」iOS 客户端（${IOS_APP_META.regionBadge}）`}
              className="focus-ring hidden h-8 items-center gap-1.5 whitespace-nowrap rounded-sm border border-line bg-surface/70 px-2.5 text-xs font-medium text-ink-soft transition-colors hover:border-jade/50 hover:bg-jade-soft/50 hover:text-jade-deep lg:inline-flex"
            >
              <AppleLogoIcon className="h-3.5 w-3.5" />
              <span>iOS App</span>
            </Link>
            <AuthNavActions />
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 sm:py-8">{children}</main>

      <footer className="mx-auto max-w-7xl px-4 pb-24 sm:px-6 md:pb-10">
        <div className="flex flex-col justify-between gap-2 border-t border-line pt-5 text-xs leading-6 text-muted sm:flex-row sm:items-center">
          <p>
            行情与规模来自本地数据管道；分类热力按重点 ETF 分类等权；市场温度为估算。历史回测不代表未来收益，不构成投资建议。
          </p>
          <Link
            href="/app"
            className="inline-flex shrink-0 items-center gap-1 font-medium text-jade-deep hover:underline"
          >
            <AppleLogoIcon className="h-3.5 w-3.5" />
            <span>守息 iOS 端（非大陆区 App Store）→</span>
          </Link>
        </div>
      </footer>

      <MobileBottomNav />
    </div>
  );
}
