export type PrimaryNavKey = "dashboard" | "etf" | "stocks" | "strategies" | "workspace";

export type PrimaryNavItem = {
  key: PrimaryNavKey;
  href: string;
  label: string;
  short: string;
  matchPrefixes: readonly string[];
};

export const PRIMARY_NAV: readonly PrimaryNavItem[] = [
  {
    key: "dashboard",
    href: "/dashboard",
    label: "市场概览",
    short: "市场",
    matchPrefixes: ["/dashboard"],
  },
  {
    key: "etf",
    href: "/etf",
    label: "ETF 投研",
    short: "ETF",
    matchPrefixes: ["/etf"],
  },
  {
    key: "stocks",
    href: "/stocks",
    label: "股票投研",
    short: "股票",
    matchPrefixes: ["/stocks"],
  },
  {
    key: "strategies",
    href: "/strategies",
    label: "策略回测",
    short: "策略",
    matchPrefixes: ["/strategies"],
  },
  {
    key: "workspace",
    href: "/watchlist",
    label: "我的资产",
    short: "资产",
    matchPrefixes: ["/watchlist", "/portfolio", "/income", "/notifications"],
  },
] as const;

export type SidebarSectionKey = "etf" | "stocks" | "strategies" | "workspace" | "admin";

export type SidebarItem = {
  href: string;
  label: string;
  short?: string;
  badge?: string;
  matchMode?: "exact" | "prefix";
  matchPrefixes?: readonly string[];
};

export type SidebarGroup = {
  title?: string;
  items: readonly SidebarItem[];
};

export type SidebarConfig = {
  title: string;
  description: string;
  groups: readonly SidebarGroup[];
};

export const SIDEBAR_CONFIGS: Record<SidebarSectionKey, SidebarConfig> = {
  etf: {
    title: "ETF 投研",
    description: "行情、分类与多标的对比",
    groups: [
      {
        title: "数据与工具",
        items: [
          { href: "/etf", label: "ETF 行情榜", short: "行情榜", matchMode: "exact" },
          { href: "/etf/category", label: "分类筛选", short: "分类", matchMode: "prefix" },
          { href: "/etf/compare", label: "ETF 对比", short: "对比", matchMode: "exact" },
        ],
      },
    ],
  },
  stocks: {
    title: "股票投研",
    description: "A 股红利筛选与深度追踪",
    groups: [
      {
        title: "基础选股",
        items: [
          { href: "/stocks", label: "高股息榜", short: "高股息", matchMode: "exact" },
          { href: "/stocks/industry", label: "行业板块", short: "行业", matchMode: "prefix" },
        ],
      },
      {
        title: "深度工具",
        items: [
          { href: "/stocks/grid", label: "股息网格", short: "网格", badge: "会员", matchMode: "exact" },
          { href: "/stocks/bollinger", label: "布林位置", short: "布林", badge: "会员", matchMode: "exact" },
          { href: "/stocks/financial", label: "财务追踪", short: "财务", badge: "会员", matchMode: "exact" },
        ],
      },
    ],
  },
  strategies: {
    title: "策略回测",
    description: "公开规则与历史快照",
    groups: [
      {
        title: "回测工作台",
        items: [
          { href: "/strategies", label: "策略实验室", short: "实验室", matchMode: "exact" },
          { href: "/strategies/history", label: "回测历史", short: "历史", badge: "会员", matchMode: "exact" },
        ],
      },
    ],
  },
  workspace: {
    title: "我的资产",
    description: "自选、私密持仓、收息账本与提醒",
    groups: [
      {
        title: "个人工作区",
        items: [
          { href: "/watchlist", label: "我的自选", short: "自选", matchMode: "prefix" },
          { href: "/portfolio", label: "私密持仓", short: "持仓", matchMode: "exact" },
          {
            href: "/income",
            label: "收息账本",
            short: "收息",
            matchMode: "prefix",
            matchPrefixes: ["/income", "/portfolio/income"],
          },
          { href: "/notifications", label: "监控与提醒", short: "提醒", matchMode: "prefix" },
        ],
      },
    ],
  },
  admin: {
    title: "管理后台",
    description: "运营管理与数据治理",
    groups: [
      {
        title: "运营管理",
        items: [
          { href: "/admin/users", label: "用户管理", short: "用户", matchMode: "prefix" },
          { href: "/admin/orders", label: "订单流水", short: "订单", matchMode: "prefix" },
          { href: "/admin/redeem-codes", label: "兑换码管理", short: "兑换码", matchMode: "prefix" },
          { href: "/admin/invites", label: "邀请码批次", short: "邀请码", matchMode: "prefix" },
        ],
      },
      {
        title: "数据治理",
        items: [
          { href: "/admin/stocks", label: "个股与分红", short: "个股数据", matchMode: "prefix" },
        ],
      },
    ],
  },
};

export function normalizePathname(pathname: string): string {
  if (!pathname) return "/";
  const clean = pathname.split("?")[0]?.split("#")[0] ?? "/";
  if (clean.length > 1 && clean.endsWith("/")) {
    return clean.slice(0, -1);
  }
  return clean;
}

function matchesPrefix(pathname: string, prefix: string): boolean {
  const normalized = normalizePathname(pathname);
  const target = normalizePathname(prefix);
  return normalized === target || normalized.startsWith(`${target}/`);
}

export function isPrimaryNavActive(item: PrimaryNavItem, pathname: string): boolean {
  return item.matchPrefixes.some((prefix) => matchesPrefix(pathname, prefix));
}

export function isSidebarItemActive(item: SidebarItem, pathname: string): boolean {
  const normalized = normalizePathname(pathname);
  const target = normalizePathname(item.href);
  if (item.matchPrefixes && item.matchPrefixes.length > 0) {
    return item.matchPrefixes.some((prefix) => matchesPrefix(normalized, prefix));
  }
  if (item.matchMode === "exact") {
    return normalized === target;
  }
  return matchesPrefix(normalized, target);
}

export function shouldHideSidebar(section: SidebarSectionKey, pathname: string): boolean {
  const normalized = normalizePathname(pathname);
  switch (section) {
    case "etf":
      return !(
        normalized === "/etf" ||
        normalized === "/etf/compare" ||
        normalized === "/etf/category" ||
        normalized.startsWith("/etf/category/")
      );
    case "stocks":
      return !(
        normalized === "/stocks" ||
        normalized === "/stocks/grid" ||
        normalized === "/stocks/bollinger" ||
        normalized === "/stocks/financial" ||
        normalized === "/stocks/industry" ||
        normalized.startsWith("/stocks/industry/")
      );
    case "strategies":
      return !(normalized === "/strategies" || normalized === "/strategies/history");
    case "workspace":
      return !(
        normalized === "/watchlist" ||
        normalized === "/portfolio" ||
        normalized === "/income" ||
        normalized === "/portfolio/income" ||
        normalized === "/notifications"
      );
    case "admin":
      return false;
  }
}
