from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

from etl.sources.eastmoney import DailyBar, DailySeries

API = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
FALLBACK_API = "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get"
RATE_LIMIT_STATUS_CODES = frozenset({403, 429, 501})
# ~2.9 calendar years (~710 trading days), safely under Tencent's 800-row single response cap.
SINGLE_REQUEST_MAX_DAYS = 1050
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def symbol_for(code: str) -> str:
    prefix = "sh" if code.startswith(("5", "6", "9")) else "sz"
    return f"{prefix}{code}"


def parse_qfqday(code: str, name: str, rows: list[list[str]]) -> DailySeries:
    bars: list[DailyBar] = []
    previous_close: float | None = None
    for row in rows:
        if len(row) < 6:
            continue
        try:
            close = float(row[2])
            high = float(row[3])
            low = float(row[4])
            amplitude = round((high - low) / previous_close * 100, 4) if previous_close else 0.0
            bars.append(
                DailyBar(
                    trade_date=date.fromisoformat(row[0]),
                    open=float(row[1]),
                    close=close,
                    high=high,
                    low=low,
                    volume=int(float(row[5])),
                    amount=0.0,
                    amplitude=amplitude,
                )
            )
            previous_close = close
        except (ValueError, OverflowError):
            continue
    return DailySeries(code=code, name=name, bars=bars, source="tencent")


def _fetch_from_endpoint(
    endpoint: str, code: str, start: date, end: date, timeout: int
) -> list[list[str]]:
    params = f"{symbol_for(code)},day,{start.isoformat()},{end.isoformat()},800,qfq"
    query = urllib.parse.urlencode({"param": params})
    request = urllib.request.Request(
        f"{endpoint}?{query}",
        headers={"User-Agent": USER_AGENT, "Referer": "https://gu.qq.com/"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    data = payload.get("data") or {}
    node = data.get(symbol_for(code)) or {}
    raw_rows = list(node.get("qfqday") or node.get("day") or [])
    start_iso, end_iso = start.isoformat(), end.isoformat()
    return [
        row
        for row in raw_rows
        if len(row) >= 6 and start_iso <= str(row[0]) <= end_iso
    ]


def _is_rate_limit_error(exc: Exception) -> bool:
    return isinstance(exc, urllib.error.HTTPError) and exc.code in RATE_LIMIT_STATUS_CODES


def _fetch_chunk(
    code: str, start: date, end: date, timeout: int, *, retries: int = 3
) -> list[list[str]]:
    endpoints = (API, FALLBACK_API)
    blocked_endpoints: set[str] = set()
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        ordered = endpoints if attempt % 2 == 1 else tuple(reversed(endpoints))
        candidates = [ep for ep in ordered if ep not in blocked_endpoints]
        if not candidates:
            break
        for endpoint in candidates:
            try:
                return _fetch_from_endpoint(endpoint, code, start, end, timeout)
            except Exception as exc:  # noqa: BLE001 - rotate mirror host & retry
                last_error = exc
                if _is_rate_limit_error(exc):
                    blocked_endpoints.add(endpoint)
        if len(blocked_endpoints) == len(endpoints):
            break
        if attempt < retries:
            time.sleep(attempt * 1.5)
    assert last_error is not None
    raise last_error


def fetch_daily_tencent(
    code: str,
    start: date,
    end: date,
    *,
    timeout: int = 30,
) -> DailySeries:
    """Fetch forward-adjusted daily bars from Tencent, chunked for long spans.

    Tencent caps a single response near 800 rows, so spans within ~3 years use
    one request while longer histories are paged by two calendar years.
    """
    rows: dict[str, list[str]] = {}
    if (end - start).days <= SINGLE_REQUEST_MAX_DAYS:
        for row in _fetch_chunk(code, start, end, timeout):
            rows[row[0]] = row
    else:
        cursor = start
        while cursor <= end:
            chunk_end = min(date(cursor.year + 1, 12, 31), end)
            for row in _fetch_chunk(code, cursor, chunk_end, timeout):
                rows[row[0]] = row
            cursor = chunk_end + timedelta(days=1)

    series = parse_qfqday(code, code, [rows[key] for key in sorted(rows)])
    return series
