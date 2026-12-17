from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.db.models import (
    Instrument,
    MarketDaily,
    PortfolioAccount,
    PortfolioEntry,
    PortfolioPrivacyAcceptance,
    StockDividend,
    StockMetric,
    StockProfile,
    StockWatchlist,
    User,
    UserNotification,
    WatchlistTarget,
)
from app.db.session import get_session
from app.main import app
from app.security import create_access_token
from app.services.alerts import run_stock_alerts


def _seed(session) -> User:
    user = User(
        email="alerts@example.com",
        email_verified_at=datetime.now(UTC),
        role="user",
        plan="free",
    )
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
    session.add(StockProfile(code="600519", industry="食品饮料", status="active"))
    session.add(
        StockMetric(
            code="600519",
            price=100,
            change_pct=6.0,
            market_cap=1000,
            dividend_yield_ttm=3,
        )
    )
    session.commit()
    session.refresh(user)
    session.add(StockWatchlist(user_id=user.id, code="600519"))
    session.commit()
    return user


def test_run_alerts_creates_daily_notification(session) -> None:
    user = _seed(session)
    result = run_stock_alerts(session, as_of=date(2026, 10, 21))
    assert result["notifications"] == 1
    row = session.query(UserNotification).filter_by(user_id=user.id).one()
    assert row.type == "price"
    assert "6.00%" in row.title

    again = run_stock_alerts(session, as_of=date(2026, 10, 21))
    assert again["notifications"] == 0


@pytest.mark.parametrize("plan,expired", [("member", False), ("trial", False), ("trial", True)])
def test_run_alerts_creates_grid_crossing(session, plan, expired) -> None:
    user = _seed(session)
    user.plan = plan
    user.plan_expires_at = datetime.now(UTC) + timedelta(days=-1 if expired else 30)
    metric = session.get(StockMetric, "600519")
    metric.change_pct = 6 if expired else 0
    metric.dividend_yield_ttm = 6
    base = date(2026, 10, 20)
    for index, close in enumerate([60, 39]):
        session.add(
            MarketDaily(
                code="600519",
                trade_date=base + timedelta(days=index),
                open=close,
                high=close,
                low=close,
                close=close,
                volume=1000,
                amount=close * 1000,
                source="test",
            )
        )
    session.commit()

    result = run_stock_alerts(session, as_of=date(2026, 10, 21))
    assert result["notifications"] == 1
    row = session.query(UserNotification).filter_by(user_id=user.id).one()
    assert row.type == ("price" if expired else "grid")
    if not expired:
        assert "5%" in row.title
        assert row.link == "/stocks/600519?tab=grid"

    again = run_stock_alerts(session, as_of=date(2026, 10, 21))
    assert again["notifications"] == 0


def test_notification_api_settings_and_read(session) -> None:
    user = _seed(session)
    run_stock_alerts(session, as_of=date(2026, 10, 21))
    app.dependency_overrides[get_session] = lambda: session
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {create_access_token(user)}"}
    try:
        listed = client.get("/api/v1/notifications", headers=headers)
        assert listed.status_code == 200
        body = listed.json()
        assert body["unread"] == 1
        notification_id = body["items"][0]["id"]

        settings = client.patch(
            "/api/v1/notifications/settings",
            json={"price_pct": 8, "dividend": False, "email": False},
            headers=headers,
        )
        assert settings.status_code == 200
        assert settings.json()["price_pct"] == 8

        read = client.post(
            f"/api/v1/notifications/{notification_id}/read",
            headers=headers,
        )
        assert read.status_code == 200
        assert client.get("/api/v1/notifications", headers=headers).json()["unread"] == 0
    finally:
        app.dependency_overrides.clear()


