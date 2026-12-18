import urllib.error
from contextlib import contextmanager
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import etl.cli as etl_cli
import etl.stocks as etl_stocks
import pytest
from etl.sources import tencent as tencent_source
from etl.sources.eastmoney_stock import DividendRecord
from etl.sources.industry import CompanyIndustry
from etl.sources.sina_stock import SinaStockRow
from etl.sources.tencent import DailyBar, DailySeries
from etl.stocks import (
    enrich_stock_industries,
    enrich_stock_industry_details,
    refresh_stock_metrics,
    sync_stock_bars_batch,
    sync_stock_daily,
    sync_stock_dividends,
    sync_stock_dividends_bulk,
    sync_stock_pilot,
    upsert_stock_universe,
)

from app.db.models import (
    MarketDaily,
    StockDividend,
    StockMetric,
    StockProfile,
    TradingCalendar,
)


def make_row(code: str, name: str, cap: float) -> SinaStockRow:
    return SinaStockRow(
        code=code,
        name=name,
        price=10.0,
        change_pct=1.0,
        market_cap=cap,
        pe_ttm=10.0,
        pb=1.0,
        industry="未分类",
        market="SH" if code.startswith("6") else "SZ",
        is_st=False,
    )


def test_upsert_universe_limit_by_market_cap(session) -> None:
    codes = upsert_stock_universe(
        session,
        [make_row("600519", "贵州茅台", 18800), make_row("000001", "平安银行", 2000)],
        limit=1,
    )
    assert codes == ["600519"]
    assert session.get(StockMetric, "600519") is not None
    assert session.get(StockMetric, "000001") is None


def test_sync_dividends_and_yield(session, monkeypatch) -> None:
    upsert_stock_universe(session, [make_row("600519", "贵州茅台", 18800)])
    records = [
        DividendRecord("600519", "贵州茅台", date(2026, 6, 26), 2025, 28.02423, "10派280", False),
        DividendRecord("600519", "贵州茅台", date(2025, 12, 19), 2025, 23.957, "10派239", False),
    ]
    monkeypatch.setattr("etl.stocks.fetch_dividends", lambda code: records)

    result = sync_stock_dividends(session, ["600519"], delay=0)
    assert result["written"] == 2
    assert session.query(StockDividend).count() == 2

    metric = session.get(StockMetric, "600519")
    metric.price = 1000
    session.commit()

    refreshed = refresh_stock_metrics(session, ["600519"], as_of=date(2026, 10, 20))
    assert refreshed == 1
    metric = session.get(StockMetric, "600519")
    assert float(metric.dividend_yield_ttm) == 5.2
    assert metric.last_ex_date == date(2026, 6, 26)


def test_sync_dividends_handles_same_year_same_plan(session, monkeypatch) -> None:
    upsert_stock_universe(session, [make_row("601877", "正泰电器", 500)])
    records = [
        DividendRecord(
            "601877",
            "正泰电器",
            date(2017, 6, 21),
            2016,
            0.3,
            "10派3.00元(含税,扣税后2.70元)",
            False,
            notice_date=date(2017, 6, 15),
            report_date=date(2016, 12, 31),
        ),
        DividendRecord(
            "601877",
            "正泰电器",
            date(2016, 9, 14),
            2016,
            0.3,
            "10派3.00元(含税,扣税后2.70元)",
            False,
            notice_date=date(2016, 9, 8),
            report_date=date(2016, 6, 30),
        ),
    ]
    monkeypatch.setattr("etl.stocks.fetch_dividends", lambda code: records)

    first = sync_stock_dividends(session, ["601877"], delay=0)
    assert first["written"] == 2
    assert session.query(StockDividend).count() == 2

    second = sync_stock_dividends(session, ["601877"], delay=0)
    assert second["written"] == 0
    assert session.query(StockDividend).count() == 2


