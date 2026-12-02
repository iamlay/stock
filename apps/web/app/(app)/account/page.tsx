"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { BacktestHistoryPanel } from "@/components/backtest-history-panel";
import { ContextLink } from "@/components/context-link";
import { MembershipSummary } from "@/components/membership-summary";
import { PaymentConfirmation } from "@/components/payment-confirmation";
import { ReturnToTask } from "@/components/return-to-task";
import { TrialPanel } from "@/components/trial-panel";
import {
  bindPhone,
  clearToken,
  fetchMe,
  getToken,
  redeem,
  resendVerification,
  type Me,
} from "@/lib/auth";

type AccountTab = "profile" | "membership" | "redeem" | "history";

const ACCOUNT_TABS: readonly { key: AccountTab; label: string; short: string }[] = [
  { key: "profile", label: "账号与安全", short: "账号" },
  { key: "membership", label: "会员与试用", short: "会员" },
  { key: "redeem", label: "兑换码核销", short: "兑换码" },
  { key: "history", label: "回测历史", short: "回测历史" },
];

function fmtDate(value: string | null): string {
  if (!value) return "—";
  return value.slice(0, 10);
}

function hashToTab(hash: string): AccountTab | null {
  const key = hash.replace(/^#/, "").trim().toLowerCase();
  if (key === "membership" || key === "trial") return "membership";
  if (key === "history") return "history";
  if (key === "redeem") return "redeem";
  if (key === "profile") return "profile";
  return null;
}

export default function AccountPage() {
  const router = useRouter();
  const [me, setMe] = useState<Me | null>(null);
  const [activeTab, setActiveTab] = useState<AccountTab>("profile");
  const [code, setCode] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [redeeming, setRedeeming] = useState(false);
  const [resending, setResending] = useState(false);
  const [verifyMessage, setVerifyMessage] = useState<string | null>(null);
  const [devVerifyToken, setDevVerifyToken] = useState<string | null>(null);
  const [bindPhoneValue, setBindPhoneValue] = useState("");
  const [bindPassword, setBindPassword] = useState("");
  const [binding, setBinding] = useState(false);
  const [bindMessage, setBindMessage] = useState<string | null>(null);

  useEffect(() => {
    const syncFromHash = () => {
      const next = hashToTab(window.location.hash);
      if (next) setActiveTab(next);
    };
    syncFromHash();
    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, []);

  useEffect(() => {
    if (!getToken()) {
      router.replace(
        `/login?next=${encodeURIComponent(
          window.location.pathname + window.location.search + window.location.hash,
        )}`,
      );
      return;
    }
    fetchMe()
      .then(setMe)
      .catch(() =>
        router.replace(
          `/login?next=${encodeURIComponent(
            window.location.pathname + window.location.search + window.location.hash,
          )}`,
        ),
      )
      .finally(() => setLoading(false));
  }, [router]);

  function selectTab(tab: AccountTab) {
    setActiveTab(tab);
    if (typeof window !== "undefined") {
      const url = new URL(window.location.href);
      url.hash = tab === "profile" ? "" : `#${tab}`;
      window.history.replaceState(null, "", url.toString());
    }
  }

  async function onRedeem(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setMessage(null);
    setRedeeming(true);
    try {
      const result = await redeem(code.trim());
      const profile = await fetchMe();
      setMe(profile);
      setMessage(
        `兑换成功，${result.plan === "trial" ? "体验" : "会员"}有效期至 ${fmtDate(result.plan_expires_at)}`,
      );
      setCode("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "兑换失败");
    } finally {
      setRedeeming(false);
    }
  }

  async function onBindPhone(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setBindMessage(null);
    setBinding(true);
    try {
      const profile = await bindPhone(bindPhoneValue, bindPassword);
      setMe(profile);
      setBindPhoneValue("");
      setBindPassword("");
      setBindMessage("手机号已绑定");
    } catch (err) {
      setError(err instanceof Error ? err.message : "绑定失败");
    } finally {
      setBinding(false);
    }
  }

  async function onResend() {
    if (!me?.email) return;
    setResending(true);
    setVerifyMessage(null);
    setDevVerifyToken(null);
    try {
      const result = await resendVerification(me.email);
      setVerifyMessage("验证邮件已发送，请查收邮箱");
      if (result.dev_verification_token) setDevVerifyToken(result.dev_verification_token);
    } catch (err) {
      setVerifyMessage(err instanceof Error ? err.message : "发送失败");
    } finally {
      setResending(false);
    }
  }

  function onLogout() {
    clearToken();
    router.replace("/login");
  }

  if (loading) {
    return <p className="text-sm text-muted">正在加载账号信息…</p>;
  }

  if (!me) return null;

  return (
    <div className="space-y-5 lg:flex lg:items-start lg:gap-7 lg:space-y-0">
      {/* Mobile & Tablet (< lg): horizontal scrollable pills */}
      <nav
        aria-label="个人中心子导航"
        className="no-scrollbar -mx-4 flex items-center gap-1.5 overflow-x-auto border-b border-line px-4 pb-3 sm:-mx-6 sm:px-6 lg:hidden"
      >
        {ACCOUNT_TABS.map((tab) => {
          const active = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              onClick={() => selectTab(tab.key)}
              aria-current={active ? "page" : undefined}
              className={[
                "shrink-0 whitespace-nowrap rounded-sm border px-3 py-1.5 text-sm transition-colors",
                active
                  ? "border-ink bg-ink font-medium text-paper"
                  : "border-line bg-surface text-ink-soft hover:border-ink/40 hover:text-ink",
              ].join(" ")}
            >
              {tab.short}
            </button>
          );
        })}
        {me.role === "admin" ? (
          <Link
            href="/admin/users"
            className="shrink-0 whitespace-nowrap rounded-sm border border-jade/30 bg-jade-soft px-3 py-1.5 text-sm font-medium text-jade-deep"
          >
            管理后台
          </Link>
        ) : null}
      </nav>

      {/* Desktop (>= lg): sticky left sidebar */}
      <aside aria-label="个人中心菜单" className="hidden lg:sticky lg:top-20 lg:block lg:w-52 lg:shrink-0">
        <div className="rounded-sm border border-line bg-surface/90 p-3">
          <div className="border-b border-line/80 px-2 pb-2.5">
            <p className="text-sm font-semibold text-ink">个人中心</p>
            <p className="mt-0.5 truncate text-[11px] text-muted">
              {me.email ?? me.phone ?? "已登录用户"}
            </p>
          </div>

          <div className="mt-3 space-y-4">
            <div>
              <p className="mb-1.5 px-2 text-[11px] font-medium tracking-wide text-muted">
                账号与权益
              </p>
              <ul className="space-y-1">
                {ACCOUNT_TABS.map((tab) => {
                  const active = activeTab === tab.key;
                  return (
                    <li key={tab.key}>
                      <button
                        type="button"
                        onClick={() => selectTab(tab.key)}
                        aria-current={active ? "page" : undefined}
                        className={[
                          "relative flex w-full items-center rounded-sm px-2.5 py-2 text-left text-sm transition-colors",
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
                        <span>{tab.label}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>

            {me.role === "admin" ? (
              <div>
                <p className="mb-1.5 px-2 text-[11px] font-medium tracking-wide text-muted">
                  系统管理
                </p>
                <Link
                  href="/admin/users"
                  className="flex items-center justify-between rounded-sm px-2.5 py-2 text-sm text-jade-deep transition-colors hover:bg-jade-soft/70"
                >
                  <span>进入管理后台</span>
                  <span aria-hidden="true">→</span>
                </Link>
              </div>
            ) : null}

            <div className="border-t border-line/80 pt-2.5">
              <button
                type="button"
                onClick={onLogout}
                className="flex w-full items-center rounded-sm px-2.5 py-2 text-left text-sm text-muted transition-colors hover:bg-loss-soft/60 hover:text-loss"
              >
                退出登录
              </button>
            </div>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <div className="min-w-0 flex-1 space-y-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-serif text-3xl text-ink">
              {ACCOUNT_TABS.find((t) => t.key === activeTab)?.label ?? "个人中心"}
            </h1>
            <p className="mt-1 text-sm text-muted">
              账号状态、会员权益、兑换码与策略回测记录
            </p>
          </div>
          <button
            type="button"
            onClick={onLogout}
            className="rounded-sm border border-line bg-surface px-3 py-1.5 text-xs text-ink-soft hover:border-ink lg:hidden"
          >
            退出登录
          </button>
        </div>

        <Suspense fallback={null}>
          <ReturnToTask />
        </Suspense>

        <Suspense fallback={<p className="text-sm text-muted">正在读取支付返回信息…</p>}>
          <PaymentConfirmation onProfile={setMe} />
        </Suspense>

        {activeTab === "profile" ? (
          <div className="space-y-6">
            <section className="grid gap-4 sm:grid-cols-3">
              <div className="card p-5">
                <p className="text-xs text-muted">账号</p>
                <p className="mt-2 break-all text-lg font-medium text-ink">
                  {me.email ?? me.phone ?? "—"}
                </p>
                {me.email ? (
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                    {me.email_verified ? (
                      <span className="rounded-sm bg-jade-soft px-1.5 py-0.5 text-jade-deep">
                        已验证
                      </span>
                    ) : (
                      <>
                        <span className="text-loss">邮箱未验证</span>
                        <button
                          type="button"
                          onClick={onResend}
                          disabled={resending}
                          className="text-jade-deep hover:underline disabled:opacity-50"
                        >
                          {resending ? "发送中…" : "重发验证邮件"}
                        </button>
                      </>
                    )}
                  </div>
                ) : null}
                {verifyMessage ? (
                  <p className="mt-2 text-xs text-jade-deep">{verifyMessage}</p>
                ) : null}
                {devVerifyToken ? (
                  <Link
                    href={`/verify-email?token=${encodeURIComponent(devVerifyToken)}`}
                    className="mt-1 block text-xs text-jade-deep hover:underline"
                  >
                    开发模式：打开验证链接
                  </Link>
                ) : null}
              </div>

              <div className="card p-5">
                <p className="text-xs text-muted">会员状态</p>
                <p
                  className={`mt-2 text-lg font-medium ${
                    me.is_member ? "text-jade-deep" : "text-ink"
                  }`}
                >
                  {me.is_member
                    ? "会员"
                    : me.entitlements?.state === "trial"
                      ? "体验中"
                      : "免费用户"}
                </p>
                <button
                  type="button"
                  onClick={() => selectTab("membership")}
                  className="mt-2 text-xs text-jade-deep hover:underline"
                >
                  查看试用与续费 →
                </button>
              </div>

              <div className="card p-5">
                <p className="text-xs text-muted">有效期</p>
                <p className="tnum mt-2 text-lg font-medium text-ink">
                  {me.entitlements?.capabilities.advanced_data
                    ? fmtDate(me.plan_expires_at)
                    : "—"}
                </p>
              </div>
            </section>

            <section className="card p-5">
              <h2 className="text-base font-medium text-ink">我的资产快捷入口</h2>
              <p className="mt-1 text-xs leading-6 text-muted">
                自选清单、私密持仓账本与监控提醒已整合至「我的资产」工作区。
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <Link
                  href="/watchlist"
                  className="rounded-sm border border-line bg-surface px-3 py-1.5 text-xs text-ink-soft hover:border-jade hover:text-jade-deep"
                >
                  我的自选 →
                </Link>
                <Link
                  href="/portfolio"
                  className="rounded-sm border border-line bg-surface px-3 py-1.5 text-xs text-ink-soft hover:border-jade hover:text-jade-deep"
                >
                  私密持仓 →
                </Link>
                <Link
                  href="/income"
                  className="rounded-sm border border-line bg-surface px-3 py-1.5 text-xs text-ink-soft hover:border-jade hover:text-jade-deep"
                >
                  收息账本 →
                </Link>
                <Link
                  href="/notifications"
                  className="rounded-sm border border-line bg-surface px-3 py-1.5 text-xs text-ink-soft hover:border-jade hover:text-jade-deep"
                >
                  监控与提醒 →
                </Link>
              </div>
            </section>

            {!me.phone && me.email ? (
              <section className="card p-5">
                <h2 className="text-base font-medium text-ink">绑定手机号</h2>
                <p className="mt-1 text-xs text-muted">
                  绑定后可用于手机号邀请码、后续短信登录。需要确认当前密码。
                </p>
                <form onSubmit={onBindPhone} className="mt-4 flex flex-wrap items-end gap-3">
                  <label className="flex w-full flex-col gap-1 sm:w-44">
                    <span className="text-xs text-muted">手机号</span>
                    <input
                      value={bindPhoneValue}
                      onChange={(event) => setBindPhoneValue(event.target.value)}
                      placeholder="11 位手机号"
                      className="rounded-sm border border-line bg-surface px-3 py-2 text-sm"
                    />
                  </label>
                  <label className="flex w-full flex-col gap-1 sm:w-48">
                    <span className="text-xs text-muted">当前密码</span>
                    <input
                      type="password"
                      value={bindPassword}
                      onChange={(event) => setBindPassword(event.target.value)}
                      className="rounded-sm border border-line bg-surface px-3 py-2 text-sm"
                    />
                  </label>
                  <button
                    type="submit"
                    disabled={binding}
                    className="rounded-sm bg-ink px-4 py-2 text-sm text-paper hover:bg-jade-deep disabled:opacity-50"
                  >
                    {binding ? "绑定中…" : "绑定"}
                  </button>
                </form>
                {bindMessage ? (
                  <p className="mt-2 text-xs text-jade-deep">{bindMessage}</p>
                ) : null}
                {error ? <p className="mt-2 text-xs text-loss">{error}</p> : null}
              </section>
            ) : null}
          </div>
        ) : null}

        {activeTab === "membership" ? (
          <div className="space-y-6">
            <TrialPanel profile={me} onProfile={setMe} />

            <section id="membership" className="card scroll-mt-24 p-5">
              <h2 className="text-base font-medium text-ink">开通与续费</h2>
              <MembershipSummary />
              <div className="mt-3 flex flex-wrap items-center gap-4">
                <ContextLink
                  href="/pricing"
                  returnPath="/account#membership"
                  className="text-sm text-jade-deep hover:underline"
                >
                  {me.is_member || me.plan === "member" ? "查看续费套餐 →" : "查看会员套餐 →"}
                </ContextLink>
                <button
                  type="button"
                  onClick={() => selectTab("redeem")}
                  className="text-sm text-muted hover:text-ink"
                >
                  有兑换码？去核销 →
                </button>
              </div>
            </section>
          </div>
        ) : null}

        {activeTab === "redeem" ? (
          <section id="redeem" className="card scroll-mt-24 p-5">
            <h2 className="text-base font-medium text-ink">兑换码</h2>
            <p className="mt-1 text-xs text-muted">
              输入会员兑换码开通权益，有效会员时长可叠加。注册邀请码不能在此兑换。
            </p>
            <form onSubmit={onRedeem} className="mt-4 flex flex-wrap gap-2">
              <input
                value={code}
                onChange={(event) => setCode(event.target.value.toUpperCase())}
                placeholder="例如 SL8K2P4Q1M"
                className="w-full rounded-sm border border-line bg-surface px-3 py-2 text-sm uppercase outline-none focus:border-jade sm:w-56"
              />
              <button
                type="submit"
                disabled={redeeming || code.trim().length < 4}
                className="rounded-sm bg-ink px-4 py-2 text-sm font-medium text-paper hover:bg-jade-deep disabled:opacity-50"
              >
                {redeeming ? "兑换中…" : "兑换"}
              </button>
            </form>
            {message ? <p className="mt-3 text-xs text-jade-deep">{message}</p> : null}
            {error ? <p className="mt-3 text-xs text-loss">{error}</p> : null}
          </section>
        ) : null}

        {activeTab === "history" ? (
          <BacktestHistoryPanel
            profile={me}
            returnPath="/account#history"
            id="history"
          />
        ) : null}
      </div>
    </div>
  );
}
