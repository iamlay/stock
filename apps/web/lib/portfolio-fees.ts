import { isTaiwanCode } from "./markets";
import type { Kind } from "./portfolio-positions";

export type MarketKey = "a_share" | "etf" | "tw_stock" | "tw_etf";

export type MarketFeeConfig = {
  buy_fee_rate: string | null;
  sell_fee_rate: string | null;
  sell_tax_rate: string | null;
  min_fee: string | null;
  dividend_tax_rate: string | null;
  auto_fill_fee: boolean;
  auto_calc_dividend_tax: boolean;
};

export type FeeSettings = {
  a_share: MarketFeeConfig;
  etf: MarketFeeConfig;
  tw_stock: MarketFeeConfig;
  tw_etf: MarketFeeConfig;
};

export const FEE_MARKETS: readonly MarketKey[] = [
  "a_share",
  "etf",
  "tw_stock",
  "tw_etf",
] as const;

export function defaultMarketFeeConfig(): MarketFeeConfig {
  return {
    buy_fee_rate: null,
    sell_fee_rate: null,
    sell_tax_rate: null,
    min_fee: null,
    dividend_tax_rate: null,
    auto_fill_fee: false,
    auto_calc_dividend_tax: false,
  };
}

export function defaultFeeSettings(): FeeSettings {
  return {
    a_share: defaultMarketFeeConfig(),
    etf: defaultMarketFeeConfig(),
    tw_stock: defaultMarketFeeConfig(),
    tw_etf: defaultMarketFeeConfig(),
  };
}

export function normalizeFeeSettings(raw: unknown): FeeSettings {
  const src = raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {};
  const out = defaultFeeSettings();
  for (const market of FEE_MARKETS) {
    const item =
      src[market] && typeof src[market] === "object"
        ? (src[market] as Record<string, unknown>)
        : {};
    const cfg = defaultMarketFeeConfig();
    for (const key of [
      "buy_fee_rate",
      "sell_fee_rate",
      "sell_tax_rate",
      "min_fee",
      "dividend_tax_rate",
    ] as const) {
      const val = item[key];
      if (typeof val === "string" && val.trim()) {
        cfg[key] = val.trim();
      }
    }
    if (market === "etf") {
      cfg.sell_tax_rate = null;
    }
    cfg.auto_fill_fee = item.auto_fill_fee === true;
    cfg.auto_calc_dividend_tax = item.auto_calc_dividend_tax === true;
    out[market] = cfg;
  }
  return out;
}

export function marketForInstrument(
  instrumentType?: string | null,
  code?: string | null,
): MarketKey {
  if (isTaiwanCode(code)) {
    if (instrumentType === "etf") return "tw_etf";
    if (instrumentType === "stock") return "tw_stock";
    if (code && /^00\d{2,4}[A-Z]?\./i.test(code.trim())) return "tw_etf";
    return "tw_stock";
  }
  if (instrumentType === "etf") return "etf";
  if (instrumentType === "stock") return "a_share";
  if (code && /^(51|52|56|58|159)\d{3}$/.test(code.trim())) return "etf";
  return "a_share";
}

export function marketLabel(market: MarketKey): string {
  switch (market) {
    case "etf":
      return "场内 ETF";
    case "tw_stock":
      return "台股个股";
    case "tw_etf":
      return "台股 ETF";
    default:
      return "A 股";
  }
}

export function isMarketFeeEnabled(cfg: MarketFeeConfig): boolean {
  return cfg.auto_fill_fee || cfg.auto_calc_dividend_tax;
}

const SCALE = 1_000_000n;
const UNIT_14_PER_SCALED = 100_000_000n; // 10^6 * 10^8 = 10^14
const UNIT_14_PER_CENT = 1_000_000_000_000n; // 10^14 / 100 = 10^12

function parseNonNegativeScaled(raw: string | null | undefined): bigint | null {
  if (raw == null) return null;
  const trimmed = raw.trim();
  if (!trimmed || !/^\d{1,12}(\.\d{1,6})?$/.test(trimmed)) return null;
  const [whole, frac = ""] = trimmed.split(".");
  return BigInt(whole) * SCALE + BigInt(frac.padEnd(6, "0"));
}

