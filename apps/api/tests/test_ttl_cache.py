from __future__ import annotations

import threading
import time
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.api.v1 import backtests as backtests_api
from app.db.models import EtfProfile, Instrument, MarketDaily
from app.db.session import get_session
from app.main import app
from app.services.ttl_cache import TTLCache


def test_ttl_cache_deduplicates_concurrent_loads_and_expires() -> None:
    cache: TTLCache[str, int] = TTLCache(ttl_seconds=0.05, max_entries=2)
    calls = 0
    started = threading.Event()
    release = threading.Event()

    def slow_loader() -> int:
        nonlocal calls
        calls += 1
        started.set()
        release.wait(timeout=2)
        return calls

    results: list[int] = []
    threads = [
        threading.Thread(
            target=lambda: results.append(cache.get_or_load("k1", slow_loader))
        )
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    assert started.wait(timeout=2)
    release.set()
    for thread in threads:
        thread.join(timeout=2)

    assert calls == 1
    assert results == [1, 1, 1, 1]

    time.sleep(0.06)
    assert cache.get_or_load("k1", lambda: 99) == 99


def test_ttl_cache_evicts_oldest_when_full() -> None:
    cache: TTLCache[str, str] = TTLCache(ttl_seconds=60, max_entries=2)
    assert cache.get_or_load("a", lambda: "A1") == "A1"
    assert cache.get_or_load("b", lambda: "B1") == "B1"
    assert cache.get_or_load("c", lambda: "C1") == "C1"
    assert cache.get_or_load("a", lambda: "A2") == "A2"


def test_strategy_summary_loads_bars_only_once(session, monkeypatch) -> None:
    app.dependency_overrides[get_session] = lambda: session
    client = TestClient(app)
    load_count = 0
    real_load_bars = backtests_api.load_bars

    def counting_load_bars(*args, **kwargs):
        nonlocal load_count
        load_count += 1
        return real_load_bars(*args, **kwargs)

    monkeypatch.setattr(backtests_api, "load_bars", counting_load_bars)
    try:
        session.add(
            Instrument(
                code="510300",
                name="沪深300ETF",
                type="etf",
                exchange="SH",
                lot_size=100,
                is_active=True,
            )
        )
        session.add(EtfProfile(code="510300", category="宽基"))
        start = date(2025, 1, 2)
        for index in range(180):
            close = 4 + index * 0.002 + (0.1 if index % 20 < 10 else 0)
            session.add(
                MarketDaily(
                    code="510300",
                    trade_date=start + timedelta(days=index),
                    open=close,
                    high=close * 1.005,
                    low=close * 0.995,
                    close=close,
                    prev_close=close,
                    volume=100000,
                    amount=1000000,
                    adj_factor=1,
                    source="test",
                )
            )
        session.commit()

        response = client.get("/api/v1/backtests/summary?code=510300")
        assert response.status_code == 200
        assert len(response.json()["items"]) >= 5
        assert load_count == 1
    finally:
        app.dependency_overrides.clear()
