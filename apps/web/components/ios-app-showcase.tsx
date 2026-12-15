"use client";

import Link from "next/link";
import { useState } from "react";

import {
  AppStoreDownloadButton,
  CopyAppStoreLinkButton,
  IosRegionCallout,
} from "@/components/ios-app-actions";
import { IOS_APP_META, IOS_SCREENSHOTS } from "@/lib/ios-app";

const HOME_TABS = IOS_SCREENSHOTS.slice(0, 4);

const QUICK_PERKS = [
  "Face ID 私密持仓锁",
  "分红日历一键提醒",
  "主屏幕自选小组件",
  "网页端数据实时同步",
] as const;

export function IosAppShowcase() {
  const [activeKey, setActiveKey] = useState<string>(HOME_TABS[0].key);
  const current = HOME_TABS.find((item) => item.key === activeKey) ?? HOME_TABS[0];

  return (
    <section id="ios-app" className="scroll-mt-20 border-b border-line bg-surface">
      <div className="mx-auto max-w-6xl px-6 py-16 lg:py-20">
        <div className="relative overflow-hidden rounded-sm border border-[#144a3a] bg-gradient-to-br from-[#0e4133] via-[#093227] to-[#06221a] text-paper shadow-[0_28px_70px_-42px_rgba(6,34,26,0.9)]">
          {/* Subtle architectural grid matching App Store artwork */}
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
            className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-[#E2C38B]/10 blur-3xl"
          />

          <div className="relative grid gap-10 p-6 sm:p-10 lg:grid-cols-[1.12fr_0.88fr] lg:items-center lg:gap-12 lg:p-12">
            {/* Left column: Value proposition, CTA, QR, Region Notice */}
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="inline-flex items-center gap-2 rounded-sm border border-white/15 bg-white/[0.06] px-2.5 py-1 text-xs font-medium text-paper/90">
                  <img
                    src="/icon.svg"
                    alt=""
                    width={18}
                    height={18}
                    className="h-4 w-4 rounded-[4px]"
                  />
                  官方 iOS 客户端 · 守息
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-sm border border-[#E2C38B]/40 bg-[#E2C38B]/15 px-2.5 py-1 text-xs font-medium text-[#F2D9A2]">
                  <span className="h-1.5 w-1.5 rounded-full bg-[#E9CF98]" />
                  {IOS_APP_META.regionBadge}
                </span>
              </div>

              <h2 className="mt-5 font-serif text-3xl leading-[1.2] tracking-tight text-paper sm:text-[38px]">
                把 ETF 投研与收息账本，
                <br />
                <span className="text-[#E9CF98]">装进口袋。</span>
              </h2>

              <p className="mt-4 max-w-xl text-sm leading-7 text-paper/75 sm:text-[15px]">
                原生 SwiftUI 打造的「守息」iOS 端已正式上架 App Store。通勤看市场温度、午休查 ETF 估值分位、到账随手记分红——账号与网页端实时互通。
              </p>

              <ul className="mt-6 grid grid-cols-2 gap-2.5 text-xs text-paper/85 sm:max-w-lg">
                {QUICK_PERKS.map((perk) => (
                  <li
                    key={perk}
                    className="flex items-center gap-2 rounded-sm border border-white/10 bg-white/[0.04] px-3 py-2"
                  >
                    <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#5fd3ac]" />
                    <span>{perk}</span>
                  </li>
                ))}
              </ul>

              {/* Download Actions + QR Card */}
              <div className="mt-7 flex flex-col gap-4 sm:flex-row sm:items-stretch">
                <div className="flex flex-col justify-between gap-3">
                  <AppStoreDownloadButton variant="gold" />
                  <div className="flex flex-wrap items-center gap-2.5">
                    <CopyAppStoreLinkButton tone="dark" />
                    <Link
                      href="/app"
                      className="focus-ring inline-flex items-center gap-1 rounded-sm px-2 py-2 text-xs font-medium text-[#E9CF98] transition-colors hover:text-paper hover:underline"
                    >
                      下载指引与全部截图 →
                    </Link>
                  </div>
                </div>

                {/* Desktop / Tablet QR Code Card */}
                <div className="flex items-center gap-3.5 rounded-sm border border-white/15 bg-white/[0.06] p-3 sm:ml-auto">
                  <div className="shrink-0 overflow-hidden rounded-[3px] bg-white p-1.5 shadow-sm">
                    <img
                      src={IOS_APP_META.qrImage}
                      alt="守息 iOS App Store 下载二维码"
                      width={80}
                      height={80}
                      className="h-20 w-20"
                    />
                  </div>
                  <div className="min-w-0 text-xs leading-5">
                    <p className="font-medium text-paper">iPhone 扫码直达</p>
                    <p className="mt-0.5 text-[11px] text-paper/65">
                      系统相机扫一扫
                      <br />
                      直达 App Store 页面
                    </p>
                    <p className="mt-1 text-[10px] text-[#E9CF98]">{IOS_APP_META.minVersion}</p>
                  </div>
                </div>
              </div>

              {/* Mandatory clear regional notice */}
              <div className="mt-6">
                <IosRegionCallout tone="dark" compact />
              </div>
            </div>

            {/* Right column: Interactive Real App Store Screenshot Preview */}
            <div className="flex flex-col items-center">
              <div className="flex flex-wrap justify-center gap-1.5 rounded-sm border border-white/10 bg-black/20 p-1">
                {HOME_TABS.map((item) => {
                  const selected = item.key === current.key;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => setActiveKey(item.key)}
                      aria-pressed={selected}
                      className={[
                        "focus-ring cursor-pointer rounded-[2px] px-3 py-1.5 text-xs transition-colors",
                        selected
                          ? "bg-[#E9CF98] font-semibold text-[#082920]"
                          : "text-paper/70 hover:bg-white/[0.07] hover:text-paper",
                      ].join(" ")}
                    >
                      {item.tab}
                    </button>
                  );
                })}
              </div>

              <div className="relative mt-5 w-full max-w-[270px] sm:max-w-[285px]">
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute -inset-3 rounded-2xl bg-[#E2C38B]/10 blur-xl"
                />
                <div className="relative overflow-hidden rounded-xl border border-[#E2C38B]/30 bg-[#07261e] shadow-[0_24px_55px_-20px_rgba(0,0,0,0.85)]">
                  <img
                    src={current.src}
                    alt={`${IOS_APP_META.name} iOS 截图：${current.title}`}
                    width={640}
                    height={1391}
                    className="block h-auto w-full object-cover"
                  />
                </div>
              </div>

              <p className="mt-3.5 max-w-xs text-center text-xs leading-5 text-paper/70">
                <span className="font-medium text-paper/95">{current.title}</span>
                {" · "}
                {current.caption}
              </p>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
