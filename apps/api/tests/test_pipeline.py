from datetime import date

from etl import pipeline
from etl.sources import tencent as tencent_source
from etl.sources.eastmoney import DailyBar, DailySeries
from etl.sources.sina_stock import parse_sina_klines
from etl.universe import ETF_UNIVERSE
from sqlalchemy import func, select

from app.db.models import DataJob, DataQualityCheck, MarketDaily, TradingCalendar


def make_series(code: str = "510300") -> DailySeries:
    bars = [
        DailyBar(date(2024, 1, 2), 1.0, 1.0, 1.0, 1.0, 100, 100.0, 0.0),
        DailyBar(date(2024, 1, 3), 1.0, 1.1, 1.0, 1.1, 110, 110.0, 0.0),
        DailyBar(date(2024, 1, 4), 1.0, 1.2, 1.0, 1.2, 120, 120.0, 0.0),
    ]
    return DailySeries(code=code, name="沪深300ETF", bars=bars, source="test")


def test_seed_universe(session) -> None:
    count = pipeline.seed_universe(session)
    assert count == len(ETF_UNIVERSE)
    assert session.scalar(select(func.count()).select_from(MarketDaily)) == 0

    # Idempotent
    assert pipeline.seed_universe(session) == len(ETF_UNIVERSE)


def test_sync_code_is_idempotent(session, monkeypatch) -> None:
    pipeline.seed_universe(session)
    monkeypatch.setattr(pipeline, "_fetch_series", lambda code, start, end: make_series(code))

    result = pipeline.sync_code(session, "510300", date(2024, 1, 1), date(2024, 1, 5))
    assert result.rows == 3
    assert result.status == "success"
    assert session.scalar(select(func.count()).select_from(MarketDaily)) == 3

    # Second run replaces the window instead of duplicating it.
    pipeline.sync_code(session, "510300", date(2024, 1, 1), date(2024, 1, 5))
    assert session.scalar(select(func.count()).select_from(MarketDaily)) == 3

    jobs = session.scalars(select(DataJob)).all()
    assert len(jobs) == 2
    assert all(job.status == "success" for job in jobs)
    checks = session.scalars(select(DataQualityCheck)).all()
    assert len(checks) == 14  # 7 checks per historical run (no freshness check)


def test_sync_calendar_is_idempotent(session) -> None:
    dates = {date(2024, 1, 2), date(2024, 1, 3)}
    assert pipeline.sync_calendar(session, dates) == 2
    assert pipeline.sync_calendar(session, dates) == 0
    assert session.scalar(select(func.count()).select_from(TradingCalendar)) == 2


def test_sync_all_collects_calendar(session, monkeypatch) -> None:
    pipeline.seed_universe(session)
    monkeypatch.setattr(pipeline, "_fetch_series", lambda code, start, end: make_series(code))

    results = pipeline.sync_all(session, date(2024, 1, 1), date(2024, 1, 5), delay_seconds=0)
    assert len(results) == len(ETF_UNIVERSE)
    assert all(item.status == "success" for item in results)
    assert session.scalar(select(func.count()).select_from(TradingCalendar)) == 3


def test_sync_all_trips_eastmoney_circuit_breaker(session, monkeypatch) -> None:
    pipeline.seed_universe(session)
    eastmoney_calls: list[str] = []
    tencent_calls: list[str] = []

    def fail_eastmoney(code, beg="20160101", end="20500101", *, retries=1):
        eastmoney_calls.append(code)
        raise RuntimeError("Remote end closed connection without response")

    def ok_tencent(code, start, end):
        tencent_calls.append(code)
        return DailySeries(
            code=code,
            name=code,
            bars=[
                DailyBar(date(2024, 1, 2), 1.0, 1.1, 0.9, 1.05, 100, 0.0, 0.0),
                DailyBar(date(2024, 1, 3), 1.05, 1.15, 1.0, 1.1, 120, 0.0, 0.0),
            ],
            source="tencent",
        )

    monkeypatch.setattr(pipeline, "fetch_daily", fail_eastmoney)
    monkeypatch.setattr(pipeline, "fetch_daily_tencent", ok_tencent)

    results = pipeline.sync_all(session, date(2024, 1, 1), date(2024, 1, 5), delay_seconds=0)
    assert len(results) == len(ETF_UNIVERSE)
    assert all(item.status == "success" for item in results)
    # Eastmoney should stop being tried after 3 consecutive failures
    assert len(eastmoney_calls) == 3
    assert len(tencent_calls) == len(ETF_UNIVERSE)


def test_fetch_series_falls_back_to_sina_when_eastmoney_and_tencent_fail(monkeypatch) -> None:
    monkeypatch.setattr(
        pipeline,
        "fetch_daily",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("eastmoney down")),
    )
    monkeypatch.setattr(
        pipeline,
        "fetch_daily_tencent",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("HTTP Error 501")),
    )
    expected = parse_sina_klines(
        "513180",
        [
            {
                "day": "2026-12-11",
                "open": "0.434",
                "high": "0.444",
                "low": "0.430",
                "close": "0.442",
                "volume": "6898560189",
            },
            {
                "day": "2026-12-14",
                "open": "0.449",
                "high": "0.456",
                "low": "0.448",
                "close": "0.453",
                "volume": "6377892690",
            },
        ],
        start=date(2026, 12, 12),
        end=date(2026, 12, 15),
    )
    assert len(expected.bars) == 1
    assert expected.bars[0].trade_date == date(2026, 12, 14)
    assert expected.bars[0].amplitude == round((0.456 - 0.448) / 0.442 * 100, 4)

    monkeypatch.setattr(pipeline, "fetch_daily_sina", lambda code, start, end: expected)
    series = pipeline._fetch_series("513180", date(2026, 12, 12), date(2026, 12, 15))
    assert series.source == "sina"
    assert len(series.bars) == 1


def test_tencent_rotates_to_proxy_mirror_on_501(monkeypatch) -> None:
    seen: list[str] = []

    def fake_endpoint(endpoint: str, code: str, start: date, end: date, timeout: int):
        seen.append(endpoint)
        if endpoint == tencent_source.API:
            raise RuntimeError("HTTP Error 501: Not Implemented")
        return [["2026-12-14", "0.449", "0.453", "0.456", "0.448", "1000"]]

    monkeypatch.setattr(tencent_source, "_fetch_from_endpoint", fake_endpoint)
    rows = tencent_source._fetch_chunk(
        "513180", date(2026, 12, 10), date(2026, 12, 15), timeout=10, retries=2
    )
    assert seen == [tencent_source.API, tencent_source.FALLBACK_API]
    assert len(rows) == 1
    assert rows[0][0] == "2026-12-14"