def test_run_alerts_includes_active_portfolio_holdings_and_skips_sold_out(session) -> None:
    now = datetime.now(UTC)
    user = User(
        email="holder@example.com",
        email_verified_at=now,
        role="user",
        plan="free",
    )
    session.add(user)
    session.add_all(
        [
            Instrument(
                code="600900",
                name="长江电力",
                type="stock",
                exchange="SH",
                lot_size=100,
                is_active=True,
            ),
            Instrument(
                code="601088",
                name="中国神华",
                type="stock",
                exchange="SH",
                lot_size=100,
                is_active=True,
            ),
        ]
    )
    session.add_all(
        [
            StockProfile(code="600900", industry="电力", status="active"),
            StockProfile(code="601088", industry="煤炭", status="active"),
            StockMetric(
                code="600900",
                price=28.0,
                change_pct=-5.5,
                market_cap=6800,
                dividend_yield_ttm=3.5,
            ),
            StockMetric(
                code="601088",
                price=40.0,
                change_pct=6.2,
                market_cap=7900,
                dividend_yield_ttm=5.6,
            ),
            StockDividend(
                code="600900",
                ex_date=date(2026, 10, 23),
                cash_per_share=0.82,
                fiscal_year=2025,
                plan="10派8.2元",
            ),
        ]
    )
    session.flush()

    consent = PortfolioPrivacyAcceptance(
        id="acc-consent-1",
        user_id=user.id,
        policy_version="v1",
        policy_sha256="0" * 64,
        policy_snapshot={"version": "v1"},
        accepted_at=now,
    )
    account = PortfolioAccount(
        id="acct-1",
        user_id=user.id,
        name="主账户",
        currency="CNY",
        is_archived=False,
        version=1,
        privacy_acceptance_id=consent.id,
        created_at=now,
        updated_at=now,
    )
    session.add_all([consent, account])
    session.flush()
    # Active holding: 600900 (qty 500); Sold-out holding: 601088 (buy 200, sell 200)
    session.add_all(
        [
            PortfolioEntry(
                id="ent-1",
                account_id=account.id,
                user_id=user.id,
                request_id="req-1",
                request_hash="h1",
                code="600900",
                kind="buy",
                event_date=date(2026, 10, 1),
                day_order=1,
                quantity=Decimal("500"),
                price=Decimal("29.0"),
                fees=Decimal("5"),
                total_cost=Decimal("14505"),
                history_status="complete",
                source="manual",
                note="",
                evidence="",
                account_version=1,
                created_at=now,
            ),
            PortfolioEntry(
                id="ent-2",
                account_id=account.id,
                user_id=user.id,
                request_id="req-2",
                request_hash="h2",
                code="601088",
                kind="buy",
                event_date=date(2026, 10, 1),
                day_order=1,
                quantity=Decimal("200"),
                price=Decimal("38.0"),
                fees=Decimal("5"),
                total_cost=Decimal("7605"),
                history_status="complete",
                source="manual",
                note="",
                evidence="",
                account_version=1,
                created_at=now,
            ),
            PortfolioEntry(
                id="ent-3",
                account_id=account.id,
                user_id=user.id,
                request_id="req-3",
                request_hash="h3",
                code="601088",
                kind="sell",
                event_date=date(2026, 10, 10),
                day_order=1,
                quantity=Decimal("200"),
                price=Decimal("40.0"),
                fees=Decimal("5"),
                total_cost=Decimal("7995"),
                history_status="complete",
                source="manual",
                note="",
                evidence="",
                account_version=1,
                created_at=now,
            ),
        ]
    )
    session.commit()

    result = run_stock_alerts(session, as_of=date(2026, 10, 21))
    assert result["notifications"] == 2
    rows = (
        session.query(UserNotification)
        .filter_by(user_id=user.id)
        .order_by(UserNotification.type)
        .all()
    )
    assert [r.code for r in rows] == ["600900", "600900"]
    assert [r.type for r in rows] == ["dividend", "price"]
    assert all(r.title.startswith("持仓·长江电力") for r in rows)


