from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_session
from app.db.models import PortfolioAccount, User
from app.security import get_current_user
from app.services.markets import INSTRUMENT_CODE_PATTERN
from app.services.portfolio import (
    POLICY,
    POLICY_SHA256,
    PortfolioError,
    account_limit_for,
    account_out,
    create_account,
    delete_account,
    enabled_for,
    export_portfolio,
    get_fee_settings,
    update_account,
    update_fee_settings,
)
from app.services.rate_limit import check_rate_limit, rate_limit_key


class PrivateRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handle(request: Request):
            try:
                response = await original(request)
            except RequestValidationError:
                # Never echo submitted names/bodies back into generic error/telemetry paths.
                response = JSONResponse(
                    {
                        "detail": {
                            "code": "invalid_request",
                            "message": "输入格式有误，请检查字段与确认选项",
                        }
                    },
                    status_code=422,
                )
            except PortfolioError as exc:
                response = JSONResponse(
                    {"detail": {"code": exc.code, "message": exc.message}}, status_code=exc.status
                )
            except HTTPException as exc:
                response = JSONResponse(
                    {"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers
                )
            except Exception as exc:  # noqa: BLE001 - redact private SQL/input exception details
                logging.getLogger(__name__).error(
                    "portfolio_request_failed error_type=%s", type(exc).__name__
                )
                response = JSONResponse(
                    {"detail": {"code": "internal_error", "message": "服务暂不可用，请稍后重试"}},
                    status_code=500,
                )
            response.headers["Cache-Control"] = "private, no-store"
            response.headers["Pragma"] = "no-cache"
            response.headers["Vary"] = "Authorization, Cookie"
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
            return response

        return handle


router = APIRouter(prefix="/portfolio", tags=["private-portfolio"], route_class=PrivateRoute)


class Consent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accepted: StrictBool

    @field_validator("accepted")
    @classmethod
    def explicit_acceptance(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("explicit acknowledgement required")
        return value

    version: Annotated[str, Field(min_length=1, max_length=64)]
    sha256: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class CreateAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=40)]
    currency: Literal["CNY", "TWD"] = "CNY"
    consent: Consent


class UpdateAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(ge=1)]
    name: Annotated[str | None, Field(min_length=1, max_length=40)] = None
    is_archived: StrictBool | None = None

    @model_validator(mode="after")
    def valid_changes(self):
        fields = self.model_fields_set - {"expected_version"}
        if not fields or any(getattr(self, field) is None for field in fields):
            raise ValueError("supply a non-null account change")
        return self


class DeleteAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(ge=1)]
    confirmation: Literal["DELETE"]


class MarketFeeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    buy_fee_rate: Annotated[str | None, Field(max_length=16)] = None
    sell_fee_rate: Annotated[str | None, Field(max_length=16)] = None
    sell_tax_rate: Annotated[str | None, Field(max_length=16)] = None
    min_fee: Annotated[str | None, Field(max_length=16)] = None
    dividend_tax_rate: Annotated[str | None, Field(max_length=16)] = None
    auto_fill_fee: StrictBool = False
    auto_calc_dividend_tax: StrictBool = False


class FeeSettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    a_share: MarketFeeConfig = Field(default_factory=MarketFeeConfig)
    etf: MarketFeeConfig = Field(default_factory=MarketFeeConfig)
    tw_stock: MarketFeeConfig = Field(default_factory=MarketFeeConfig)
    tw_etf: MarketFeeConfig = Field(default_factory=MarketFeeConfig)


SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[User, Depends(get_current_user)]


def write_limit(session: Session, user_id: int, *, export: bool = False) -> None:
    check_rate_limit(
        session,
        key=rate_limit_key("portfolio_export" if export else "portfolio_write", str(user_id)),
        limit=10 if export else 30,
        window_seconds=60,
    )


def commit_mutation(session: Session, action):
    try:
        result = action()
        session.commit()
        return result
    except PortfolioError:
        session.rollback()
        raise
    except IntegrityError as exc:
        session.rollback()
        raise PortfolioError("account_conflict", "账户信息发生冲突，请刷新后重试") from exc


@router.get("/policy", summary="私人账本说明的当前版本和文本摘要")
def policy() -> dict:
    return {"policy": POLICY, "sha256": POLICY_SHA256}


