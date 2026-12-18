from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from etl.pipeline import seed_universe, sync_calendar
from etl.sources.tw_market import TwValuation
from etl.tw_stocks import refresh_tw_metrics, seed_tw_universe
from etl.tw_universe import TW_ETF_UNIVERSE, TW_STOCK_UNIVERSE, TW_UNIVERSE
from pydantic import ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.v1.etfs import list_etfs
from app.api.v1.market import market_overview
from app.api.v1.portfolio import CreateEntry, PositionInput, ReceiptInput
from app.api.v1.stocks import (
    list_stock_bollinger,
    list_stock_financials,
    list_stock_grid,
    list_stocks,
    search_stocks,
)
from app.api.v1.watchlist import WatchlistRequest
from app.db.models import (
    Instrument,
    MarketDaily,
    StockDividend,
    TradingCalendar,
    User,
)
from app.services import portfolio as accounts
from app.services import portfolio_positions as positions
from app.services.markets import (
    fee_market_for,
    infer_market,
    is_allowed_exchange,
    is_valid_code,
    parse_supported_markets,
)


def test_market_code_validation_and_helpers() -> None:
    assert is_valid_code("600519")
    assert is_valid_code("510300")
    assert is_valid_code("2330.TW")
    assert is_valid_code("00878.tw")
    assert is_valid_code("00687B.TWO")
    assert is_valid_code("00937B.TWO")

    assert not is_valid_code("12345")
    assert not is_valid_code("2330")
    assert not is_valid_code("AAPL.US")
    assert not is_valid_code("00878.HK")

    assert infer_market("600519") == "CN"
    assert infer_market("00687B.TWO") == "TW"
    assert infer_market("bad") is None

    assert is_allowed_exchange("SH")
    assert is_allowed_exchange("TWSE")
    assert is_allowed_exchange("TPEX")
    assert not is_allowed_exchange("NASDAQ")

    assert fee_market_for("stock", market="CN") == "a_share"
    assert fee_market_for("etf", market="CN") == "etf"
    assert fee_market_for("stock", market="TW") == "tw_stock"
    assert fee_market_for("etf", market="TW") == "tw_etf"

    assert parse_supported_markets("CN") == ["CN"]
    assert parse_supported_markets("CN, TW, CN, XX") == ["CN", "TW"]
    assert parse_supported_markets("") == ["CN"]


def test_portfolio_and_watchlist_schemas_accept_tw_codes() -> None:
    uid = uuid4()
    day_str = "2026-12-18"
    pos = PositionInput(
        expected_version=1,
        request_id=uid,
        code=" 2330.tw ",
        kind="snapshot",
        event_date=day_str,
        quantity="1000",
        cost="1000000",
        basis="weighted",
    )
    assert pos.code == "2330.TW"
    entry = CreateEntry(
        expected_version=1,
        request_id=uid,
        code="00687B.TWO",
        kind="buy",
        event_date=day_str,
        day_order=1,
        quantity="1000",
        price="30",
        history_status="since_date",
    )
    assert entry.code == "00687B.TWO"
    receipt = ReceiptInput(
        expected_version=1,
        request_id=uid,
        code="00878.TW",
        received_date=day_str,
        net_amount="500",
    )
    assert receipt.code == "00878.TW"
    assert WatchlistRequest(code="00687B.TWO").code == "00687B.TWO"

    with pytest.raises(ValidationError):
        PositionInput(
            expected_version=1,
            request_id=uid,
            code="AAPL.US",
            kind="snapshot",
            event_date=day_str,
            quantity="10",
            cost="1000",
            basis="weighted",
        )


def test_tw_universe_integrity() -> None:
    codes = [item.code for item in TW_UNIVERSE]
    assert len(codes) == len(set(codes))
    assert len(TW_ETF_UNIVERSE) >= 30
    assert len(TW_STOCK_UNIVERSE) == 50
    for item in TW_UNIVERSE:
        assert is_valid_code(item.code), f"invalid TW code: {item.code}"
        assert infer_market(item.code) == "TW"
        assert item.exchange in {"TWSE", "TPEX"}


