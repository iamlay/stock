from __future__ import annotations

import json
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel

SHANGHAI = ZoneInfo("Asia/Shanghai")
CACHE_TTL_SECONDS = 20.0

EASTMONEY_QUOTE_API = "https://push2.eastmoney.com/api/qt/stock/get"
TENCENT_QUOTE_API = "https://qt.gtimg.cn/q="
SINA_QUOTE_API = "https://hq.sinajs.cn/list=gds_AU9999,hf_XAU"

DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

CORE_INDICES: tuple[tuple[str, str, str, str], ...] = (
    ("sh000001", "000001", "上证指数", "1.000001"),
    ("sz399001", "399001", "深证成指", "0.399001"),
    ("sz399006", "399006", "创业板指", "0.399006"),
    ("sh000300", "000300", "沪深300", "1.000300"),
)

GOLD_SPECS: tuple[dict[str, str], ...] = (
    {
        "code": "AU9999",
        "name": "上海金 Au99.99",
        "market_label": "上海黄金交易所",
        "unit": "元/克",
        "currency_symbol": "¥",
        "em_secid": "118.AU9999",
        "sina_symbol": "gds_AU9999",
    },
    {
        "code": "XAU",
        "name": "伦敦金 XAU/USD",
        "market_label": "国际现货黄金",
        "unit": "美元/盎司",
        "currency_symbol": "$",
        "em_secid": "122.XAU",
        "sina_symbol": "hf_XAU",
    },
)


class GoldQuote(BaseModel):
    code: str
    name: str
    market_label: str
    unit: str
    currency_symbol: str
    price: float
    change: float
    change_pct: float
    open: float | None = None
    high: float | None = None
    low: float | None = None
    prev_close: float | None = None
    quote_time: str | None = None
    source: str = "eastmoney"


class MarketIndexQuote(BaseModel):
    code: str
    symbol: str
    name: str
    price: float
    change: float
    change_pct: float
    high: float | None = None
    low: float | None = None
    turnover_billion: float | None = None
    quote_time: str | None = None


class MarketPulse(BaseModel):
    updated_at: str
    gold: list[GoldQuote]
    indices: list[MarketIndexQuote]


_cache_lock = threading.Lock()
_cached_at: float = 0.0
_cached_gold: list[GoldQuote] = []
_cached_indices: list[MarketIndexQuote] = []


def clear_market_pulse_cache() -> None:
    global _cached_at, _cached_gold, _cached_indices
    with _cache_lock:
        _cached_at = 0.0
        _cached_gold = []
        _cached_indices = []


def _opt_float(value: Any) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _pos_float(value: Any) -> float | None:
    parsed = _opt_float(value)
    if parsed is None or parsed <= 0:
        return None
    return parsed


def _iso_from_unix(ts: Any) -> str | None:
    try:
        epoch = int(ts or 0)
    except (TypeError, ValueError):
        return None
    if epoch <= 0:
        return None
    return datetime.fromtimestamp(epoch, tz=UTC).astimezone(SHANGHAI).isoformat(timespec="seconds")


def _iso_from_tencent_stamp(stamp: str) -> str | None:
    if len(stamp) < 14 or not stamp[:14].isdigit():
        return None
    try:
        dt = datetime(
            int(stamp[0:4]),
            int(stamp[4:6]),
            int(stamp[6:8]),
            int(stamp[8:10]),
            int(stamp[10:12]),
            int(stamp[12:14]),
            tzinfo=SHANGHAI,
        )
        return dt.isoformat(timespec="seconds")
    except ValueError:
        return None


def _http_get_text(url: str, *, referer: str, encoding: str = "utf-8", timeout: float = 5.0) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": DEFAULT_UA,
            "Referer": referer,
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode(encoding, errors="replace")


def _fetch_eastmoney_quote(secid: str, *, timeout: float = 5.0) -> dict[str, Any] | None:
    url = (
        f"{EASTMONEY_QUOTE_API}?fltt=2&invt=2"
        f"&fields=f43,f44,f45,f46,f47,f48,f57,f58,f60,f86,f169,f170&secid={secid}"
    )
    raw = _http_get_text(url, referer="https://quote.eastmoney.com/", timeout=timeout)
    payload = json.loads(raw)
    data = payload.get("data")
    return data if isinstance(data, dict) else None