@router.get("/accounts", summary="只列出本人账本，不自动创建")
def accounts(session: SessionDep, user: UserDep) -> dict:
    rows = session.scalars(
        select(PortfolioAccount)
        .where(PortfolioAccount.user_id == user.id)
        .order_by(PortfolioAccount.created_at, PortfolioAccount.id)
    ).all()
    return {
        "items": [account_out(row) for row in rows],
        "create_enabled": enabled_for(user.id),
        "account_limit": account_limit_for(user),
        "scope": "holdings_and_trades_v2_51",
        "capabilities": {"positions": True, "trades": True, "automatic_dividends": False},
    }


@router.post("/accounts", status_code=201, summary="主动确认说明后创建本人单账户")
def create(body: CreateAccount, session: SessionDep, user: UserDep) -> dict:
    write_limit(session, user.id)
    account = commit_mutation(
        session,
        lambda: create_account(
            session,
            user.id,
            body.name,
            body.consent.model_dump(),
            currency=body.currency,
        ),
    )
    return account_out(account)


@router.get("/accounts/{account_id}", summary="本人账本信息")
def detail(account_id: str, session: SessionDep, user: UserDep) -> dict:
    from app.services.portfolio import own_account

    return account_out(own_account(session, user.id, account_id))


@router.patch("/accounts/{account_id}", summary="维护本人账本，不依赖会员")
def update(account_id: str, body: UpdateAccount, session: SessionDep, user: UserDep) -> dict:
    write_limit(session, user.id)
    account = commit_mutation(
        session,
        lambda: update_account(
            session,
            user.id,
            account_id,
            body.expected_version,
            body.model_dump(exclude_unset=True, exclude={"expected_version"}),
        ),
    )
    return account_out(account)


@router.delete("/accounts/{account_id}", summary="明确确认后删除本人账本和关联操作记录")
def remove(account_id: str, body: DeleteAccount, session: SessionDep, user: UserDep) -> dict:
    write_limit(session, user.id)
    commit_mutation(
        session,
        lambda: delete_account(
            session,
            user.id,
            account_id,
            body.expected_version,
        ),
    )
    return {"deleted": True, "retained": "minimal_privacy_acknowledgement_and_deletion_marker"}


@router.get(
    "/accounts/{account_id}/fee-settings",
    summary="读取本人账本各市场交易费率与分红税率配置",
)
def fee_settings_detail(account_id: str, session: SessionDep, user: UserDep) -> dict:
    return get_fee_settings(session, user.id, account_id)


@router.put(
    "/accounts/{account_id}/fee-settings",
    summary="保存本人账本各市场交易费率与分红税率配置",
)
def fee_settings_save(
    account_id: str, body: FeeSettingsInput, session: SessionDep, user: UserDep
) -> dict:
    write_limit(session, user.id)
    return commit_mutation(
        session,
        lambda: update_fee_settings(
            session,
            user.id,
            account_id,
            body.model_dump(mode="json"),
        ),
    )


@router.get("/export", summary="免费导出本人账户、持仓流水、冲正及说明确认")
def export(session: SessionDep, user: UserDep) -> JSONResponse:
    write_limit(session, user.id, export=True)
    data = export_portfolio(session, user.id)
    return JSONResponse(
        jsonable_encoder(data),
        headers={
            "Content-Disposition": 'attachment; filename="stocklab-portfolio.json"',
            "Content-Type": "application/json; charset=utf-8",
        },
    )


