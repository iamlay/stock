from __future__ import annotations

from datetime import date, timedelta
from math import sqrt
from statistics import pstdev
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.db.models import (
    EtfProfile,
    EtfShareDaily,
    IndexValuation,
    Instrument,
    RealtimeQuote,
    StockDividend,
)
from app.services.indicators import compute_indicators, load_recent_closes
from app.services.quote_freshness import is_etf_quote_fresh
from app.services.ttl_cache import TTLCache, should_cache_session

router = APIRouter(prefix="/etfs", tags=["etfs"])
_ETF_SUMMARIES_CACHE: TTLCache[str, list[EtfSummary]] = TTLCache(
    ttl_seconds=300,
    max_entries=4,
)


class EtfSummary(BaseModel):
    code: str
    name: str
    category: str
    tracked_index: str | None
    trade_date: str | None
    price: float
    change_pct: float
    ma5: float | None
    ma20: float | None
    ma60: float | None
    volatility_20d: float | None
    max_drawdown_1y: float | None
    high_52w: float | None
    low_52w: float | None
    aum: float | None
    shares: float | None
    turnover: float | None
    pe: float | None
    pb: float | None
    pe_percentile: float | None
    dividend_yield: float | None
    quote_time: str | None
    group_name: str = "默认"
    market: str = "CN"
    currency: str = "CNY"
    exchange: str = "SH"
    lot_size: int = 100
    dividend_freq: str | None = None


class Bar(BaseModel):
    date: str
    close: float


class EtfDetail(EtfSummary):
    fee_rate: float | None
    return_1m: float | None
    return_3m: float | None
    return_1y: float | None
    bars: list[Bar]


class ComparePoint(BaseModel):
    date: str
    value: float


class CompareItem(BaseModel):
    code: str
    name: str
    category: str
    total_return: float
    max_drawdown: float
    volatility: float
    series: list[ComparePoint]


class CompareResponse(BaseModel):
    start: str
    end: str
    days: int
    items: list[CompareItem]


def _latest_shares(
    session: Session, codes: list[str] | None = None
) -> dict[str, EtfShareDaily]:
    if codes is not None and not codes:
        return {}
    ranked_stmt = select(
        EtfShareDaily,
        func.row_number()
        .over(
            partition_by=EtfShareDaily.code,
            order_by=EtfShareDaily.trade_date.desc(),
        )
        .label("rn"),
    )
    if codes is not None:
        ranked_stmt = ranked_stmt.where(EtfShareDaily.code.in_(codes))
    ranked = ranked_stmt.subquery()
    rows = session.execute(select(ranked).where(ranked.c.rn == 1)).all()
    return {row.code: row for row in rows}


def _latest_valuations(
    session: Session, index_codes: list[str]
) -> dict[str, IndexValuation]:
    if not index_codes:
        return {}
    ranked = (
        select(
            IndexValuation,
            func.row_number()
            .over(
                partition_by=IndexValuation.index_code,
                order_by=IndexValuation.trade_date.desc(),
            )
            .label("rn"),
        )
        .where(IndexValuation.index_code.in_(index_codes))
        .subquery()
    )
    rows = session.execute(select(ranked).where(ranked.c.rn == 1)).all()
    return {row.index_code: row for row in rows}


