"""Taiwan market data adapters (FinMind + TWSE OpenAPI + TPEx OpenAPI).

All prices and cash dividends are in TWD (per share, NOT per 10 shares).
Uses stdlib urllib to stay aligned with existing ETL source modules.
"""

from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta

FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"
TWSE_EXRIGHT_URL = "https://openapi.twse.com.tw/v1/exchangeReport/TWT48U_ALL"
TPEX_EXRIGHT_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_exright_preannounce"
TWSE_DAILY_ALL_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TWSE_VALUATION_URL = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
TWSE_SHARES_URL = "https://openapi.twse.com.tw/v1/opendata/t187ap03_L"
USER_AGENT = "Mozilla/5.0 (compatible; StockLabETL/0.1)"


@dataclass(frozen=True)
class TwBar:
    trade_date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    amount: float
    prev_close: float | None = None
    source: str = "finmind"


@dataclass(frozen=True)
class TwDividend:
    ex_date: date | None
    payment_date: date | None
    announce_date: date | None
    fiscal_year: int
    cash_per_share: float
    stock_dividend: float
    plan: str
    progress: str
    source: str = "finmind"


def _request_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 30,
    retries: int = 3,
    backoff: float = 1.5,
) -> object:
    merged_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        merged_headers.update(headers)
    last_exc: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=merged_headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
            if isinstance(exc, urllib.error.HTTPError) and exc.code in {400, 401, 403, 404}:
                raise
            if attempt + 1 < retries:
                time.sleep(backoff * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def _finmind_token(explicit: str | None = None) -> str:
    direct = (explicit or os.getenv("STOCKLAB_FINMIND_TOKEN") or "").strip()
    if direct:
        return direct
    try:
        from app.settings import settings

        return (settings.finmind_token or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _finmind_get(
    dataset: str,
    *,
    data_id: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    token: str | None = None,
    timeout: int = 30,
) -> list[dict]:
    params: dict[str, str] = {"dataset": dataset}
    if data_id:
        params["data_id"] = data_id
    if start_date:
        params["start_date"] = start_date.isoformat()
    if end_date:
        params["end_date"] = end_date.isoformat()
    tok = _finmind_token(token)
    headers = {"Authorization": f"Bearer {tok}"} if tok else None
    url = f"{FINMIND_URL}?{urllib.parse.urlencode(params)}"
    payload = _request_json(url, headers=headers, timeout=timeout)
    if not isinstance(payload, dict):
        raise TypeError(f"FinMind unexpected payload type for {dataset}")
    status = payload.get("status")
    if status != 200:
        msg = payload.get("msg", "unknown error")
        raise RuntimeError(f"FinMind error (status={status}, dataset={dataset}): {msg}")
    data = payload.get("data")
    if not isinstance(data, list):
        return []
    return [row for row in data if isinstance(row, dict)]


def _parse_iso_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    text = value.strip()[:10]
    if not text or text in {"0000-00-00", "None", "nan"}:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _parse_roc_date(value: object) -> date | None:
    """Parse ROC (民國) date strings such as '115年12月21日', '115/12/21', or '1151221'."""
    if not isinstance(value, str):
        return None
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) == 7:
        try:
            year = int(digits[:3]) + 1911
            month = int(digits[3:5])
            day = int(digits[5:7])
            return date(year, month, day)
        except ValueError:
            return None
    if len(digits) == 8:
        try:
            return date(int(digits[:4]), int(digits[4:6]), int(digits[6:8]))
        except ValueError:
            return None
    return _parse_iso_date(value)


def _to_float(value: object) -> float:
    if value is None or isinstance(value, bool):
        return 0.0
    try:
        text = str(value).replace(",", "").strip()
        if not text or text in {"-", "--", "N/A", "nan", "None"}:
            return 0.0
        val = float(text)
        return val if math.isfinite(val) else 0.0
    except ValueError:
        return 0.0


def fetch_tw_bars_finmind(
    raw_code: str,
    start_date: date,
    end_date: date | None = None,
    *,
    token: str | None = None,
) -> list[TwBar]:
    rows = _finmind_get(
        "TaiwanStockPrice",
        data_id=raw_code,
        start_date=start_date,
        end_date=end_date,
        token=token,
    )
    bars: list[TwBar] = []
    for row in rows:
        td = _parse_iso_date(row.get("date"))
        if td is None:
            continue
        close_px = _to_float(row.get("close"))
        open_px = _to_float(row.get("open"))
        high_px = _to_float(row.get("max"))
        low_px = _to_float(row.get("min"))
        volume = int(_to_float(row.get("Trading_Volume")))
        amount = _to_float(row.get("Trading_money"))
        if close_px <= 0:
            continue
        bars.append(
            TwBar(
                trade_date=td,
                open=open_px if open_px > 0 else close_px,
                high=high_px if high_px > 0 else close_px,
                low=low_px if low_px > 0 else close_px,
                close=close_px,
                volume=volume,
                amount=amount,
                source="finmind",
            )
        )
    bars.sort(key=lambda b: b.trade_date)
    return bars


def _format_tw_plan(cash: float, stock_div: float, freq: str | None = None) -> str:
    if cash <= 0 and stock_div > 0:
        sd_str = f"{stock_div:.4f}".rstrip("0").rstrip(".")
        return f"股票股利 {sd_str} 元（暫未自動計入）"
    # Keep up to 4 decimals without noisy trailing zeros (min 2 decimals)
    cash_str = f"{cash:.4f}".rstrip("0")
    if cash_str.endswith("."):
        cash_str += "00"
    elif len(cash_str.split(".")[1]) == 1:
        cash_str += "0"
    base = f"現金股利 NT${cash_str} / 股"
    if freq:
        base = f"{base}（{freq}）"
    if stock_div > 0:
        sd_str = f"{stock_div:.4f}".rstrip("0").rstrip(".")
        base = f"{base}；另含股票股利 {sd_str} 元（暫未自動計入）"
    return base


def _parse_fiscal_year(value: object, fallback_date: date | None) -> int:
    text = str(value or "").strip()
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) >= 4:
        yr = int(digits[:4])
        if 1990 <= yr <= 2100:
            return yr
    if len(digits) == 3:
        yr = int(digits) + 1911
        if 1990 <= yr <= 2100:
            return yr
    return fallback_date.year if fallback_date else date.today().year