def test_pilot_pipeline(session, monkeypatch) -> None:
    rows = [make_row("600519", "贵州茅台", 18800), make_row("601398", "工商银行", 20000)]
    monkeypatch.setattr("etl.stocks.fetch_stock_universe", lambda: (2, rows))
    monkeypatch.setattr("etl.stocks.fetch_dividends", lambda code: [])
    result = sync_stock_pilot(session, limit=2, dividend_limit=2, delay=0)
    assert result["stored"] == 2
    assert result["metrics"] == 2
    assert session.query(StockMetric).count() == 2


def test_enrich_industry_prefers_eastmoney(session, monkeypatch) -> None:
    upsert_stock_universe(session, [make_row("600519", "贵州茅台", 18800)])
    monkeypatch.setattr(
        "etl.stocks.fetch_sina_industry_map",
        lambda: ([], {"600519": "酿酒行业"}),
    )
    monkeypatch.setattr(
        "etl.stocks.fetch_eastmoney_industry",
        lambda code: CompanyIndustry(
            code=code,
            name="贵州茅台",
            eastmoney_industry="食品饮料-饮料-白酒",
            csrc_industry="制造业-酒",
            board="上交所主板A股",
            listing_date="2001-08-27",
        ),
    )
    result = enrich_stock_industries(session, limit=1, delay=0)
    profile = session.get(StockProfile, "600519")
    assert result["eastmoney"] == 1
    assert profile.industry == "食品饮料"
    assert profile.industry_path == "食品饮料-饮料-白酒"
    assert profile.industry_source == "eastmoney"
    assert profile.list_date == date(2001, 8, 27)


def test_daily_only_updates_existing_stocks(session, monkeypatch) -> None:
    upsert_stock_universe(session, [make_row("600519", "贵州茅台", 18800)])
    rows = [
        make_row("600519", "贵州茅台", 19000),
        make_row("000001", "平安银行", 2000),
    ]
    monkeypatch.setattr("etl.stocks.fetch_stock_universe", lambda: (2, rows))

    result = sync_stock_daily(session, include_dividends=False)
    assert result["matched"] == 1
    assert result["metrics"] == 1
    assert session.get(StockProfile, "000001") is None
    metric = session.get(StockMetric, "600519")
    assert float(metric.market_cap) == 19000


def test_bulk_dividends_only_keeps_known_codes(session, monkeypatch) -> None:
    upsert_stock_universe(
        session,
        [make_row("600519", "贵州茅台", 18800), make_row("000001", "平安银行", 2000)],
    )
    records = [
        DividendRecord("600519", "贵州茅台", date(2026, 6, 26), 2025, 28.0, "10派280", False),
        DividendRecord("999999", "未知", date(2026, 6, 26), 2025, 1.0, "10派10", False),
    ]
    monkeypatch.setattr("etl.stocks.fetch_dividends_bulk", lambda since: records)

    result = sync_stock_dividends_bulk(session, days=730)
    assert result["codes"] == 2
    assert result["written"] == 1
    assert session.query(StockDividend).count() == 1


def test_metrics_mark_one_off_dividend(session, monkeypatch) -> None:
    upsert_stock_universe(session, [make_row("600519", "贵州茅台", 18800)])
    metric = session.get(StockMetric, "600519")
    metric.price = 10
    session.commit()
    records = [
        DividendRecord("600519", "贵州茅台", date(2025, 6, 26), 2024, 0.2, "", False),
        DividendRecord("600519", "贵州茅台", date(2026, 6, 26), 2025, 1.0, "", False),
    ]
    monkeypatch.setattr("etl.stocks.fetch_dividends", lambda code: records)
    sync_stock_dividends(session, ["600519"], delay=0)

    refresh_stock_metrics(session, ["600519"], as_of=date(2026, 10, 21))
    metric = session.get(StockMetric, "600519")
    assert metric.sustainability == "one_off"
    latest = session.query(StockDividend).order_by(StockDividend.ex_date.desc()).first()
    assert latest.is_one_off is True