def parse_sina_gold_body(body: str) -> dict[str, dict[str, Any]]:
    parsed: dict[str, dict[str, Any]] = {}
    for raw_line in body.splitlines():
        line = raw_line.strip().rstrip(";")
        if "hq_str_" not in line or '="' not in line:
            continue
        left, right = line.split('="', 1)
        symbol = left.split("hq_str_", 1)[-1].strip()
        content = right.rstrip('"')
        parts = content.split(",")
        if len(parts) < 13:
            continue
        price = _pos_float(parts[0])
        if price is None:
            continue
        prev_close = _pos_float(parts[7])
        high = _pos_float(parts[4])
        low = _pos_float(parts[5])
        open_price = _pos_float(parts[8])
        time_part = parts[6].strip()
        date_part = parts[12].strip()
        quote_time: str | None = None
        if date_part and time_part:
            try:
                dt = datetime.fromisoformat(f"{date_part}T{time_part}").replace(tzinfo=SHANGHAI)
                quote_time = dt.isoformat(timespec="seconds")
            except ValueError:
                quote_time = None
        change = round(price - prev_close, 2) if prev_close else 0.0
        change_pct = (
            round((price - prev_close) / prev_close * 100, 2)
            if prev_close and prev_close > 0
            else 0.0
        )
        parsed[symbol] = {
            "price": round(price, 2),
            "prev_close": round(prev_close, 2) if prev_close else None,
            "change": change,
            "change_pct": change_pct,
            "open": round(open_price, 2) if open_price else None,
            "high": round(high, 2) if high else None,
            "low": round(low, 2) if low else None,
            "quote_time": quote_time,
        }
    return parsed


def _build_gold_from_em(spec: dict[str, str], data: dict[str, Any]) -> GoldQuote | None:
    price = _pos_float(data.get("f43"))
    if price is None:
        return None
    prev_close = _pos_float(data.get("f60"))
    change = _opt_float(data.get("f169"))
    if change is None:
        change = round(price - prev_close, 2) if prev_close else 0.0
    change_pct = _opt_float(data.get("f170"))
    if change_pct is None:
        change_pct = (
            round((price - prev_close) / prev_close * 100, 2)
            if prev_close and prev_close > 0
            else 0.0
        )
    open_price = _pos_float(data.get("f46"))
    high = _pos_float(data.get("f44"))
    low = _pos_float(data.get("f45"))
    return GoldQuote(
        code=spec["code"],
        name=spec["name"],
        market_label=spec["market_label"],
        unit=spec["unit"],
        currency_symbol=spec["currency_symbol"],
        price=round(price, 2),
        change=round(change, 2),
        change_pct=round(change_pct, 2),
        open=round(open_price, 2) if open_price else None,
        high=round(high, 2) if high else None,
        low=round(low, 2) if low else None,
        prev_close=round(prev_close, 2) if prev_close else None,
        quote_time=_iso_from_unix(data.get("f86")),
        source="eastmoney",
    )


def fetch_gold_quotes() -> list[GoldQuote]:
    results_by_code: dict[str, GoldQuote] = {}

    def _load_em(spec: dict[str, str]) -> GoldQuote | None:
        try:
            data = _fetch_eastmoney_quote(spec["em_secid"])
            return _build_gold_from_em(spec, data) if data else None
        except Exception:  # noqa: BLE001
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {spec["code"]: pool.submit(_load_em, spec) for spec in GOLD_SPECS}
        for code, fut in futures.items():
            quote = fut.result()
            if quote is not None:
                results_by_code[code] = quote

    missing_specs = [spec for spec in GOLD_SPECS if spec["code"] not in results_by_code]
    if missing_specs:
        try:
            sina_raw = _http_get_text(
                SINA_QUOTE_API,
                referer="https://finance.sina.com.cn/",
                encoding="gbk",
            )
            sina_map = parse_sina_gold_body(sina_raw)
            for spec in missing_specs:
                row = sina_map.get(spec["sina_symbol"])
                if row is not None:
                    results_by_code[spec["code"]] = GoldQuote(
                        code=spec["code"],
                        name=spec["name"],
                        market_label=spec["market_label"],
                        unit=spec["unit"],
                        currency_symbol=spec["currency_symbol"],
                        source="sina",
                        **row,
                    )
        except Exception:  # noqa: BLE001
            pass

    return [results_by_code[spec["code"]] for spec in GOLD_SPECS if spec["code"] in results_by_code]