class AcceptLedger(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    consent: Consent


def _normalize_code(value: object) -> object:
    return value.strip().upper() if isinstance(value, str) else value


InstrumentCode = Annotated[
    str, BeforeValidator(_normalize_code), Field(pattern=INSTRUMENT_CODE_PATTERN)
]


class CreateEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    request_id: UUID
    code: InstrumentCode
    kind: Literal["opening", "buy", "sell", "adjustment", "reversal", "bonus", "reinvest"]
    event_date: date
    day_order: Annotated[int, Field(strict=True, ge=1, le=1000000)]
    quantity: Annotated[str, Field(max_length=19)]
    price: Annotated[str, Field(max_length=19)] = "0"
    fees: Annotated[str, Field(max_length=19)] = "0"
    total_cost: Annotated[str, Field(max_length=19)] = "0"
    history_status: Literal["since_date", "incomplete"]
    note: Annotated[str, Field(max_length=500)] = ""
    evidence: Annotated[str, Field(max_length=500)] = ""
    reverses_id: UUID | None = None

    @model_validator(mode="after")
    def explicit_opening_cost(self):
        if self.kind in {"opening", "adjustment"} and "total_cost" not in self.model_fields_set:
            raise ValueError("explicit balance cost required")
        return self

    @field_validator("event_date", mode="before")
    @classmethod
    def calendar_date_only(cls, value):
        import re

        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("calendar date required")
        return value


@router.post("/accounts/{account_id}/consent", summary="再次主动确认持仓交易数据范围")
def ledger_consent(account_id: str, body: AcceptLedger, session: SessionDep, user: UserDep):
    from app.services.portfolio_ledger import accept_ledger

    write_limit(session, user.id)
    return commit_mutation(
        session,
        lambda: accept_ledger(
            session, user.id, account_id, body.expected_version, body.consent.model_dump()
        ),
    )


@router.get("/accounts/{account_id}/ledger", summary="本人有效持仓、原始流水及冲正历史")
def ledger(account_id: str, session: SessionDep, user: UserDep):
    from app.services.portfolio_ledger import ledger_snapshot

    return ledger_snapshot(session, user.id, account_id)


@router.post("/accounts/{account_id}/entries", status_code=201, summary="录入或关联冲正后完整重算")
def entry(account_id: str, body: CreateEntry, session: SessionDep, user: UserDep):
    from app.services.portfolio_ledger import add_entry

    write_limit(session, user.id)
    return commit_mutation(
        session, lambda: add_entry(session, user.id, account_id, body.model_dump(mode="json"))
    )


class ReceiptInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    request_id: UUID
    entitlement_id: Annotated[str | None, Field(max_length=36)] = None
    code: InstrumentCode
    quantity: Annotated[str | None, Field(max_length=19)] = None
    cash_per_share: Annotated[str | None, Field(max_length=19)] = None
    received_date: date
    net_amount: Annotated[str, Field(max_length=20)]
    gross_amount: Annotated[str | None, Field(max_length=20)] = None
    tax_amount: Annotated[str | None, Field(max_length=20)] = None
    note: Annotated[str, Field(max_length=500)] = ""

    @field_validator("received_date", mode="before")
    @classmethod
    def calendar_date_only(cls, value):
        return CreateEntry.calendar_date_only(value)


class ReverseReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(strict=True, ge=1)]


class ReceiptUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    received_date: date
    net_amount: Annotated[str, Field(max_length=20)]
    gross_amount: Annotated[str | None, Field(max_length=20)] = None
    tax_amount: Annotated[str | None, Field(max_length=20)] = None
    quantity: Annotated[str | None, Field(max_length=19)] = None
    cash_per_share: Annotated[str | None, Field(max_length=19)] = None
    note: Annotated[str, Field(max_length=500)] = ""

    @field_validator("received_date", mode="before")
    @classmethod
    def calendar_date_only(cls, value):
        return CreateEntry.calendar_date_only(value)


@router.get("/accounts/{account_id}/income", summary="本人应收与实收汇总")
def income(account_id: str, session: SessionDep, user: UserDep):
    from app.services.portfolio_income import income_snapshot

    return income_snapshot(session, user.id, account_id)


@router.get("/accounts/{account_id}/income/home", summary="收息首页与分红日历")
def income_home(
    account_id: str,
    session: SessionDep,
    user: UserDep,
    year: int | None = None,
):
    from app.services.portfolio_income import income_home as home

    target = year or datetime.now(UTC).year
    return home(session, user.id, account_id, target)


@router.post("/accounts/{account_id}/income/refresh", summary="按已核对事件重算应收")
def income_refresh(account_id: str, session: SessionDep, user: UserDep):
    from app.services.portfolio_income import sync_entitlements

    write_limit(session, user.id)
    result = commit_mutation(
        session, lambda: sync_entitlements(session, user.id, account_id)
    )
    return result


@router.post("/accounts/{account_id}/receipts", status_code=201, summary="登记实际到账")
def add_receipt(
    account_id: str, body: ReceiptInput, session: SessionDep, user: UserDep
):
    from app.services.portfolio_income import create_receipt

    write_limit(session, user.id)
    return commit_mutation(
        session,
        lambda: create_receipt(
            session,
            user.id,
            account_id,
            expected_version=body.expected_version,
            request_id=str(body.request_id),
            entitlement_id=body.entitlement_id,
            code=body.code,
            received_date=body.received_date,
            net_amount=body.net_amount,
            gross_amount=body.gross_amount,
            tax_amount=body.tax_amount,
            note=body.note,
            quantity=body.quantity,
            cash_per_share=body.cash_per_share,
        ),
    )


