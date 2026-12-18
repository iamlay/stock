"""Real historical DCA (Dollar-Cost Averaging) + DRIP (Dividend Reinvestment) backtest simulator.

Simulates investing a fixed annual budget (split equally across each month's first trading day)
into a specific A-share stock or on-exchange ETF over the past N years, reinvesting ``drip_ratio``%
of real historical cash dividends on ex-dividend dates and pocketing the remainder.
"""

from __future__ import annotations

import bisect
import calendar
import json
import math
import urllib.parse
import urllib.request
from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Instrument, MarketDaily, StockDividend
from app.services.markets import is_a_share_market


def _year_before(day: date, years: int) -> date:
    target_year = day.year - years
    max_day = calendar.monthrange(target_year, day.month)[1]
    return day.replace(year=target_year, day=min(day.day, max_day))


def _fetch_tencent_unadjusted_bars(
    code: str, start: date, end: date, timeout: int = 5
) -> list[tuple[date, float]]:
    """Supplement multi-year unadjusted daily close bars from Tencent when DB cache is short."""
    prefix = "sh" if code.startswith(("5", "6", "9")) else "sz"
    symbol = f"{prefix}{code}"
    merged: dict[date, float] = {}
    cursor = start
    try:
        while cursor <= end:
            chunk_end = min(date(cursor.year + 1, 12, 31), end)
            param = f"{symbol},day,{cursor.isoformat()},{chunk_end.isoformat()},800,"
            qs = urllib.parse.urlencode({"param": param})
            req = urllib.request.Request(
                f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?{qs}",
                headers={
                    "User-Agent": "Mozilla/5.0 (compatible; StockLab/1.0)",
                    "Referer": "https://gu.qq.com/",
                },
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.load(resp)
            node = (payload.get("data") or {}).get(symbol) or {}
            rows = node.get("day") or node.get("qfqday") or []
            for row in rows:
                if len(row) >= 3:
                    try:
                        d = date.fromisoformat(str(row[0])[:10])
                        c = float(row[2])
                        if start <= d <= end and c > 0:
                            merged[d] = c
                    except ValueError:
                        continue
            cursor = chunk_end + timedelta(days=1)
    except Exception:  # noqa: BLE001
        return []
    return sorted(merged.items(), key=lambda x: x[0])


def _compute_xirr_pct(cash_flows: list[tuple[date, float]]) -> float | None:
    """Solve annualized XIRR (%) via robust bisection on dated cash flows."""
    if len(cash_flows) < 2:
        return None
    has_neg = any(amount < 0 for _, amount in cash_flows)
    has_pos = any(amount > 0 for _, amount in cash_flows)
    if not (has_neg and has_pos):
        return None

    d0 = cash_flows[0][0]
    dated = [((d - d0).days / 365.25, amount) for d, amount in cash_flows]
    if dated[-1][0] <= 0.02:
        return None

    def npv(rate: float) -> float:
        base = 1.0 + rate
        if base <= 1e-6:
            return float("inf")
        total = 0.0
        for years_elapsed, amt in dated:
            total += amt / (base**years_elapsed)
        return total

    low, high = -0.90, 5.0
    f_low, f_high = npv(low), npv(high)
    if f_low * f_high > 0:
        return None

    for _ in range(70):
        mid = (low + high) / 2.0
        f_mid = npv(mid)
        if abs(f_mid) < 1e-5:
            return round(mid * 100.0, 2)
        if f_low * f_mid <= 0:
            high, f_high = mid, f_mid
        else:
            low, f_low = mid, f_mid
    return round(((low + high) / 2.0) * 100.0, 2)


def _simulate_path(
    trade_dates: list[date],
    closes: list[float],
    div_by_idx: dict[int, float],
    monthly_budget: float,
    drip_ratio_pct: float,
    record_series: bool,
) -> dict:
    invest_cash = 0.0
    drip_cash = 0.0
    total_invested = 0.0
    dca_shares = 0
    drip_shares = 0
    shares = 0
    total_dividends = 0.0
    reinvested_dividends = 0.0
    pocketed_dividends = 0.0
    months_invested = 0
    dividend_events_hit = 0
    cash_flows: list[tuple[date, float]] = []
    series: list[dict] = []

    current_ym: tuple[int, int] | None = None
    last_sampled_quarter: tuple[int, int] | None = None
    ratio = max(0.0, min(100.0, drip_ratio_pct)) / 100.0

    for idx, (day, close) in enumerate(zip(trade_dates, closes, strict=False)):
        if close <= 0:
            continue

        # 1. Ex-dividend payout applies to shares held entering ex_date
        if idx in div_by_idx and shares > 0:
            dps = div_by_idx[idx]
            div_cash = shares * dps
            total_dividends += div_cash
            dividend_events_hit += 1
            reinvest_part = div_cash * ratio
            pocket_part = div_cash - reinvest_part
            pocketed_dividends += pocket_part
            if pocket_part > 0:
                cash_flows.append((day, pocket_part))
            drip_cash += reinvest_part
            if drip_cash >= close:
                bought_drip = math.floor(drip_cash / close)
                drip_shares += bought_drip
                shares += bought_drip
                spent = bought_drip * close
                drip_cash -= spent
                reinvested_dividends += spent

        # 2. Monthly contribution on first trading day of each calendar month
        ym = (day.year, day.month)
        if ym != current_ym:
            current_ym = ym
            months_invested += 1
            invest_cash += monthly_budget
            total_invested += monthly_budget
            cash_flows.append((day, -monthly_budget))
            if invest_cash >= close:
                bought_dca = math.floor(invest_cash / close)
                dca_shares += bought_dca
                shares += bought_dca
                invest_cash -= bought_dca * close

        # 3. Sample quarterly & endpoints for smooth equity curve
        if record_series:
            quarter_key = (day.year, (day.month - 1) // 3)
            is_last = idx == len(trade_dates) - 1
            if idx == 0 or is_last or quarter_key != last_sampled_quarter:
                last_sampled_quarter = quarter_key
                mv = shares * close
                uninvested = invest_cash + drip_cash
                series.append(
                    {
                        "date": day.isoformat(),
                        "total_invested": round(total_invested, 2),
                        "market_value": round(mv, 2),
                        "total_value": round(mv + pocketed_dividends + uninvested, 2),
                        "cumulative_dividends": round(total_dividends, 2),
                        "shares": shares,
                    }
                )

    last_close = closes[-1]
    final_market_value = shares * last_close
    uninvested_cash = invest_cash + drip_cash
    final_total_value = final_market_value + pocketed_dividends + uninvested_cash
    if final_market_value + uninvested_cash > 0:
        cash_flows.append((trade_dates[-1], final_market_value + uninvested_cash))

    total_return = final_total_value - total_invested
    total_return_pct = (total_return / total_invested * 100.0) if total_invested > 0 else 0.0
    irr_pct = _compute_xirr_pct(cash_flows)

    return {
        "total_invested": round(total_invested, 2),
        "months_invested": months_invested,
        "final_shares": shares,
        "dca_shares": dca_shares,
        "drip_shares": drip_shares,
        "final_price": round(last_close, 4),
        "average_cost_per_share": round(total_invested / shares, 4) if shares > 0 else None,
        "net_diluted_cost_per_share": (
            round((total_invested - pocketed_dividends) / shares, 4) if shares > 0 else None
        ),
        "final_market_value": round(final_market_value, 2),
        "uninvested_cash": round(uninvested_cash, 2),
        "total_dividends": round(total_dividends, 2),
        "reinvested_dividends": round(reinvested_dividends, 2),
        "pocketed_dividends": round(pocketed_dividends, 2),
        "dividend_events_hit": dividend_events_hit,
        "final_total_value": round(final_total_value, 2),
        "total_return_amount": round(total_return, 2),
        "total_return_pct": round(total_return_pct, 2),
        "annualized_irr_pct": irr_pct,
        "series": series,
    }


def run_stock_dca_backtest(
    session: Session,
    code: str,
    *,
    years: int = 10,
    annual_amount: float = 60000.0,
    drip_ratio: float = 100.0,
) -> dict:
    instrument = session.get(Instrument, code)
    if instrument is None or instrument.type not in {"stock", "etf"}:
        raise HTTPException(status_code=404, detail="未找到该股票或场内ETF")

    latest_bar = session.scalar(
        select(MarketDaily)
        .where(MarketDaily.code == code)
        .order_by(MarketDaily.trade_date.desc())
        .limit(1)
    )
    end_day = latest_bar.trade_date if latest_bar is not None else date.today()
    requested_start = _year_before(end_day, years)
    bars = list(
        session.scalars(
            select(MarketDaily)
            .where(
                MarketDaily.code == code,
                MarketDaily.trade_date >= requested_start,
                MarketDaily.trade_date <= end_day,
            )
            .order_by(MarketDaily.trade_date.asc())
        ).all()
    )
    price_map: dict[date, float] = {
        b.trade_date: float(b.close) for b in bars if float(b.close) > 0
    }

    need_remote = len(price_map) < 2 or (
        (min(price_map) - requested_start).days > 60
        and (
            instrument.listed_on is None
            or instrument.listed_on < min(price_map) - timedelta(days=60)
        )
    )
    if need_remote and is_a_share_market(instrument.market):
        remote_bars = _fetch_tencent_unadjusted_bars(code, requested_start, date.today())
        for d, c in remote_bars:
            price_map.setdefault(d, c)

    if len(price_map) < 2:
        raise HTTPException(status_code=422, detail="历史日线样本不足，暂无法执行定投回测")

    sorted_pairs = sorted(price_map.items(), key=lambda item: item[0])
    trade_dates = [d for d, _ in sorted_pairs]
    closes = [c for _, c in sorted_pairs]
    actual_start = trade_dates[0]
    actual_end = trade_dates[-1]
    actual_years = round(max(0.08, (actual_end - actual_start).days / 365.25), 2)
    is_truncated = (actual_start - requested_start).days > 45

    dividends = list(
        session.scalars(
            select(StockDividend).where(
                StockDividend.code == code,
                StockDividend.ex_date.is_not(None),
                StockDividend.ex_date >= actual_start,
                StockDividend.ex_date <= actual_end,
            )
        ).all()
    )
    div_by_idx: dict[int, float] = {}
    for div in dividends:
        cps = float(div.cash_per_share)
        if cps <= 0 or div.ex_date is None:
            continue
        pos = bisect.bisect_left(trade_dates, div.ex_date)
        if pos < len(trade_dates):
            div_by_idx[pos] = div_by_idx.get(pos, 0.0) + cps

    # Compute trailing 12-month ordinary dividend per share for forward income projection
    ttm_cutoff = _year_before(actual_end, 1)
    all_recent_divs = list(
        session.scalars(
            select(StockDividend).where(
                StockDividend.code == code,
                StockDividend.ex_date.is_not(None),
                StockDividend.ex_date > ttm_cutoff,
                StockDividend.ex_date <= actual_end,
            )
        ).all()
    )
    ttm_dps = sum(
        float(d.cash_per_share)
        for d in all_recent_divs
        if float(d.cash_per_share) > 0 and not d.is_special and not d.is_one_off
    )

    monthly_budget = annual_amount / 12.0
    main_res = _simulate_path(
        trade_dates=trade_dates,
        closes=closes,
        div_by_idx=div_by_idx,
        monthly_budget=monthly_budget,
        drip_ratio_pct=drip_ratio,
        record_series=True,
    )
    no_drip_res = _simulate_path(
        trade_dates=trade_dates,
        closes=closes,
        div_by_idx=div_by_idx,
        monthly_budget=monthly_budget,
        drip_ratio_pct=0.0,
        record_series=False,
    )

    projected_annual_div = round(main_res["final_shares"] * ttm_dps, 2)
    projected_yoc = (
        round(projected_annual_div / main_res["total_invested"] * 100.0, 2)
        if main_res["total_invested"] > 0 and ttm_dps > 0
        else None
    )

    coverage_note = (
        f"历史收录行情始于 {actual_start.isoformat()}（实际回测 {actual_years:.1f} 年）"
        if is_truncated
        else (
            f"完整覆盖 {actual_start.isoformat()} 至 {actual_end.isoformat()}"
            f"（{actual_years:.1f} 年）"
        )
    )

    return {
        "code": code,
        "name": instrument.name,
        "requested_years": years,
        "actual_years": actual_years,
        "start_date": actual_start.isoformat(),
        "end_date": actual_end.isoformat(),
        "is_truncated": is_truncated,
        "coverage_note": coverage_note,
        "annual_amount": round(annual_amount, 2),
        "monthly_amount": round(monthly_budget, 2),
        "drip_ratio": round(drip_ratio, 1),
        "ttm_dividend_per_share": round(ttm_dps, 4),
        "projected_annual_dividend": projected_annual_div,
        "projected_yield_on_cost_pct": projected_yoc,
        "extra_shares_from_drip": main_res["final_shares"] - no_drip_res["final_shares"],
        "extra_value_from_drip": round(
            main_res["final_total_value"] - no_drip_res["final_total_value"], 2
        ),
        **main_res,
    }
