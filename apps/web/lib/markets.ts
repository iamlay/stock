export type MarketCode = "CN" | "TW";
export type CurrencyCode = "CNY" | "TWD";

export const CN_CODE_RE = /^\d{6}$/;
export const TW_CODE_RE = /^\d{4,6}[A-Z]?\.(?:TW|TWO)$/i;
export const MARKET_STORAGE_KEY = "stocklab_market";

export function isValidInstrumentCode(code: string | null | undefined): boolean {
  if (!code) return false;
  const trimmed = code.trim();
  return CN_CODE_RE.test(trimmed) || TW_CODE_RE.test(trimmed);
}

export function parseMarket(raw: string | string[] | null | undefined): MarketCode {
  const val = Array.isArray(raw) ? raw[0] : raw;
  return (val ?? "").trim().toUpperCase() === "TW" ? "TW" : "CN";
}

export function isTaiwanCode(code: string | null | undefined): boolean {
  if (!code) return false;
  return TW_CODE_RE.test(code.trim());
}

export function inferCurrency(code: string | null | undefined): CurrencyCode {
  return isTaiwanCode(code) ? "TWD" : "CNY";
}

export function currencySymbol(currency: string | null | undefined): string {
  return (currency ?? "CNY").toUpperCase() === "TWD" ? "NT$" : "¥";
}

export function currencyName(currency: string | null | undefined): string {
  return (currency ?? "CNY").toUpperCase() === "TWD" ? "新台币" : "人民币";
}

export function marketLabel(market: MarketCode): string {
  return market === "TW" ? "台股" : "A股";
}

export function withMarketHref(href: string, market: MarketCode): string {
  if (market !== "TW") return href;
  const [base, query = ""] = href.split("?", 2);
  const params = new URLSearchParams(query);
  params.set("market", "TW");
  return `${base}?${params.toString()}`;
}

export function isMarketListPathname(pathname: string | null | undefined): boolean {
  if (!pathname) return false;
  if (
    [
      "/dashboard",
      "/etf",
      "/stocks",
      "/stocks/industry",
      "/stocks/grid",
      "/stocks/bollinger",
      "/stocks/financial",
      "/strategies",
    ].includes(pathname)
  ) {
    return true;
  }
  return pathname.startsWith("/stocks/industry/");
}

export function isWorkspacePathname(pathname: string | null | undefined): boolean {
  if (!pathname) return false;
  return ["/watchlist", "/portfolio", "/income", "/notifications", "/account", "/admin"].some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}