def test_bars_batch_caches_ohlcv(session, monkeypatch) -> None:
    upsert_stock_universe(session, [make_row("600519", "贵州茅台", 18800)])
    series = DailySeries(
        code="600519",
        name="贵州茅台",
        bars=[
            DailyBar(date(2026, 10, 19), 10, 11, 9, 10.5, 1000, 0, 0),
            DailyBar(date(2026, 10, 20), 10.5, 12, 10, 11.5, 1200, 0, 0),
        ],
    )
    monkeypatch.setattr("etl.stocks.fetch_daily_tencent", lambda code, start, end: series)

    result = sync_stock_bars_batch(session, limit=1, delay=0)
    assert result["selected"] == 1
    assert result["updated"] == 1
    assert result["skipped"] == 0
    assert session.query(MarketDaily).filter_by(code="600519").count() == 2


def test_industry_detail_preserves_sw1_level(session, monkeypatch) -> None:
    upsert_stock_universe(session, [make_row("600519", "贵州茅台", 18800)])
    profile = session.get(StockProfile, "600519")
    profile.industry = "食品饮料"
    profile.industry_path = "食品饮料"
    metric = session.get(StockMetric, "600519")
    metric.dividend_yield_ttm = 5
    session.commit()
    monkeypatch.setattr(
        "etl.stocks.fetch_eastmoney_industry",
        lambda code: CompanyIndustry(
            code=code,
            name="贵州茅台",
            eastmoney_industry="食品饮料-饮料-白酒",
            csrc_industry="制造业-酒",
            board="上交所主板A股",
            listing_date="2001-08-27",
        ),
    )

    result = enrich_stock_industry_details(session, limit=1, delay=0)
    profile = session.get(StockProfile, "600519")
    assert result["updated"] == 1
    assert profile.industry == "食品饮料"
    assert profile.industry_path == "食品饮料-饮料-白酒"


def _ohlcv_row(
    code: str,
    name: str,
    cap: float,
    *,
    price: float = 1520.0,
    open_price: float | None = 1500.0,
    high: float | None = 1530.0,
    low: float | None = 1495.0,
    prev_close: float | None = 1500.0,
    volume: int | None = 50000,
    amount: float | None = 76_000_000.0,
) -> SinaStockRow:
    return SinaStockRow(
        code=code,
        name=name,
        price=price,
        change_pct=1.33,
        market_cap=cap,
        pe_ttm=22.0,
        pb=7.0,
        industry="未分类",
        market="SH" if code.startswith("6") else "SZ",
        is_st=False,
        open=open_price,
        high=high,
        low=low,
        prev_close=prev_close,
        volume=volume,
        amount=amount,
    )


