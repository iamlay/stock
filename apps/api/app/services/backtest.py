from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Instrument, MarketDaily
from app.quant.engine import run_backtest, with_code
from app.quant.models import BacktestConfig, BacktestResult, Bar
from app.quant.strategies import get_strategy
from app.services.markets import market_spec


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
    config: BacktestConfig | None = None,
) -> BacktestResult:
    spec = get_strategy(strategy)
    if len(bars) < 2:
        raise ValueError(f"not enough bars for {code} in the selected range")

    result = run_backtest(
        bars,
        spec,
        params,
        config or BacktestConfig(initial_cash=initial_cash),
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
    lot_size: int | None = None,
) -> BacktestResult:
    bars = load_bars(session, code, start, end)
    instrument = session.get(Instrument, code)
    mspec = market_spec(instrument.market if instrument else "CN")
    cfg = BacktestConfig(
        initial_cash=initial_cash,
        commission_rate=mspec.commission_rate,
        min_commission=mspec.min_commission,
        lot_size=lot_size if lot_size is not None else mspec.default_lot_size,
        limit_pct=mspec.limit_pct,
    )
    return run_for_bars(
        bars,
        code,
        strategy,
        params=params,
        initial_cash=initial_cash,
        config=cfg,
    )
