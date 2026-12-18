"""Shared multi-market rules (CN / TW; extensible to HK / US).

Centralizes code validation, exchange allowlists, currency defaults, trading close
times, backtest execution defaults, and portfolio fee-market routing so ETL, API,
and services never drift or hardcode A-share assumptions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import time as clock_time
from zoneinfo import ZoneInfo

CN_CODE_RE = re.compile(r"^\d{6}$")
TW_CODE_RE = re.compile(r"^\d{4,6}[A-Z]?\.(?:TW|TWO)$")
INSTRUMENT_CODE_PATTERN = r"^(?:\d{6}|\d{4,6}[A-Z]?\.(?:TW|TWO))$"

SUPPORTED_MARKETS: tuple[str, ...] = ("CN", "TW")
SUPPORTED_CURRENCIES: tuple[str, ...] = ("CNY", "TWD")


@dataclass(frozen=True)
class MarketSpec:
    code: str
    currency: str
    currency_symbol: str
    timezone_name: str
    close_time: clock_time
    exchanges: frozenset[str]
    default_lot_size: int
    limit_pct: float
    commission_rate: float
    min_commission: float
    default_initial_cash: float

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone_name)


MARKETS: dict[str, MarketSpec] = {
    "CN": MarketSpec(
        code="CN",
        currency="CNY",
        currency_symbol="¥",
        timezone_name="Asia/Shanghai",
        close_time=clock_time(15, 0),
        exchanges=frozenset({"SH", "SZ", "BJ", "SSE", "SZSE", "BSE"}),
        default_lot_size=100,
        limit_pct=0.10,
        commission_rate=0.0002,
        min_commission=5.0,
        default_initial_cash=100_000.0,
    ),
    "TW": MarketSpec(
        code="TW",
        currency="TWD",
        currency_symbol="NT$",
        timezone_name="Asia/Taipei",
        close_time=clock_time(13, 30),
        exchanges=frozenset({"TWSE", "TPEX"}),
        default_lot_size=1000,
        limit_pct=0.10,
        commission_rate=0.001425,
        min_commission=20.0,
        default_initial_cash=1_000_000.0,
    ),
}

ALLOWED_EXCHANGES: frozenset[str] = frozenset().union(
    *(spec.exchanges for spec in MARKETS.values())
)
CN_EXCHANGES: frozenset[str] = MARKETS["CN"].exchanges
TW_EXCHANGES: frozenset[str] = MARKETS["TW"].exchanges

FEE_MARKETS: tuple[str, ...] = ("a_share", "etf", "tw_stock", "tw_etf")
SELL_TAX_MARKETS: frozenset[str] = frozenset({"a_share", "tw_stock", "tw_etf"})


def normalize_code(code: str) -> str:
    return code.strip().upper()


def is_valid_code(code: str | None) -> bool:
    if not code:
        return False
    normalized = normalize_code(code)
    return bool(CN_CODE_RE.fullmatch(normalized) or TW_CODE_RE.fullmatch(normalized))


def infer_market(code: str | None) -> str | None:
    if not code:
        return None
    normalized = normalize_code(code)
    if CN_CODE_RE.fullmatch(normalized):
        return "CN"
    if TW_CODE_RE.fullmatch(normalized):
        return "TW"
    return None


def market_for_exchange(exchange: str | None) -> str:
    upper = (exchange or "").strip().upper()
    if upper in TW_EXCHANGES:
        return "TW"
    return "CN"


def market_spec(market: str | None) -> MarketSpec:
    key = (market or "CN").strip().upper()
    return MARKETS.get(key, MARKETS["CN"])


def is_allowed_exchange(exchange: str | None) -> bool:
    if not exchange:
        return False
    return exchange.strip().upper() in ALLOWED_EXCHANGES


def is_a_share_market(market: str | None) -> bool:
    return (market or "CN").strip().upper() == "CN"


def fee_market_for(
    instrument_type: str | None,
    *,
    market: str | None = None,
    exchange: str | None = None,
) -> str:
    resolved_market = (market or market_for_exchange(exchange)).strip().upper()
    is_etf = (instrument_type or "").strip().lower() == "etf"
    if resolved_market == "TW":
        return "tw_etf" if is_etf else "tw_stock"
    return "etf" if is_etf else "a_share"


def currency_label(currency: str) -> str:
    return {"CNY": "人民币", "TWD": "新台币"}.get(currency.upper(), currency.upper())


def parse_supported_markets(raw: str | None) -> list[str]:
    if not raw:
        return ["CN"]
    seen: list[str] = []
    for part in raw.split(","):
        key = part.strip().upper()
        if key in MARKETS and key not in seen:
            seen.append(key)
    return seen or ["CN"]