def test_watchlist_targets_api_and_target_alerts(session) -> None:
    user = _seed(session)
    # Add 2 more instruments (1 stock, 1 ETF) to test free limit (2) and ETF target alerts.
    session.add_all(
        [
            Instrument(
                code="600900",
                name="长江电力",
                type="stock",
                exchange="SH",
                lot_size=100,
                is_active=True,
            ),
            Instrument(
                code="510880",
                name="红利ETF",
                type="etf",
                exchange="SH",
                lot_size=100,
                is_active=True,
            ),
            StockProfile(code="600900", industry="电力", status="active"),
            StockMetric(
                code="600900",
                price=25.0,
                change_pct=-1.0,
                market_cap=6000,
                dividend_yield_ttm=4.0,  # annual cash = 1.00 -> 5% yield target price = 20.00
            ),
            MarketDaily(
                code="510880",
                trade_date=date(2026, 10, 21),
                open=3.05,
                high=3.08,
                low=2.98,
                close=2.99,
                volume=100000,
                amount=300000,
                source="test",
            ),
        ]
    )
    # Silence price alert on 600519 so we isolate target alerts
    metric_519 = session.get(StockMetric, "600519")
    metric_519.change_pct = 0.5
    metric_519.price = 100.0
    metric_519.dividend_yield_ttm = 5.0  # annual cash = 5.0 -> 5% yield target price = 100.00
    session.commit()

    app.dependency_overrides[get_session] = lambda: session
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {create_access_token(user)}"}
    try:
        # Upsert 2 targets (free quota = 2): 1 yield target on 600519, 1 price target on 510880
        r1 = client.put(
            "/api/v1/watchlist-targets/600519",
            json={"mode": "yield", "target_price": 100.0, "target_yield_pct": 5.0},
            headers=headers,
        )
        assert r1.status_code == 200
        assert r1.json()["mode"] == "yield"

        r2 = client.put(
            "/api/v1/watchlist-targets/510880",
            json={"mode": "price", "target_price": 3.00},
            headers=headers,
        )
        assert r2.status_code == 200

        # 3rd target for free user should be rejected with 403
        r3 = client.put(
            "/api/v1/watchlist-targets/600900",
            json={"mode": "price", "target_price": 24.0},
            headers=headers,
        )
        assert r3.status_code == 403

        # Updating existing target stays allowed for free user
        r2_upd = client.put(
            "/api/v1/watchlist-targets/510880",
            json={"mode": "price", "target_price": 3.02, "note": "低吸"},
            headers=headers,
        )
        assert r2_upd.status_code == 200
        assert r2_upd.json()["target_price"] == 3.02

        listed = client.get("/api/v1/watchlist-targets", headers=headers)
        assert listed.status_code == 200
        assert len(listed.json()) == 2

        # Run alerts: both 600519 (yield 5% reached at 100) and 510880 (2.99 <= 3.02) trigger
        res = run_stock_alerts(session, as_of=date(2026, 10, 21))
        assert res["notifications"] == 2
        notifs = (
            session.query(UserNotification)
            .filter_by(user_id=user.id, type="target")
            .order_by(UserNotification.code)
            .all()
        )
        assert [n.code for n in notifs] == ["510880", "600519"]
        assert notifs[0].link == "/etf/510880"
        assert "心选买点" in notifs[0].title
        assert notifs[1].link == "/stocks/600519"
        assert "5% 目标息率买点" in notifs[1].title

        # Same ISO week does not spam duplicate target alerts
        again = run_stock_alerts(session, as_of=date(2026, 10, 22))
        assert again["notifications"] == 0

        # Delete target works
        deleted = client.delete("/api/v1/watchlist-targets/510880", headers=headers)
        assert deleted.status_code == 200
        assert deleted.json()["removed"] is True
        assert session.query(WatchlistTarget).filter_by(user_id=user.id).count() == 1
    finally:
        app.dependency_overrides.clear()