def test_daily_appends_bar_after_close_and_skips_intraday(session, monkeypatch) -> None:
    sh = ZoneInfo("Asia/Shanghai")
    upsert_stock_universe(
        session,
        [
            _ohlcv_row("600519", "贵州茅台", 18800),
            _ohlcv_row(
                "601398",
                "工商银行",
                20000,
                price=8.9,
                open_price=8.8,
                high=9.0,
                low=8.7,
                prev_close=8.85,
            ),
            _ohlcv_row(
                "600036",
                "招商银行",
                9000,
                price=40.0,
                open_price=None,
                high=None,
                low=None,
                volume=0,
            ),
        ],
    )
    session.add(TradingCalendar(trade_date=date(2026, 12, 15)))
    # Only 600519 and 600036 already have K-line history; 601398 does not.
    session.add(
        MarketDaily(
            code="600519",
            trade_date=date(2026, 12, 14),
            open=1490.0,
            high=1510.0,
            low=1480.0,
            close=1500.0,
            prev_close=1495.0,
            volume=40000,
            amount=60_000_000.0,
            amplitude=2.0067,
            adj_factor=1,
            source="tencent",
        )
    )
    session.add(
        MarketDaily(
            code="600036",
            trade_date=date(2026, 12, 14),
            open=39.5,
            high=40.2,
            low=39.4,
            close=40.0,
            prev_close=39.8,
            volume=10000,
            amount=400_000.0,
            amplitude=2.0101,
            adj_factor=1,
            source="tencent",
        )
    )
    session.commit()

    rows = [
        _ohlcv_row("600519", "贵州茅台", 19000, price=1520.0),
        _ohlcv_row(
            "601398",
            "工商银行",
            20100,
            price=8.95,
            open_price=8.9,
            high=9.0,
            low=8.88,
            prev_close=8.9,
        ),
        _ohlcv_row(
            "600036",
            "招商银行",
            9000,
            price=40.0,
            open_price=None,
            high=None,
            low=None,
            volume=0,
        ),
    ]
    monkeypatch.setattr("etl.stocks.fetch_stock_universe", lambda: (3, rows))

    # 1) Intraday (13:30 CST) refreshes StockMetric but skips market_daily bar write
    intraday = sync_stock_daily(
        session,
        now=datetime(2026, 12, 15, 13, 30, tzinfo=sh),
    )
    assert intraday["matched"] == 3
    assert intraday["bar_date"] is None
    assert intraday["bars_written"] == 0
    assert session.get(MarketDaily, ("600519", date(2026, 12, 15))) is None

    # 2) Post-close (18:30 CST) appends bar for tracked non-suspended stock only
    post_close = sync_stock_daily(
        session,
        now=datetime(2026, 12, 15, 18, 30, tzinfo=sh),
    )
    assert post_close["bar_date"] == "2026-12-15"
    assert post_close["bars_written"] == 1
    bar = session.get(MarketDaily, ("600519", date(2026, 12, 15)))
    assert bar is not None
    assert float(bar.close) == 1520.0
    assert float(bar.open) == 1500.0
    assert bar.source == "sina"
    assert session.get(MarketDaily, ("601398", date(2026, 12, 15))) is None
    assert session.get(MarketDaily, ("600036", date(2026, 12, 15))) is None

    # 3) Preserves authoritative Tencent bar if already stored for that date
    bar.source = "tencent"
    bar.close = 1525.0
    session.commit()
    rerun = sync_stock_daily(
        session,
        now=datetime(2026, 12, 15, 19, 0, tzinfo=sh),
    )
    assert rerun["bars_written"] == 0
    assert float(session.get(MarketDaily, ("600519", date(2026, 12, 15))).close) == 1525.0


def test_daily_bar_weekend_and_stale_weekday_guards(session, monkeypatch) -> None:
    sh = ZoneInfo("Asia/Shanghai")
    upsert_stock_universe(session, [_ohlcv_row("600519", "贵州茅台", 18800)])
    session.add(TradingCalendar(trade_date=date(2026, 12, 11)))
    session.add(
        MarketDaily(
            code="600519",
            trade_date=date(2026, 12, 10),
            open=1480.0,
            high=1500.0,
            low=1470.0,
            close=1490.0,
            adj_factor=1,
            source="tencent",
        )
    )
    session.commit()
    monkeypatch.setattr(
        "etl.stocks.fetch_stock_universe",
        lambda: (1, [_ohlcv_row("600519", "贵州茅台", 18800, price=1505.0)]),
    )

    # Delayed Friday run firing Saturday morning writes Friday's bar (2026-12-11)
    sat = sync_stock_daily(session, now=datetime(2026, 12, 12, 11, 34, tzinfo=sh))
    assert sat["bar_date"] == "2026-12-11"
    assert sat["bars_written"] == 1
    assert session.get(MarketDaily, ("600519", date(2026, 12, 11))) is not None

    # Monday run with stale calendar (still 2026-12-11) must NOT overwrite Friday
    mon_stale = sync_stock_daily(session, now=datetime(2026, 12, 14, 18, 30, tzinfo=sh))
    assert mon_stale["bar_date"] is None
    assert mon_stale["bars_written"] == 0


