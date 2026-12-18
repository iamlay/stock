"""Taiwan market ETL pipeline (curated TWSE/TPEx universe, EOD post-market sync)."""

from __future__ import annotations

import logging
import time
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.db.models import (
    DataJob,
    DataQualityCheck,
    EtfProfile,
    Instrument,
    MarketDaily,
    StockDividend,
    StockMetric,
    StockProfile,
    TradingCalendar,
)
from app.settings import settings
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from etl.pipeline import sync_calendar
from etl.sources.tw_market import (
    TwBar,
    TwDividend,
    fetch_tpex_upcoming_dividends,
    fetch_tw_bars_finmind,
    fetch_tw_dividends_finmind,
    fetch_twse_issued_shares,
    fetch_twse_upcoming_dividends,
    fetch_twse_valuations,
    ttm_tw_yield,
)
from etl.tw_universe import TW_BY_CODE, TW_UNIVERSE, TwInstrumentSeed

logger = logging.getLogger(__name__)
TAIPEI = ZoneInfo("Asia/Taipei")


def _select_seeds(codes: list[str] | None = None) -> list[TwInstrumentSeed]:
    if not codes:
        return list(TW_UNIVERSE)
    out: list[TwInstrumentSeed] = []
    for raw in codes:
        key = raw.strip().upper()
        if key in TW_BY_CODE:
            out.append(TW_BY_CODE[key])
    return out


def seed_tw_universe(session: Session, *, codes: list[str] | None = None) -> int:
    """Idempotently upsert curated Taiwan ETFs and stocks."""
    seeds = _select_seeds(codes)
    if not seeds:
        return 0
    target_codes = [s.code for s in seeds]
    instruments = {
        row.code: row
        for row in session.scalars(
            select(Instrument).where(Instrument.code.in_(target_codes))
        ).all()
    }
    etf_profiles = {
        row.code: row
        for row in session.scalars(
            select(EtfProfile).where(EtfProfile.code.in_(target_codes))
        ).all()
    }
    stock_profiles = {
        row.code: row
        for row in session.scalars(
            select(StockProfile).where(StockProfile.code.in_(target_codes))
        ).all()
    }

    for seed in seeds:
        inst = instruments.get(seed.code)
        if inst is None:
            inst = Instrument(
                code=seed.code,
                name=seed.name,
                type=seed.type,
                market="TW",
                currency="TWD",
                exchange=seed.exchange,
                lot_size=seed.lot_size,
                is_active=True,
            )
            session.add(inst)
            instruments[seed.code] = inst
        else:
            inst.name = seed.name
            inst.type = seed.type
            inst.market = "TW"
            inst.currency = "TWD"
            inst.exchange = seed.exchange
            inst.lot_size = seed.lot_size
            inst.is_active = True

    # Flush parent Instrument rows before inserting child profile rows (PostgreSQL FK order).
    session.flush()

    for seed in seeds:
        if seed.type == "etf":
            extra = {"dividend_freq": seed.dividend_freq} if seed.dividend_freq else {}
            prof = etf_profiles.get(seed.code)
            if prof is None:
                session.add(
                    EtfProfile(
                        code=seed.code,
                        category=seed.category,
                        tracked_index=seed.tracked_index,
                        valuation_index=None,
                        extra=extra,
                    )
                )
            else:
                prof.category = seed.category
                prof.tracked_index = seed.tracked_index
                merged = dict(prof.extra or {})
                if seed.dividend_freq:
                    merged["dividend_freq"] = seed.dividend_freq
                prof.extra = merged
        else:
            sprof = stock_profiles.get(seed.code)
            if sprof is None:
                session.add(
                    StockProfile(
                        code=seed.code,
                        industry=seed.category,
                        industry_source="curated_tw",
                        market=seed.exchange,
                        is_st=False,
                        status="active",
                    )
                )
            else:
                sprof.industry = seed.category
                sprof.market = seed.exchange
                sprof.is_st = False
                sprof.status = "active"

    if codes is None:
        session.execute(
            update(Instrument)
            .where(Instrument.market == "TW", Instrument.code.notin_(target_codes))
            .values(is_active=False)
        )
    session.commit()
    return len(seeds)


