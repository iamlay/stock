from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from itertools import groupby

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    EtfShareDaily,
    Instrument,
    MarketDaily,
    PortfolioAccount,
    PortfolioEntry,
    RealtimeQuote,
    StockDividend,
    StockMetric,
    StockRealtimeQuote,
    StockWatchlist,
    User,
    UserNotification,
    WatchlistItem,
    WatchlistTarget,
)
from app.services.apns import dispatch_user_alert_pushes
from app.services.bollinger import compute_bollinger
from app.services.email import EmailNotConfigured, EmailSendError, send_email
from app.services.membership import has_premium_access
from app.services.portfolio_positions import project
from app.services.quote_freshness import is_etf_quote_fresh, is_realtime_quote_fresh


def _active_portfolio_holdings_by_user(
    session: Session,
) -> tuple[dict[int, set[str]], dict[int, set[str]]]:
    """Replay active non-archived portfolio ledgers to find each user's held stocks & ETFs."""
    rows = session.execute(
        select(PortfolioEntry, Instrument.type)
        .join(
            PortfolioAccount,
            (PortfolioAccount.id == PortfolioEntry.account_id)
            & (PortfolioAccount.user_id == PortfolioEntry.user_id),
        )
        .join(Instrument, Instrument.code == PortfolioEntry.code)
        .where(
            PortfolioAccount.is_archived.is_(False),
            Instrument.is_active.is_(True),
            Instrument.type.in_(["stock", "etf"]),
        )
        .order_by(PortfolioEntry.user_id, PortfolioEntry.account_id)
    ).all()

    held_stocks: dict[int, set[str]] = {}
    held_etfs: dict[int, set[str]] = {}
    for (user_id, _account_id), grp in groupby(
        rows, key=lambda pair: (pair[0].user_id, pair[0].account_id)
    ):
        group_list = list(grp)
        type_by_code = {entry.code: inst_type for entry, inst_type in group_list}
        for pos in project([entry for entry, _ in group_list]):
            if Decimal(pos["quantity"]) <= 0:
                continue
            code = pos["code"]
            if type_by_code.get(code) == "etf":
                held_etfs.setdefault(user_id, set()).add(code)
            else:
                held_stocks.setdefault(user_id, set()).add(code)
    return held_stocks, held_etfs


def _send_digest(user: User, lines: list[str]) -> bool:
    if not user.alert_email or not user.email or user.email_verified_at is None or not lines:
        return False
    try:
        send_email(
            user.email,
            "守息 标的提醒",
            "你关注的标的有新的提醒：\n\n" + "\n".join(f"- {line}" for line in lines),
        )
        return True
    except (EmailNotConfigured, EmailSendError):
        return False