@router.patch(
    "/accounts/{account_id}/receipts/{receipt_id}",
    summary="修改实际到账记录",
)
def edit_receipt(
    account_id: str,
    receipt_id: str,
    body: ReceiptUpdate,
    session: SessionDep,
    user: UserDep,
):
    from app.services.portfolio_income import update_receipt

    write_limit(session, user.id)
    return commit_mutation(
        session,
        lambda: update_receipt(
            session,
            user.id,
            account_id,
            receipt_id,
            expected_version=body.expected_version,
            received_date=body.received_date,
            net_amount=body.net_amount,
            gross_amount=body.gross_amount,
            tax_amount=body.tax_amount,
            note=body.note,
            quantity=body.quantity,
            cash_per_share=body.cash_per_share,
        ),
    )


@router.post(
    "/accounts/{account_id}/receipts/{receipt_id}/reverse",
    summary="撤销实际到账记录，保留审计链",
)
def reverse_receipt(
    account_id: str,
    receipt_id: str,
    body: ReverseReceipt,
    session: SessionDep,
    user: UserDep,
):
    from app.services.portfolio_income import reverse_receipt as reverse

    write_limit(session, user.id)
    return commit_mutation(
        session,
        lambda: reverse(
            session,
            user.id,
            account_id,
            receipt_id,
            expected_version=body.expected_version,
        ),
    )


class DeleteHolding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    confirmation: Literal["DELETE"]


class PositionPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    basis: Literal["weighted", "net", "dividend", "unknown"] = "weighted"
    group: Annotated[str, Field(max_length=40)] = ""
    forecast: Literal["skip", "12", "36", "60", "custom"] = "12"
    custom: Annotated[str | None, Field(max_length=19)] = None


class PositionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    request_id: UUID
    code: InstrumentCode
    kind: Literal[
        "snapshot",
        "buy",
        "sell",
        "opening",
        "adjustment",
        "reversal",
        "preference",
        "rebase",
        "bonus",
        "reinvest",
    ]
    event_date: date
    quantity: Annotated[str, Field(max_length=19)] = "0"
    cost: Annotated[str, Field(max_length=20)] = "0"
    input_mode: Literal["per_share", "total"] = "per_share"
    basis: Literal["weighted", "net", "dividend", "unknown"] = "weighted"
    fees: Annotated[str | None, Field(max_length=19)] = None
    preferences: PositionPreferences = Field(default_factory=PositionPreferences)
    day_order: Annotated[int | None, Field(strict=True, ge=1, le=1000000)] = None
    note: Annotated[str, Field(max_length=500)] = ""
    evidence: Annotated[str, Field(max_length=500)] = ""
    reverses_id: UUID | None = None

    @field_validator("event_date", mode="before")
    @classmethod
    def calendar_date_only(cls, value):
        return CreateEntry.calendar_date_only(value)

    @model_validator(mode="after")
    def explicit_baseline(self):
        if self.kind in {"snapshot", "rebase", "opening", "adjustment"} and not {
            "quantity",
            "cost",
            "basis",
        }.issubset(self.model_fields_set):
            raise ValueError("baseline quantity, cost and basis must be explicit")
        if self.kind in {"buy", "sell"} and self.input_mode != "per_share":
            raise ValueError("trade price must be per share")
        return self


class ConfirmPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry: PositionInput
    preview_token: Annotated[str, Field(min_length=1, max_length=2048)]


class StockSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: Annotated[str, Field(max_length=64)]


class SyncDividendReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    request_id: UUID
    forecast: Literal["skip", "12", "36", "60"]


class BackfillReceiptItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: Annotated[str | None, Field(max_length=120)] = None
    received_date: date
    quantity: Annotated[str | None, Field(max_length=19)] = None
    cash_per_share: Annotated[str | None, Field(max_length=19)] = None
    gross_amount: Annotated[str | None, Field(max_length=19)] = None
    tax_amount: Annotated[str | None, Field(max_length=19)] = None
    net_amount: Annotated[str, Field(max_length=19)]
    note: Annotated[str, Field(max_length=240)] = ""

    @field_validator("received_date", mode="before")
    @classmethod
    def calendar_date_only(cls, value):
        return CreateEntry.calendar_date_only(value)


class BackfillCommitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(strict=True, ge=1)]
    request_id: UUID
    items: Annotated[list[BackfillReceiptItem], Field(min_length=1, max_length=50)]


@router.post("/accounts/{account_id}/stock-search", summary="按名称或代码搜索全部已收录A股")
def position_search(account_id: str, body: StockSearch, session: SessionDep, user: UserDep):
    from app.services.portfolio_positions import search

    return search(session, user.id, account_id, body.query)


@router.get("/accounts/{account_id}/holdings", summary="本人持仓、多口径成本和分红参考")
def position_list(account_id: str, session: SessionDep, user: UserDep):
    from app.services.portfolio_positions import holdings

    return holdings(session, user.id, account_id)


@router.delete(
    "/accounts/{account_id}/holdings/{code}",
    summary="删除单只股票持仓、交易与关联分红记录",
)
def delete_holding(
    account_id: str,
    code: str,
    body: DeleteHolding,
    session: SessionDep,
    user: UserDep,
):
    from app.services.portfolio_ledger import delete_holding as remove

    write_limit(session, user.id)
    return commit_mutation(
        session,
        lambda: remove(
            session,
            user.id,
            account_id,
            code,
            expected_version=body.expected_version,
        ),
    )


@router.post("/accounts/{account_id}/position-preview", summary="只试算，不保存持仓")
def position_preview(account_id: str, body: PositionInput, session: SessionDep, user: UserDep):
    from app.services.portfolio_positions import preview

    return preview(session, user.id, account_id, body.model_dump(mode="json"))


@router.post(
    "/accounts/{account_id}/position-confirm",
    status_code=201,
    summary="核验预览版本后幂等保存持仓或交易",
)
def position_confirm(account_id: str, body: ConfirmPosition, session: SessionDep, user: UserDep):
    from app.services.portfolio_positions import confirm

    write_limit(session, user.id)
    return commit_mutation(
        session,
        lambda: confirm(
            session, user.id, account_id, body.entry.model_dump(mode="json"), body.preview_token
        ),
    )


@router.get(
    "/accounts/{account_id}/holdings/{code}/dividend-references",
    summary="查询单只持仓近1年/近3年/近5年分红参考口径及报告期明细",
)
def position_dividend_references(
    account_id: str,
    code: str,
    session: SessionDep,
    user: UserDep,
):
    from app.services.portfolio_positions import dividend_references

    return dividend_references(session, user.id, account_id, code)


@router.post(
    "/accounts/{account_id}/sync-dividend-reference",
    summary="将分红参考口径一键同步至账本其他持仓",
)
def sync_account_dividend_reference(
    account_id: str,
    body: SyncDividendReference,
    session: SessionDep,
    user: UserDep,
):
    from app.services.portfolio_positions import sync_dividend_reference

    write_limit(session, user.id)
    return commit_mutation(
        session,
        lambda: sync_dividend_reference(
            session,
            user.id,
            account_id,
            expected_version=body.expected_version,
            forecast=body.forecast,
            request_id=str(body.request_id),
        ),
    )


@router.get(
    "/accounts/{account_id}/holdings/{code}/dividend-backfill",
    summary="按交易流水反推近N年历史分红时点持股并核对未记录分红",
)
def position_dividend_backfill_preview(
    account_id: str,
    code: str,
    session: SessionDep,
    user: UserDep,
    years: int = 5,
):
    from app.services.portfolio_backfill import preview_dividend_backfill

    return preview_dividend_backfill(
        session, user.id, account_id, code, years=years
    )


@router.post(
    "/accounts/{account_id}/holdings/{code}/dividend-backfill",
    status_code=201,
    summary="一键批量补录历史分红回溯结果",
)
def position_dividend_backfill_commit(
    account_id: str,
    code: str,
    body: BackfillCommitInput,
    session: SessionDep,
    user: UserDep,
):
    from app.services.portfolio_backfill import commit_dividend_backfill

    write_limit(session, user.id)
    return commit_mutation(
        session,
        lambda: commit_dividend_backfill(
            session,
            user.id,
            account_id,
            code,
            expected_version=body.expected_version,
            request_id=str(body.request_id),
            items=[item.model_dump(mode="json") for item in body.items],
        ),
    )
