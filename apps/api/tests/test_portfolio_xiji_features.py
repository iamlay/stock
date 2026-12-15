from datetime import date, timedelta
from uuid import uuid4

from test_portfolio import clients as clients
from test_portfolio_ledger import ledger as ledger
from test_portfolio_positions import input_data, save

from app.db.models import MarketDaily, StockDividend


def test_receipts_deduct_dividend_cost_dynamic_cost_yield_and_holding_days(ledger, session):
    client, _, headers, account = ledger
    start_day = date.today() - timedelta(days=120)
    adj_day = date.today() - timedelta(days=30)
    rec_day = date.today() - timedelta(days=10)

    # 1) Buy 1000 @ 5 -> net = 5000, weighted = 5000
    save(
        ledger,
        input_data(
            kind="buy",
            event_date=start_day.isoformat(),
            quantity="1000",
            cost="5",
            fees="0",
            preferences=dict(basis="dividend", group="红利", forecast="custom", custom="0.40"),
        ),
    )

    # 2) Record an actual dividend receipt of 500 CNY -> dividend cost becomes 4500 (4.50/share)
    r = client.post(
        f"/api/v1/portfolio/accounts/{account['id']}/receipts",
        headers=headers[0],
        json={
            "expected_version": 2,
            "request_id": str(uuid4()),
            "code": "600036",
            "received_date": rec_day.isoformat(),
            "quantity": "1000",
            "cash_per_share": "0.50",
            "tax_amount": "0",
            "net_amount": "500.00",
        },
    )
    assert r.status_code == 201, r.text

    holdings_res = client.get(
        f"/api/v1/portfolio/accounts/{account['id']}/holdings",
        headers=headers[0],
    )
    assert holdings_res.status_code == 200
    pos = holdings_res.json()["positions"][0]
    assert pos["dividends_received"] == "500.000000"
    assert pos["costs"]["net"]["total"] == "5000.000000"
    assert pos["costs"]["dividend"]["total"] == "4500.000000"
    assert pos["costs"]["dividend"]["per_share"] == "4.500000"
    assert pos["holding_days"] == 120
    # Active basis is 'dividend': 0.40 / 4.50 * 100 = 8.888889%
    assert pos["cost_yields"]["weighted"] == "8.000000"
    assert pos["cost_yields"]["dividend"] == "8.888889"
    assert pos["active_cost_yield"] == "8.888889"
    assert pos["cost_yield"] == "8.888889"

    # 3) Partial rebase preserves continuous holding_days from initial buy cycle
    rebased = save(
        ledger,
        input_data(
            expected_version=holdings_res.json()["account_version"],
            kind="rebase",
            event_date=adj_day.isoformat(),
            quantity="800",
            cost="4.00",
            basis="dividend",
            note="对齐持仓",
            evidence="手动校准",
            preferences=dict(basis="dividend", group="红利", forecast="custom", custom="0.40"),
        ),
    )
    pos_after = rebased["positions"][0]
    assert pos_after["holding_days"] == 120
    # Receipt after adj_day deducts from rebased dividend balance (3200 - 500 = 2700)
    assert pos_after["costs"]["dividend"]["total"] == "2700.000000"


def test_dividend_references_and_sync_across_holdings(ledger, session):
    client, _, headers, account = ledger
    today_day = date.today()
    session.add_all(
        [
            StockDividend(
                code="600036",
                fiscal_year=today_day.year - 1,
                report_date=date(today_day.year - 1, 12, 31),
                ex_date=today_day - timedelta(days=90),
                cash_per_share=1.80,
                plan="10派18元",
                progress="实施分配",
                source="test",
            ),
            StockDividend(
                code="600036",
                fiscal_year=today_day.year - 2,
                report_date=date(today_day.year - 2, 12, 31),
                ex_date=today_day - timedelta(days=450),
                cash_per_share=1.50,
                plan="10派15元",
                progress="实施分配",
                source="test",
            ),
        ]
    )
    session.commit()

    first = save(
        ledger,
        input_data(code="600036", quantity="500", cost="30", basis="weighted"),
    )
    second = save(
        ledger,
        input_data(
            expected_version=first["account_version"],
            code="000001",
            quantity="1000",
            cost="10",
            basis="dividend",
        ),
    )

    refs = client.get(
        f"/api/v1/portfolio/accounts/{account['id']}/holdings/600036/dividend-references",
        headers=headers[0],
    )
    assert refs.status_code == 200, refs.text
    win12 = refs.json()["windows"]["12"]
    assert win12["annual_per_share"] == "1.800000"
    assert len([d for d in win12["details"] if d["included"]]) == 1

    # Owner isolation check
    assert (
        client.get(
            f"/api/v1/portfolio/accounts/{account['id']}/holdings/600036/dividend-references",
            headers=headers[1],
        ).status_code
        == 404
    )

    sync_req = {
        "expected_version": second["account_version"],
        "request_id": str(uuid4()),
        "forecast": "36",
    }
    synced = client.post(
        f"/api/v1/portfolio/accounts/{account['id']}/sync-dividend-reference",
        headers=headers[0],
        json=sync_req,
    )
    assert synced.status_code == 200, synced.text
    assert synced.json()["updated_count"] == 2
    for p in synced.json()["holdings"]["positions"]:
        assert p["preferences"]["forecast"] == "36"