def fetch_tw_dividends_finmind(
    raw_code: str,
    start_date: date = date(2018, 1, 1),
    *,
    freq: str | None = None,
    token: str | None = None,
) -> list[TwDividend]:
    rows = _finmind_get(
        "TaiwanStockDividend",
        data_id=raw_code,
        start_date=start_date,
        token=token,
    )
    items: list[TwDividend] = []
    for row in rows:
        cash = _to_float(row.get("CashEarningsDistribution")) + _to_float(
            row.get("CashStatutorySurplus")
        )
        stock_div = _to_float(row.get("StockEarningsDistribution")) + _to_float(
            row.get("StockStatutorySurplus")
        )
        if cash <= 0 and stock_div <= 0:
            continue
        ex_date = _parse_iso_date(row.get("CashExDividendTradingDate")) or _parse_iso_date(
            row.get("StockExDividendTradingDate")
        )
        pay_date = _parse_iso_date(row.get("CashDividendPaymentDate"))
        announce_date = _parse_iso_date(row.get("AnnouncementDate")) or _parse_iso_date(
            row.get("date")
        )
        if ex_date is None and announce_date is None:
            continue
        fiscal_year = _parse_fiscal_year(row.get("year"), ex_date or announce_date)
        items.append(
            TwDividend(
                ex_date=ex_date,
                payment_date=pay_date,
                announce_date=announce_date,
                fiscal_year=fiscal_year,
                cash_per_share=round(cash, 6),
                stock_dividend=round(stock_div, 6),
                plan=_format_tw_plan(cash, stock_div, freq),
                progress="已公告" if ex_date else "預告",
                source="finmind",
            )
        )
    items.sort(key=lambda d: (d.ex_date or d.announce_date or date.min), reverse=True)
    return items