def _replace_tw_bars(session: Session, code: str, bars: list[TwBar]) -> int:
    if not bars:
        return 0
    first, last = bars[0].trade_date, bars[-1].trade_date
    # Look up the previous close strictly before `first` so daily change_pct stays accurate.
    prior_close = session.scalar(
        select(MarketDaily.close)
        .where(MarketDaily.code == code, MarketDaily.trade_date < first)
        .order_by(MarketDaily.trade_date.desc())
        .limit(1)
    )
    prev = float(prior_close) if prior_close is not None else None
    session.execute(
        delete(MarketDaily).where(
            MarketDaily.code == code,
            MarketDaily.trade_date >= first,
            MarketDaily.trade_date <= last,
        )
    )
    rows: list[dict] = []
    for bar in bars:
        amp = ((bar.high - bar.low) / prev * 100.0) if prev and prev > 0 else None
        rows.append(
            {
                "code": code,
                "trade_date": bar.trade_date,
                "open": bar.open,
                "high": bar.high,
                "low": bar.low,
                "close": bar.close,
                "prev_close": prev,
                "volume": bar.volume,
                "amount": bar.amount,
                "amplitude": round(amp, 4) if amp is not None else None,
                "adj_factor": 1,
                "source": bar.source,
            }
        )
        prev = bar.close
    session.bulk_insert_mappings(MarketDaily, rows)
    return len(rows)


def sync_tw_bars(
    session: Session,
    *,
    start: date,
    end: date | None = None,
    codes: list[str] | None = None,
    delay: float = 0.35,
    token: str | None = None,
) -> dict:
    seeds = _select_seeds(codes)
    effective_token = token or settings.finmind_token or None
    job = DataJob(
        job_name="tw_bars",
        status="running",
        params={"start": start.isoformat(), "end": end.isoformat() if end else None, "count": len(seeds)},
    )
    session.add(job)
    session.commit()

    total_rows = 0
    synced = 0
    errors: list[str] = []
    all_dates: set[date] = set()

    for seed in seeds:
        try:
            bars = fetch_tw_bars_finmind(seed.raw_code, start, end, token=effective_token)
            written = _replace_tw_bars(session, seed.code, bars)
            session.commit()
            total_rows += written
            synced += 1
            all_dates.update(b.trade_date for b in bars)
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            errors.append(f"{seed.code}: {exc}")
        if delay > 0:
            time.sleep(delay)

    cal_added = sync_calendar(session, all_dates, market="TW", source="finmind") if all_dates else 0

    job = session.get(DataJob, job.id)
    if job is not None:
        job.rows_written = total_rows
        job.status = "success" if not errors else ("warning" if synced > 0 else "failed")
        job.error = "\n".join(errors[:20])[:2000] if errors else None
        job.finished_at = datetime.now(UTC)
        session.commit()

    return {
        "codes": len(seeds),
        "synced": synced,
        "rows": total_rows,
        "calendar_added": cal_added,
        "errors": errors,
    }


