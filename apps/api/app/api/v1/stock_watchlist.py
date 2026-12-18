from __future__ import annotations

from datetime import date, timedelta
from typing import Annotated

from etl.stocks import sync_stock_quote
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.stocks import (
    BandOut,
    StockOut,
    _band_out,
    _base_query,
    _out,
    _quotes_by_code,
)
from app.db import get_session
from app.db.models import (
    Instrument,
    MarketDaily,
    StockFinancial,
    StockMetric,
    StockProfile,
    StockRealtimeQuote,
    StockWatchlist,
    User,
)
from app.security import get_current_user
from app.services.bollinger import compute_bollinger
from app.services.entitlements import ensure_watchlist_slot
from app.services.markets import infer_market, is_valid_code, normalize_code
from app.services.membership import has_premium_access
from app.services.quote_freshness import is_realtime_quote_fresh

router = APIRouter(prefix="/stock-watchlist", tags=["stock-watchlist"])


class WatchIn(BaseModel):
    code: str


class GroupIn(BaseModel):
    group_name: str


class FinancialLite(BaseModel):
    report_date: str
    period: str
    net_profit: float | None
    net_profit_yoy: float | None
    disclosure_date: str | None


class GridTargetLite(BaseModel):
    target_yield: float
    target_price: float
    distance_pct: float


class WatchlistStockOut(StockOut):
    group_name: str = "默认"
    quote_time: str | None = None
    bollinger_daily: BandOut | None = None
    bollinger_weekly: BandOut | None = None
    bollinger_monthly: BandOut | None = None
    bollinger_rating: str | None = None
    latest_financial: FinancialLite | None = None
    grid_targets: list[GridTargetLite] = []


