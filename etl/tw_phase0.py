"""Phase 0 probe for Taiwan market data sources (FinMind, TWSE OpenAPI, TPEx OpenAPI).

Run:
    .venv/bin/python -m etl.tw_phase0
"""

from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path

from etl.sources.tw_market import (
    fetch_tpex_upcoming_dividends,
    fetch_tw_bars_finmind,
    fetch_tw_dividends_finmind,
    fetch_twse_upcoming_dividends,
    ttm_tw_yield,
)
from etl.tw_universe import TW_BY_CODE, TW_ETF_UNIVERSE, TW_STOCK_UNIVERSE

SAMPLE_CODES = [
    "2330.TW",
    "2881.TW",
    "0050.TW",
    "00878.TW",
    "00929.TW",
    "00687B.TWO",
]


def run_tw_probe(
    *,
    start: date = date(2020, 1, 1),
    out_path: Path = Path("etl/out/tw_phase0.json"),
    delay: float = 0.4,
) -> dict:
    today = date.today()
    samples: list[dict] = []

    for code in SAMPLE_CODES:
        seed = TW_BY_CODE[code]
        entry: dict = {
            "code": seed.code,
            "raw_code": seed.raw_code,
            "name": seed.name,
            "type": seed.type,
            "exchange": seed.exchange,
            "freq": seed.dividend_freq,
        }
        try:
            bars = fetch_tw_bars_finmind(seed.raw_code, start, today)
            entry["bars"] = {
                "rows": len(bars),
                "first": bars[0].trade_date.isoformat() if bars else None,
                "last": bars[-1].trade_date.isoformat() if bars else None,
                "last_close": bars[-1].close if bars else None,
            }
        except Exception as exc:  # noqa: BLE001
            entry["bars"] = {"error": str(exc)}

        time.sleep(delay)

        try:
            divs = fetch_tw_dividends_finmind(seed.raw_code, start, freq=seed.dividend_freq)
            last_close = entry["bars"].get("last_close")
            ttm_pct, ttm_cash = ttm_tw_yield(divs, last_close, as_of=today)
            entry["dividends"] = {
                "count": len(divs),
                "ttm_yield_pct": ttm_pct,
                "ttm_cash": ttm_cash,
                "latest": [
                    {
                        "ex_date": d.ex_date.isoformat() if d.ex_date else None,
                        "payment_date": d.payment_date.isoformat() if d.payment_date else None,
                        "cash_per_share": d.cash_per_share,
                        "stock_dividend": d.stock_dividend,
                        "plan": d.plan,
                    }
                    for d in divs[:3]
                ],
            }
        except Exception as exc:  # noqa: BLE001
            entry["dividends"] = {"error": str(exc)}

        samples.append(entry)
        time.sleep(delay)

    openapi: dict = {}
    try:
        twse_up = fetch_twse_upcoming_dividends()
        openapi["twse_upcoming_count"] = len(twse_up)
        openapi["twse_sample_codes"] = sorted(twse_up.keys())[:10]
    except Exception as exc:  # noqa: BLE001
        openapi["twse_upcoming_error"] = str(exc)

    try:
        tpex_up = fetch_tpex_upcoming_dividends()
        openapi["tpex_upcoming_count"] = len(tpex_up)
        openapi["tpex_sample_codes"] = sorted(tpex_up.keys())[:10]
    except Exception as exc:  # noqa: BLE001
        openapi["tpex_upcoming_error"] = str(exc)

    report = {
        "generated_at": today.isoformat(),
        "universe_counts": {
            "etfs": len(TW_ETF_UNIVERSE),
            "stocks": len(TW_STOCK_UNIVERSE),
            "total": len(TW_ETF_UNIVERSE) + len(TW_STOCK_UNIVERSE),
        },
        "samples": samples,
        "openapi": openapi,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def print_tw_report(report: dict, out_path: Path) -> None:
    counts = report["universe_counts"]
    print(f"TW universe: etfs={counts['etfs']} stocks={counts['stocks']} total={counts['total']}")
    print(
        f"{'code':12} {'name':10} {'bars':>6} {'last_date':>10} {'close':>8} "
        f"{'divs':>5} {'TTM%':>7} {'latest_ex':>10} {'latest_pay':>10}"
    )
    for item in report["samples"]:
        bars = item["bars"]
        divs = item["dividends"]
        if "error" in bars:
            print(f"{item['code']:12} {item['name']:10} BARS ERROR: {bars['error']}")
            continue
        if "error" in divs:
            print(f"{item['code']:12} {item['name']:10} DIVS ERROR: {divs['error']}")
            continue
        latest = divs["latest"][0] if divs["latest"] else {}
        print(
            f"{item['code']:12} {item['name']:10} {bars['rows']:6d} "
            f"{bars['last'] or '-'!s:>10} {bars['last_close'] or 0:8.2f} "
            f"{divs['count']:5d} "
            f"{divs['ttm_yield_pct'] if divs['ttm_yield_pct'] is not None else '-':>7} "
            f"{latest.get('ex_date') or '-'!s:>10} "
            f"{latest.get('payment_date') or '-'!s:>10}"
        )
    print(f"OpenAPI: {json.dumps(report['openapi'], ensure_ascii=False)}")
    print(f"report: {out_path}")


if __name__ == "__main__":
    path = Path("etl/out/tw_phase0.json")
    rep = run_tw_probe(out_path=path)
    print_tw_report(rep, path)
