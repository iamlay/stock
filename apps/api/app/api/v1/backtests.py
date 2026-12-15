from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.db.models import BacktestRun, Instrument, User
from app.quant.strategies import list_strategies
from app.security import (
    get_current_user,
    get_optional_user,
    has_valid_apple_guest_entitlement,
)
from app.services.backtest import load_bars, run_for_bars, run_for_code
from app.services.membership import client_key_for, has_premium_access, quota_for
from app.services.ttl_cache import TTLCache, should_cache_session

router = APIRouter(prefix="/backtests", tags=["backtests"])
_STRATEGY_SUMMARY_CACHE: TTLCache[str, StrategySummaryResponse] = TTLCache(
    ttl_seconds=600,
    max_entries=32,
)


class BacktestRequest(BaseModel):
    code: str = Field(min_length=6, max_length=6)
    strategy: str
    start: date | None = None
    end: date | None = None
    initial_cash: float = Field(default=100_000, gt=0, le=1_000_000_000)
    params: dict[str, Any] = Field(default_factory=dict)


class QuotaOut(BaseModel):
    plan: str
    used: int
    limit: int | None
    remaining: int | None


class MetricsOut(BaseModel):
    total_return: float
    annualized_return: float
    max_drawdown: float
    volatility: float
    sharpe: float
    exposure: float
    trades: int
    win_rate: float | None
    benchmark_return: float
    final_equity: float


class EquityOut(BaseModel):
    date: str
    equity: float
    benchmark: float
    shares: int


class TradeOut(BaseModel):
    date: str
    side: str
    price: float
    shares: int
    amount: float
    fee: float
    reason: str
    realized_pnl: float | None


class BacktestResponse(BaseModel):
    code: str
    strategy: str
    params: dict[str, Any]
    start: str | None
    end: str | None
    metrics: MetricsOut
    equity: list[EquityOut]
    trades: list[TradeOut]
    warnings: list[str]
    run_id: int | None = None
    saved: bool = False
    quota: QuotaOut | None = None


class HistoryItem(BaseModel):
    id: int
    code: str
    strategy: str
    total_return: float
    created_at: str


class StrategySummaryItem(BaseModel):
    slug: str
    name: str
    description: str
    total_return: float
    annualized_return: float
    max_drawdown: float
    sharpe: float
    trades: int
    benchmark_return: float
    curve: list[float]


class StrategySummaryResponse(BaseModel):
    code: str
    name: str
    start: str
    end: str
    items: list[StrategySummaryItem]


def _downsample(points: list, maximum: int = 600) -> list:
    if len(points) <= maximum:
        return points
    step = len(points) / maximum
    sampled = [points[int(index * step)] for index in range(maximum)]
    sampled[-1] = points[-1]
    return sampled


def _serialize(result) -> dict[str, Any]:
    return {
        "code": result.code,
        "strategy": result.strategy,
        "params": result.params,
        "start": result.start.isoformat() if result.start else None,
        "end": result.end.isoformat() if result.end else None,
        "metrics": asdict(result.metrics),
        "equity": [
            {
                "date": point.trade_date.isoformat(),
                "equity": round(point.equity, 2),
                "benchmark": round(point.benchmark, 2),
                "shares": point.shares,
            }
            for point in _downsample(result.equity)
        ],
        "trades": [
            {
                "date": trade.trade_date.isoformat(),
                "side": trade.side,
                "price": trade.price,
                "shares": trade.shares,
                "amount": trade.amount,
                "fee": trade.fee,
                "reason": trade.reason,
                "realized_pnl": trade.realized_pnl,
            }
            for trade in result.trades
        ],
        "warnings": result.warnings,
    }


@router.get("/strategies", summary="可用策略与参数")
def strategies() -> list[dict[str, Any]]:
    return list_strategies()


