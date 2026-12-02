"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { ContextLink } from "@/components/context-link";
import { fetchMe, fetchNotifications, getToken, type Me } from "@/lib/auth";

type State = "loading" | "guest" | "user";

function BellIcon() {
  return (
    <svg viewBox="0 0 20 20" fill="none" className="h-4 w-4" aria-hidden="true">
      <path
        d="M10 3a4.5 4.5 0 0 0-4.5 4.5v2.4c0 .7-.26 1.38-.73 1.9l-.77.85h12l-.77-.85a2.85 2.85 0 0 1-.73-1.9V7.5A4.5 4.5 0 0 0 10 3Z"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
      <path
        d="M8.25 15.25a1.85 1.85 0 0 0 3.5 0"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function AuthNavActions({
  variant = "app",
}: {
  variant?: "app" | "site";
}) {
  const pathname = usePathname() ?? "/";
  const [state, setState] = useState<State>("loading");
  const [me, setMe] = useState<Me | null>(null);
  const [unread, setUnread] = useState<number>(0);

  useEffect(() => {
    let active = true;
    if (!getToken()) {
      setState("guest");
      setMe(null);
      setUnread(0);
      return;
    }
    setState("loading");
    fetchMe()
      .then((profile) => {
        if (!active) return;
        setMe(profile);
        setState("user");
        if (variant === "app") {
          fetchNotifications()
            .then((page) => {
              if (active) setUnread(page.unread ?? 0);
            })
            .catch(() => {
              if (active) setUnread(0);
            });
        }
      })
      .catch(() => {
        if (!active) return;
        setMe(null);
        setUnread(0);
        setState("guest");
      });
    return () => {
      active = false;
    };
  }, [pathname, variant]);

  useEffect(() => {
    function onStorage(event: StorageEvent) {
      if (event.key === "stocklab.token") {
        setState("loading");
        if (!getToken()) {
          setMe(null);
          setUnread(0);
          setState("guest");
        }
      }
    }
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  if (variant === "site") {
    const siteBtn =
      "hidden sm:inline-flex rounded-sm border border-line px-3.5 py-2 text-sm text-ink-soft transition-colors hover:border-ink hover:text-ink";
    if (state === "loading") {
      return <span className="hidden text-sm text-muted sm:inline">账号…</span>;
    }
    if (state === "user") {
      return (
        <Link href="/account" className={siteBtn} title={me?.email ?? me?.phone ?? "个人中心"}>
          个人中心
        </Link>
      );
    }
    return (
      <ContextLink href="/login" className={siteBtn}>
        登录
      </ContextLink>
    );
  }

  const isNotifications = pathname === "/notifications" || pathname.startsWith("/notifications/");
  const isAccount = pathname === "/account" || pathname.startsWith("/account/");
  const isAdmin = pathname === "/admin" || pathname.startsWith("/admin/");
  const isMember = Boolean(me?.is_member);

  return (
    <div className="flex items-center gap-1.5 sm:gap-2">
      {state === "user" ? (
        <Link
          href="/notifications"
          aria-label={unread > 0 ? `监控与提醒，${unread} 条未读` : "监控与提醒"}
          title="监控与提醒"
          className={[
            "relative inline-flex h-8 w-8 items-center justify-center rounded-sm border transition-colors",
            isNotifications
              ? "border-jade/40 bg-jade-soft text-jade-deep"
              : "border-line bg-surface/60 text-ink-soft hover:border-ink/40 hover:text-ink",
          ].join(" ")}
        >
          <BellIcon />
          {unread > 0 ? (
            <span className="tnum absolute -right-1 -top-1 flex min-w-4 items-center justify-center rounded-full bg-loss px-1 text-[10px] font-medium leading-4 text-paper">
              {unread > 99 ? "99+" : unread}
            </span>
          ) : null}
        </Link>
      ) : null}

      <ContextLink
        href="/pricing"
        className={[
          "inline-flex h-8 items-center whitespace-nowrap rounded-sm border px-2.5 text-xs font-medium transition-colors",
          isMember
            ? "border-jade/30 bg-jade-soft text-jade-deep hover:border-jade"
            : "border-amber/30 bg-amber-soft text-amber hover:border-amber",
        ].join(" ")}
      >
        {isMember ? "会员" : "升级会员"}
      </ContextLink>

      {state === "user" && me?.role === "admin" ? (
        <Link
          href="/admin/users"
          className={[
            "hidden h-8 items-center whitespace-nowrap rounded-sm border px-2.5 text-xs transition-colors sm:inline-flex",
            isAdmin
              ? "border-ink bg-ink text-paper"
              : "border-line bg-surface/60 text-ink-soft hover:border-ink hover:text-ink",
          ].join(" ")}
        >
          后台
        </Link>
      ) : null}

      {state === "loading" ? (
        <span className="px-1.5 text-xs text-muted">账号…</span>
      ) : state === "user" ? (
        <Link
          href="/account"
          title={me?.email ?? me?.phone ?? "个人中心"}
          className={[
            "inline-flex h-8 items-center whitespace-nowrap rounded-sm border px-2.5 text-xs transition-colors",
            isAccount
              ? "border-jade/40 bg-jade-soft font-medium text-jade-deep"
              : "border-line bg-surface/60 text-ink-soft hover:border-ink hover:text-ink",
          ].join(" ")}
        >
          个人中心
        </Link>
      ) : (
        <ContextLink
          href="/login"
          className="inline-flex h-8 items-center whitespace-nowrap rounded-sm border border-line bg-surface/60 px-2.5 text-xs text-ink-soft transition-colors hover:border-ink hover:text-ink"
        >
          登录
        </ContextLink>
      )}
    </div>
  );
}