def parse_tencent_indices_body(body: str) -> list[MarketIndexQuote]:
    by_symbol: dict[str, list[str]] = {}
    for raw_line in body.splitlines():
        line = raw_line.strip().rstrip(";")
        if not line.startswith("v_") or '="' not in line:
            continue
        header, payload = line.split('="', 1)
        symbol = header[2:].strip()
        by_symbol[symbol] = payload.rstrip('"').split("~")

    items: list[MarketIndexQuote] = []
    for symbol, code, display_name, _ in CORE_INDICES:
        fields = by_symbol.get(symbol)
        if not fields or len(fields) < 35:
            continue
        price = _pos_float(fields[3])
        if price is None:
            continue
        prev_close = _pos_float(fields[4])
        change = _opt_float(fields[31])
        if change is None:
            change = round(price - prev_close, 2) if prev_close else 0.0
        change_pct = _opt_float(fields[32])
        if change_pct is None:
            change_pct = (
                round((price - prev_close) / prev_close * 100, 2)
                if prev_close and prev_close > 0
                else 0.0
            )
        high = _pos_float(fields[33])
        low = _pos_float(fields[34])
        amount_wan = _pos_float(fields[37]) if len(fields) > 37 else None
        turnover_billion = round(amount_wan / 10_000, 2) if amount_wan else None
        quote_time = _iso_from_tencent_stamp(fields[30]) if len(fields) > 30 else None
        items.append(
            MarketIndexQuote(
                code=code,
                symbol=symbol,
                name=display_name,
                price=round(price, 2),
                change=round(change, 2),
                change_pct=round(change_pct, 2),
                high=round(high, 2) if high else None,
                low=round(low, 2) if low else None,
                turnover_billion=turnover_billion,
                quote_time=quote_time,
            )
        )
    return items


def fetch_core_indices() -> list[MarketIndexQuote]:
    symbols = ",".join(item[0] for item in CORE_INDICES)
    try:
        raw = _http_get_text(
            f"{TENCENT_QUOTE_API}{symbols}",
            referer="https://gu.qq.com/",
            encoding="gbk",
        )
        items = parse_tencent_indices_body(raw)
        if items:
            return items
    except Exception:  # noqa: BLE001
        pass

    fallback: list[MarketIndexQuote] = []
    for symbol, code, display_name, em_secid in CORE_INDICES:
        try:
            data = _fetch_eastmoney_quote(em_secid)
            if not data:
                continue
            price = _pos_float(data.get("f43")) or _pos_float(data.get("f60"))
            if price is None:
                continue
            prev_close = _pos_float(data.get("f60"))
            change = _opt_float(data.get("f169"))
            if change is None:
                change = round(price - prev_close, 2) if prev_close else 0.0
            change_pct = _opt_float(data.get("f170")) or 0.0
            amount_yuan = _pos_float(data.get("f48"))
            fallback.append(
                MarketIndexQuote(
                    code=code,
                    symbol=symbol,
                    name=display_name,
                    price=round(price, 2),
                    change=round(change, 2),
                    change_pct=round(change_pct, 2),
                    high=_pos_float(data.get("f44")),
                    low=_pos_float(data.get("f45")),
                    turnover_billion=round(amount_yuan / 1e8, 2) if amount_yuan else None,
                    quote_time=_iso_from_unix(data.get("f86")),
                )
            )
        except Exception:  # noqa: BLE001
            continue
    return fallback


def get_market_pulse(*, force_refresh: bool = False) -> MarketPulse:
    global _cached_at, _cached_gold, _cached_indices
    now_mono = time.monotonic()
    with _cache_lock:
        if (
            not force_refresh
            and _cached_at > 0
            and (now_mono - _cached_at) < CACHE_TTL_SECONDS
            and (_cached_gold or _cached_indices)
        ):
            gold_snapshot = list(_cached_gold)
            index_snapshot = list(_cached_indices)
            now_iso = datetime.now(SHANGHAI).isoformat(timespec="seconds")
            return MarketPulse(updated_at=now_iso, gold=gold_snapshot, indices=index_snapshot)

    with ThreadPoolExecutor(max_workers=2) as pool:
        gold_future = pool.submit(fetch_gold_quotes)
        index_future = pool.submit(fetch_core_indices)
        fresh_gold = gold_future.result()
        fresh_indices = index_future.result()

    with _cache_lock:
        if fresh_gold:
            _cached_gold = fresh_gold
        if fresh_indices:
            _cached_indices = fresh_indices
        if fresh_gold or fresh_indices:
            _cached_at = time.monotonic()
        gold_out = list(fresh_gold or _cached_gold)
        indices_out = list(fresh_indices or _cached_indices)

    return MarketPulse(
        updated_at=datetime.now(SHANGHAI).isoformat(timespec="seconds"),
        gold=gold_out,
        indices=indices_out,
    )