def _compute_strategy_summary(
    session: Session,
    code: str,
) -> StrategySummaryResponse:
    instrument = session.scalar(
        select(Instrument).where(Instrument.code == code, Instrument.type == "etf")
    )
    if instrument is None:
        raise HTTPException(status_code=404, detail=f"unknown ETF {code}")

    bars = load_bars(session, code)
    items: list[StrategySummaryItem] = []
    start = end = None
    for spec in list_strategies():
        try:
            result = run_for_bars(bars, code, spec["slug"])
        except ValueError:
            continue
        if not result.equity:
            continue
        metrics = asdict(result.metrics)
        base = result.equity[0].equity or 1
        curve = [
            round(point.equity / base * 100, 2)
            for point in _downsample(result.equity, 60)
        ]
        items.append(
            StrategySummaryItem(
                slug=spec["slug"],
                name=spec["name"],
                description=spec["description"],
                total_return=float(metrics["total_return"]),
                annualized_return=float(metrics["annualized_return"]),
                max_drawdown=float(metrics["max_drawdown"]),
                sharpe=float(metrics["sharpe"]),
                trades=int(metrics["trades"]),
                benchmark_return=float(metrics["benchmark_return"]),
                curve=curve,
            )
        )
        start = result.start.isoformat() if result.start else start
        end = result.end.isoformat() if result.end else end

    if not items:
        raise HTTPException(status_code=400, detail=f"no backtest data for {code}")
    return StrategySummaryResponse(
        code=code,
        name=instrument.name,
        start=start or "",
        end=end or "",
        items=items,
    )


@router.get("/summary", response_model=StrategySummaryResponse, summary="策略真实回测概览")
def strategy_summary(
    session: Annotated[Session, Depends(get_session)],
    code: str = "510300",
) -> StrategySummaryResponse:
    return _STRATEGY_SUMMARY_CACHE.get_or_load(
        code,
        lambda: _compute_strategy_summary(session, code),
        enabled=should_cache_session(session),
    )


@router.post("", response_model=BacktestResponse, summary="运行日频回测")
def run(
    payload: BacktestRequest,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User | None, Depends(get_optional_user)],
) -> BacktestResponse:
    instrument = session.scalar(select(Instrument).where(Instrument.code == payload.code))
    if instrument is None:
        raise HTTPException(status_code=404, detail=f"unknown code {payload.code}")

    forwarded = request.headers.get("x-forwarded-for", "")
    ip = (
        forwarded.split(",")[0].strip()
        if forwarded
        else (request.client.host if request.client else "unknown")
    )
    client_key = client_key_for(ip)

    guest_apple_member = user is None and has_valid_apple_guest_entitlement(request)
    quota = (
        {"plan": "member", "used": 0, "limit": None, "remaining": None}
        if guest_apple_member
        else quota_for(session, user, client_key)
    )
    if quota["limit"] is not None and quota["used"] >= quota["limit"]:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "message": "今日回测次数已用完。登录或开通会员可继续。",
                "quota": quota,
            },
        )

    try:
        result = run_for_code(
            session,
            payload.code,
            payload.strategy,
            start=payload.start,
            end=payload.end,
            params=payload.params,
            initial_cash=payload.initial_cash,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    data = _serialize(result)
    saved = BacktestRun(
        user_id=user.id if user else None,
        client_key=client_key,
        code=result.code,
        strategy=result.strategy,
        params=result.params,
        start_date=result.start,
        end_date=result.end,
        initial_cash=payload.initial_cash,
        status="success",
        metrics=data["metrics"],
        result=data,
        finished_at=datetime.now(UTC),
    )
    session.add(saved)
    session.commit()
    session.refresh(saved)

    refreshed = (
        {"plan": "member", "used": 0, "limit": None, "remaining": None}
        if guest_apple_member
        else quota_for(session, user, client_key)
    )
    return BacktestResponse(
        **data,
        run_id=saved.id,
        saved=True,
        quota=QuotaOut(**refreshed),
    )


@router.get("/quota", response_model=QuotaOut, summary="当前账号的回测配额")
def current_quota(
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> QuotaOut:
    return QuotaOut(**quota_for(session, user, ""))


@router.get("/history", response_model=list[HistoryItem], summary="会员回测历史")
def history(
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> list[HistoryItem]:
    if not has_premium_access(user):
        raise HTTPException(status_code=403, detail="会员可查看回测历史")

    rows = session.scalars(
        select(BacktestRun)
        .where(BacktestRun.user_id == user.id)
        .order_by(BacktestRun.created_at.desc())
        .limit(50)
    ).all()
    return [
        HistoryItem(
            id=row.id,
            code=row.code,
            strategy=row.strategy,
            total_return=float(row.metrics.get("total_return", 0)),
            created_at=row.created_at.isoformat(),
        )
        for row in rows
    ]


@router.get("/history/{run_id}", response_model=BacktestResponse, summary="回测快照")
def history_detail(
    run_id: int,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> BacktestResponse:
    if not has_premium_access(user):
        raise HTTPException(status_code=403, detail="会员可查看回测历史")

    row = session.get(BacktestRun, run_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="backtest not found")
    return BacktestResponse(**row.result, run_id=row.id, saved=True)
