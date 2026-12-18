from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

from app.db.models import (
    DividendEntitlement,
    DividendEvent,
    DividendEventVersion,
    Instrument,
    PortfolioEntry,
    StockDividend,
    User,
)
from app.services.portfolio import POLICY, POLICY_SHA256, create_account
from app.services.portfolio_income import (
    create_receipt,
    generate_due_receipts,
    income_home,
    income_snapshot,
    reverse_receipt,
    sync_entitlements,
    update_receipt,
)
from app.settings import settings


def _account(session):
    user = User(phone="13800005555", role="member", plan="free")
    session.add(user)
    session.commit()
    session.refresh(user)
    account = create_account(
        session,
        user.id,
        "收息账本",
        {
            "accepted": True,
            "version": POLICY["version"],
            "sha256": POLICY_SHA256,
        },
    )
    session.commit()
    return user, account


def _event(session, code: str = "600519") -> DividendEvent:
    session.add(
        Instrument(
            code=code,
            name="贵州茅台",
            type="stock",
            exchange="SH",
            lot_size=100,
            is_active=True,
        )
    )
    event = DividendEvent(
        id=str(uuid4()),
        code=code,
        current_revision=1,
        origin="reviewed_observation",
    )
    session.add(event)
    session.flush()
    session.add(
        DividendEventVersion(
            event_id=event.id,
            revision=1,
            source="eastmoney",
            report_date=date(2025, 12, 31),
            notice_date=date(2026, 6, 1),
            record_date=date(2026, 6, 20),
            ex_date=date(2026, 6, 21),
            payment_date=date(2026, 6, 30),
            cash_per_share=Decimal("0.50"),
            plan="10派5.00元(含税)",
            progress="实施分配",
            stage="implemented",
            evidence_status="reviewed",
            review_reasons=[],
            rule_version="v2-49.1",
            raw_payload={},
            review_note="reviewed fixture",
            observed_at=datetime.now(UTC),
            source_url="https://example.com/announcement",
        )
    )
    session.flush()
    return event


