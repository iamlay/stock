from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from etl.pipeline import is_trading_session, sync_stock_watchlist_quotes
from etl.sources.tencent_quote import EtfQuote
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.models import (
    Instrument,
    StockMetric,
    StockProfile,
    StockRealtimeQuote,
    StockWatchlist,
    User,
)
from app.db.session import get_session
from app.main import app
from app.security import create_access_token
from app.services.portfolio_positions import quote_reference


def test_sync_stock_watchlist_quotes(session, monkeypatch) -> None:
    user = User(phone="13800006666", role="member", plan="free")
    session.add(user)
    session.add(
        Instrument(
            code="600519",
            name="贵州茅台",
            type="stock",
            exchange="SH",
            lot_size=100,
            is_active=True,
        )
    )
    session.commit()
    session.refresh(user)
    session.add(StockWatchlist(user_id=user.id, code="600519"))
    session.commit()

    quote = EtfQuote(
        code="600519",
        name="贵州茅台",
        trade_date=date(2026, 10, 27),
        quote_time=datetime(2026, 10, 27, 14, 35),
        price=1500.0,
        prev_close=1490.0,
        open=1495.0,
        change_pct=0.67,
        high=1510.0,
        low=1480.0,
        volume=1000,
        amount=1_500_000.0,
        aum=0.0,
        shares=0.0,
    )
    monkeypatch.setattr("etl.pipeline.fetch_quotes", lambda codes: [quote])

    result = sync_stock_watchlist_quotes(session)
    assert result["codes"] == 1
    assert result["quotes"] == 1
    row = session.scalar(
        select(StockRealtimeQuote).where(StockRealtimeQuote.code == "600519")
    )
    assert row is not None
    assert float(row.price) == 1500.0
    assert float(row.change_pct) == 0.67


def test_is_trading_session_includes_post_close_buffer(session) -> None:
    sh = ZoneInfo("Asia/Shanghai")
    # Weekday (Friday 2026-12-11)
    assert not is_trading_session(session, datetime(2026, 12, 11, 9, 24, 59, tzinfo=sh))
    assert is_trading_session(session, datetime(2026, 12, 11, 9, 25, 0, tzinfo=sh))
    assert is_trading_session(session, datetime(2026, 12, 11, 11, 38, 0, tzinfo=sh))
    assert not is_trading_session(session, datetime(2026, 12, 11, 11, 41, 0, tzinfo=sh))
    assert is_trading_session(session, datetime(2026, 12, 11, 15, 8, 0, tzinfo=sh))
    assert not is_trading_session(session, datetime(2026, 12, 11, 15, 16, 0, tzinfo=sh))
    # Weekend (Sunday 2026-12-13)
    assert not is_trading_session(session, datetime(2026, 12, 13, 14, 0, 0, tzinfo=sh))


def test_quote_freshness_prefers_evening_metric_over_stale_preclose_quote(
    session,
) -> None:
    sh = ZoneInfo("Asia/Shanghai")
    user = User(phone="13800007777", role="admin", plan="member")
    session.add(user)
    session.add(
        Instrument(
            code="601318",
            name="中国平安",
            type="stock",
            exchange="SH",
            lot_size=100,
            is_active=True,
        )
    )
    session.add(
        StockProfile(code="601318", market="SH", industry="金融", status="active")
    )
    session.add(
        StockMetric(
            code="601318",
            price=54.98,
            change_pct=-0.58,
            market_cap=10000,
            dividend_yield_ttm=4.50,
            updated_at=datetime(2026, 12, 11, 18, 30, 15, tzinfo=sh).astimezone(UTC),
        )
    )
    session.add(
        StockRealtimeQuote(
            code="601318",
            price=55.20,
            prev_close=55.30,
            change_pct=-0.18,
            amount=1_000_000,
            trade_date=date(2026, 12, 11),
            quote_time=datetime(2026, 12, 11, 14, 55, 3, tzinfo=sh).astimezone(UTC),
        )
    )
    session.commit()
    session.refresh(user)
    session.add(StockWatchlist(user_id=user.id, code="601318"))
    session.commit()

    # 1) Pre-close 14:55 quote (55.20) must yield to 18:30 closing StockMetric (54.98)
    ref = quote_reference(session, "601318")
    assert ref is not None
    assert ref["price"] == "54.980000"
    assert ref["source"] == "stock_metrics"

    headers = {"Authorization": f"Bearer {create_access_token(user)}"}
    app.dependency_overrides[get_session] = lambda: session
    client = TestClient(app)
    try:
        detail = client.get("/api/v1/stocks/601318")
        assert detail.status_code == 200
        assert detail.json()["price"] == 54.98

        enriched = client.get("/api/v1/stock-watchlist/enriched", headers=headers)
        assert enriched.status_code == 200
        assert enriched.json()[0]["price"] == 54.98
        assert enriched.json()[0]["quote_time"] is None

        # 2) Next trading day intraday quote (Monday 10:05, 55.60) overrides Friday StockMetric
        live = session.get(StockRealtimeQuote, "601318")
        assert live is not None
        live.price = 55.60
        live.change_pct = 1.13
        live.trade_date = date(2026, 12, 14)
        live.quote_time = datetime(2026, 12, 14, 10, 5, 0, tzinfo=sh).astimezone(UTC)
        session.commit()

        ref_live = quote_reference(session, "601318")
        assert ref_live is not None
        assert ref_live["price"] == "55.600000"
        assert ref_live["source"] == "stock_realtime_quotes"

        detail_live = client.get("/api/v1/stocks/601318")
        assert detail_live.json()["price"] == 55.60

        enriched_live = client.get("/api/v1/stock-watchlist/enriched", headers=headers)
        item = enriched_live.json()[0]
        assert item["price"] == 55.60
        assert item["quote_time"] is not None
        # Grid target distance_pct uses live price (55.60), while annual_cash comes from metric
        annual_cash = 54.98 * 4.50 / 100
        expected_dist_5pct = round((annual_cash / 0.05 / 55.60 - 1) * 100, 2)
        assert item["grid_targets"][0]["distance_pct"] == expected_dist_5pct
    finally:
        app.dependency_overrides.clear()
