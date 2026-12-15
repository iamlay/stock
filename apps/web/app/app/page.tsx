import type { Metadata } from "next";
import Link from "next/link";

import { SiteFooter, SiteHeader } from "@/components/chrome";
import {
  AppStoreDownloadButton,
  CopyAppStoreLinkButton,
  IosRegionCallout,
} from "@/components/ios-app-actions";
import { IosAppGallery } from "@/components/ios-app-gallery";
import {
  IOS_APP_META,
  IOS_DOWNLOAD_FAQS,
  IOS_DOWNLOAD_STEPS,
  IOS_NATIVE_HIGHLIGHTS,
  IOS_SCREENSHOTS,
} from "@/lib/ios-app";

export const metadata: Metadata = {
  title: "守息 iOS 客户端下载",
  description:
    "下载守息（StockLab 官方 iOS 客户端），随时追踪 ETF 估值分位、策略回测、私密持仓与分红日历。目前在非中国大陆地区 App Store 上架。",
  openGraph: {
    title: "守息 · StockLab 官方 iOS 客户端下载",
    description:
      "把 ETF 投研、规则回测与私密收息账本装进口袋。支持非中国大陆地区 App Store 下载。",
    type: "website",
    locale: "zh_CN",
  },
};

export default function IosAppDownloadPage() {
  const heroPrimary = IOS_SCREENSHOTS[0];
  const heroSecondary = IOS_SCREENSHOTS[1];

  return (
    <div className="min-h-screen bg-paper">
      <SiteHeader />

      <main>
        {/* Hero Section */}
        <section className="relative overflow-hidden border-b border-[#144a3a] bg-gradient-to-br from-[#0e4133] via-[#093227] to-[#06221a] text-paper">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 opacity-[0.12]"
            style={{
              backgroundImage:
                "linear-gradient(to right, rgba(226,195,139,0.28) 1px, transparent 1px), linear-gradient(to bottom, rgba(226,195,139,0.28) 1px, transparent 1px)",
              backgroundSize: "36px 36px",
            }}
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -right-24 top-8 h-96 w-96 rounded-full bg-[#E2C38B]/10 blur-3xl"
          />

          <div className="relative mx-auto grid max-w-6xl gap-12 px-6 py-14 lg:grid-cols-[1.15fr_0.85fr] lg:items-center lg:py-20">
            <div>
              {/* App Identity Header */}
              <div className="flex items-center gap-3.5">
                <div className="overflow-hidden rounded-[14px] border border-[#E2C38B]/40 shadow-lg">
                  <img
                    src="/icon.svg"
                    alt="守息 App 图标"
                    width={54}
                    height={54}
                    className="h-[54px] w-[54px]"
                  />
                </div>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-base font-semibold tracking-tight text-paper">
                      {IOS_APP_META.fullName}
                    </span>
                  </div>
                  <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-paper/70">
                    <span>{IOS_APP_META.minVersion}</span>
                    <span aria-hidden="true">·</span>
                    <span>{IOS_APP_META.priceLabel}</span>
                    <span aria-hidden="true">·</span>
                    <span className="text-[#F2D9A2]">{IOS_APP_META.regionBadge}</span>
                  </p>
                </div>
              </div>

              <h1 className="mt-7 font-serif text-[34px] leading-[1.18] tracking-tight text-paper sm:text-[46px]">
                把 ETF 投研与收息账本，
                <br />
                <span className="text-[#E9CF98]">装进口袋。</span>
              </h1>

              <p className="mt-5 max-w-xl text-sm leading-7 text-paper/78 sm:text-[15px]">
                「守息」是 StockLab 原生开发的 iOS 客户端，延续克制、透明的数据口径，并在移动端带来 Face ID 私密持仓锁、分红日历一键提醒、主屏幕小组件与券商截图识别，账号与会员权益与网页端实时互通。
              </p>

              {/* Prominent Region Alert before/with CTA */}
              <div className="mt-6 max-w-xl">
                <IosRegionCallout tone="dark" />
              </div>

              {/* CTA Row + QR Code */}
              <div className="mt-7 flex flex-col gap-4 sm:flex-row sm:items-stretch">
                <div className="flex flex-col justify-between gap-3">
                  <AppStoreDownloadButton variant="gold" />
                  <div className="flex flex-wrap items-center gap-2.5">
                    <CopyAppStoreLinkButton tone="dark" />
                    <a
                      href="#guide"
                      className="focus-ring inline-flex items-center gap-1 rounded-sm px-2 py-2 text-xs font-medium text-[#E9CF98] hover:text-paper hover:underline"
                    >
                      查看非大陆区下载步骤 ↓
                    </a>
                  </div>
                </div>

                <div className="flex items-center gap-3.5 rounded-sm border border-white/15 bg-white/[0.06] p-3 sm:ml-auto">
                  <div className="shrink-0 overflow-hidden rounded-[3px] bg-white p-1.5 shadow-sm">
                    <img
                      src={IOS_APP_META.qrImage}
                      alt="守息 iOS App Store 下载二维码"
                      width={88}
                      height={88}
                      className="h-[88px] w-[88px]"
                    />
                  </div>
                  <div className="text-xs leading-5">
                    <p className="font-medium text-paper">iPhone 扫码下载</p>
                    <p className="mt-0.5 text-[11px] text-paper/65">
                      打开 iPhone 相机扫码
                      <br />
                      直达 App Store 页面
                    </p>
                    <p className="mt-1 text-[10px] text-[#F2D9A2]">
                      需海外区 Apple ID
                    </p>
                  </div>
                </div>
              </div>
            </div>

            {/* Right: Staggered Real iPhone Visual */}
            <div className="relative mx-auto flex w-full max-w-[380px] items-center justify-center py-2">
              <div className="relative flex items-end justify-center">
                <div className="hidden w-[185px] -rotate-3 translate-x-6 translate-y-4 overflow-hidden rounded-xl border border-[#E2C38B]/20 bg-[#07261e] opacity-80 shadow-2xl sm:block">
                  <img
                    src={heroSecondary.src}
                    alt={`${IOS_APP_META.name} iOS 界面：${heroSecondary.title}`}
                    width={640}
                    height={1391}
                    className="block h-auto w-full"
                  />
                </div>
                <div className="relative z-10 w-[245px] overflow-hidden rounded-xl border border-[#E2C38B]/40 bg-[#07261e] shadow-[0_30px_70px_-20px_rgba(0,0,0,0.9)] sm:w-[250px] sm:-translate-x-4">
                  <img
                    src={heroPrimary.src}
                    alt={`${IOS_APP_META.name} iOS 界面：${heroPrimary.title}`}
                    width={640}
                    height={1391}
                    className="block h-auto w-full"
                  />
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Native Highlights */}
        <section className="border-b border-line bg-surface">
          <div className="mx-auto max-w-6xl px-6 py-16">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
              <div>
                <p className="text-xs font-medium uppercase tracking-[0.18em] text-jade">
                  Native iOS Experience
                </p>
                <h2 className="mt-2 font-serif text-3xl text-ink">
                  专为移动端打造的长期收息工具
                </h2>
              </div>
              <p className="max-w-sm text-sm leading-6 text-muted">
                不只是把网页搬进手机，而是把隐私保护、分红提醒与快速看盘做到顺手。
              </p>
            </div>

            <div className="mt-10 grid gap-px overflow-hidden rounded-sm border border-line bg-line md:grid-cols-2 lg:grid-cols-4">
              {IOS_NATIVE_HIGHLIGHTS.map((item) => (
                <article key={item.index} className="bg-surface p-6">
                  <div className="flex items-center justify-between">
                    <span className="tnum text-xs text-muted">{item.index}</span>
                    <span className="rounded-sm bg-jade-soft px-2 py-0.5 text-[11px] text-jade-deep">
                      {item.tag}
                    </span>
                  </div>
                  <h3 className="mt-5 text-base font-semibold text-ink">{item.title}</h3>
                  <p className="mt-2.5 text-sm leading-6 text-ink-soft">{item.body}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        {/* Full 6-Screen Real App Gallery */}
        <section className="border-b border-line">
          <div className="mx-auto max-w-6xl px-6 py-16">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
              <div>
                <p className="text-xs font-medium uppercase tracking-[0.18em] text-jade">
                  App Preview
                </p>
                <h2 className="mt-2 font-serif text-3xl text-ink">实机界面一览</h2>
              </div>
              <p className="max-w-md text-sm leading-6 text-muted">
                涵盖市场概览、ETF 投研、策略实验室、红利个股、自选提醒与私密收息账本六大核心场景。
              </p>
            </div>

            <div className="mt-10">
              <IosAppGallery />
            </div>
          </div>
        </section>

        {/* Non-Mainland China Download Guide */}
        <section id="guide" className="scroll-mt-20 border-b border-line bg-surface">
          <div className="mx-auto max-w-6xl px-6 py-16">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
              <div>
                <p className="text-xs font-medium uppercase tracking-[0.18em] text-amber">
                  Region Guide
                </p>
                <h2 className="mt-2 font-serif text-3xl text-ink">
                  非中国大陆区 App Store 下载指引
                </h2>
              </div>
              <span className="inline-flex w-fit items-center gap-1.5 rounded-sm border border-amber/35 bg-amber-soft px-2.5 py-1 text-xs font-medium text-amber">
                当前支持海外区 Apple ID（美 / 港 / 日 / 台 / 新等）
              </span>
            </div>

            <div className="mt-6">
              <IosRegionCallout tone="light" />
            </div>

            <div className="mt-8 grid gap-6 lg:grid-cols-3">
              {IOS_DOWNLOAD_STEPS.map((item) => (
                <div key={item.step} className="card p-6">
                  <div className="flex items-center justify-between">
                    <span className="tnum text-xs font-semibold text-jade-deep">
                      STEP {item.step}
                    </span>
                    <span className="h-1.5 w-1.5 rounded-full bg-jade" />
                  </div>
                  <h3 className="mt-4 text-base font-semibold text-ink">{item.title}</h3>
                  <p className="mt-2.5 text-sm leading-6 text-ink-soft">{item.body}</p>
                </div>
              ))}
            </div>

            {/* Mainland-only fallback tip */}
            <div className="mt-8 flex flex-col items-start justify-between gap-4 rounded-sm border border-line bg-paper p-5 sm:flex-row sm:items-center">
              <div className="max-w-2xl">
                <p className="text-sm font-semibold text-ink">
                  暂时没有非中国大陆区 Apple ID？
                </p>
                <p className="mt-1 text-xs leading-6 text-ink-soft">
                  您可以直接继续使用 StockLab 网页版，所有核心投研数据、策略回测与收息账本功能完全可用。在 iPhone Safari 中打开本站后点击底部「分享 → 添加到主屏幕」，即可像 App 一样一键打开。
                </p>
              </div>
              <Link
                href="/dashboard"
                className="focus-ring shrink-0 rounded-sm bg-ink px-4 py-2.5 text-xs font-medium text-paper transition-colors hover:bg-jade-deep"
              >
                直接使用网页工作台 →
              </Link>
            </div>
          </div>
        </section>

        {/* FAQ */}
        <section className="border-b border-line">
          <div className="mx-auto max-w-6xl px-6 py-16">
            <p className="text-xs font-medium uppercase tracking-[0.18em] text-jade">FAQ</p>
            <h2 className="mt-2 font-serif text-3xl text-ink">下载与使用常见问题</h2>

            <div className="mt-8 grid gap-4 md:grid-cols-2">
              {IOS_DOWNLOAD_FAQS.map((faq) => (
                <article key={faq.question} className="card p-6">
                  <h3 className="text-sm font-semibold leading-6 text-ink">{faq.question}</h3>
                  <p className="mt-2.5 text-xs leading-6 text-ink-soft">{faq.answer}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        {/* Final CTA */}
        <section className="border-b border-line bg-jade-soft/45">
          <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-6 px-6 py-10 md:flex-row md:items-center">
            <div>
              <p className="font-serif text-2xl text-ink">
                准备好在 iPhone 上使用「{IOS_APP_META.name}」了吗？
              </p>
              <p className="mt-1.5 text-xs leading-6 text-ink-soft">
                提醒：请确认 App Store 当前已登录非中国大陆地区 Apple ID。App ID：{IOS_APP_META.appId}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <AppStoreDownloadButton variant="ink" />
              <CopyAppStoreLinkButton tone="light" />
            </div>
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