def run_stock_alerts(session: Session, *, as_of: date | None = None) -> dict:
    """Create in-app alerts, email digests, and APNs pushes for watchlists, holdings & targets."""
    today = as_of or date.today()
    held_stocks_by_user, held_etfs_by_user = _active_portfolio_holdings_by_user(session)

    user_ids = set(session.scalars(select(WatchlistItem.user_id)).all())
    user_ids.update(session.scalars(select(StockWatchlist.user_id)).all())
    user_ids.update(session.scalars(select(WatchlistTarget.user_id)).all())
    user_ids.update(held_stocks_by_user.keys())
    user_ids.update(held_etfs_by_user.keys())
    if not user_ids:
        return {"users": 0, "notifications": 0, "emails": 0, "pushes": 0}

    users = session.scalars(
        select(User).where(User.id.in_(user_ids), User.status == "active")
    ).all()
    created_total = 0
    emails = 0
    pushes = 0
    iso = today.isocalendar()
    week_key = f"{iso.year}-W{iso.week:02d}"

    for user in users:
        watch_stock_codes = set(
            session.scalars(
                select(StockWatchlist.code).where(StockWatchlist.user_id == user.id)
            ).all()
        )
        held_stock_codes = held_stocks_by_user.get(user.id, set())
        stock_codes = sorted(watch_stock_codes | held_stock_codes)

        watch_etf_codes = set(
            session.scalars(
                select(WatchlistItem.code).where(WatchlistItem.user_id == user.id)
            ).all()
        )
        held_etf_codes = held_etfs_by_user.get(user.id, set())
        etf_codes = sorted(watch_etf_codes | held_etf_codes)

        targets = list(
            session.scalars(
                select(WatchlistTarget).where(WatchlistTarget.user_id == user.id)
            ).all()
        )

        existing = set(
            session.scalars(
                select(UserNotification.dedupe_key).where(
                    UserNotification.user_id == user.id
                )
            ).all()
        )
        lines: list[str] = []
        new_count = 0

        if stock_codes:
            stock_metrics = {
                item.code: item
                for item in session.scalars(
                    select(StockMetric).where(StockMetric.code.in_(stock_codes))
                ).all()
            }
            instruments = {
                item.code: item
                for item in session.scalars(
                    select(Instrument).where(Instrument.code.in_(stock_codes))
                ).all()
            }
            bars_by_code: dict[str, list[tuple[date, float]]] = {}
            for code, trade_date, close in session.execute(
                select(MarketDaily.code, MarketDaily.trade_date, MarketDaily.close)
                .where(
                    MarketDaily.code.in_(stock_codes),
                    MarketDaily.trade_date >= today - timedelta(days=900),
                )
                .order_by(MarketDaily.code, MarketDaily.trade_date)
            ).all():
                bars_by_code.setdefault(code, []).append((trade_date, float(close)))

            threshold = float(user.alert_price_pct or 5)
            for code in stock_codes:
                metric = stock_metrics.get(code)
                instrument = instruments.get(code)
                if metric is None or instrument is None or metric.change_pct is None:
                    continue
                change = float(metric.change_pct)
                if abs(change) < threshold:
                    continue
                key = f"price:{today.isoformat()}:{code}"
                if key in existing:
                    continue
                direction = "上涨" if change > 0 else "下跌"
                prefix = "持仓·" if code in held_stock_codes else ""
                title = f"{prefix}{instrument.name} 今日{direction} {abs(change):.2f}%"
                session.add(
                    UserNotification(
                        user_id=user.id,
                        type="price",
                        code=code,
                        title=title,
                        body=(
                            f"{code} {instrument.name} 今日涨跌 {change:+.2f}%，"
                            f"触发阈值 {threshold:g}%。"
                        ),
                        link=f"/stocks/{code}",
                        dedupe_key=key,
                    )
                )
                existing.add(key)
                lines.append(title)
                new_count += 1

            if user.alert_dividend:
                upcoming = session.scalars(
                    select(StockDividend).where(
                        StockDividend.code.in_(stock_codes),
                        StockDividend.ex_date > today,
                        StockDividend.ex_date <= today + timedelta(days=3),
                    )
                ).all()
                for dividend in upcoming:
                    key = f"dividend:{dividend.ex_date.isoformat()}:{dividend.code}"
                    if key in existing:
                        continue
                    instrument = instruments.get(dividend.code)
                    name = instrument.name if instrument else dividend.code
                    prefix = "持仓·" if dividend.code in held_stock_codes else ""
                    title = f"{prefix}{name} 将于 {dividend.ex_date.isoformat()} 除息"
                    session.add(
                        UserNotification(
                            user_id=user.id,
                            type="dividend",
                            code=dividend.code,
                            title=title,
                            body=(
                                f"{dividend.code} {name} 将于 {dividend.ex_date.isoformat()} 除息，"
                                f"每股现金 {float(dividend.cash_per_share):.4f} 元。"
                            ),
                            link=f"/stocks/{dividend.code}",
                            dedupe_key=key,
                        )
                    )
                    existing.add(key)
                    lines.append(title)
                    new_count += 1

            if user.alert_grid and has_premium_access(user):
                grid_yield = float(user.alert_grid_yield or 5)
                for code in stock_codes:
                    metric = stock_metrics.get(code)
                    instrument = instruments.get(code)
                    bars = bars_by_code.get(code, [])
                    if (
                        metric is None
                        or instrument is None
                        or metric.dividend_yield_ttm is None
                        or len(bars) < 2
                    ):
                        continue
                    ttm = float(metric.dividend_yield_ttm)
                    if ttm <= 0:
                        continue
                    _, prev_close = bars[-2]
                    latest_date, latest_close = bars[-1]
                    if latest_close <= 0:
                        continue
                    annual_cash = latest_close * ttm / 100
                    target = annual_cash / (grid_yield / 100)
                    if not (prev_close > target >= latest_close):
                        continue
                    key = f"grid:{latest_date.isoformat()}:{code}:{grid_yield:g}"
                    if key in existing:
                        continue
                    prefix = "持仓·" if code in held_stock_codes else ""
                    title = f"{prefix}{instrument.name} 跌破 {grid_yield:g}% 股息网格"
                    session.add(
                        UserNotification(
                            user_id=user.id,
                            type="grid",
                            code=code,
                            title=title,
                            body=(
                                f"{code} {instrument.name} 现价 {latest_close:.2f}，"
                                f"跌破 {grid_yield:g}% 目标价 {target:.2f}，"
                                f"当前 TTM 股息率约 {ttm:.2f}%。"
                            ),
                            link=f"/stocks/{code}?tab=grid",
                            dedupe_key=key,
                        )
                    )
                    existing.add(key)
                    lines.append(title)
                    new_count += 1

            if user.alert_resonance and has_premium_access(user):
                for code in stock_codes:
                    metric = stock_metrics.get(code)
                    instrument = instruments.get(code)
                    bars = bars_by_code.get(code, [])
                    if (
                        metric is None
                        or instrument is None
                        or metric.yield_percentile is None
                        or float(metric.yield_percentile) < 80
                        or len(bars) < 20
                    ):
                        continue
                    result = compute_bollinger(bars)
                    weekly = result["weekly"]
                    monthly = result["monthly"]
                    if weekly is None or monthly is None:
                        continue
                    low_positions = {"中下", "下轨下方"}
                    if (
                        weekly.position not in low_positions
                        or monthly.position not in low_positions
                    ):
                        continue
                    key = f"resonance:{week_key}:{code}"
                    if key in existing:
                        continue
                    prefix = "持仓·" if code in held_stock_codes else ""
                    title = f"{prefix}{instrument.name} 低估值 + 低位共振"
                    session.add(
                        UserNotification(
                            user_id=user.id,
                            type="resonance",
                            code=code,
                            title=title,
                            body=(
                                f"{code} {instrument.name} 10 年股息率分位 "
                                f"{float(metric.yield_percentile):.0f}%，"
                                f"周线 {weekly.position}、月线 {monthly.position}，"
                                "处于低估值与低位共振区间。"
                            ),
                            link=f"/stocks/{code}?tab=bollinger",
                            dedupe_key=key,
                        )
                    )
                    existing.add(key)
                    lines.append(title)
                    new_count += 1

        if etf_codes:
            latest_dates = (
                select(
                    EtfShareDaily.code,
                    func.max(EtfShareDaily.trade_date).label("trade_date"),
                )
                .where(EtfShareDaily.code.in_(etf_codes))
                .group_by(EtfShareDaily.code)
                .subquery()
            )
            rows = session.scalars(
                select(EtfShareDaily)
                .join(
                    latest_dates,
                    (EtfShareDaily.code == latest_dates.c.code)
                    & (EtfShareDaily.trade_date == latest_dates.c.trade_date),
                )
                .where(EtfShareDaily.code.in_(etf_codes))
            ).all()
            etf_names = {
                item.code: item.name
                for item in session.scalars(
                    select(Instrument).where(Instrument.code.in_(etf_codes))
                ).all()
            }
            threshold = float(user.alert_price_pct or 5)
            for row in rows:
                change = float(row.change_pct or 0)
                if abs(change) < threshold:
                    continue
                key = f"price:{today.isoformat()}:{row.code}"
                if key in existing:
                    continue
                name = etf_names.get(row.code, row.code)
                direction = "上涨" if change > 0 else "下跌"
                prefix = "持仓·" if row.code in held_etf_codes else ""
                title = f"{prefix}{name} 今日{direction} {abs(change):.2f}%"
                session.add(
                    UserNotification(
                        user_id=user.id,
                        type="price",
                        code=row.code,
                        title=title,
                        body=(
                            f"{row.code} {name} 今日涨跌 {change:+.2f}%，"
                            f"触发阈值 {threshold:g}%。"
                        ),
                        link=f"/etf/{row.code}",
                        dedupe_key=key,
                    )
                )
                existing.add(key)
                lines.append(title)
                new_count += 1

        if targets:
            target_codes = sorted({item.code for item in targets})
            target_instruments = {
                item.code: item
                for item in session.scalars(
                    select(Instrument).where(Instrument.code.in_(target_codes))
                ).all()
            }
            target_metrics = {
                item.code: item
                for item in session.scalars(
                    select(StockMetric).where(StockMetric.code.in_(target_codes))
                ).all()
            }
            target_stock_quotes = {
                item.code: item
                for item in session.scalars(
                    select(StockRealtimeQuote).where(StockRealtimeQuote.code.in_(target_codes))
                ).all()
            }
            target_etf_quotes = {
                item.code: item
                for item in session.scalars(
                    select(RealtimeQuote).where(RealtimeQuote.code.in_(target_codes))
                ).all()
            }
            latest_bar_sub = (
                select(
                    MarketDaily.code,
                    func.max(MarketDaily.trade_date).label("trade_date"),
                )
                .where(MarketDaily.code.in_(target_codes))
                .group_by(MarketDaily.code)
                .subquery()
            )
            target_latest_bars = {
                row.code: (row.trade_date, float(row.close))
                for row in session.scalars(
                    select(MarketDaily)
                    .join(
                        latest_bar_sub,
                        (MarketDaily.code == latest_bar_sub.c.code)
                        & (MarketDaily.trade_date == latest_bar_sub.c.trade_date),
                    )
                    .where(MarketDaily.code.in_(target_codes))
                ).all()
            }

            for target in targets:
                instrument = target_instruments.get(target.code)
                if instrument is None:
                    continue
                is_etf = instrument.type == "etf"
                bar_info = target_latest_bars.get(target.code)
                latest_bar_date = bar_info[0] if bar_info is not None else None
                latest_bar_close = bar_info[1] if bar_info is not None else 0.0

                current_price = 0.0
                metric = target_metrics.get(target.code)
                if is_etf:
                    etf_quote = target_etf_quotes.get(target.code)
                    if (
                        etf_quote is not None
                        and float(etf_quote.price) > 0
                        and is_etf_quote_fresh(etf_quote.trade_date, latest_bar_date)
                    ):
                        current_price = float(etf_quote.price)
                    elif latest_bar_close > 0:
                        current_price = latest_bar_close
                else:
                    stock_quote = target_stock_quotes.get(target.code)
                    has_metric_price = (
                        metric is not None and metric.price is not None and float(metric.price) > 0
                    )
                    if (
                        stock_quote is not None
                        and float(stock_quote.price) > 0
                        and is_realtime_quote_fresh(
                            stock_quote.quote_time,
                            metric.updated_at if has_metric_price and metric is not None else None,
                        )
                    ):
                        current_price = float(stock_quote.price)
                    elif has_metric_price and metric is not None and metric.price is not None:
                        current_price = float(metric.price)
                    elif latest_bar_close > 0:
                        current_price = latest_bar_close

                if current_price <= 0:
                    continue

                effective_target_price = round(float(target.target_price), 2)
                target_yield = (
                    float(target.target_yield_pct)
                    if target.target_yield_pct is not None
                    else None
                )
                current_yield: float | None = None
                if (
                    target.mode == "yield"
                    and target_yield is not None
                    and target_yield > 0
                    and metric is not None
                    and metric.price is not None
                    and float(metric.price) > 0
                    and metric.dividend_yield_ttm is not None
                    and float(metric.dividend_yield_ttm) > 0
                ):
                    annual_cash = float(metric.price) * float(metric.dividend_yield_ttm) / 100.0
                    effective_target_price = round(annual_cash / (target_yield / 100.0), 2)
                    current_yield = round(annual_cash / current_price * 100.0, 2)

                if effective_target_price <= 0 or current_price > effective_target_price:
                    continue

                key = f"target:{week_key}:{target.code}:{target.mode}:{effective_target_price:.2f}"
                if key in existing:
                    continue

                is_held = target.code in held_stock_codes or target.code in held_etf_codes
                prefix = "持仓·" if is_held else ""
                if target.mode == "yield" and target_yield is not None:
                    title = f"{prefix}{instrument.name} 触及 {target_yield:g}% 目标息率买点"
                    yield_suffix = (
                        f"（当前息率约 {current_yield:.2f}%）" if current_yield is not None else ""
                    )
                    body = (
                        f"{target.code} {instrument.name} 现价 ¥{current_price:.2f}，"
                        f"已触及目标息率 {target_yield:g}% 对应买点 ¥{effective_target_price:.2f}"
                        f"{yield_suffix}。"
                    )
                else:
                    title = f"{prefix}{instrument.name} 触及 ¥{effective_target_price:.2f} 心选买点"
                    body = (
                        f"{target.code} {instrument.name} 现价 ¥{current_price:.2f}，"
                        f"已触及你设定的心选买点 ¥{effective_target_price:.2f}。"
                    )
                session.add(
                    UserNotification(
                        user_id=user.id,
                        type="target",
                        code=target.code,
                        title=title,
                        body=body,
                        link=f"/etf/{target.code}" if is_etf else f"/stocks/{target.code}",
                        dedupe_key=key,
                    )
                )
                existing.add(key)
                lines.append(title)
                new_count += 1

        if new_count:
            session.flush()
            created_total += new_count
            if _send_digest(user, lines):
                emails += 1
            unread = len(
                session.scalars(
                    select(UserNotification.id).where(
                        UserNotification.user_id == user.id,
                        UserNotification.read_at.is_(None),
                    )
                ).all()
            )
            push_title = lines[0] if len(lines) == 1 else f"守息 有 {len(lines)} 条新提醒"
            push_body = lines[0] if len(lines) == 1 else "；".join(lines[:3])
            pushes += dispatch_user_alert_pushes(
                session,
                user_id=user.id,
                title=push_title,
                body=push_body,
                route="/notifications",
                badge=unread,
            )

    session.commit()
    return {
        "users": len(users),
        "notifications": created_total,
        "emails": emails,
        "pushes": pushes,
    }