def test_seed_isolation_and_composite_calendar(session: Session) -> None:
    session.execute(text("PRAGMA foreign_keys=ON"))
    seed_tw_universe(session, codes=["00878.TW", "00687B.TWO", "2330.TW"])
    seed_universe(session)  # CN ETF seed must NOT retire TW ETFs

    tw_etf = session.get(Instrument, "00878.TW")
    assert tw_etf is not None
    assert tw_etf.is_active is True
    assert tw_etf.market == "TW"
    assert tw_etf.currency == "TWD"

    cn_etf = session.get(Instrument, "510300")
    assert cn_etf is not None
    assert cn_etf.is_active is True
    assert cn_etf.market == "CN"

    # Re-seeding full TW universe must NOT retire CN ETFs
    seed_tw_universe(session)
    session.refresh(cn_etf)
    assert cn_etf.is_active is True

    # Composite PK on TradingCalendar allows independent CN & TW rows
    day = date(2026, 12, 18)
    assert sync_calendar(session, {day}, market="CN", source="eastmoney") == 1
    assert sync_calendar(session, {day}, market="TW", source="finmind") == 1
    assert sync_calendar(session, {day}, market="TW", source="finmind") == 0
    total_rows = session.scalar(
        select(func.count()).select_from(TradingCalendar).where(TradingCalendar.trade_date == day)
    )
    assert total_rows == 2