def test_daily_bar_refreshes_qfq_on_ex_dividend_day(session, monkeypatch) -> None:
    sh = ZoneInfo("Asia/Shanghai")
    upsert_stock_universe(session, [_ohlcv_row("600519", "贵州茅台", 18800)])
    session.add(TradingCalendar(trade_date=date(2026, 12, 15)))
    session.add(
        MarketDaily(
            code="600519",
            trade_date=date(2026, 12, 14),
            open=1500.0,
            high=1510.0,
            low=1495.0,
            close=1505.0,
            adj_factor=1,
            source="tencent",
        )
    )
    session.add(
        StockDividend(
            code="600519",
            fiscal_year=2026,
            ex_date=date(2026, 12, 15),
            cash_per_share=25.6,
            plan="10派256.00元",
        )
    )
    session.commit()

    refreshed_codes: list[str] = []

    def fake_tencent(code: str, start: date, end: date) -> DailySeries:
        refreshed_codes.append(code)
        return DailySeries(
            code=code,
            name="贵州茅台",
            bars=[
                DailyBar(date(2026, 12, 14), 1474.4, 1484.4, 1469.4, 1479.4, 40000, 0, 1.0),
                DailyBar(date(2026, 12, 15), 1480.0, 1495.0, 1475.0, 1490.0, 42000, 0, 1.3),
            ],
        )

    monkeypatch.setattr(
        "etl.stocks.fetch_stock_universe",
        lambda: (1, [_ohlcv_row("600519", "贵州茅台", 18800, price=1490.0)]),
    )
    monkeypatch.setattr("etl.stocks.fetch_daily_tencent", fake_tencent)

    result = sync_stock_daily(session, now=datetime(2026, 12, 15, 18, 30, tzinfo=sh))
    assert result["ex_dividend_refreshed"] == 1
    assert refreshed_codes == ["600519"]
    adjusted_prev = session.get(MarketDaily, ("600519", date(2026, 12, 14)))
    assert adjusted_prev is not None
    assert float(adjusted_prev.close) == 1479.4


def test_upsert_universe_bumps_updated_at_when_flat(session) -> None:
    row = make_row("600519", "贵州茅台", 18800)
    upsert_stock_universe(session, [row])
    metric = session.get(StockMetric, "600519")
    old_stamp = datetime(2026, 12, 12, 3, 51, 3, tzinfo=UTC)
    metric.updated_at = old_stamp
    session.commit()

    upsert_stock_universe(session, [row])
    session.refresh(metric)
    refreshed_stamp = (
        metric.updated_at.replace(tzinfo=UTC)
        if metric.updated_at.tzinfo is None
        else metric.updated_at
    )
    assert refreshed_stamp > old_stamp


def test_cli_daily_all_orchestrates_post_market_pipeline(session, monkeypatch) -> None:
    calls: list[str] = []

    @contextmanager
    def fake_session_local():
        yield session

    monkeypatch.setattr(etl_cli, "SessionLocal", fake_session_local)
    monkeypatch.setattr(etl_cli, "seed_universe", lambda s: calls.append("seed"))
    monkeypatch.setattr(
        etl_cli,
        "sync_all",
        lambda s, start, end, delay_seconds=0.2: (calls.append("sync_all"), [])[1],
    )
    monkeypatch.setattr(
        etl_cli,
        "sync_shares",
        lambda s: (calls.append("sync_shares"), {"rows": 20})[1],
    )
    monkeypatch.setattr(
        etl_cli,
        "sync_valuation",
        lambda s: (calls.append("sync_valuation"), {"rows": 10})[1],
    )
    monkeypatch.setattr(
        etl_cli,
        "sync_stock_daily",
        lambda s, delay=0.15, sync_bars=True: (
            calls.append(f"stock_daily:{sync_bars}"),
            {
                "universe": 5000,
                "matched": 4873,
                "metrics": 4873,
                "bars_written": 2000,
                "bar_date": "2026-12-15",
                "ex_dividend_refreshed": 2,
                "bar_errors": [],
            },
        )[1],
    )

    def fail_quotes(s):
        calls.append("watchlist_quotes")
        raise RuntimeError("transient quote timeout")

    monkeypatch.setattr(etl_cli, "sync_stock_watchlist_quotes", fail_quotes)
    monkeypatch.setattr(
        etl_cli,
        "run_stock_alerts",
        lambda s: (
            calls.append("alerts"),
            {"users": 5, "notifications": 1, "emails": 0, "pushes": 0},
        )[1],
    )

    exit_code = etl_cli.main(["daily-all"])
    assert exit_code == 0
    assert calls == [
        "seed",
        "sync_all",
        "sync_shares",
        "sync_valuation",
        "stock_daily:True",
        "watchlist_quotes",
        "alerts",
    ]