function parsePositiveScaled(raw: string | null | undefined): bigint | null {
  const val = parseNonNegativeScaled(raw);
  return val != null && val > 0n ? val : null;
}

function formatCents(cents: bigint): string {
  const whole = cents / 100n;
  const frac = String(cents % 100n).padStart(2, "0");
  return `${whole}.${frac}`.replace(/\.00$/, "").replace(/(\.\d)0$/, "$1");
}

/**
 * Exact BigInt auto-calculation of transaction fees matching backend Decimal ROUND_HALF_UP.
 */
export function computeAutoTradeFee(
  settings: FeeSettings | null | undefined,
  market: MarketKey,
  kind: Kind,
  quantity: string,
  cost: string,
  inputMode: "per_share" | "total" = "per_share",
): string | null {
  if (!settings || !["snapshot", "buy", "sell"].includes(kind)) return null;
  const cfg = settings[market];
  if (!cfg || !cfg.auto_fill_fee) return null;

  let turnoverScaled: bigint | null = null;
  if (kind === "snapshot" && inputMode === "total") {
    turnoverScaled = parsePositiveScaled(cost);
  } else {
    const q = parsePositiveScaled(quantity);
    const p = parsePositiveScaled(cost);
    if (q != null && p != null) {
      turnoverScaled = (q * p + SCALE / 2n) / SCALE;
    }
  }
  if (turnoverScaled == null || turnoverScaled <= 0n) return null;

  const minScaled = parseNonNegativeScaled(cfg.min_fee);
  const min14 = minScaled != null ? minScaled * UNIT_14_PER_SCALED : 0n;

  if (kind === "buy" || kind === "snapshot") {
    const rateScaled = parseNonNegativeScaled(cfg.buy_fee_rate);
    if (rateScaled == null && minScaled == null) return null;
    let commission14 = turnoverScaled * (rateScaled ?? 0n);
    if (min14 > 0n && commission14 < min14) {
      commission14 = min14;
    }
    const cents = (commission14 + UNIT_14_PER_CENT / 2n) / UNIT_14_PER_CENT;
    return formatCents(cents);
  }

  if (kind === "sell") {
    const rateScaled = parseNonNegativeScaled(cfg.sell_fee_rate);
    const taxScaled =
      market !== "etf" ? parseNonNegativeScaled(cfg.sell_tax_rate) : null;
    if (rateScaled == null && taxScaled == null && minScaled == null) return null;
    let commission14 = 0n;
    if (rateScaled != null || (minScaled != null && taxScaled == null)) {
      commission14 = turnoverScaled * (rateScaled ?? 0n);
      if (min14 > 0n && commission14 < min14) {
        commission14 = min14;
      }
    }
    const tax14 = taxScaled != null ? turnoverScaled * taxScaled : 0n;
    const total14 = commission14 + tax14;
    const cents = (total14 + UNIT_14_PER_CENT / 2n) / UNIT_14_PER_CENT;
    return formatCents(cents);
  }

  return null;
}

/**
 * Exact BigInt auto-calculation of dividend withholding tax matching backend Decimal ROUND_HALF_UP.
 */
export function computeAutoDividendTax(
  settings: FeeSettings | null | undefined,
  market: MarketKey,
  grossAmount: string | null | undefined,
): string | null {
  if (!settings || !grossAmount) return null;
  const cfg = settings[market];
  if (!cfg || !cfg.auto_calc_dividend_tax) return null;
  const rateScaled = parseNonNegativeScaled(cfg.dividend_tax_rate);
  const grossScaled = parsePositiveScaled(grossAmount);
  if (rateScaled == null || grossScaled == null) return null;
  const tax14 = grossScaled * rateScaled;
  const grossCents = (grossScaled * 100n + SCALE / 2n) / SCALE;
  let cents = (tax14 + UNIT_14_PER_CENT / 2n) / UNIT_14_PER_CENT;
  if (cents > grossCents) cents = grossCents;
  return formatCents(cents);
}