def test_tw_etf_and_stock_api_market_isolation(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_tw_universe(session, codes=["00878.TW", "2330.TW"])
    seed_universe(session)

    today = date.today()
    prev = today - timedelta(days=1)
    sample_prices = [("00878.TW", 20.0, 22.0), ("2330.TW", 1000.0, 1020.0), ("510300", 4.0, 4.1)]
    for code, p0, p1 in sample_prices:
        session.add(
            MarketDaily(
                code=code, trade_date=prev, open=p0, high=p0, low=p0, close=p0,
                volume=1000, amount=1000 * p0, source="test",
            )
        )
        session.add(
            MarketDaily(
                code=code, trade_date=today, open=p1, high=p1, low=p1, close=p1,
                prev_close=p0, volume=2000, amount=2000 * p1, source="test",
            )
        )

    session.add(
        StockDividend(
            code="00878.TW",
            ex_date=today - timedelta(days=30),
            fiscal_year=today.year,
            cash_per_share=1.10,
            currency="TWD",
            plan="現金股利 NT$1.10 / 股（季配）",
            source="finmind",
        )
    )
    session.add(
        StockDividend(
            code="2330.TW",
            ex_date=today - timedelta(days=10),
            fiscal_year=today.year,
            cash_per_share=10.20,
            currency="TWD",
            plan="現金股利 NT$10.20 / 股（季配）",
            source="finmind",
        )
    )
    session.commit()

    monkeypatch.setattr(
        "etl.tw_stocks.fetch_twse_valuations",
        lambda: {"2330": TwValuation(pe_ttm=21.27, pb=7.75)},
    )
    monkeypatch.setattr(
        "etl.tw_stocks.fetch_twse_issued_shares",
        lambda: {"2330": 25_000_000_000},
    )
    assert refresh_tw_metrics(session, codes=["2330.TW"], as_of=today) == 1

    # Default market=CN hides TW ETFs
    cn_etfs = list_etfs(session)
    assert [e.code for e in cn_etfs] == ["510300"]

    # market=TW returns TW ETF with dividend_freq & TTM yield fallback (1.10 / 22.0 = 5.0%)
    tw_etfs = list_etfs(session, market="TW")
    assert len(tw_etfs) == 1
    assert tw_etfs[0].code == "00878.TW"
    assert tw_etfs[0].currency == "TWD"
    assert tw_etfs[0].dividend_freq == "季配"
    assert tw_etfs[0].dividend_yield == 5.0

    # Market overview respects market filter
    cn_ov = market_overview(session, market="CN")
    tw_ov = market_overview(session, market="TW")
    assert cn_ov.etf_count == 1
    assert tw_ov.etf_count == 1
    assert tw_ov.top_gainers[0].code == "00878.TW"

    # Stocks list defaults to CN (empty here) and returns 2330.TW under market=TW
    assert (
        list_stocks(
            session,
            sort="dividend_yield_ttm",
            q=None,
            industry=None,
            min_yield=None,
            page=1,
            page_size=20,
        ).total
        == 0
    )
    tw_stocks = list_stocks(
        session,
        sort="dividend_yield_ttm",
        q=None,
        industry=None,
        min_yield=None,
        market="TW",
        page=1,
        page_size=20,
    )
    assert tw_stocks.total == 1
    assert tw_stocks.items[0].code == "2330.TW"
    assert tw_stocks.items[0].currency == "TWD"
    assert tw_stocks.items[0].market_code == "TW"
    assert tw_stocks.items[0].dividend_yield_ttm == 1.0
    assert tw_stocks.items[0].pe_ttm == 21.27
    assert tw_stocks.items[0].pb == 7.75
    assert tw_stocks.items[0].market_cap == 255000.0

    # Search, grid, bollinger, and financials respect market isolation
    assert search_stocks(session, q="2330", limit=10) == []
    assert [s.code for s in search_stocks(session, q="2330", limit=10, market="TW")] == ["2330.TW"]
    assert (
        list_stock_grid(
            session, None, q=None, industry=None, min_yield=None, page=1, page_size=20
        ).total
        == 0
    )
    tw_grid = list_stock_grid(
        session, None, q=None, industry=None, min_yield=None, market="TW", page=1, page_size=20
    )
    assert [item.code for item in tw_grid.items] == ["2330.TW"]
    assert (
        list_stock_bollinger(session, None, q=None, industry=None, page=1, page_size=20).total == 0
    )
    assert (
        list_stock_bollinger(
            session, None, q=None, industry=None, market="TW", page=1, page_size=20
        ).total
        == 0
    )
    assert (
        list_stock_financials(session, None, q=None, industry=None, page=1, page_size=20).total == 0
    )
    assert (
        list_stock_financials(
            session, None, q=None, industry=None, market="TW", page=1, page_size=20
        ).total
        == 0
    )


def test_portfolio_single_currency_guard_and_tw_fees(session: Session) -> None:
    seed_tw_universe(session, codes=["00878.TW"])
    seed_universe(session)

    user = User(
        email="tw-test@example.com",
        plan="member",
        plan_expires_at=datetime.now(UTC) + timedelta(days=30),
        status="active",
    )
    session.add(user)
    session.commit()

    consent = {
        "accepted": True,
        "version": accounts.POLICY["version"],
        "sha256": accounts.POLICY_SHA256,
    }
    cn_acc = accounts.create_account(session, user.id, "主账户", consent, currency="CNY")
    tw_acc = accounts.create_account(session, user.id, "台股存股", consent, currency="TWD")
    session.commit()
    assert tw_acc.currency == "TWD"

    # Search scopes to account currency
    cn_search = positions.search(session, user.id, cn_acc.id, "00878")
    tw_search = positions.search(session, user.id, tw_acc.id, "00878")
    assert cn_search["items"] == []
    assert [i["code"] for i in tw_search["items"]] == ["00878.TW"]
    assert tw_search["items"][0]["currency"] == "TWD"

    # Adding TWD stock into CNY account raises currency_mismatch
    with pytest.raises(accounts.PortfolioError) as exc_info:
        positions.prepare(
            session,
            user.id,
            cn_acc.id,
            {
                "kind": "snapshot",
                "code": "00878.TW",
                "event_date": date.today().isoformat(),
                "quantity": "1000",
                "price": "22.5",
                "fees": "0",
                "total_cost": "22500",
                "note": "",
                "evidence": "",
            },
            [],
        )
    assert exc_info.value.code == "currency_mismatch"

    # TW ETF allows sell_tax_rate (0.1%), while A-share ETF still forbids it
    cleaned = accounts.clean_fee_settings(
        {
            "tw_etf": {
                "buy_fee_rate": "0.1425",
                "sell_fee_rate": "0.1425",
                "sell_tax_rate": "0.1",
                "min_fee": "20",
                "auto_fill_fee": True,
                "auto_calc_dividend_tax": False,
            }
        }
    )
    fee = accounts.compute_trade_fee(cleaned, "tw_etf", "sell", Decimal("100000"))
    assert fee == Decimal("242.50")  # 142.50 commission + 100.00 tax

    with pytest.raises(accounts.PortfolioError):
        accounts.clean_fee_settings({"etf": {"sell_tax_rate": "0.1"}})