def test_tencent_short_span_uses_single_request_and_skips_501_retries(monkeypatch) -> None:
    calls: list[tuple[str, date, date]] = []
    sleeps: list[float] = []

    def fake_ok(endpoint: str, code: str, start: date, end: date, timeout: int):
        calls.append((endpoint, start, end))
        return [["2026-12-17", "10", "11", "12", "9", "1000"]]

    monkeypatch.setattr(tencent_source, "_fetch_from_endpoint", fake_ok)
    monkeypatch.setattr(tencent_source.time, "sleep", sleeps.append)

    series = tencent_source.fetch_daily_tencent("600519", date(2024, 3, 1), date(2026, 12, 17))
    assert len(series.bars) == 1
    assert len(calls) == 1
    assert sleeps == []

    calls.clear()

    def fake_501(endpoint: str, code: str, start: date, end: date, timeout: int):
        calls.append((endpoint, start, end))
        raise urllib.error.HTTPError(endpoint, 501, "Not Implemented", {}, None)

    monkeypatch.setattr(tencent_source, "_fetch_from_endpoint", fake_501)

    with pytest.raises(urllib.error.HTTPError) as exc_info:
        tencent_source.fetch_daily_tencent("600519", date(2024, 3, 1), date(2026, 12, 17))
    assert exc_info.value.code == 501
    assert len(calls) == 2
    assert sleeps == []


def test_bars_batch_falls_back_to_eastmoney_and_cools_down_tencent(session, monkeypatch) -> None:
    codes = ["600001", "600002", "600003", "600004", "600005"]
    upsert_stock_universe(
        session, [make_row(code, f"股票{code}", 1000 - i) for i, code in enumerate(codes)]
    )

    tencent_calls: list[str] = []
    eastmoney_calls: list[str] = []

    def fail_tencent(code: str, start: date, end: date) -> DailySeries:
        tencent_calls.append(code)
        raise urllib.error.HTTPError("https://web.ifzq.gtimg.cn", 501, "Not Implemented", {}, None)

    def ok_eastmoney(code: str, *, beg: str, end: str, retries: int = 1) -> DailySeries:
        eastmoney_calls.append(code)
        return DailySeries(
            code=code,
            name=code,
            bars=[DailyBar(date(2026, 12, 17), 10, 11, 9, 10.5, 1000, 0, 0)],
            source="eastmoney",
        )

    monkeypatch.setattr("etl.stocks.fetch_daily_tencent", fail_tencent)
    monkeypatch.setattr("etl.stocks.fetch_daily_eastmoney", ok_eastmoney)

    result = sync_stock_bars_batch(
        session,
        codes=codes,
        delay=0,
        rate_limit_threshold=3,
        cooldown_seconds=300,
    )
    assert result["updated"] == 5
    assert result["errors"] == []
    assert result["aborted_reason"] is None
    assert result["sources"] == {"eastmoney": 5}
    # After 3 consecutive 501s, tencent is cooled down and skipped for the last 2 stocks.
    assert tencent_calls == codes[:3]
    assert eastmoney_calls == codes
    saved = session.get(MarketDaily, ("600005", date(2026, 12, 17)))
    assert saved is not None
    assert saved.source == "eastmoney"


def test_bars_batch_aborts_when_all_sources_rate_limited_and_commits_progress(
    session, monkeypatch
) -> None:
    codes = ["600010", "600011", "600012", "600013", "600014"]
    upsert_stock_universe(
        session, [make_row(code, f"股票{code}", 1000 - i) for i, code in enumerate(codes)]
    )

    def fake_tencent(code: str, start: date, end: date) -> DailySeries:
        if code == "600010":
            return DailySeries(
                code=code,
                name=code,
                bars=[DailyBar(date(2026, 12, 17), 10, 11, 9, 10.5, 1000, 0, 0)],
                source="tencent",
            )
        raise urllib.error.HTTPError("https://web.ifzq.gtimg.cn", 501, "Not Implemented", {}, None)

    def fail_eastmoney(code: str, *, beg: str, end: str, retries: int = 1) -> DailySeries:
        raise RuntimeError(f"eastmoney fetch failed for {code}: HTTP Error 429: Too Many Requests")

    monkeypatch.setattr("etl.stocks.fetch_daily_tencent", fake_tencent)
    monkeypatch.setattr("etl.stocks.fetch_daily_eastmoney", fail_eastmoney)

    result = sync_stock_bars_batch(
        session,
        codes=codes,
        delay=0,
        rate_limit_threshold=2,
        cooldown_seconds=300,
    )
    assert result["updated"] == 1
    assert len(result["errors"]) == 2
    assert result["aborted_reason"] == "all bar sources are rate-limited / cooling down"
    assert session.get(MarketDaily, ("600010", date(2026, 12, 17))) is not None


