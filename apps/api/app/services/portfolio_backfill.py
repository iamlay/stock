"""Historical dividend backfill preview & atomic batch commit for a single holding.

Infers eligible share balance at each ex-dividend / record date over the recent N years
from the user's transaction ledger, cross-checks against active DividendReceipts, and
allows user-edited one-click batch recording.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    DividendEntitlement,
    DividendEvent,
    DividendEventVersion,
    DividendReceipt,
    Instrument,
)
from app.services import portfolio as accounts
from app.services.markets import fee_market_for, is_valid_code
from app.services.portfolio_dividend_reference import _records, decimal_text, year_before
from app.services.portfolio_income import (
    _active_received,
    _money,
    _prepare_receipt_amounts,
    _receipt_out,
    _status_for,
    _text,
    _write_account,
    quantity_at,
)
from app.services.portfolio_ledger import ZERO, entries_for, text_input
from app.services.portfolio_positions import active_rows


def _qty_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == value.to_integral_value():
        return str(int(value))
    return format(value.normalize(), "f")


def _shanghai_today() -> date:
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def _event_dates_map(session: Session, code: str) -> dict[str, tuple[date | None, date | None]]:
    rows = session.execute(
        select(
            DividendEvent.id,
            DividendEventVersion.record_date,
            DividendEventVersion.payment_date,
        )
        .join(
            DividendEventVersion,
            (DividendEvent.id == DividendEventVersion.event_id)
            & (DividendEvent.current_revision == DividendEventVersion.revision),
        )
        .where(DividendEvent.code == code)
    ).all()
    return {event_id: (rec_date, pay_date) for event_id, rec_date, pay_date in rows}


def preview_dividend_backfill(
    session: Session,
    user_id: int,
    account_id: str,
    code: str,
    *,
    years: int = 5,
    as_of: date | None = None,
) -> dict:
    if not is_valid_code(code):
        raise accounts.PortfolioError("invalid_code", "股票代码格式不正确", 422)
    if not 1 <= years <= 15:
        raise accounts.PortfolioError("invalid_years", "回溯年限需在 1 至 15 年之间", 422)

    accounts.lock_owner(session, user_id)
    account = accounts.own_account(session, user_id, account_id)
    stock = session.get(Instrument, code)
    if stock is None:
        raise accounts.PortfolioError("not_found", "未找到该股票或场内ETF", 404)

    rows = entries_for(session, user_id, account_id)
    relevant = [r for r in active_rows(rows) if r.code == code and r.kind != "preference"]
    if not relevant:
        raise accounts.PortfolioError("position_missing", "当前账本暂无该标的持仓记录", 404)

    first_known_since = relevant[0].event_date
    today_day = as_of or _shanghai_today()
    start_day = year_before(today_day, years)
    dates_by_event = _event_dates_map(session, code)

    raw_candidates = _records(session, code)
    grouped: dict[tuple[date | None, date], list[dict]] = {}
    for item in raw_candidates:
        ex = item.get("ex_date")
        cash = item.get("cash_per_share")
        stage = item.get("stage")
        if (
            ex is None
            or not (start_day < ex <= today_day)
            or stage not in {"implemented", "historical"}
            or cash is None
            or not cash.is_finite()
            or cash <= ZERO
        ):
            continue
        rec_date, pay_date = dates_by_event.get(item["event_id"], (None, None))
        target_pay = pay_date or ex
        if target_pay > today_day:
            continue
        enriched = {
            **item,
            "record_date": rec_date,
            "payment_date": target_pay,
        }
        grouped.setdefault((item.get("report_date"), ex), []).append(enriched)

    deduped: list[dict] = []
    for group in grouped.values():
        group.sort(key=lambda r: (not r["reviewed"], str(r["event_id"])))
        deduped.append(group[0])
    deduped.sort(key=lambda r: (r["ex_date"], str(r["event_id"])), reverse=True)

    active_receipts = list(
        session.scalars(
            select(DividendReceipt)
            .where(
                DividendReceipt.account_id == account.id,
                DividendReceipt.user_id == user_id,
                DividendReceipt.code == code,
                DividendReceipt.status == "active",
            )
            .order_by(DividendReceipt.received_date.desc())
        ).all()
    )
    entitlements = {
        ent.id: ent
        for ent in session.scalars(
            select(DividendEntitlement).where(
                DividendEntitlement.account_id == account.id,
                DividendEntitlement.user_id == user_id,
                DividendEntitlement.code == code,
            )
        ).all()
    }

    consumed_receipt_ids: set[str] = set()
    market = fee_market_for(stock.type, market=stock.market, exchange=stock.exchange)
    items: list[dict] = []
    sum_missing_net = ZERO

    for cand in deduped:
        event_id = str(cand["event_id"])
        ex_date: date = cand["ex_date"]
        pay_date: date = cand["payment_date"]
        eligibility_date: date = cand["record_date"] or (ex_date - timedelta(days=1))
        cash_ps: Decimal = cand["cash_per_share"]
        plan_str = cand.get("plan") or ""
        has_bonus = bool(re.search(r"(?:送|转增|转)(?:股)?\s*[1-9]", plan_str))

        matched_receipt: DividendReceipt | None = None
        for rec in active_receipts:
            if rec.id in consumed_receipt_ids:
                continue
            if rec.entitlement_id and rec.entitlement_id in entitlements:
                if entitlements[rec.entitlement_id].event_id == event_id:
                    matched_receipt = rec
                    break
        if matched_receipt is None:
            best: tuple[int, DividendReceipt] | None = None
            for rec in active_receipts:
                if rec.id in consumed_receipt_ids:
                    continue
                day_diff = abs((rec.received_date - pay_date).days)
                ex_diff = abs((rec.received_date - ex_date).days)
                min_diff = min(day_diff, ex_diff)
                same_dps = (
                    rec.cash_per_share is not None
                    and abs(Decimal(rec.cash_per_share) - cash_ps) <= Decimal("0.001")
                )
                if (same_dps and min_diff <= 45) or min_diff <= 20:
                    if best is None or min_diff < best[0]:
                        best = (min_diff, rec)
            if best is not None:
                matched_receipt = best[1]

        if matched_receipt is not None:
            consumed_receipt_ids.add(matched_receipt.id)

        qty, _, reason = quantity_at(rows, code, eligibility_date)

        if matched_receipt is not None:
            status = "recorded"
            suggested_qty = (
                Decimal(matched_receipt.quantity)
                if matched_receipt.quantity is not None
                else (qty if qty and qty > ZERO else ZERO)
            )
        elif reason == "record_date_before_history":
            status = "before_history"
            suggested_qty = ZERO
        elif qty is not None and qty > ZERO:
            status = "missing"
            suggested_qty = qty
        else:
            status = "no_holding"
            suggested_qty = ZERO

        gross = _money(suggested_qty * cash_ps) if suggested_qty > ZERO else ZERO
        auto_tax = (
            accounts.compute_dividend_tax(account.fee_settings, market, gross)
            if gross > ZERO
            else None
        )
        tax = auto_tax if auto_tax is not None else ZERO
        net = _money(max(ZERO, gross - tax))
        if status == "missing":
            sum_missing_net += net

        items.append(
            {
                "event_id": event_id,
                "report_date": cand["report_date"].isoformat() if cand.get("report_date") else None,
                "ex_date": ex_date.isoformat(),
                "record_date": eligibility_date.isoformat(),
                "payment_date": pay_date.isoformat(),
                "plan": plan_str,
                "cash_per_share": decimal_text(cash_ps),
                "is_special": bool(cand.get("special")),
                "has_bonus_shares": has_bonus,
                "status": status,
                "reason": reason,
                "inferred_quantity": _qty_text(qty),
                "suggested_quantity": _qty_text(suggested_qty) if suggested_qty > ZERO else None,
                "gross_amount": _text(gross) if suggested_qty > ZERO else None,
                "tax_amount": _text(tax) if suggested_qty > ZERO else "0.00",
                "net_amount": _text(net) if suggested_qty > ZERO else None,
                "existing_receipt_id": matched_receipt.id if matched_receipt else None,
                "existing_net_amount": (
                    _text(Decimal(matched_receipt.net_amount)) if matched_receipt else None
                ),
                "existing_received_date": (
                    matched_receipt.received_date.isoformat() if matched_receipt else None
                ),
            }
        )

    return {
        "code": code,
        "name": stock.name,
        "instrument_type": stock.type,
        "years": years,
        "from_date": start_day.isoformat(),
        "to_date": today_day.isoformat(),
        "known_since": first_known_since.isoformat(),
        "missing_count": sum(1 for row in items if row["status"] == "missing"),
        "before_history_count": sum(1 for row in items if row["status"] == "before_history"),
        "recorded_count": sum(1 for row in items if row["status"] == "recorded"),
        "no_holding_count": sum(1 for row in items if row["status"] == "no_holding"),
        "estimated_missing_net": _text(sum_missing_net),
        "items": items,
    }


def commit_dividend_backfill(
    session: Session,
    user_id: int,
    account_id: str,
    code: str,
    *,
    expected_version: int,
    request_id: str,
    items: list[dict],
) -> dict:
    if not is_valid_code(code):
        raise accounts.PortfolioError("invalid_code", "股票代码格式不正确", 422)
    if not items:
        raise accounts.PortfolioError("empty_backfill", "请至少勾选一笔需要补录的分红", 422)
    if len(items) > 50:
        raise accounts.PortfolioError("too_many_items", "单次最多批量补录 50 笔分红记录", 422)

    accounts.lock_owner(session, user_id)
    account_check = accounts.own_account(session, user_id, account_id, lock=True)
    first_item_req = str(uuid5(NAMESPACE_URL, f"stocklab:backfill:{request_id}:0"))
    prior = session.scalar(
        select(DividendReceipt).where(
            DividendReceipt.account_id == account_check.id,
            DividendReceipt.request_id == first_item_req,
        )
    )
    batch_digest = hashlib.sha256(
        json.dumps(
            {"code": code, "items": items},
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        ).encode()
    ).hexdigest()
    if prior is not None:
        if prior.request_hash != batch_digest:
            raise accounts.PortfolioError("request_conflict", "同一请求编号提交了不同补录内容", 409)
        all_rows = session.scalars(
            select(DividendReceipt).where(
                DividendReceipt.account_id == account_check.id,
                DividendReceipt.request_hash == batch_digest,
            )
        ).all()
        total_net = sum((Decimal(r.net_amount) for r in all_rows), ZERO)
        return {
            "created_count": len(all_rows),
            "total_net_amount": _text(total_net),
            "account_version": account_check.version,
            "receipts": [_receipt_out(r) for r in all_rows],
        }

    account = _write_account(session, user_id, account_id, expected_version)
    stock = session.get(Instrument, code)
    if stock is None:
        raise accounts.PortfolioError("not_found", "未找到该股票或场内ETF", 404)

    today_day = _shanghai_today()
    active_entitlements = {
        ent.event_id: ent
        for ent in session.scalars(
            select(DividendEntitlement).where(
                DividendEntitlement.account_id == account.id,
                DividendEntitlement.user_id == user_id,
                DividendEntitlement.code == code,
                DividendEntitlement.is_active.is_(True),
            )
        ).all()
    }

    created_rows: list[DividendReceipt] = []
    total_net = ZERO
    now = datetime.now(UTC)

    for idx, item in enumerate(items):
        rec_date = (
            item["received_date"]
            if isinstance(item["received_date"], date)
            else date.fromisoformat(str(item["received_date"]))
        )
        if rec_date > today_day:
            raise accounts.PortfolioError("future_date", "补录到账日期不能晚于今天", 422)
        raw_tax = item.get("tax_amount")
        tax_str = None if raw_tax in {None, ""} else str(raw_tax)
        net, gross, tax, parsed_qty, parsed_cash = _prepare_receipt_amounts(
            net_amount=str(item["net_amount"]),
            gross_amount=str(item["gross_amount"]) if item.get("gross_amount") else None,
            tax_amount=tax_str,
            quantity=str(item["quantity"]) if item.get("quantity") else None,
            cash_per_share=str(item["cash_per_share"]) if item.get("cash_per_share") else None,
        )
        event_id = item.get("event_id")
        linked_ent = active_entitlements.get(str(event_id)) if event_id else None
        item_req_id = str(uuid5(NAMESPACE_URL, f"stocklab:backfill:{request_id}:{idx}"))
        note_str = text_input(item.get("note") or "历史分红回溯一键补录")

        row = DividendReceipt(
            id=str(uuid4()),
            account_id=account.id,
            user_id=user_id,
            entitlement_id=linked_ent.id if linked_ent else None,
            code=code,
            quantity=parsed_qty,
            cash_per_share=parsed_cash,
            received_date=rec_date,
            gross_amount=gross,
            tax_amount=tax,
            net_amount=net,
            status="active",
            source="backfill",
            note=note_str,
            request_id=item_req_id,
            request_hash=batch_digest,
            created_at=now,
        )
        session.add(row)
        created_rows.append(row)
        total_net += net

    session.flush()
    for row in created_rows:
        if row.entitlement_id:
            ent = session.get(DividendEntitlement, row.entitlement_id)
            if ent is not None:
                rec_sum = _active_received(session, ent.id)
                ent.status = _status_for(Decimal(ent.gross_amount), rec_sum)
                ent.updated_at = now

    account.version += 1
    account.updated_at = now
    accounts._audit(session, account, "dividend_backfill")
    session.flush()

    return {
        "created_count": len(created_rows),
        "total_net_amount": _text(total_net),
        "account_version": account.version,
        "receipts": [_receipt_out(r) for r in created_rows],
    }