def _dedupe_dividends(items: list[TwDividend]) -> list[TwDividend]:
    seen: set[tuple[date | None, str]] = set()
    out: list[TwDividend] = []
    for item in items:
        key = (item.ex_date, item.plan)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def sync_tw_dividends(
    session: Session,
    *,
    start: date = date(2018, 1, 1),
    codes: list[str] | None = None,
    include_upcoming: bool = True,
    delay: float = 0.35,
    token: str | None = None,
) -> dict:
    seeds = _select_seeds(codes)
    effective_token = token or settings.finmind_token or None
    job = DataJob(
        job_name="tw_dividends",
        status="running",
        params={"start": start.isoformat(), "count": len(seeds)},
    )
    session.add(job)
    session.commit()

    upcoming_twse: dict[str, list[TwDividend]] = {}
    upcoming_tpex: dict[str, list[TwDividend]] = {}
    warnings: list[str] = []
    if include_upcoming:
        try:
            upcoming_twse = fetch_twse_upcoming_dividends()
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"twse_upcoming: {exc}")
        try:
            upcoming_tpex = fetch_tpex_upcoming_dividends()
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"tpex_upcoming: {exc}")

    total_written = 0
    synced = 0
    errors: list[str] = []

    for seed in seeds:
        try:
            divs = fetch_tw_dividends_finmind(
                seed.raw_code, start, freq=seed.dividend_freq, token=effective_token
            )
            extra = upcoming_twse.get(seed.raw_code, []) or upcoming_tpex.get(seed.raw_code, [])
            existing_ex = {d.ex_date for d in divs if d.ex_date is not None}
            for up in extra:
                if up.ex_date is not None and up.ex_date not in existing_ex:
                    divs.append(up)
                    existing_ex.add(up.ex_date)

            merged = _dedupe_dividends(divs)
            if merged:
                session.execute(
                    delete(StockDividend).where(
                        StockDividend.code == seed.code,
                        StockDividend.source.in_(["finmind", "twse", "tpex"]),
                    )
                )
                session.bulk_insert_mappings(
                    StockDividend,
                    [
                        {
                            "code": seed.code,
                            "ex_date": d.ex_date,
                            "notice_date": d.announce_date,
                            "report_date": d.payment_date,
                            "progress": d.progress,
                            "fiscal_year": d.fiscal_year,
                            "cash_per_share": d.cash_per_share,
                            "currency": "TWD",
                            "plan": d.plan[:128],
                            "is_special": False,
                            "is_one_off": False,
                            "source": d.source,
                        }
                        for d in merged
                    ],
                )
                session.commit()
                total_written += len(merged)
            synced += 1
        except Exception as exc:  # noqa: BLE001
            session.rollback()
            errors.append(f"{seed.code}: {exc}")
        if delay > 0:
            time.sleep(delay)

    job = session.get(DataJob, job.id)
    if job is not None:
        job.rows_written = total_written
        job.status = "success" if not errors else ("warning" if synced > 0 else "failed")
        combined = errors + warnings
        job.error = "\n".join(combined[:20])[:2000] if combined else None
        job.finished_at = datetime.now(UTC)
        session.commit()

    return {
        "codes": len(seeds),
        "synced": synced,
        "written": total_written,
        "warnings": warnings,
        "errors": errors,
    }