@router.get("", response_model=list[StockOut], summary="个股自选列表")
def list_stock_watchlist(
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> list[StockOut]:
    rows = session.execute(
        _base_query()
        .join(StockWatchlist, StockWatchlist.code == Instrument.code)
        .where(StockWatchlist.user_id == user.id)
        .order_by(StockWatchlist.created_at.desc())
    ).all()
    quotes = _quotes_by_code(
        session, [instrument.code for instrument, _, _ in rows]
    )
    return [
        _out(instrument, profile, metric, quotes.get(instrument.code))
        for instrument, profile, metric in rows
    ]


@router.get(
    "/enriched",
    response_model=list[WatchlistStockOut],
    summary="自选个股增强信息",
)
def list_enriched_stock_watchlist(
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> list[WatchlistStockOut]:
    rows = session.execute(
        _base_query()
        .join(StockWatchlist, StockWatchlist.code == Instrument.code)
        .where(StockWatchlist.user_id == user.id)
        .order_by(StockWatchlist.created_at.desc())
    ).all()
    if not rows:
        return []

    codes = [instrument.code for instrument, _, _ in rows]
    group_by_code = {
        code: group
        for code, group in session.execute(
            select(StockWatchlist.code, StockWatchlist.group_name).where(
                StockWatchlist.user_id == user.id
            )
        ).all()
    }
    quote_by_code = {
        row.code: row
        for row in session.scalars(
            select(StockRealtimeQuote).where(StockRealtimeQuote.code.in_(codes))
        ).all()
    }
    cutoff = date.today() - timedelta(days=900)
    bar_rows = session.execute(
        select(MarketDaily.code, MarketDaily.trade_date, MarketDaily.close)
        .where(
            MarketDaily.code.in_(codes),
            MarketDaily.trade_date >= cutoff,
        )
        .order_by(MarketDaily.code, MarketDaily.trade_date)
    ).all()
    bars_by_code: dict[str, list[tuple[date, float]]] = {}
    for code, trade_date, close in bar_rows:
        bars_by_code.setdefault(code, []).append((trade_date, float(close)))

    financial_rows = session.scalars(
        select(StockFinancial)
        .where(StockFinancial.code.in_(codes))
        .order_by(StockFinancial.code, StockFinancial.report_date.desc())
    ).all()
    latest_financial: dict[str, StockFinancial] = {}
    for item in financial_rows:
        latest_financial.setdefault(item.code, item)

    member = has_premium_access(user)
    items: list[WatchlistStockOut] = []
    for instrument, profile, metric in rows:
        quote = quote_by_code.get(instrument.code)
        has_metric_price = metric.price is not None and metric.price > 0
        use_quote = (
            quote is not None
            and quote.price > 0
            and is_realtime_quote_fresh(
                quote.quote_time,
                metric.updated_at if has_metric_price else None,
            )
        )
        item = WatchlistStockOut(
            **_out(
                instrument, profile, metric, quote if use_quote else None
            ).model_dump(),
            group_name=group_by_code.get(instrument.code, "默认"),
            quote_time=quote.quote_time.isoformat() if use_quote and quote else None,
        )
        if member:
            bars = bars_by_code.get(instrument.code, [])
            if len(bars) >= 20:
                result = compute_bollinger(bars)
                item.bollinger_daily = _band_out(result["daily"])
                item.bollinger_weekly = _band_out(result["weekly"])
                item.bollinger_monthly = _band_out(result["monthly"])
                item.bollinger_rating = result["rating"]
            report = latest_financial.get(instrument.code)
            if report is not None:
                item.latest_financial = FinancialLite(
                    report_date=report.report_date.isoformat(),
                    period=report.period,
                    net_profit=(
                        float(report.net_profit)
                        if report.net_profit is not None
                        else None
                    ),
                    net_profit_yoy=(
                        float(report.net_profit_yoy)
                        if report.net_profit_yoy is not None
                        else None
                    ),
                    disclosure_date=(
                        report.disclosure_date.isoformat()
                        if report.disclosure_date
                        else None
                    ),
                )
            metric_price = float(metric.price) if metric.price is not None else 0
            current_price = (
                item.price
                if item.price is not None and item.price > 0
                else metric_price
            )
            ttm = float(metric.dividend_yield_ttm or 0)
            if metric_price > 0 and current_price > 0 and ttm > 0:
                annual_cash = metric_price * ttm / 100
                item.grid_targets = [
                    GridTargetLite(
                        target_yield=target,
                        target_price=round(annual_cash / (target / 100), 2),
                        distance_pct=round(
                            (annual_cash / (target / 100) / current_price - 1) * 100,
                            2,
                        ),
                    )
                    for target in (5, 5.5, 6)
                ]
        items.append(item)
    return items


@router.post("", summary="加入个股自选")
def add_stock_watchlist(
    body: WatchIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> dict:
    code = normalize_code(body.code)
    if not is_valid_code(code):
        raise HTTPException(status_code=400, detail="invalid stock code")
    instrument = session.get(Instrument, code)
    metric = session.get(StockMetric, code)
    profile = session.get(StockProfile, code)
    if instrument is None or metric is None or profile is None:
        if infer_market(code) != "CN":
            raise HTTPException(status_code=404, detail=f"unknown stock {code}")
        try:
            sync_stock_quote(session, code)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=404, detail=f"stock not found: {exc}") from exc
        instrument = session.get(Instrument, code)
        metric = session.get(StockMetric, code)
        profile = session.get(StockProfile, code)
    if instrument is None or metric is None or profile is None:
        raise HTTPException(status_code=404, detail="stock not found")
    if profile.status == "excluded":
        raise HTTPException(status_code=400, detail="stock excluded")

    existing = session.scalar(
        select(StockWatchlist).where(
            StockWatchlist.user_id == user.id,
            StockWatchlist.code == code,
        )
    )
    if existing is not None:
        return {"code": code, "saved": False}

    ensure_watchlist_slot(session, user)
    session.add(StockWatchlist(user_id=user.id, code=code))
    session.commit()
    return {"code": code, "saved": True}


@router.patch("/{code}/group", summary="修改自选分组")
def update_stock_group(
    code: str,
    body: GroupIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> dict:
    name = body.group_name.strip()
    if not name or len(name) > 20:
        raise HTTPException(status_code=400, detail="分组名称需在 1–20 字之间")
    row = session.scalar(
        select(StockWatchlist).where(
            StockWatchlist.user_id == user.id,
            StockWatchlist.code == code,
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="stock not in watchlist")
    row.group_name = name
    session.commit()
    return {"code": code, "group_name": name}


@router.delete("/{code}", summary="移出个股自选")
def remove_stock_watchlist(
    code: str,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> dict:
    row = session.scalar(
        select(StockWatchlist).where(
            StockWatchlist.user_id == user.id,
            StockWatchlist.code == code,
        )
    )
    if row is None:
        return {"code": code, "removed": False}
    session.delete(row)
    session.commit()
    return {"code": code, "removed": True}
