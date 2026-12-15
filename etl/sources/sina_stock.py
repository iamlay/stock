from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date

from etl.sources.eastmoney import DailyBar, DailySeries

API = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
KLINE_API = (
    "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "CN_MarketData.getKLineData"
)
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"


@dataclass(frozen=True)
class SinaStockRow:
    code: str
    name: str
    price: float
    change_pct: float
    market_cap: float
    pe_ttm: float | None
    pb: float | None
    industry: str
    market: str
    is_st: bool
    open: float | None = None
    high: float | None = None
    low: float | None = None
    prev_close: float | None = None
    volume: int | None = None
    amount: float | None = None


def _float(value, default: float | None = 0.0) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _positive_float(value) -> float | None:
    parsed = _float(value, None)
    return parsed if parsed is not None and parsed > 0 else None


def _non_negative_int(value) -> int | None:
    parsed = _float(value, None)
    if parsed is None or parsed < 0:
        return None
    return int(parsed)


def _non_negative_float(value) -> float | None:
    parsed = _float(value, None)
    return parsed if parsed is not None and parsed >= 0 else None


def parse_rows(items: list[dict]) -> list[SinaStockRow]:
    rows: list[SinaStockRow] = []
    for item in items:
        symbol = str(item.get("symbol") or "")
        if not symbol.startswith(("sh", "sz")):
            continue
        code = str(item.get("code") or symbol[2:])
        name = str(item.get("name") or "")
        price = _float(item.get("trade"))
        if price is None or price <= 0:
            continue
        cap = _float(item.get("mktcap"), 0.0) or 0.0
        rows.append(
            SinaStockRow(
                code=code,
                name=name,
                price=price,
                change_pct=_float(item.get("changepercent"), 0.0) or 0.0,
                market_cap=round(cap / 10_000, 2),
                pe_ttm=_float(item.get("per")),
                pb=_float(item.get("pb")),
                industry="未分类",
                market="SH" if symbol.startswith("sh") else "SZ",
                is_st="ST" in name.upper(),
                open=_positive_float(item.get("open")),
                high=_positive_float(item.get("high")),
                low=_positive_float(item.get("low")),
                prev_close=_positive_float(item.get("settlement")),
                volume=_non_negative_int(item.get("volume")),
                amount=_non_negative_float(item.get("amount")),
            )
        )
    return rows


def fetch_stock_universe(
    *, page_size: int = 100, max_pages: int | None = None
) -> tuple[int, list[SinaStockRow]]:
    rows: list[SinaStockRow] = []
    page = 1
    while True:
        query = urllib.parse.urlencode(
            {
                "page": page,
                "num": page_size,
                "sort": "symbol",
                "asc": 1,
                "node": "hs_a",
                "symbol": "",
                "_s_r_a": "page",
            }
        )
        request = urllib.request.Request(
            f"{API}?{query}",
            headers={"User-Agent": USER_AGENT, "Referer": "https://finance.sina.com.cn/"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            items = json.load(response)
        if not items:
            break
        rows.extend(parse_rows(items))
        if max_pages is not None and page >= max_pages:
            break
        page += 1
    return len(rows), rows


def parse_sina_klines(
    code: str, items: list[dict], *, start: date | None = None, end: date | None = None
) -> DailySeries:
    """Parse Sina CN_MarketData.getKLineData daily rows into DailySeries."""
    bars: list[DailyBar] = []
    previous_close: float | None = None
    for item in items:
        raw_day = str(item.get("day") or "")[:10]
        try:
            trade_date = date.fromisoformat(raw_day)
            open_price = float(item["open"])
            high = float(item["high"])
            low = float(item["low"])
            close = float(item["close"])
            volume = int(float(item.get("volume") or 0))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        amplitude = (
            round((high - low) / previous_close * 100, 4)
            if previous_close and previous_close > 0
            else 0.0
        )
        previous_close = close
        if start is not None and trade_date < start:
            continue
        if end is not None and trade_date > end:
            continue
        bars.append(
            DailyBar(
                trade_date=trade_date,
                open=open_price,
                high=high,
                low=low,
                close=close,
                volume=volume,
                amount=0.0,
                amplitude=amplitude,
            )
        )
    return DailySeries(code=code, name=code, bars=bars, source="sina")


def fetch_daily_sina(
    code: str,
    start: date,
    end: date,
    *,
    timeout: int = 30,
    retries: int = 2,
) -> DailySeries:
    """Fetch recent daily K-line bars from Sina as a tertiary fallback."""
    prefix = "sh" if code.startswith(("5", "6", "9")) else "sz"
    span_days = max(1, (date.today() - start).days + 15)
    datalen = min(1023, max(60, span_days))
    query = urllib.parse.urlencode(
        {
            "symbol": f"{prefix}{code}",
            "scale": 240,
            "ma": "no",
            "datalen": datalen,
        }
    )
    url = f"{KLINE_API}?{query}"
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = urllib.request.Request(
                url,
                headers={"User-Agent": USER_AGENT, "Referer": "https://finance.sina.com.cn/"},
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                items = json.load(response)
            if not isinstance(items, list):
                raise TypeError(f"unexpected sina kline payload for {code}")
            return parse_sina_klines(code, items, start=start, end=end)
        except Exception as exc:  # noqa: BLE001 - retried and re-raised
            last_error = exc
            if attempt < retries:
                time.sleep(attempt * 1.5)
    assert last_error is not None
    raise RuntimeError(f"sina fetch failed for {code}: {last_error}") from last_error