def refresh_tw_metrics(
    session: Session,
    *,
    codes: list[str] | None = None,
    as_of: date | None = None,
    fetch_valuation: bool = True,
) -> int:
    """Recompute price, change_pct, yields, and TWSE valuation/market cap for TW stocks."""
    today = as_of or datetime.now(TAIPEI).date()
    query = select(Instrument.code).where(
        Instrument.market == "TW",
        Instrument.type == "stock",
        Instrument.is_active.is_(True),
    )
    if codes:
        query = query.where(Instrument.code.in_(codes))
    target_codes = list(session.scalars(query).all())
    if not target_codes:
        return 0

    valuations = {}
    shares_map: dict[str, int] = {}
    if fetch_valuation and any(c.endswith(".TW") for c in target_codes):
        try:
            valuations = fetch_twse_valuations()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch TWSE valuations (keeping existing): %s", exc)
        try:
            shares_map = fetch_twse_issued_shares()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch TWSE issued shares (keeping existing): %s", exc)

    existing_metrics = {
        m.code: m
        for m in session.scalars(
            select(StockMetric).where(StockMetric.code.in_(target_codes))
        ).all()
    }
    divs_by_code: dict[str, list[StockDividend]] = {c: [] for c in target_codes}
    for row in session.scalars(
        select(StockDividend).where(StockDividend.code.in_(target_codes))
    ).all():
        divs_by_code[row.code].append(row)

    updated = 0
    for code in target_codes:
        recent = list(
            session.scalars(
                select(MarketDaily)
                .where(MarketDaily.code == code)
                .order_by(MarketDaily.trade_date.desc())
                .limit(2)
            ).all()
        )
        if not recent:
            continue
        latest = recent[0]
        price = float(latest.close)
        prev = float(latest.prev_close) if latest.prev_close is not None else (
            float(recent[1].close) if len(recent) > 1 else None
        )
        change_pct = ((price - prev) / prev * 100.0) if prev and prev > 0 else 0.0

        tw_divs = [
            TwDividend(
                ex_date=d.ex_date,
                payment_date=d.report_date,
                announce_date=d.notice_date,
                fiscal_year=d.fiscal_year,
                cash_per_share=float(d.cash_per_share),
                stock_dividend=0.0,
                plan=d.plan,
                progress=d.progress,
                source=d.source,
            )
            for d in divs_by_code[code]
        ]
        ttm_pct, _ = ttm_tw_yield(tw_divs, price, as_of=today)
        past = [d for d in tw_divs if d.ex_date is not None and d.ex_date <= today and d.cash_per_share > 0]
        last_ex = max((d.ex_date for d in past), default=None)

        by_year: dict[int, float] = {}
        for d in past:
            by_year[d.fiscal_year] = by_year.get(d.fiscal_year, 0.0) + d.cash_per_share
        latest_fy = max(by_year.keys(), default=None)
        fy_yield = round((by_year[latest_fy] / price) * 100.0, 4) if latest_fy and price > 0 else None
        ly_cash = sum(d.cash_per_share for d in past if d.ex_date and d.ex_date.year == today.year - 1)
        ly_yield = round((ly_cash / price) * 100.0, 4) if ly_cash > 0 and price > 0 else fy_yield

        metric = existing_metrics.get(code)
        if metric is None:
            metric = StockMetric(code=code)
            session.add(metric)
        metric.price = price
        metric.change_pct = round(change_pct, 4)
        metric.dividend_yield_ttm = ttm_pct
        metric.dividend_yield_fy = fy_yield
        metric.dividend_yield_ly = ly_yield
        metric.last_ex_date = last_ex
        if code.endswith(".TW"):
            raw_code = code[:-3]
            if raw_code in valuations:
                val = valuations[raw_code]
                metric.pe_ttm = val.pe_ttm
                metric.pb = val.pb
            shares = shares_map.get(raw_code)
            if shares and price > 0:
                # Stored in hundred millions (亿元), matching A-share market_cap unit.
                metric.market_cap = round(price * shares / 100_000_000, 2)
        updated += 1

    session.commit()
    return updated


def run_tw_quality(session: Session) -> dict:
    today = datetime.now(TAIPEI).date()
    total = session.scalar(
        select(func.count()).select_from(Instrument).where(
            Instrument.market == "TW", Instrument.is_active.is_(True)
        )
    ) or 0
    latest_cal = session.scalar(
        select(func.max(TradingCalendar.trade_date)).where(TradingCalendar.market == "TW")
    )
    stale = latest_cal is None or (today - latest_cal) > timedelta(days=5)
    missing_bars = session.scalar(
        select(func.count())
        .select_from(Instrument)
        .where(
            Instrument.market == "TW",
            Instrument.is_active.is_(True),
            Instrument.code.notin_(select(MarketDaily.code).distinct()),
        )
    ) or 0

    status = "pass"
    if total == 0 or missing_bars == total:
        status = "fail"
    elif stale or missing_bars > 0:
        status = "warning"

    detail = {
        "active_instruments": int(total),
        "latest_trade_date": latest_cal.isoformat() if latest_cal else None,
        "missing_bars": int(missing_bars),
        "stale": stale,
    }
    session.add(DataQualityCheck(check_name="tw_market_health", status=status, detail=detail))
    session.commit()
    return {"status": status, **detail}
