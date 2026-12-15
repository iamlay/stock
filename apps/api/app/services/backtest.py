from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import MarketDaily
from app.quant.engine import run_backtest, with_code
from app.quant.models import BacktestConfig, BacktestResult, Bar
from app.quant.strategies import get_strategy


def load_bars(
    session: Session,
    code: str,
    start: date | None = None,
    end: date | None = None,
) -> list[Bar]:
    statement = select(
        MarketDaily.trade_date,
        MarketDaily.open,
        MarketDaily.high,
        MarketDaily.low,
        MarketDaily.close,
        MarketDaily.prev_close,
        MarketDaily.volume,
    ).where(MarketDaily.code == code)
    if start is not None:
        statement = statement.where(MarketDaily.trade_date >= start)
    if end is not None:
        statement = statement.where(MarketDaily.trade_date <= end)
    rows = session.execute(statement.order_by(MarketDaily.trade_date)).all()

    return [
        Bar(
            trade_date=trade_date,
            open=float(open_price),
            high=float(high_price),
            low=float(low_price),
            close=float(close_price),
            prev_close=float(prev_close) if prev_close is not None else None,
            volume=int(volume or 0),
        )
        for trade_date, open_price, high_price, low_price, close_price, prev_close, volume in rows
    ]


def run_for_bars(
    bars: list[Bar],
    code: str,
    strategy: str,
    *,
    params: dict | None = None,
    initial_cash: float = 100_000.0,
) -> BacktestResult:
    spec = get_strategy(strategy)
    if len(bars) < 2:
        raise ValueError(f"not enough bars for {code} in the selected range")

    result = run_backtest(
        bars,
        spec,
        params,
        BacktestConfig(initial_cash=initial_cash),
    )
    return with_code(result, code)


def run_for_code(
    session: Session,
    code: str,
    strategy: str,
    *,
    start: date | None = None,
    end: date | None = None,
    params: dict | None = None,
    initial_cash: float = 100_000.0,
) -> BacktestResult:
    bars = load_bars(session, code, start, end)
    return run_for_bars(
        bars,
        code,
        strategy,
        params=params,
        initial_cash=initial_cash,
    )
