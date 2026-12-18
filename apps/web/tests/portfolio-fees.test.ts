import assert from "node:assert/strict";
import test from "node:test";

import {
  computeAutoDividendTax,
  computeAutoTradeFee,
  marketForInstrument,
  normalizeFeeSettings,
} from "../lib/portfolio-fees";

test("marketForInstrument detects A-share vs on-exchange ETF", () => {
  assert.equal(marketForInstrument("etf", "510880"), "etf");
  assert.equal(marketForInstrument("stock", "601088"), "a_share");
  assert.equal(marketForInstrument(null, "159915"), "etf");
  assert.equal(marketForInstrument(null, "600036"), "a_share");
});

test("computeAutoTradeFee matches reference specification for A-share and ETF", () => {
  const settings = normalizeFeeSettings({
    a_share: {
      buy_fee_rate: "0.025",
      sell_fee_rate: "0.025",
      sell_tax_rate: "0.05",
      min_fee: "5",
      dividend_tax_rate: "10",
      auto_fill_fee: true,
      auto_calc_dividend_tax: true,
    },
    etf: {
      buy_fee_rate: "0.01",
      sell_fee_rate: "0.01",
      sell_tax_rate: "0.05",
      min_fee: "",
      dividend_tax_rate: "0",
      auto_fill_fee: true,
      auto_calc_dividend_tax: false,
    },
  });

  // ETF sell_tax_rate is stripped on normalization
  assert.equal(settings.etf.sell_tax_rate, null);

  // 1. Buy 10,000 CNY @ 0.025%, min 5 -> 5
  assert.equal(
    computeAutoTradeFee(settings, "a_share", "buy", "1000", "10"),
    "5",
  );
  // 2. Snapshot 10,000 CNY @ 0.025%, min 5 -> 5 (per_share and total mode)
  assert.equal(
    computeAutoTradeFee(settings, "a_share", "snapshot", "1000", "10", "per_share"),
    "5",
  );
  assert.equal(
    computeAutoTradeFee(settings, "a_share", "snapshot", "1000", "10000", "total"),
    "5",
  );
  // 3. Buy 30,000 CNY @ 0.025%, min 5 -> 7.5
  assert.equal(
    computeAutoTradeFee(settings, "a_share", "buy", "3000", "10"),
    "7.5",
  );
  // 4. Sell 10,000 CNY @ 0.025% (min 5) + 0.05% stamp tax -> 10
  assert.equal(
    computeAutoTradeFee(settings, "a_share", "sell", "1000", "10"),
    "10",
  );
  // 5. ETF sell 10,000 CNY @ 0.01% no min, no stamp tax -> 1
  assert.equal(
    computeAutoTradeFee(settings, "etf", "sell", "1000", "10"),
    "1",
  );
  // 6. Negative diluted cost on snapshot does not generate fee
  assert.equal(
    computeAutoTradeFee(settings, "a_share", "snapshot", "100", "-2", "per_share"),
    null,
  );
});

test("computeAutoDividendTax calculates rounded withholding tax when enabled", () => {
  const settings = normalizeFeeSettings({
    a_share: {
      dividend_tax_rate: "10",
      auto_calc_dividend_tax: true,
    },
    etf: {
      dividend_tax_rate: "10",
      auto_calc_dividend_tax: false,
    },
  });

  assert.equal(computeAutoDividendTax(settings, "a_share", "500.000000"), "50");
  assert.equal(computeAutoDividendTax(settings, "a_share", "35.55"), "3.56");
  assert.equal(computeAutoDividendTax(settings, "etf", "500"), null);
});

test("Taiwan stock and ETF fee routing keeps tw_etf sell_tax_rate", () => {
  assert.equal(marketForInstrument("etf", "00878.TW"), "tw_etf");
  assert.equal(marketForInstrument("etf", "00687B.TWO"), "tw_etf");
  assert.equal(marketForInstrument("stock", "2330.TW"), "tw_stock");
  assert.equal(marketForInstrument(null, "00919.TW"), "tw_etf");
  assert.equal(marketForInstrument(null, "2881.TW"), "tw_stock");

  const settings = normalizeFeeSettings({
    tw_etf: {
      buy_fee_rate: "0.1425",
      sell_fee_rate: "0.1425",
      sell_tax_rate: "0.1",
      min_fee: "20",
      auto_fill_fee: true,
    },
  });
  assert.equal(settings.tw_etf.sell_tax_rate, "0.1");
  assert.equal(
    computeAutoTradeFee(settings, "tw_etf", "sell", "1000", "100"),
    "242.5",
  );
});
