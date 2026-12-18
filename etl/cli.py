from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from app.db.models import (
    DataJob,
    DataQualityCheck,
    StockDividend,
    StockMetric,
    StockProfile,
)
from app.db.session import SessionLocal
from app.services.alerts import run_stock_alerts
from app.services.apns import missing_apns_env_fields
from app.services.invites import expire_invites
from app.services.status import collect_status
from app.settings import settings
from sqlalchemy import desc, func, select

from etl.industry_phase0 import print_report as print_industry_report
from etl.industry_phase0 import run_probe as run_industry_probe
from etl.phase0 import print_report, run_probe
from etl.pipeline import (
    is_trading_session,
    seed_universe,
    sync_all,
    sync_calendar,
    sync_code,
    sync_quotes,
    sync_shares,
    sync_stock_watchlist_quotes,
    sync_valuation,
)
from etl.sources.sina_stock import fetch_stock_universe as fetch_sina_stocks
from etl.stock_quality import (
    run_stock_quality,
    write_quality_checks,
)
from etl.stock_quality import (
    write_report as write_quality_report,
)
from etl.stocks import (
    enrich_stock_industries,
    enrich_stock_industry_details,
    refresh_stock_metrics,
    refresh_yield_percentiles,
    sync_stock_bars_batch,
    sync_stock_daily,
    sync_stock_dividends,
    sync_stock_dividends_bulk,
    sync_stock_financials_batch,
    sync_stock_pilot,
    sync_stock_quote,
    upsert_stock_universe,
)
from etl.tw_phase0 import print_tw_report, run_tw_probe
from etl.tw_stocks import (
    refresh_tw_metrics,
    run_tw_quality,
    seed_tw_universe,
    sync_tw_bars,
    sync_tw_dividends,
)
from etl.universe import ETF_BY_CODE, ETF_UNIVERSE


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def cmd_seed(_: argparse.Namespace) -> int:
    with SessionLocal() as session:
        count = seed_universe(session)
    print(f"seeded {count} ETFs")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    codes = [item.strip() for item in args.codes.split(",") if item.strip()] if args.codes else []
    unknown = [code for code in codes if code not in ETF_BY_CODE]
    if unknown:
        print(f"unknown codes: {', '.join(unknown)}", file=sys.stderr)
        return 2

    with SessionLocal() as session:
        seed_universe(session)
        targets = codes or [seed.code for seed in ETF_UNIVERSE]
        failures = 0
        all_dates: set[date] = set()

        for code in targets:
            try:
                result = sync_code(session, code, args.start, args.end)
                all_dates.update(result.dates)
                marker = "OK " if result.status == "success" else "WARN"
                print(f"{marker} {code} rows={result.rows} status={result.status}")
                for check in result.failures:
                    print(f"     ! {check.name}: {check.detail}")
            except Exception as exc:  # noqa: BLE001 - report and continue
                failures += 1
                print(f"FAIL {code}: {exc}", file=sys.stderr)

        if not args.skip_calendar:
            added = sync_calendar(session, all_dates)
            print(f"calendar: +{added} dates")

    return 1 if failures else 0


def cmd_status(_: argparse.Namespace) -> int:
    with SessionLocal() as session:
        status = collect_status(session)
    for key, value in status.items():
        print(f"{key:24} {value}")
    return 0