def fetch_twse_upcoming_dividends() -> dict[str, list[TwDividend]]:
    """Fetch upcoming TWSE ex-dividend/ex-right pre-announcements keyed by raw_code."""
    payload = _request_json(TWSE_EXRIGHT_URL, timeout=30)
    if not isinstance(payload, list):
        return {}
    grouped: dict[str, list[TwDividend]] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        raw_code = str(row.get("Code") or "").strip()
        if not raw_code:
            continue
        ex_date = _parse_roc_date(row.get("Date"))
        cash = _to_float(row.get("CashDividend"))
        stock_div = _to_float(row.get("StockDividendRatio"))
        if cash <= 0:
            continue
        item = TwDividend(
            ex_date=ex_date,
            payment_date=None,
            announce_date=date.today(),
            fiscal_year=ex_date.year if ex_date else date.today().year,
            cash_per_share=round(cash, 6),
            stock_dividend=round(stock_div, 6),
            plan=_format_tw_plan(cash, stock_div),
            progress="預告",
            source="twse",
        )
        grouped.setdefault(raw_code, []).append(item)
    return grouped


def fetch_tpex_upcoming_dividends() -> dict[str, list[TwDividend]]:
    """Fetch upcoming TPEx ex-dividend pre-announcements keyed by raw_code."""
    payload = _request_json(TPEX_EXRIGHT_URL, timeout=30)
    if not isinstance(payload, list):
        return {}
    grouped: dict[str, list[TwDividend]] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        raw_code = str(
            row.get("SecuritiesCompanyCode") or row.get("Code") or ""
        ).strip()
        if not raw_code:
            continue
        ex_date = _parse_roc_date(
            row.get("ExdividendDate") or row.get("ExrightDate") or row.get("Date")
        )
        cash = _to_float(row.get("CashDividend") or row.get("CashDividendPerShare"))
        if cash <= 0:
            continue
        item = TwDividend(
            ex_date=ex_date,
            payment_date=None,
            announce_date=date.today(),
            fiscal_year=ex_date.year if ex_date else date.today().year,
            cash_per_share=round(cash, 6),
            stock_dividend=0.0,
            plan=_format_tw_plan(cash, 0.0),
            progress="預告",
            source="tpex",
        )
        grouped.setdefault(raw_code, []).append(item)
    return grouped


@dataclass(frozen=True)
class TwValuation:
    pe_ttm: float | None
    pb: float | None


def fetch_twse_valuations() -> dict[str, TwValuation]:
    """Fetch latest TWSE daily P/E and P/B ratios keyed by raw_code (all listed stocks)."""
    payload = _request_json(TWSE_VALUATION_URL, timeout=30)
    if not isinstance(payload, list):
        return {}
    out: dict[str, TwValuation] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        raw_code = str(row.get("Code") or "").strip()
        if not raw_code:
            continue
        pe = _to_float(row.get("PEratio"))
        pb = _to_float(row.get("PBratio"))
        if pe <= 0 and pb <= 0:
            continue
        out[raw_code] = TwValuation(
            pe_ttm=round(pe, 4) if pe > 0 else None,
            pb=round(pb, 4) if pb > 0 else None,
        )
    return out


def fetch_twse_issued_shares() -> dict[str, int]:
    """Fetch TWSE issued common share counts keyed by raw_code (all listed companies)."""
    payload = _request_json(TWSE_SHARES_URL, timeout=30)
    if not isinstance(payload, list):
        return {}
    out: dict[str, int] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        raw_code = str(row.get("公司代號") or row.get("Code") or "").strip()
        if not raw_code:
            continue
        shares = int(_to_float(row.get("已發行普通股數或TDR原股發行股數")))
        if shares > 0:
            out[raw_code] = shares
    return out


def ttm_tw_yield(dividends: list[TwDividend], price: float | None, *, as_of: date | None = None) -> tuple[float | None, float]:
    if not price or price <= 0:
        return None, 0.0
    ref = as_of or date.today()
    cutoff = ref - timedelta(days=365)
    total_cash = sum(
        d.cash_per_share
        for d in dividends
        if d.ex_date is not None and cutoff < d.ex_date <= ref and d.cash_per_share > 0
    )
    if total_cash <= 0:
        return 0.0, 0.0
    return round((total_cash / price) * 100.0, 4), round(total_cash, 6)