def test_entitlement_and_receipts(session, monkeypatch) -> None:
    monkeypatch.setattr(settings, "portfolio_enabled", True)
    user, account = _account(session)
    event = _event(session)
    session.add(
        PortfolioEntry(
            id=str(uuid4()),
            account_id=account.id,
            user_id=user.id,
            request_id=str(uuid4()),
            request_hash="hash",
            code="600519",
            kind="opening",
            event_date=date(2026, 1, 1),
            day_order=1,
            quantity=Decimal("100"),
            price=Decimal("0"),
            fees=Decimal("0"),
            total_cost=Decimal("1000"),
            history_status="since_date",
            source="manual",
            note="",
            evidence="",
            account_version=1,
            created_at=datetime.now(UTC),
        )
    )
    session.commit()

    result = sync_entitlements(session, user.id, account.id)
    session.commit()
    assert result["created"] == 1
    snapshot = income_snapshot(session, user.id, account.id)
    assert snapshot["summary"]["gross_amount"] == "50.00"
    entitlement = snapshot["entitlements"][0]
    assert entitlement["eligible_quantity"] == "100.000000"
    assert entitlement["status"] == "pending"

    first = create_receipt(
        session,
        user.id,
        account.id,
        expected_version=account.version,
        request_id=str(uuid4()),
        entitlement_id=entitlement["id"],
        code="600519",
        received_date=date(2026, 6, 30),
        net_amount="20.00",
        gross_amount="20.00",
        tax_amount="0",
        quantity="40",
        cash_per_share="0.50",
    )
    session.commit()
    assert first["status"] == "active"
    assert first["quantity"] == "40.000000"
    assert first["cash_per_share"] == "0.50000000"
    snapshot = income_snapshot(session, user.id, account.id)
    assert snapshot["entitlements"][0]["status"] == "partial"
    assert snapshot["entitlements"][0]["remaining_amount"] == "30.00"

    updated = update_receipt(
        session,
        user.id,
        account.id,
        first["id"],
        expected_version=account.version,
        received_date=date(2026, 6, 30),
        net_amount="25.00",
        gross_amount="25.00",
        tax_amount="0",
        quantity="50",
        cash_per_share="0.50",
    )
    session.commit()
    assert updated["net_amount"] == "25.00"
    assert updated["quantity"] == "50.000000"
    snapshot = income_snapshot(session, user.id, account.id)
    assert snapshot["entitlements"][0]["remaining_amount"] == "25.00"

    create_receipt(
        session,
        user.id,
        account.id,
        expected_version=account.version,
        request_id=str(uuid4()),
        entitlement_id=entitlement["id"],
        code="600519",
        received_date=date(2026, 7, 1),
        net_amount="25.00",
        gross_amount="25.00",
        tax_amount="0",
    )
    session.commit()
    snapshot = income_snapshot(session, user.id, account.id)
    assert snapshot["entitlements"][0]["status"] == "settled"

    reverse_receipt(
        session,
        user.id,
        account.id,
        first["id"],
        expected_version=account.version,
    )
    session.commit()
    snapshot = income_snapshot(session, user.id, account.id)
    assert snapshot["entitlements"][0]["status"] == "partial"
    assert len(snapshot["receipts"]) == 2
    assert any(row["status"] == "reversed" for row in snapshot["receipts"])

    home = income_home(session, user.id, account.id, 2026)
    assert home["summary"]["received"] == "25.00"
    assert home["summary"]["pending"] == "25.00"
    assert home["calendar"]
    assert any(
        item["date_type"] == "payment"
        for day in home["calendar"]
        for item in day["items"]
    )

    session.add(
        DividendEntitlement(
            id=str(uuid4()),
            account_id=account.id,
            user_id=user.id,
            event_id=event.id,
            event_revision=2,
            account_version=account.version,
            revision=2,
            code="600519",
            record_date=date(2026, 6, 20),
            payment_date=date(2026, 6, 30),
            eligible_quantity=Decimal("100"),
            cash_per_share=Decimal("0.50"),
            gross_amount=Decimal("50.00"),
            status="pending",
            is_active=True,
            calculation_version="test",
            review_reasons=[],
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    session.commit()
    generated = generate_due_receipts(session, as_of=date(2026, 6, 30))
    assert generated["created"] == 1
    snapshot = income_snapshot(session, user.id, account.id)
    automatic = [row for row in snapshot["receipts"] if row["source"] == "automatic"]
    assert len(automatic) == 1
    assert automatic[0]["code"] == "600519"
    assert automatic[0]["net_amount"] == "50.00"


def _add_entry(session, user_id: int, account_id: str, code: str, kind: str, day: date, qty: str):
    session.add(
        PortfolioEntry(
            id=str(uuid4()),
            account_id=account_id,
            user_id=user_id,
            request_id=str(uuid4()),
            request_hash=str(uuid4()).replace("-", "") * 2,
            code=code,
            kind=kind,
            event_date=day,
            day_order=1,
            quantity=Decimal(qty),
            price=Decimal("10"),
            fees=Decimal("0"),
            total_cost=Decimal("1000"),
            history_status="since_date",
            source="manual",
            note="",
            evidence="",
            account_version=1,
            created_at=datetime.now(UTC),
        )
    )
    session.flush()


def _add_legacy_dividend(
    session,
    code: str,
    *,
    ex_date: date,
    report_date: date = date(2025, 12, 31),
    cash: str = "0.50",
    progress: str = "实施分配",
    plan: str = "10派5.00元(含税)",
) -> StockDividend:
    row = StockDividend(
        code=code,
        ex_date=ex_date,
        report_date=report_date,
        progress=progress,
        fiscal_year=report_date.year,
        cash_per_share=Decimal(cash),
        plan=plan,
        is_special=False,
        is_one_off=False,
        source="eastmoney",
    )
    session.add(row)
    session.flush()
    return row


def test_income_home_falls_back_to_stock_dividends_without_entitlements(
    session, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "portfolio_enabled", True)
    user, account = _account(session)
    session.add(Instrument(code="601398", name="工商银行", type="stock", exchange="SH"))
    _add_entry(session, user.id, account.id, "601398", "buy", date(2024, 6, 1), "100")
    _add_legacy_dividend(session, "601398", ex_date=date(2026, 6, 15))
    session.commit()

    home = income_home(session, user.id, account.id, 2026)
    assert home["summary"]["received"] == "0.00"
    assert home["summary"]["pending"] == "0.00"
    assert home["entitlements"] == []
    items = [item for day in home["calendar"] for item in day["items"] if item["code"] == "601398"]
    assert len(items) == 1
    assert items[0]["date_type"] == "ex"
    assert items[0]["is_reference"] is True
    assert items[0]["eligible_quantity"] == "100.000000"
    assert items[0]["amount"] == "50.00"
    assert items[0]["history_status"] == "missing"
    assert items[0]["can_backfill"] is True


def test_income_home_marks_before_history_when_snapshot_is_later(session, monkeypatch) -> None:
    monkeypatch.setattr(settings, "portfolio_enabled", True)
    user, account = _account(session)
    session.add(Instrument(code="600900", name="长江电力", type="stock", exchange="SH"))
    _add_entry(session, user.id, account.id, "600900", "snapshot", date(2026, 12, 18), "200")
    _add_legacy_dividend(session, "600900", ex_date=date(2026, 7, 10), cash="0.80")
    session.commit()

    home = income_home(session, user.id, account.id, 2026)
    assert home["summary"]["received"] == "0.00"
    assert home["summary"]["pending"] == "0.00"
    items = [item for day in home["calendar"] for item in day["items"] if item["code"] == "600900"]
    assert len(items) == 1
    assert items[0]["eligible_quantity"] is None
    assert items[0]["amount"] is None
    assert items[0]["reason"] == "record_date_before_history"
    assert items[0]["known_since"] == "2026-12-18"
    assert items[0]["history_status"] == "before_history"
    assert items[0]["can_backfill"] is True
    assert items[0]["status_note"]


def test_income_home_prefers_reviewed_event_and_marks_recorded_receipt(
    session, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "portfolio_enabled", True)
    user, account = _account(session)
    _event(session, "600519")
    # Duplicate legacy row with identical report_date and ex_date should be deduplicated.
    _add_legacy_dividend(session, "600519", ex_date=date(2026, 6, 21), cash="0.50")
    _add_entry(session, user.id, account.id, "600519", "buy", date(2024, 1, 2), "100")
    session.commit()

    home = income_home(session, user.id, account.id, 2026)
    ex_items = [
        item for day in home["calendar"] for item in day["items"] if item["date_type"] == "ex"
    ]
    assert len(ex_items) == 1
    assert ex_items[0]["is_reference"] is False

    create_receipt(
        session,
        user.id,
        account.id,
        request_id=str(uuid4()),
        expected_version=account.version,
        entitlement_id=None,
        code="600519",
        received_date=date(2026, 6, 30),
        net_amount="50.00",
        gross_amount="50.00",
        tax_amount="0",
    )
    session.commit()
    after = income_home(session, user.id, account.id, 2026)
    ex_after = [
        item for day in after["calendar"] for item in day["items"] if item["date_type"] == "ex"
    ]
    assert len(ex_after) == 1
    assert ex_after[0]["history_status"] == "recorded"
    assert ex_after[0]["can_backfill"] is False