def cmd_quality(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        rows = session.execute(
            select(DataQualityCheck, DataJob)
            .join(DataJob, DataQualityCheck.job_id == DataJob.id, isouter=True)
            .order_by(desc(DataQualityCheck.id))
            .limit(args.limit)
        ).all()

    if not rows:
        print("no quality checks yet")
        return 0

    for check, job in rows:
        code = (job.params or {}).get("code", "?") if job else "?"
        print(f"{check.created_at:%Y-%m-%d %H:%M} {code:8} {check.check_name:22} {check.status:6} {check.detail}")
    return 0


def cmd_sync_shares(args: argparse.Namespace) -> int:
    codes = [item.strip() for item in args.codes.split(",") if item.strip()] if args.codes else None
    with SessionLocal() as session:
        seed_universe(session)
        result = sync_shares(session, codes)

    print(f"shares rows={result['rows']} status={result['status']} latest={result['latest']}")
    for check in result["checks"]:
        if check.status != "pass":
            print(f"  {check.status.upper()} {check.name}: {check.detail}")
    return 0


def cmd_sync_quotes(args: argparse.Namespace) -> int:
    codes = [item.strip() for item in args.codes.split(",") if item.strip()] if args.codes else None
    with SessionLocal() as session:
        seed_universe(session)
        if not args.force and not is_trading_session(session):
            print("skip: outside A-share trading session")
            return 0
        result = sync_quotes(session, codes)
    print(f"quotes rows={result['quotes']} latest={result['latest']}")
    return 0


def cmd_cron(args: argparse.Namespace) -> int:
    stock_quotes = None
    stock_error = None
    with SessionLocal() as session:
        seed_universe(session)
        expired = expire_invites(session)
        quotes = None
        if args.force or is_trading_session(session):
            quotes = sync_quotes(session)
            try:
                stock_quotes = sync_stock_watchlist_quotes(session)
            except Exception as exc:  # noqa: BLE001
                stock_error = str(exc)[:300]

    if quotes is None:
        print(f"cron: quotes skipped, expired_invites={expired}")
    else:
        print(
            f"cron: quotes={quotes['quotes']} latest={quotes['latest']} "
            f"expired_invites={expired}"
        )
    if stock_quotes is not None:
        print(
            f"cron: stock_watchlist codes={stock_quotes['codes']} "
            f"quotes={stock_quotes['quotes']}"
        )
    elif stock_error:
        print(f"cron: stock_watchlist failed={stock_error}")
    return 0


def cmd_stock_watchlist_quotes(args: argparse.Namespace) -> int:
    codes = (
        [item.strip() for item in args.codes.split(",") if item.strip()]
        if args.codes
        else None
    )
    with SessionLocal() as session:
        if not args.force and not is_trading_session(session):
            print("skip: outside A-share trading session")
            return 0
        result = sync_stock_watchlist_quotes(session, codes)
    print(
        f"stock watchlist quotes codes={result['codes']} "
        f"rows={result['quotes']} latest={result['latest']}"
    )
    return 0


def cmd_stock_probe(args: argparse.Namespace) -> int:
    out = Path(args.out)
    report = run_probe(
        samples=args.samples,
        bars=args.bars,
        out_path=out,
        max_pages=args.max_pages,
    )
    print_report(report, out)
    return 0


def cmd_stock_industry_probe(args: argparse.Namespace) -> int:
    out = Path(args.out)
    report = run_industry_probe(
        samples=args.samples,
        max_nodes=args.max_nodes,
        out_path=out,
    )
    print_industry_report(report, out)
    return 0


def cmd_stock_universe(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        total, rows = fetch_sina_stocks()
        codes = upsert_stock_universe(session, rows, limit=args.limit)
    print(f"stocks universe={total} stored={len(codes)} limit={args.limit}")
    return 0


def cmd_stock_dividends(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        query = (
            select(StockProfile.code)
            .join(StockMetric, StockMetric.code == StockProfile.code)
            .where(StockProfile.status == "active")
            .order_by(StockMetric.market_cap.desc())
        )
        if args.limit:
            query = query.limit(args.limit)
        codes = list(session.scalars(query).all())
        result = sync_stock_dividends(session, codes, delay=args.delay)
        refreshed = refresh_stock_metrics(session, codes)
    print(
        f"stock dividends codes={result['codes']} written={result['written']} "
        f"errors={len(result['errors'])} metrics={refreshed}"
    )
    return 1 if result["errors"] and args.strict else 0


def cmd_stock_dividends_bulk(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        result = sync_stock_dividends_bulk(session, days=args.days)
    print(
        f"stock dividends bulk codes={result['codes']} records={result['records']} "
        f"written={result['written']} metrics={result.get('metrics', 0)}"
    )
    return 0


def cmd_stock_financials(args: argparse.Namespace) -> int:
    codes = [item.strip() for item in args.codes.split(",") if item.strip()] if args.codes else None
    with SessionLocal() as session:
        result = sync_stock_financials_batch(
            session,
            limit=args.limit,
            codes=codes,
            delay=args.delay,
            shard_index=args.shard_index,
            shard_count=args.shard_count,
            force=args.force,
        )
    print(
        f"stock financials selected={result['selected']} skipped={result['skipped']} "
        f"written={result['written']} updated={result['updated']} "
        f"errors={len(result['errors'])}"
    )
    for error in result["errors"][:5]:
        print(f"  {error['code']}: {error['error']}", file=sys.stderr)
    return 1 if result["errors"] and args.strict else 0


def cmd_stock_metrics(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        codes = None
        if args.limit:
            codes = list(
                session.scalars(
                    select(StockMetric.code)
                    .order_by(StockMetric.market_cap.desc())
                    .limit(args.limit)
                ).all()
            )
        refreshed = refresh_stock_metrics(session, codes)
    print(f"stock metrics refreshed={refreshed}")
    return 0


def cmd_stock_sync(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        result = sync_stock_quote(session, args.code)
    print(f"stock sync {args.code} dividends={result['written']} errors={len(result['errors'])}")
    return 1 if result["errors"] else 0


def cmd_stock_pilot(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        result = sync_stock_pilot(
            session,
            limit=args.limit,
            dividend_limit=args.dividend_limit,
            delay=args.delay,
        )
    print(
        f"stock pilot universe={result['universe']} stored={result['stored']} "
        f"dividend_codes={result['dividend_codes']} dividends={result['dividends']} "
        f"errors={len(result['errors'])} metrics={result['metrics']}"
    )
    return 0


def cmd_stock_status(_: argparse.Namespace) -> int:
    with SessionLocal() as session:
        profiles = session.scalar(select(func.count()).select_from(StockProfile)) or 0
        metrics = session.scalar(select(func.count()).select_from(StockMetric)) or 0
        dividends = session.scalar(select(func.count()).select_from(StockDividend)) or 0
        with_yield = (
            session.scalar(
                select(func.count())
                .select_from(StockMetric)
                .where(StockMetric.dividend_yield_ttm.is_not(None))
            )
            or 0
        )
        st_count = (
            session.scalar(
                select(func.count()).select_from(StockProfile).where(StockProfile.is_st.is_(True))
            )
            or 0
        )
    print(
        f"stocks profiles={profiles} metrics={metrics} dividends={dividends} "
        f"with_yield={with_yield} st={st_count}"
    )
    return 0


def _format_source_summary(sources: dict[str, int] | None) -> str:
    if not sources:
        return ""
    return " (" + " ".join(f"{name}={count}" for name, count in sorted(sources.items())) + ")"


def cmd_stock_bars(args: argparse.Namespace) -> int:
    codes = [item.strip() for item in args.codes.split(",") if item.strip()] if args.codes else None

    def _report_progress(info: dict) -> None:
        suffix = _format_source_summary(info.get("sources"))
        print(
            f"stock bars progress {info['index']}/{info['selected']} "
            f"updated={info['updated']} skipped={info['skipped']} "
            f"errors={info['errors']}{suffix}",
            flush=True,
        )

    with SessionLocal() as session:
        result = sync_stock_bars_batch(
            session,
            limit=args.limit,
            codes=codes,
            force=args.force,
            days=args.days,
            delay=args.delay,
            on_progress=_report_progress,
        )
    suffix = _format_source_summary(result.get("sources"))
    print(
        f"stock bars selected={result['selected']} updated={result['updated']} "
        f"skipped={result['skipped']} errors={len(result['errors'])}{suffix}"
    )
    aborted_reason = result.get("aborted_reason")
    if aborted_reason:
        print(f"  ABORTED {aborted_reason}")
    for error in result["errors"][:10]:
        print(f"  ERROR {error}")
    if aborted_reason:
        return 1
    attempted = result["updated"] + len(result["errors"])
    if attempted > 0 and len(result["errors"]) / attempted > 0.2:
        return 1
    return 0


def cmd_stock_yield_percentile(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        result = refresh_yield_percentiles(
            session,
            limit=args.limit,
            days=args.days,
        )
    print(
        f"yield percentile selected={result['selected']} "
        f"updated={result['updated']} insufficient={result['insufficient']}"
    )
    return 0


def cmd_stock_industry_detail(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        result = enrich_stock_industry_details(
            session,
            limit=args.limit,
            delay=args.delay,
        )
    print(
        f"stock industry detail selected={result['selected']} "
        f"updated={result['updated']} errors={len(result['errors'])}"
    )
    return 0


def cmd_stock_quality(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        report = run_stock_quality(session, limit=args.limit)
        if args.write:
            write_quality_checks(session, report)
    write_quality_report(report, Path(args.out))
    summary = report["summary"]
    print(
        f"stock quality metrics={summary['metrics']} st={summary['st']} "
        f"issues={summary['issues']} fail={summary['fail']} warn={summary['warn']}"
    )
    for name, check in summary["checks"].items():
        print(f"  {check['status'].upper():4} {name:20} count={check['count']}")
    print("top yields:")
    for item in summary["top_yields"][:10]:
        print(
            f"  {item['code']} {item['name']} "
            f"ttm={item['yield_ttm']} fy={item['yield_fy']} price={item['price']}"
        )
    print(f"report: {args.out}")
    if args.fail_on_fail and summary["fail"] > 0:
        return 1
    return 0


def cmd_stock_industry(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        result = enrich_stock_industries(
            session,
            limit=args.limit,
            include_sina=not args.skip_sina,
            sina_only=args.sina_only,
            sina_prefix=args.sina_prefix,
            overwrite=args.overwrite,
            delay=args.delay,
        )
    print(
        f"stock industry selected={result['selected']} sina={result['sina']} "
        f"eastmoney={result['eastmoney']} errors={len(result['errors'])}"
    )
    return 0


def cmd_stock_daily(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        result = sync_stock_daily(
            session,
            include_dividends=args.dividends,
            dividend_limit=args.dividend_limit,
            delay=args.delay,
            sync_bars=not args.skip_bars,
        )
    print(
        f"stock daily universe={result['universe']} matched={result['matched']} "
        f"dividends={result['dividends']} errors={len(result['errors'])} "
        f"metrics={result['metrics']} bars={result['bars_written']} "
        f"bar_date={result['bar_date']} ex_div={result['ex_dividend_refreshed']}"
    )
    for error in result["bar_errors"][:10]:
        print(f"  BAR ERROR {error}", file=sys.stderr)
    return 0


def cmd_sync_valuation(_: argparse.Namespace) -> int:
    with SessionLocal() as session:
        seed_universe(session)
        result = sync_valuation(session)

    print(f"valuation rows={result['rows']} status={result['status']} latest={result['latest']}")
    for check in result["checks"]:
        if check.status != "pass":
            print(f"  {check.status.upper()} {check.name}: {check.detail}")
    for error in result["errors"]:
        print(f"  ERROR {error}", file=sys.stderr)
    return 0


def cmd_daily(args: argparse.Namespace) -> int:
    start = args.start or (date.today() - timedelta(days=30))
    with SessionLocal() as session:
        seed_universe(session)
        bars = sync_all(session, start, None, delay_seconds=args.delay)
        shares = sync_shares(session)
        valuation = sync_valuation(session)

    failed_bars = [item for item in bars if item.status == "failed"]
    print(
        f"daily: bars={len(bars)} failures={len(failed_bars)} "
        f"shares={shares['rows']} valuation={valuation['rows']}"
    )
    return 1 if failed_bars else 0


def cmd_daily_all(args: argparse.Namespace) -> int:
    """Full post-market refresh for Railway Cron or manual recovery."""
    start = args.start or (date.today() - timedelta(days=30))
    with SessionLocal() as session:
        seed_universe(session)
        bars = sync_all(session, start, None, delay_seconds=args.delay)
        shares = sync_shares(session)
        valuation = sync_valuation(session)
        stock_result = sync_stock_daily(
            session,
            delay=args.stock_delay,
            sync_bars=not args.skip_bars,
        )
        quote_summary = None
        quote_error = None
        try:
            quote_summary = sync_stock_watchlist_quotes(session)
        except Exception as exc:  # noqa: BLE001 - best-effort overlay
            quote_error = str(exc)[:300]

        alerts_summary = None
        alerts_error = None
        if not args.skip_alerts:
            try:
                alerts_summary = run_stock_alerts(session)
            except Exception as exc:  # noqa: BLE001 - do not mask core refresh
                alerts_error = str(exc)[:300]

    failed_bars = [item for item in bars if item.status == "failed"]
    print(
        f"daily-all: etf_bars={len(bars)} failures={len(failed_bars)} "
        f"shares={shares['rows']} valuation={valuation['rows']}"
    )
    print(
        f"daily-all: stock universe={stock_result['universe']} "
        f"matched={stock_result['matched']} metrics={stock_result['metrics']} "
        f"bars={stock_result['bars_written']} bar_date={stock_result['bar_date']} "
        f"ex_div={stock_result['ex_dividend_refreshed']} "
        f"bar_errors={len(stock_result['bar_errors'])}"
    )
    if quote_summary is not None:
        print(
            f"daily-all: watchlist_quotes codes={quote_summary['codes']} "
            f"rows={quote_summary['quotes']} latest={quote_summary['latest']}"
        )
    elif quote_error:
        print(f"daily-all: WARN watchlist_quotes failed={quote_error}", file=sys.stderr)
    if alerts_summary is not None:
        if not settings.apns_configured:
            print(
                "daily-all: WARN APNs not configured "
                f"(missing: {', '.join(missing_apns_env_fields())}); iOS pushes skipped",
                file=sys.stderr,
            )
        print(
            f"daily-all: alerts users={alerts_summary['users']} "
            f"notifications={alerts_summary['notifications']} "
            f"emails={alerts_summary['emails']} "
            f"pushes={alerts_summary['pushes']}"
        )
    elif alerts_error:
        print(f"daily-all: WARN alerts failed={alerts_error}", file=sys.stderr)
    return 1 if failed_bars else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="stocklab-etl", description="StockLab data pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    seed = sub.add_parser("seed", help="upsert the frozen 20-ETF universe")
    seed.set_defaults(func=cmd_seed)

    sync = sub.add_parser("sync", help="sync daily bars for selected codes")
    sync.add_argument("--codes", default="", help="comma separated codes; default: all")
    sync.add_argument("--start", type=_parse_date, default=date(2016, 1, 1))
    sync.add_argument("--end", type=_parse_date, default=None)
    sync.add_argument("--skip-calendar", action="store_true")
    sync.set_defaults(func=cmd_sync)

    sync_all_cmd = sub.add_parser("sync-all", help="sync the whole universe")
    sync_all_cmd.add_argument("--start", type=_parse_date, default=date(2016, 1, 1))
    sync_all_cmd.add_argument("--end", type=_parse_date, default=None)
    sync_all_cmd.add_argument("--delay", type=float, default=0.4)
    sync_all_cmd.set_defaults(
        func=lambda args: _run_sync_all(args.start, args.end, args.delay)
    )

    shares = sub.add_parser("sync-shares", help="snapshot ETF shares/AUM from Tencent")
    shares.add_argument("--codes", default="", help="comma separated codes; default: all")
    shares.set_defaults(func=cmd_sync_shares)

    quotes = sub.add_parser("sync-quotes", help="refresh latest ETF quotes")
    quotes.add_argument("--codes", default="", help="comma separated codes; default: all")
    quotes.add_argument("--force", action="store_true", help="ignore trading session guard")
    quotes.set_defaults(func=cmd_sync_quotes)

    stock_quotes = sub.add_parser(
        "stock-watchlist-quotes",
        help="refresh latest quotes for stocks in watchlists",
    )
    stock_quotes.add_argument(
        "--codes", default="", help="comma separated codes; default: all watchlists"
    )
    stock_quotes.add_argument(
        "--force", action="store_true", help="ignore trading session guard"
    )
    stock_quotes.set_defaults(func=cmd_stock_watchlist_quotes)

    cron = sub.add_parser("cron", help="5-minute maintenance: quotes + invite expiry")
    cron.add_argument("--force", action="store_true", help="ignore trading session guard")
    cron.set_defaults(func=cmd_cron)

    probe = sub.add_parser("stock-probe", help="Phase 0: validate full-market stock sources")
    probe.add_argument("--samples", type=int, default=10)
    probe.add_argument("--bars", type=int, default=3)
    probe.add_argument("--max-pages", type=int, default=None)
    probe.add_argument("--out", default="etl/out/stock_phase0.json")
    probe.set_defaults(func=cmd_stock_probe)

    industry = sub.add_parser(
        "stock-industry-probe",
        help="Phase 0: validate industry data sources",
    )
    industry.add_argument("--samples", type=int, default=20)
    industry.add_argument("--max-nodes", type=int, default=None)
    industry.add_argument("--out", default="etl/out/stock_industry_phase0.json")
    industry.set_defaults(func=cmd_stock_industry_probe)

    stock_universe = sub.add_parser("stock-universe", help="sync A-share stock list")
    stock_universe.add_argument("--limit", type=int, default=None)
    stock_universe.set_defaults(func=cmd_stock_universe)

    stock_quality = sub.add_parser("stock-quality", help="check stock data quality")
    stock_quality.add_argument("--limit", type=int, default=None)
    stock_quality.add_argument("--write", action="store_true")
    stock_quality.add_argument("--fail-on-fail", action="store_true")
    stock_quality.add_argument("--out", default="etl/out/stock_quality.json")
    stock_quality.set_defaults(func=cmd_stock_quality)

    stock_daily = sub.add_parser("stock-daily", help="refresh existing stock prices")
    stock_daily.add_argument("--dividends", action="store_true")
    stock_daily.add_argument("--dividend-limit", type=int, default=None)
    stock_daily.add_argument("--delay", type=float, default=0.15)
    stock_daily.add_argument(
        "--skip-bars",
        action="store_true",
        help="skip incremental daily market_daily bar upsert",
    )
    stock_daily.set_defaults(func=cmd_stock_daily)

    stock_bars = sub.add_parser("stock-bars", help="backfill stock K-line bars")
    stock_bars.add_argument("--limit", type=int, default=2000)
    stock_bars.add_argument("--days", type=int, default=600)
    stock_bars.add_argument("--codes", default="")
    stock_bars.add_argument("--force", action="store_true")
    stock_bars.add_argument("--delay", type=float, default=0.2)
    stock_bars.set_defaults(func=cmd_stock_bars)

    stock_yield_percentile = sub.add_parser(
        "stock-yield-percentile",
        help="compute 10-year weekly dividend yield percentile",
    )
    stock_yield_percentile.add_argument("--limit", type=int, default=1000)
    stock_yield_percentile.add_argument("--days", type=int, default=3650)
    stock_yield_percentile.set_defaults(func=cmd_stock_yield_percentile)

    stock_dividends = sub.add_parser("stock-dividends", help="sync stock dividends")
    stock_dividends.add_argument("--limit", type=int, default=None)
    stock_dividends.add_argument("--delay", type=float, default=0.2)
    stock_dividends.add_argument("--strict", action="store_true")
    stock_dividends.set_defaults(func=cmd_stock_dividends)

    stock_dividends_bulk = sub.add_parser(
        "stock-dividends-bulk",
        help="sync all dividends in bulk",
    )
    stock_dividends_bulk.add_argument("--days", type=int, default=3650)
    stock_dividends_bulk.set_defaults(func=cmd_stock_dividends_bulk)

    stock_financials = sub.add_parser(
        "stock-financials",
        help="sync annual/quarterly financials",
    )
    stock_financials.add_argument("--limit", type=int, default=5000)
    stock_financials.add_argument("--codes", default="")
    stock_financials.add_argument("--delay", type=float, default=0.2)
    stock_financials.add_argument("--shard-index", type=int, default=0)
    stock_financials.add_argument("--shard-count", type=int, default=1)
    stock_financials.add_argument(
        "--force", action="store_true", help="ignore incremental skip"
    )
    stock_financials.add_argument("--strict", action="store_true")
    stock_financials.set_defaults(func=cmd_stock_financials)

    stock_metrics = sub.add_parser("stock-metrics", help="recompute stock yields")
    stock_metrics.add_argument("--limit", type=int, default=None)
    stock_metrics.set_defaults(func=cmd_stock_metrics)

    stock_industry = sub.add_parser("stock-industry", help="enrich stock industries")
    stock_industry.add_argument("--limit", type=int, default=500)
    stock_industry.add_argument("--delay", type=float, default=0.2)
    stock_industry.add_argument("--skip-sina", action="store_true")
    stock_industry.add_argument("--sina-only", action="store_true")
    stock_industry.add_argument("--sina-prefix", default="sw_")
    stock_industry.add_argument("--overwrite", action="store_true")
    stock_industry.set_defaults(func=cmd_stock_industry)

    stock_industry_detail = sub.add_parser(
        "stock-industry-detail",
        help="fill three-level industry paths for high-yield stocks",
    )
    stock_industry_detail.add_argument("--limit", type=int, default=500)
    stock_industry_detail.add_argument("--delay", type=float, default=0.2)
    stock_industry_detail.set_defaults(func=cmd_stock_industry_detail)

    stock_sync = sub.add_parser("stock-sync", help="sync one stock on demand")
    stock_sync.add_argument("--code", required=True)
    stock_sync.set_defaults(func=cmd_stock_sync)

    stock_pilot = sub.add_parser("stock-pilot", help="seed and sync a pilot universe")
    stock_pilot.add_argument("--limit", type=int, default=500)
    stock_pilot.add_argument("--dividend-limit", type=int, default=100)
    stock_pilot.add_argument("--delay", type=float, default=0.2)
    stock_pilot.set_defaults(func=cmd_stock_pilot)

    sub.add_parser("stock-status", help="stock module row counts").set_defaults(
        func=cmd_stock_status
    )

    valuation = sub.add_parser("sync-valuation", help="snapshot index PE/PB percentiles")
    valuation.set_defaults(func=cmd_sync_valuation)

    daily = sub.add_parser("daily", help="incremental daily refresh for all datasets")
    daily.add_argument("--start", type=_parse_date, default=None)
    daily.add_argument("--delay", type=float, default=0.2)
    daily.set_defaults(func=cmd_daily)

    daily_all = sub.add_parser(
        "daily-all",
        help="full post-market refresh (ETFs + all stocks + daily bars + watchlist quotes + alerts)",
    )
    daily_all.add_argument("--start", type=_parse_date, default=None)
    daily_all.add_argument("--delay", type=float, default=0.2)
    daily_all.add_argument("--stock-delay", type=float, default=0.15)
    daily_all.add_argument(
        "--skip-bars",
        action="store_true",
        help="skip incremental daily market_daily bar upsert",
    )
    daily_all.add_argument(
        "--skip-alerts",
        action="store_true",
        help="skip watchlist price/dividend alerts after refresh",
    )
    daily_all.set_defaults(func=cmd_daily_all)

    status = sub.add_parser("status", help="show row counts and last job")
    status.set_defaults(func=cmd_status)

    quality = sub.add_parser("quality", help="show recent quality checks")
    quality.add_argument("--limit", type=int, default=20)
    quality.set_defaults(func=cmd_quality)

    tw_phase0 = sub.add_parser("tw-phase0", help="probe Taiwan market data sources")
    tw_phase0.add_argument("--start", type=_parse_date, default=date(2020, 1, 1))
    tw_phase0.add_argument("--out", default="etl/out/tw_phase0.json")
    tw_phase0.set_defaults(func=cmd_tw_phase0)

    tw_seed = sub.add_parser("tw-seed", help="seed curated Taiwan universe (TWSE/TPEx)")
    tw_seed.add_argument("--codes", default="")
    tw_seed.set_defaults(func=cmd_tw_seed)

    tw_bars = sub.add_parser("tw-sync-bars", help="sync Taiwan EOD daily bars")
    tw_bars.add_argument("--start", type=_parse_date, default=None)
    tw_bars.add_argument("--days", type=int, default=14)
    tw_bars.add_argument("--codes", default="")
    tw_bars.add_argument("--delay", type=float, default=0.35)
    tw_bars.set_defaults(func=cmd_tw_sync_bars)

    tw_divs = sub.add_parser("tw-sync-dividends", help="sync Taiwan dividend history & pre-announcements")
    tw_divs.add_argument("--start", type=_parse_date, default=date(2018, 1, 1))
    tw_divs.add_argument("--codes", default="")
    tw_divs.add_argument("--delay", type=float, default=0.35)
    tw_divs.add_argument("--skip-upcoming", action="store_true")
    tw_divs.set_defaults(func=cmd_tw_sync_dividends)

    tw_metrics = sub.add_parser("tw-refresh-metrics", help="recompute Taiwan stock prices & yields")
    tw_metrics.add_argument("--codes", default="")
    tw_metrics.set_defaults(func=cmd_tw_refresh_metrics)

    tw_all = sub.add_parser("tw-sync-all", help="full post-market refresh for Taiwan universe")
    tw_all.add_argument("--start", type=_parse_date, default=None)
    tw_all.add_argument("--days", type=int, default=14)
    tw_all.add_argument("--div-start", type=_parse_date, default=date(2018, 1, 1))
    tw_all.add_argument("--codes", default="")
    tw_all.add_argument("--delay", type=float, default=0.35)
    tw_all.set_defaults(func=cmd_tw_sync_all)

    sub.add_parser("tw-quality", help="run Taiwan market health check").set_defaults(
        func=cmd_tw_quality
    )

    return parser


def _split_codes(raw: str) -> list[str] | None:
    items = [item.strip().upper() for item in raw.split(",") if item.strip()]
    return items or None


def cmd_tw_phase0(args: argparse.Namespace) -> int:
    out_path = Path(args.out)
    report = run_tw_probe(start=args.start, out_path=out_path)
    print_tw_report(report, out_path)
    return 0


def cmd_tw_seed(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        count = seed_tw_universe(session, codes=_split_codes(args.codes))
    print(f"seeded {count} Taiwan instruments")
    return 0


def cmd_tw_sync_bars(args: argparse.Namespace) -> int:
    start = args.start or (date.today() - timedelta(days=args.days))
    with SessionLocal() as session:
        res = sync_tw_bars(session, start=start, codes=_split_codes(args.codes), delay=args.delay)
    print(
        f"tw bars: synced={res['synced']}/{res['codes']} rows={res['rows']} "
        f"calendar=+{res['calendar_added']} errors={len(res['errors'])}"
    )
    for err in res["errors"][:10]:
        print(f"  ERR {err}", file=sys.stderr)
    return 1 if res["synced"] == 0 and res["codes"] > 0 else 0


def cmd_tw_sync_dividends(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        res = sync_tw_dividends(
            session,
            start=args.start,
            codes=_split_codes(args.codes),
            include_upcoming=not args.skip_upcoming,
            delay=args.delay,
        )
    print(
        f"tw dividends: synced={res['synced']}/{res['codes']} written={res['written']} "
        f"errors={len(res['errors'])} warnings={len(res['warnings'])}"
    )
    for err in res["errors"][:10]:
        print(f"  ERR {err}", file=sys.stderr)
    for warn in res["warnings"][:5]:
        print(f"  WARN {warn}", file=sys.stderr)
    return 1 if res["synced"] == 0 and res["codes"] > 0 else 0


def cmd_tw_refresh_metrics(args: argparse.Namespace) -> int:
    with SessionLocal() as session:
        updated = refresh_tw_metrics(session, codes=_split_codes(args.codes))
    print(f"tw metrics updated: {updated}")
    return 0


def cmd_tw_sync_all(args: argparse.Namespace) -> int:
    start = args.start or (date.today() - timedelta(days=args.days))
    codes = _split_codes(args.codes)
    with SessionLocal() as session:
        seeded = seed_tw_universe(session, codes=codes)
        bars = sync_tw_bars(session, start=start, codes=codes, delay=args.delay)
        divs = sync_tw_dividends(session, start=args.div_start, codes=codes, delay=args.delay)
        metrics = refresh_tw_metrics(session, codes=codes)
        health = run_tw_quality(session)
    print(
        f"tw-sync-all: seeded={seeded} bars={bars['rows']} ({bars['synced']}/{bars['codes']}) "
        f"divs={divs['written']} metrics={metrics} health={health['status']}"
    )
    return 1 if bars["synced"] == 0 and bars["codes"] > 0 else 0


def cmd_tw_quality(_: argparse.Namespace) -> int:
    with SessionLocal() as session:
        res = run_tw_quality(session)
    print(res)
    return 0 if res["status"] != "fail" else 1


def _run_sync_all(start: date, end: date | None, delay: float) -> int:
    with SessionLocal() as session:
        seed_universe(session)
        results = sync_all(session, start, end, delay_seconds=delay)
    failures = [item for item in results if item.status == "failed"]
    warnings = [item for item in results if item.status == "warning"]
    print(f"synced {len(results)} codes, failures={len(failures)}, warnings={len(warnings)}")
    for item in failures:
        print(f"  FAIL {item.code}: {item.error}", file=sys.stderr)
    for item in warnings:
        print(f"  WARN {item.code}: {', '.join(check.name for check in item.failures)}")
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