def _quote_time(value) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo("UTC"))
    return value.astimezone(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")


def _latest_quotes(session: Session, codes: list[str]) -> dict[str, RealtimeQuote]:
    if not codes:
        return {}
    rows = session.scalars(
        select(RealtimeQuote).where(RealtimeQuote.code.in_(codes))
    ).all()
    return {row.code: row for row in rows}


def _ttm_dividend_cash_by_code(
    session: Session, codes: list[str], *, as_of: date
) -> dict[str, float]:
    if not codes:
        return {}
    cutoff = as_of - timedelta(days=365)
    rows = session.execute(
        select(StockDividend.code, func.sum(StockDividend.cash_per_share))
        .where(
            StockDividend.code.in_(codes),
            StockDividend.ex_date.is_not(None),
            StockDividend.ex_date > cutoff,
            StockDividend.ex_date <= as_of,
            StockDividend.cash_per_share > 0,
        )
        .group_by(StockDividend.code)
    ).all()
    return {code: float(total or 0) for code, total in rows}


def _load_all_summaries(session: Session) -> list[EtfSummary]:
    stmt = (
        select(Instrument, EtfProfile)
        .join(EtfProfile, EtfProfile.code == Instrument.code, isouter=True)
        .where(Instrument.is_active.is_(True), Instrument.type == "etf")
        .order_by(Instrument.code)
    )

    records = session.execute(stmt).all()
    codes = [instrument.code for instrument, _ in records]
    closes = load_recent_closes(session, codes, limit=260)
    quotes = _latest_quotes(session, codes)
    shares = _latest_shares(session, codes)
    index_codes = sorted(
        {profile.valuation_index for _, profile in records if profile and profile.valuation_index}
    )
    valuations = _latest_valuations(session, index_codes)
    unvalued_codes = [
        inst.code for inst, prof in records if not (prof and prof.valuation_index in valuations)
    ]
    ttm_cash = _ttm_dividend_cash_by_code(session, unvalued_codes, as_of=date.today())

    summaries: list[EtfSummary] = []
    for instrument, profile in records:
        points = closes.get(instrument.code, [])
        indicator = compute_indicators(points)
        if indicator is None:
            continue
        share = shares.get(instrument.code)
        raw_quote = quotes.get(instrument.code)
        quote = (
            raw_quote
            if raw_quote is not None
            and is_etf_quote_fresh(raw_quote.trade_date, points[-1].trade_date)
            else None
        )
        valuation = valuations.get(profile.valuation_index) if profile else None
        price_val = float(quote.price) if quote else indicator.last_close
        div_yield = (
            round(float(valuation.dividend_yield) * 100, 2)
            if valuation
            else (
                round((ttm_cash[instrument.code] / price_val) * 100, 2)
                if price_val > 0 and ttm_cash.get(instrument.code, 0) > 0
                else None
            )
        )
        extra = profile.extra if profile and isinstance(profile.extra, dict) else {}
        summaries.append(
            EtfSummary(
                code=instrument.code,
                name=instrument.name,
                category=profile.category if profile else "未分类",
                tracked_index=profile.tracked_index if profile else None,
                trade_date=(
                    quote.trade_date.isoformat() if quote else points[-1].trade_date.isoformat()
                ),
                price=price_val,
                change_pct=float(quote.change_pct) if quote else indicator.change_pct,
                ma5=indicator.ma5,
                ma20=indicator.ma20,
                ma60=indicator.ma60,
                volatility_20d=indicator.volatility_20d,
                max_drawdown_1y=indicator.max_drawdown_1y,
                high_52w=indicator.high_52w,
                low_52w=indicator.low_52w,
                aum=float(share.aum) if share else None,
                shares=float(share.shares) if share else None,
                turnover=float(quote.amount) if quote else indicator.last_amount,
                pe=float(valuation.pe) if valuation else None,
                pb=float(valuation.pb) if valuation else None,
                pe_percentile=round(float(valuation.pe_percentile) * 100, 1)
                if valuation
                else None,
                dividend_yield=div_yield,
                quote_time=_quote_time(quote.quote_time) if quote else None,
                market=instrument.market,
                currency=instrument.currency,
                exchange=instrument.exchange,
                lot_size=instrument.lot_size,
                dividend_freq=extra.get("dividend_freq"),
            )
        )
    return summaries


def _summaries(
    session: Session,
    category: str | None = None,
    market: str = "CN",
) -> list[EtfSummary]:
    all_summaries = _ETF_SUMMARIES_CACHE.get_or_load(
        "all",
        lambda: _load_all_summaries(session),
        enabled=should_cache_session(session),
    )
    items = all_summaries if market == "ALL" else [i for i in all_summaries if i.market == market]
    if category:
        return [item for item in items if item.category == category]
    return items


@router.get("", response_model=list[EtfSummary], summary="ETF 列表与指标")
def list_etfs(
    session: Annotated[Session, Depends(get_session)],
    category: Annotated[
        str | None,
        Query(description="红利 / 现金流 / 跨境 / 宽基 / 行业 / 高股息 / 市值型 / 債券型"),
    ] = None,
    market: Annotated[Literal["CN", "TW", "ALL"], Query(description="市场过滤")] = "CN",
) -> list[EtfSummary]:
    return _summaries(session, category, market=market)


@router.get("/compare", response_model=CompareResponse, summary="ETF 归一化对比")
def compare_etfs(
    session: Annotated[Session, Depends(get_session)],
    codes: Annotated[str, Query(description="逗号分隔的 2-5 个 ETF 代码")],
    days: Annotated[int, Query(ge=30, le=1000)] = 250,
) -> CompareResponse:
    requested = list(dict.fromkeys(code.strip() for code in codes.split(",") if code.strip()))
    if len(requested) < 2 or len(requested) > 5:
        raise HTTPException(status_code=400, detail="请选择 2-5 只 ETF")
    records = session.execute(
        select(Instrument, EtfProfile)
        .join(EtfProfile, EtfProfile.code == Instrument.code, isouter=True)
        .where(Instrument.code.in_(requested), Instrument.is_active.is_(True))
    ).all()
    if len(records) != len(requested):
        raise HTTPException(status_code=404, detail="存在未知 ETF")
    by_code = {instrument.code: (instrument, profile) for instrument, profile in records}

    closes = load_recent_closes(session, requested, limit=max(days * 2, 400))
    close_maps = {
        code: {point.trade_date: float(point.close) for point in points}
        for code, points in closes.items()
    }
    if any(not close_maps.get(code) for code in requested):
        raise HTTPException(status_code=400, detail="部分 ETF 没有行情数据")
    common_dates = sorted(set.intersection(*(set(close_maps[code]) for code in requested)))
    common_dates = common_dates[-days:]
    if len(common_dates) < 2:
        raise HTTPException(status_code=400, detail="共同交易日不足")

    items: list[CompareItem] = []
    for code in requested:
        instrument, profile = by_code[code]
        raw = [close_maps[code][day] for day in common_dates]
        base = raw[0]
        values = [round(value / base * 100, 3) for value in raw]
        peak = values[0]
        max_drawdown = 0.0
        for value in values:
            peak = max(peak, value)
            max_drawdown = min(max_drawdown, (value / peak - 1) * 100)
        daily_returns = [
            raw[index] / raw[index - 1] - 1 for index in range(1, len(raw))
        ]
        volatility = (
            pstdev(daily_returns) * sqrt(252) * 100 if len(daily_returns) > 1 else 0.0
        )
        items.append(
            CompareItem(
                code=code,
                name=instrument.name,
                category=profile.category if profile else "未分类",
                total_return=round((raw[-1] / base - 1) * 100, 2),
                max_drawdown=round(max_drawdown, 2),
                volatility=round(volatility, 2),
                series=[
                    ComparePoint(date=day.isoformat(), value=value)
                    for day, value in zip(common_dates, values, strict=False)
                ],
            )
        )

    return CompareResponse(
        start=common_dates[0].isoformat(),
        end=common_dates[-1].isoformat(),
        days=len(common_dates),
        items=items,
    )


@router.get("/{code}", response_model=EtfDetail, summary="ETF 详情")
def get_etf(
    code: str, session: Annotated[Session, Depends(get_session)]
) -> EtfDetail:
    record = session.execute(
        select(Instrument, EtfProfile)
        .join(EtfProfile, EtfProfile.code == Instrument.code, isouter=True)
        .where(Instrument.code == code)
    ).first()
    if record is None:
        raise HTTPException(status_code=404, detail=f"unknown ETF {code}")

    instrument, profile = record
    points = load_recent_closes(session, [code], limit=260).get(code, [])
    indicator = compute_indicators(points)
    if indicator is None:
        raise HTTPException(status_code=404, detail=f"no price data for {code}")

    share = _latest_shares(session, [code]).get(code)
    quote = _latest_quotes(session, [code]).get(code)
    valuation = (
        _latest_valuations(session, [profile.valuation_index]).get(profile.valuation_index)
        if profile and profile.valuation_index
        else None
    )
    price_val = float(quote.price) if quote else indicator.last_close
    if valuation:
        div_yield = round(float(valuation.dividend_yield) * 100, 2)
    else:
        cash_ttm = _ttm_dividend_cash_by_code(session, [code], as_of=date.today()).get(code, 0)
        div_yield = (
            round((cash_ttm / price_val) * 100, 2) if price_val > 0 and cash_ttm > 0 else None
        )
    extra = profile.extra if profile and isinstance(profile.extra, dict) else {}
    return EtfDetail(
        code=instrument.code,
        name=instrument.name,
        category=profile.category if profile else "未分类",
        tracked_index=profile.tracked_index if profile else None,
        trade_date=(
            quote.trade_date.isoformat() if quote else points[-1].trade_date.isoformat()
        ),
        price=price_val,
        change_pct=float(quote.change_pct) if quote else indicator.change_pct,
        ma5=indicator.ma5,
        ma20=indicator.ma20,
        ma60=indicator.ma60,
        volatility_20d=indicator.volatility_20d,
        max_drawdown_1y=indicator.max_drawdown_1y,
        high_52w=indicator.high_52w,
        low_52w=indicator.low_52w,
        aum=float(share.aum) if share else None,
        shares=float(share.shares) if share else None,
        turnover=float(quote.amount) if quote else indicator.last_amount,
        pe=float(valuation.pe) if valuation else None,
        pb=float(valuation.pb) if valuation else None,
        pe_percentile=round(float(valuation.pe_percentile) * 100, 1) if valuation else None,
        dividend_yield=div_yield,
        quote_time=_quote_time(quote.quote_time) if quote else None,
        market=instrument.market,
        currency=instrument.currency,
        exchange=instrument.exchange,
        lot_size=instrument.lot_size,
        dividend_freq=extra.get("dividend_freq"),
        fee_rate=float(profile.fee_rate) if profile and profile.fee_rate else None,
        return_1m=indicator.return_1m,
        return_3m=indicator.return_3m,
        return_1y=indicator.return_1y,
        bars=[Bar(date=point.trade_date.isoformat(), close=point.close) for point in points[-120:]],
    )