def test_cli_stock_bars_returns_nonzero_on_high_error_rate_or_abort(session, monkeypatch) -> None:
    @contextmanager
    def fake_session_local():
        yield session

    monkeypatch.setattr(etl_cli, "SessionLocal", fake_session_local)

    monkeypatch.setattr(
        etl_cli,
        "sync_stock_bars_batch",
        lambda *args, **kwargs: {
            "selected": 10,
            "updated": 9,
            "skipped": 0,
            "errors": ["600001: timeout"],
            "sources": {"tencent": 7, "eastmoney": 2},
            "aborted_reason": None,
        },
    )
    assert etl_cli.main(["stock-bars", "--limit", "10"]) == 0

    monkeypatch.setattr(
        etl_cli,
        "sync_stock_bars_batch",
        lambda *args, **kwargs: {
            "selected": 10,
            "updated": 5,
            "skipped": 0,
            "errors": ["e1", "e2", "e3", "e4", "e5"],
            "sources": {"tencent": 5},
            "aborted_reason": None,
        },
    )
    assert etl_cli.main(["stock-bars", "--limit", "10"]) == 1

    monkeypatch.setattr(
        etl_cli,
        "sync_stock_bars_batch",
        lambda *args, **kwargs: {
            "selected": 10,
            "updated": 8,
            "skipped": 0,
            "errors": ["e1", "e2"],
            "sources": {"tencent": 8},
            "aborted_reason": "all bar sources are rate-limited / cooling down",
        },
    )
    assert etl_cli.main(["stock-bars", "--limit", "10"]) == 1


def test_bars_batch_rolls_back_after_db_error_and_reports_progress(session, monkeypatch) -> None:
    codes = ["600020", "600021", "600022"]
    upsert_stock_universe(
        session, [make_row(code, f"股票{code}", 1000 - i) for i, code in enumerate(codes)]
    )

    rollbacks = 0
    real_rollback = session.rollback

    def spy_rollback() -> None:
        nonlocal rollbacks
        rollbacks += 1
        real_rollback()

    monkeypatch.setattr(session, "rollback", spy_rollback)

    real_sync = etl_stocks.sync_stock_bars
    bar_series = DailySeries(
        code="600020",
        name="600020",
        bars=[DailyBar(date(2026, 12, 17), 10, 11, 9, 10.5, 1000, 0, 0)],
        source="tencent",
    )
    monkeypatch.setattr("etl.stocks.fetch_daily_tencent", lambda code, start, end: bar_series)

    def flaky_sync(sess, code: str, **kwargs) -> int:
        if code == "600021":
            raise RuntimeError("SSL error: unexpected eof while reading")
        return real_sync(sess, code, **kwargs)

    monkeypatch.setattr(etl_stocks, "sync_stock_bars", flaky_sync)

    progress_events: list[dict] = []
    result = sync_stock_bars_batch(
        session,
        codes=codes,
        delay=0,
        on_progress=progress_events.append,
        progress_every=2,
    )
    assert result["updated"] == 2
    assert len(result["errors"]) == 1
    assert "600021" in result["errors"][0]
    assert rollbacks == 1
    assert session.get(MarketDaily, ("600020", date(2026, 12, 17))) is not None
    assert session.get(MarketDaily, ("600021", date(2026, 12, 17))) is None
    assert session.get(MarketDaily, ("600022", date(2026, 12, 17))) is not None
    assert len(progress_events) == 1
    assert progress_events[0]["index"] == 2
