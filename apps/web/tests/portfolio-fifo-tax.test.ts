import assert from "node:assert/strict";
import test from "node:test";

import { computeFifoDividendTaxQuota } from "../lib/portfolio-fifo-tax";
import type { Entry, Position } from "../lib/portfolio-positions";

const basePosition = (overrides: Partial<Position> = {}): Position => ({
  code: "601398",
  name: "工商银行",
  instrument_type: "stock",
  quantity: "800",
  costs: {
    weighted: { total: "5600", per_share: "7.0", status: "known" },
    net: { total: "5600", per_share: "7.0", status: "known" },
    dividend: { total: "5322.46", per_share: "6.6531", status: "known" },
  },
  reference: null,
  preferences: { basis: "dividend", group: "", forecast: "12", custom: null },
  known_since: "2025-06-01",
  history_status: "since_date",
  date_semantics: "trade",
  realized_pnl: "0",
  estimated: false,
  market_value: "7144",
  quote: null,
  forecast: {
    window: "12",
    status: "historical_reference",
    note: "",
    annual_per_share: "0.32",
    annual_amount: "256",
    from_date: "2025-12-13",
    to_date: "2026-12-13",
    details: [],
  },
  price_yield: "3.58",
  cost_yield: "4.81",
  closed_cycles: [],
  ...overrides,
});

const makeEntry = (overrides: Partial<Entry>): Entry => ({
  id: crypto.randomUUID(),
  code: "601398",
  kind: "buy",
  event_date: "2025-06-01",
  day_order: 1,
  quantity: "1000",
  price: "7.0",
  fees: "0",
  total_cost: "7000",
  active: true,
  reverses_id: null,
  note: "",
  evidence: "",
  details: null,
  ...overrides,
});

test("computeFifoDividendTaxQuota buckets FIFO lots into 0%, 10%, and 20% tiers", () => {
  const entries: Entry[] = [
    makeEntry({ kind: "buy", event_date: "2025-06-01", quantity: "1000" }), // > 365 days
    makeEntry({ kind: "sell", event_date: "2026-02-01", quantity: "600" }), // leaves 400 tax-free
    makeEntry({ kind: "buy", event_date: "2026-09-01", quantity: "300" }), // 1m~1y -> 10%
    makeEntry({ kind: "buy", event_date: "2026-12-01", quantity: "100" }), // <= 30d -> 20%
  ];
  const res = computeFifoDividendTaxQuota(
    basePosition({ quantity: "800" }),
    entries,
    "2026-12-13",
  );
  assert.equal(res.isEtfExempt, false);
  assert.equal(res.taxFreeShares, 400);
  assert.equal(res.tenPercentTaxShares, 300);
  assert.equal(res.twentyPercentTaxShares, 100);
  assert.ok(res.daysUntilNextTaxFree != null && res.daysUntilNextTaxFree > 0);
});

test("computeFifoDividendTaxQuota marks on-exchange ETF as 100% tax-exempt", () => {
  const res = computeFifoDividendTaxQuota(
    basePosition({ code: "510880", instrument_type: "etf", quantity: "2000" }),
    [],
    "2026-12-13",
  );
  assert.equal(res.isEtfExempt, true);
  assert.equal(res.taxFreeShares, 2000);
  assert.equal(res.tenPercentTaxShares, 0);
  assert.equal(res.twentyPercentTaxShares, 0);
});
