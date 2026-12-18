from __future__ import annotations

from datetime import UTC, date, datetime
from datetime import time as clock_time
from zoneinfo import ZoneInfo

from app.services.markets import market_spec

SHANGHAI = ZoneInfo("Asia/Shanghai")
MARKET_CLOSE = clock_time(15, 0)


def as_utc(stamp: datetime) -> datetime:
    return stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)


def is_realtime_quote_fresh(
    quote_time: datetime | None,
    metric_updated_at: datetime | None,
    *,
    market: str = "CN",
) -> bool:
    """Return True if a realtime stock quote is at least as fresh as StockMetric.

    A quote is fresh when:
    - StockMetric has no valid timestamp, or
    - quote_time >= metric_updated_at, or
    - both fall on the same Shanghai calendar day and quote_time >= 15:00
      (the quote already captured that session's final closing price, even if
      evening ETL later updated StockMetric at 18:30+).
    """
    if quote_time is None:
        return False
    if metric_updated_at is None:
        return True
    q_utc = as_utc(quote_time)
    m_utc = as_utc(metric_updated_at)
    if q_utc >= m_utc:
        return True
    spec = market_spec(market)
    q_local = q_utc.astimezone(spec.tz)
    m_local = m_utc.astimezone(spec.tz)
    return q_local.date() == m_local.date() and q_local.time() >= spec.close_time


def is_etf_quote_fresh(
    quote_trade_date: date | None,
    latest_bar_date: date | None,
) -> bool:
    """Return True if an ETF realtime quote is not older than MarketDaily's latest trade_date."""
    if quote_trade_date is None:
        return False
    if latest_bar_date is None:
        return True
    return quote_trade_date >= latest_bar_date