def test_historical_dividend_backfill_preview_and_commit(ledger, session):
    client, _, headers, account = ledger
    today_day = date.today()
    buy_d1 = today_day - timedelta(days=150)
    buy_d2 = today_day - timedelta(days=140)
    div_ex_1 = today_day - timedelta(days=80)
    rebase_d = today_day - timedelta(days=40)
    older_ex = today_day - timedelta(days=400)

    session.add_all(
        [
            StockDividend(
                code="600036",
                fiscal_year=today_day.year,
                report_date=date(today_day.year, 6, 30),
                ex_date=div_ex_1,
                cash_per_share=0.1511,
                plan="10派1.511元",
                progress="实施分配",
                source="test",
            ),
            StockDividend(
                code="600036",
                fiscal_year=today_day.year - 1,
                report_date=date(today_day.year - 1, 12, 31),
                ex_date=older_ex,
                cash_per_share=0.20,
                plan="10派2元",
                progress="实施分配",
                source="test",
            ),
        ]
    )
    session.commit()

    # Reproduce XiJi example: Buy 1300 + Buy 100 = 1400 held at div_ex_1, then rebased to 800 later
    s1 = save(
        ledger,
        input_data(
            kind="buy",
            event_date=buy_d1.isoformat(),
            quantity="1300",
            cost="7.675",
            fees="0",
        ),
    )
    s2 = save(
        ledger,
        input_data(
            expected_version=s1["account_version"],
            kind="buy",
            event_date=buy_d2.isoformat(),
            quantity="100",
            cost="7.46",
            fees="0",
        ),
    )
    s3 = save(
        ledger,
        input_data(
            expected_version=s2["account_version"],
            kind="rebase",
            event_date=rebase_d.isoformat(),
            quantity="800",
            cost="5600",
            input_mode="total",
            basis="net",
            note="调整",
            evidence="校准",
        ),
    )

    preview = client.get(
        f"/api/v1/portfolio/accounts/{account['id']}/holdings/600036/dividend-backfill?years=5",
        headers=headers[0],
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["missing_count"] == 1
    assert body["before_history_count"] == 1
    missing_item = next(row for row in body["items"] if row["status"] == "missing")
    assert missing_item["suggested_quantity"] == "1400"
    assert missing_item["net_amount"] == "211.54"

    commit_res = client.post(
        f"/api/v1/portfolio/accounts/{account['id']}/holdings/600036/dividend-backfill",
        headers=headers[0],
        json={
            "expected_version": s3["account_version"],
            "request_id": str(uuid4()),
            "items": [
                {
                    "event_id": missing_item["event_id"],
                    "received_date": missing_item["payment_date"],
                    "quantity": "1400",
                    "cash_per_share": missing_item["cash_per_share"],
                    "tax_amount": "0",
                    "net_amount": "211.54",
                }
            ],
        },
    )
    assert commit_res.status_code == 201, commit_res.text
    assert commit_res.json()["created_count"] == 1

    # Re-running preview shows the item is now 'recorded' instead of 'missing'
    after_preview = client.get(
        f"/api/v1/portfolio/accounts/{account['id']}/holdings/600036/dividend-backfill?years=5",
        headers=headers[0],
    )
    assert after_preview.json()["missing_count"] == 0
    assert after_preview.json()["recorded_count"] == 1


def test_stock_dca_drip_backtest_simulator(ledger, session):
    client, _, _, _ = ledger
    base_day = date(2021, 1, 4)
    bars = []
    for month_idx in range(60):
        d = base_day + timedelta(days=month_idx * 30)
        price = 5.0 + (month_idx % 12) * 0.1
        bars.append(
            MarketDaily(
                code="600036",
                trade_date=d,
                open=price,
                high=price + 0.1,
                low=price - 0.1,
                close=price,
                adj_factor=1.0,
            )
        )
    session.add_all(bars)
    session.add_all(
        [
            StockDividend(
                code="600036",
                fiscal_year=2021 + yr,
                report_date=date(2021 + yr, 12, 31),
                ex_date=base_day + timedelta(days=yr * 360 + 180),
                cash_per_share=0.35,
                plan="10派3.5元",
                progress="实施分配",
                source="test",
            )
            for yr in range(4)
        ]
    )
    session.commit()

    drip_100 = client.post(
        "/api/v1/stocks/600036/dca-backtest",
        json={"years": 5, "annual_amount": 60000, "drip_ratio": 100},
    )
    assert drip_100.status_code == 200, drip_100.text
    d100 = drip_100.json()
    assert d100["drip_shares"] > 0
    assert d100["extra_shares_from_drip"] > 0
    assert d100["total_dividends"] > 0
    assert d100["annualized_irr_pct"] is not None
    assert len(d100["series"]) >= 4

    drip_0 = client.post(
        "/api/v1/stocks/600036/dca-backtest",
        json={"years": 5, "annual_amount": 60000, "drip_ratio": 0},
    )
    assert drip_0.status_code == 200
    d0 = drip_0.json()
    assert d0["drip_shares"] == 0
    assert d0["pocketed_dividends"] > 0
    assert d100["final_shares"] > d0["final_shares"]
