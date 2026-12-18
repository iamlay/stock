"""Private account ownership and versioned consent; ledger replay lives separately."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from uuid import uuid4

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import (
    PortfolioAccount,
    PortfolioAuditEvent,
    PortfolioDeletion,
    PortfolioPrivacyAcceptance,
    User,
)
from app.services.markets import FEE_MARKETS, SELL_TAX_MARKETS, SUPPORTED_CURRENCIES
from app.services.membership import has_premium_access
from app.settings import settings

FREE_ACCOUNT_LIMIT = 1
MEMBER_ACCOUNT_LIMIT = 5

FEE_RATE_RE = re.compile(r"^(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,6})?$")
MIN_FEE_RE = re.compile(r"^(?:0|[1-9][0-9]{0,4})(?:\.[0-9]{1,6})?$")


def default_market_fee_config() -> dict:
    return {
        "buy_fee_rate": None,
        "sell_fee_rate": None,
        "sell_tax_rate": None,
        "min_fee": None,
        "dividend_tax_rate": None,
        "auto_fill_fee": False,
        "auto_calc_dividend_tax": False,
    }


def _trim_decimal_str(value: Decimal) -> str:
    text = f"{value.normalize():f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def normalize_fee_settings(raw: dict | None) -> dict:
    out: dict[str, dict] = {}
    src = raw if isinstance(raw, dict) else {}
    for market in FEE_MARKETS:
        item = src.get(market) if isinstance(src.get(market), dict) else {}
        base = default_market_fee_config()
        for field in (
            "buy_fee_rate",
            "sell_fee_rate",
            "sell_tax_rate",
            "min_fee",
            "dividend_tax_rate",
        ):
            val = item.get(field)
            if isinstance(val, str) and val.strip():
                base[field] = val.strip()
        if market == "etf":
            base["sell_tax_rate"] = None
        base["auto_fill_fee"] = item.get("auto_fill_fee") is True
        base["auto_calc_dividend_tax"] = item.get("auto_calc_dividend_tax") is True
        out[market] = base
    return out


def _clean_rate_field(raw_val: str | None, *, label: str) -> str | None:
    if raw_val is None:
        return None
    if not isinstance(raw_val, str):
        raise PortfolioError("invalid_fee_rate", f"{label}格式不正确", 422)
    trimmed = raw_val.strip()
    if not trimmed:
        return None
    if not FEE_RATE_RE.fullmatch(trimmed):
        raise PortfolioError("invalid_fee_rate", f"{label}需为0–100之间的数字，最多6位小数", 422)
    dec = Decimal(trimmed)
    if dec < 0 or dec > Decimal(100):
        raise PortfolioError("invalid_fee_rate", f"{label}需在0%–100%之间", 422)
    return _trim_decimal_str(dec)


def _clean_min_fee_field(raw_val: str | None) -> str | None:
    if raw_val is None:
        return None
    if not isinstance(raw_val, str):
        raise PortfolioError("invalid_min_fee", "最低收费格式不正确", 422)
    trimmed = raw_val.strip()
    if not trimmed:
        return None
    if not MIN_FEE_RE.fullmatch(trimmed):
        raise PortfolioError("invalid_min_fee", "最低收费需为0–10000之间的非负数字", 422)
    dec = Decimal(trimmed)
    if dec < 0 or dec > Decimal(10000):
        raise PortfolioError("invalid_min_fee", "最低收费需在0–10000元之间", 422)
    return None if dec == 0 else _trim_decimal_str(dec)


def clean_fee_settings(raw: dict) -> dict:
    if not isinstance(raw, dict) or set(raw.keys()) - set(FEE_MARKETS):
        raise PortfolioError("invalid_fee_settings", "费率设置市场标识不支持", 422)
    cleaned: dict[str, dict] = {}
    allowed_keys = set(default_market_fee_config().keys())
    for market in FEE_MARKETS:
        item = raw.get(market)
        if item is None:
            cleaned[market] = default_market_fee_config()
            continue
        if not isinstance(item, dict) or set(item.keys()) - allowed_keys:
            raise PortfolioError("invalid_fee_settings", "费率设置字段格式不正确", 422)
        auto_fill = item.get("auto_fill_fee", False)
        auto_tax = item.get("auto_calc_dividend_tax", False)
        if not isinstance(auto_fill, bool) or not isinstance(auto_tax, bool):
            raise PortfolioError("invalid_fee_settings", "自动计算开关必须为布尔值", 422)
        sell_tax = _clean_rate_field(item.get("sell_tax_rate"), label="卖出税费率")
        if market == "etf":
            if sell_tax not in (None, "0"):
                raise PortfolioError("invalid_fee_rate", "场内ETF不设卖出税费率", 422)
            sell_tax = None
        cleaned[market] = {
            "buy_fee_rate": _clean_rate_field(item.get("buy_fee_rate"), label="买入费率"),
            "sell_fee_rate": _clean_rate_field(item.get("sell_fee_rate"), label="卖出费率"),
            "sell_tax_rate": sell_tax,
            "min_fee": _clean_min_fee_field(item.get("min_fee")),
            "dividend_tax_rate": _clean_rate_field(item.get("dividend_tax_rate"), label="分红税率"),
            "auto_fill_fee": auto_fill,
            "auto_calc_dividend_tax": auto_tax,
        }
    return cleaned


def compute_trade_fee(
    fee_settings: dict | None,
    market: str,
    side: str,
    turnover: Decimal,
) -> Decimal | None:
    if market not in FEE_MARKETS or turnover <= 0:
        return None
    cfg = normalize_fee_settings(fee_settings)[market]
    if not cfg["auto_fill_fee"]:
        return None
    min_fee = Decimal(cfg["min_fee"]) if cfg["min_fee"] is not None else Decimal(0)
    if side in {"buy", "snapshot"}:
        rate_str = cfg["buy_fee_rate"]
        if rate_str is None and cfg["min_fee"] is None:
            return None
        rate = Decimal(rate_str) if rate_str is not None else Decimal(0)
        commission = turnover * rate / Decimal(100)
        if min_fee > 0:
            commission = max(commission, min_fee)
        return commission.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if side == "sell":
        rate_str = cfg["sell_fee_rate"]
        tax_str = cfg["sell_tax_rate"] if market in SELL_TAX_MARKETS else None
        if rate_str is None and tax_str is None and cfg["min_fee"] is None:
            return None
        commission = Decimal(0)
        if rate_str is not None or (cfg["min_fee"] is not None and tax_str is None):
            rate = Decimal(rate_str) if rate_str is not None else Decimal(0)
            commission = turnover * rate / Decimal(100)
            if min_fee > 0:
                commission = max(commission, min_fee)
        tax = (turnover * Decimal(tax_str) / Decimal(100)) if tax_str is not None else Decimal(0)
        return (commission + tax).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return None


def compute_dividend_tax(
    fee_settings: dict | None,
    market: str,
    gross_amount: Decimal,
) -> Decimal | None:
    if market not in FEE_MARKETS or gross_amount <= 0:
        return None
    cfg = normalize_fee_settings(fee_settings)[market]
    if not cfg["auto_calc_dividend_tax"] or cfg["dividend_tax_rate"] is None:
        return None
    rate = Decimal(cfg["dividend_tax_rate"])
    tax = (gross_amount * rate / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return min(gross_amount, max(Decimal(0), tax))

POLICY = {
    "version": "portfolio-positions-2026-10-28.v3",
    "scope": "private_holdings_and_trades",
    "title": "私人账本数据说明",
    "sections": [
        "你可以自愿建立一个人民币私人账本。保存自定义名称、币种、归档状态、期初持仓、股票代码、日期、数量、成交价、费用、成本、备注及依据，并保存日终持仓快照、成本口径、费用是否已知、分组及个人分红参考设置，用于重算持仓和交易盈亏；收息到账尚未开放，不连接券商。",
        "名称只用于自己的账本管理，不需要填写证券账户号码、身份证、银行卡、券商密码或上传证件。其他用户和普通管理员接口均不能查看你的账本。",
        "确认后，服务器会保存本说明版本、文本摘要和确认时间。基础账户维护、JSON导出和删除免费，会员到期不影响使用。",
        "私人账本页面不加载第三方访问统计，不把名称、持仓、交易及备注存入页面地址、本地草稿、业务分析或通用后台审计。运行平台可能保留请求路径与安全日志，请勿在地址栏提交私人信息。",
        "删除会移除在线账本、持仓流水、冲正历史及其操作记录；保留不含名称的说明确认和最小删除凭据。历史备份按各存储方周期保留，GitHub加密备份当前保留14天；Railway备份期限取决于部署配置，不能承诺统一14天删除。恢复旧备份后须按最新删除清单重新清理，再开放账本服务。",
        "需要进一步访问、更正或删除个人信息，可联系1187074543@qq.com；不会要求提供券商密码。",
    ],
    "privacy_path": "/legal/privacy#portfolio-data",
}
POLICY_SHA256 = hashlib.sha256(
    json.dumps(POLICY, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()


class PortfolioError(ValueError):
    def __init__(self, code: str, message: str, status: int = 409):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


def enabled_for(user_id: int) -> bool:
    return settings.portfolio_enabled or str(user_id) in {
        item.strip() for item in settings.portfolio_user_ids.split(",") if item.strip().isdigit()
    }


def account_limit_for(user: User | None) -> int:
    return MEMBER_ACCOUNT_LIMIT if has_premium_access(user) else FREE_ACCOUNT_LIMIT


def lock_owner(session: Session, user_id: int) -> None:
    if session.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
        raise PortfolioError("user_unavailable", "账号不可用", 401)


def own_account(
    session: Session, user_id: int, account_id: str, *, lock: bool = False
) -> PortfolioAccount:
    query = select(PortfolioAccount).where(
        PortfolioAccount.id == account_id,
        PortfolioAccount.user_id == user_id,
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    account = session.scalar(query)
    if account is None:
        raise PortfolioError("account_not_found", "账本不存在", 404)
    return account


def clean_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= 40 or any(unicodedata.category(c).startswith("C") for c in name):
        raise PortfolioError("invalid_name", "名称需为1–40个字符，不能包含控制字符", 422)
    return name


def account_out(account: PortfolioAccount) -> dict:
    out = {
        key: getattr(account, key)
        for key in (
            "id",
            "name",
            "currency",
            "is_archived",
            "version",
            "created_at",
            "updated_at",
        )
    }
    out["fee_settings"] = normalize_fee_settings(account.fee_settings)
    return out


def get_fee_settings(session: Session, user_id: int, account_id: str) -> dict:
    account = own_account(session, user_id, account_id)
    return normalize_fee_settings(account.fee_settings)


def update_fee_settings(
    session: Session, user_id: int, account_id: str, fee_settings: dict
) -> dict:
    lock_owner(session, user_id)
    account = own_account(session, user_id, account_id, lock=True)
    if account.is_archived:
        raise PortfolioError("account_archived", "账本已归档，请先恢复")
    cleaned = clean_fee_settings(fee_settings)
    if normalize_fee_settings(account.fee_settings) != cleaned:
        account.fee_settings = cleaned
        account.updated_at = datetime.now(UTC)
        _audit(session, account, "fee_settings")
        session.flush()
    return cleaned


def _audit(session: Session, account: PortfolioAccount, action: str) -> None:
    session.add(
        PortfolioAuditEvent(
            id=str(uuid4()),
            account_id=account.id,
            user_id=account.user_id,
            action=action,
            account_version=account.version,
            created_at=datetime.now(UTC),
        )
    )


def _acceptance(session: Session, user_id: int, consent: dict) -> PortfolioPrivacyAcceptance:
    if consent.get("accepted") is not True:
        raise PortfolioError("privacy_ack_required", "请先阅读并主动确认私人账本数据说明", 422)
    if consent.get("version") != POLICY["version"] or consent.get("sha256") != POLICY_SHA256:
        raise PortfolioError("privacy_policy_changed", "数据说明已更新，请刷新并重新确认")
    existing = session.scalar(
        select(PortfolioPrivacyAcceptance).where(
            PortfolioPrivacyAcceptance.user_id == user_id,
            PortfolioPrivacyAcceptance.policy_version == POLICY["version"],
            PortfolioPrivacyAcceptance.policy_sha256 == POLICY_SHA256,
        )
    )
    if existing:
        return existing
    existing = PortfolioPrivacyAcceptance(
        id=str(uuid4()),
        user_id=user_id,
        policy_version=POLICY["version"],
        policy_sha256=POLICY_SHA256,
        policy_snapshot=json.loads(json.dumps(POLICY)),
        accepted_at=datetime.now(UTC),
    )
    session.add(existing)
    session.flush()
    return existing


def create_account(
    session: Session,
    user_id: int,
    name: str,
    consent: dict,
    *,
    currency: str = "CNY",
) -> PortfolioAccount:
    lock_owner(session, user_id)
    if currency not in SUPPORTED_CURRENCIES:
        raise PortfolioError("unsupported_currency", f"暂不支持币种 {currency}", 422)
    if not enabled_for(user_id):
        raise PortfolioError("portfolio_not_enabled", "私人账本正在内测，暂未开放创建", 403)
    user = session.get(User, user_id)
    limit = account_limit_for(user)
    existing_count = (
        session.scalar(
            select(func.count())
            .select_from(PortfolioAccount)
            .where(PortfolioAccount.user_id == user_id)
        )
        or 0
    )
    if existing_count >= limit:
        if limit <= FREE_ACCOUNT_LIMIT:
            raise PortfolioError(
                "account_limit",
                (
                    f"免费账号支持 {FREE_ACCOUNT_LIMIT} 个收息账本，"
                    f"开通标准会员最多可创建 {MEMBER_ACCOUNT_LIMIT} 个独立账本"
                ),
            )
        raise PortfolioError(
            "account_limit",
            f"每个会员账号最多创建 {MEMBER_ACCOUNT_LIMIT} 个独立收息账本",
        )
    name = clean_name(name)
    acknowledgement = _acceptance(session, user_id, consent)
    now = datetime.now(UTC)
    account = PortfolioAccount(
        id=str(uuid4()),
        user_id=user_id,
        name=name,
        currency=currency,
        version=1,
        is_archived=False,
        privacy_acceptance_id=acknowledgement.id,
        created_at=now,
        updated_at=now,
    )
    session.add(account)
    session.flush()
    _audit(session, account, "create")
    session.flush()
    return account


def update_account(
    session: Session, user_id: int, account_id: str, expected_version: int, patch: dict
) -> PortfolioAccount:
    lock_owner(session, user_id)
    account = own_account(session, user_id, account_id, lock=True)
    if account.version != expected_version:
        raise PortfolioError("account_changed", "账本已变化，请刷新后重试")
    if not patch or patch.keys() - {"name", "is_archived"}:
        raise PortfolioError("invalid_update", "请选择需要修改的账户信息", 422)
    if "name" in patch:
        patch["name"] = clean_name(patch["name"])
    changed = {key: value for key, value in patch.items() if getattr(account, key) != value}
    if not changed:
        return account
    for key, value in changed.items():
        setattr(account, key, value)
    account.version += 1
    account.updated_at = datetime.now(UTC)
    _audit(session, account, "update")
    session.flush()
    return account


def delete_account(session: Session, user_id: int, account_id: str, expected_version: int) -> None:
    lock_owner(session, user_id)
    existing = session.scalar(
        select(PortfolioDeletion).where(
            PortfolioDeletion.account_id == account_id,
            PortfolioDeletion.user_id == user_id,
        )
    )
    if existing:
        return
    account = own_account(session, user_id, account_id, lock=True)
    if account.version != expected_version:
        raise PortfolioError("account_changed", "账本已变化，请刷新后重新确认删除")
    session.add(
        PortfolioDeletion(account_id=account_id, user_id=user_id, deleted_at=datetime.now(UTC))
    )
    from app.services.portfolio_ledger import clear_ledger

    clear_ledger(session, user_id, account_id)
    # Future private tables MUST also cascade from account+owner.
    session.execute(
        delete(PortfolioAuditEvent).where(
            PortfolioAuditEvent.account_id == account_id,
            PortfolioAuditEvent.user_id == user_id,
        )
    )
    session.delete(account)
    session.flush()


def export_portfolio(session: Session, user_id: int) -> dict:
    # Serialize with create/update/delete so one export is an internally consistent snapshot.
    lock_owner(session, user_id)
    accounts = session.scalars(
        select(PortfolioAccount).where(PortfolioAccount.user_id == user_id)
    ).all()
    acknowledgements = session.scalars(
        select(PortfolioPrivacyAcceptance)
        .where(
            PortfolioPrivacyAcceptance.user_id == user_id,
        )
        .order_by(PortfolioPrivacyAcceptance.accepted_at)
    ).all()
    history = session.scalars(
        select(PortfolioAuditEvent)
        .where(
            PortfolioAuditEvent.user_id == user_id,
        )
        .order_by(PortfolioAuditEvent.created_at, PortfolioAuditEvent.id)
    ).all()
    from app.services.portfolio_ledger import ledger_snapshot

    ledgers = [
        {"account_id": row.id, **ledger_snapshot(session, user_id, row.id)} for row in accounts
    ]
    redesigned = any(entry.get("details") for ledger in ledgers for entry in ledger["entries"])
    return {
        "schema_version": "portfolio-positions-export-v3"
        if redesigned
        else "portfolio-ledger-export-v2",
        "scope": "holdings_and_trades_v2_51",
        "generated_at": datetime.now(UTC),
        "accounts": [account_out(row) for row in accounts],
        "privacy_acknowledgements": [
            {
                "version": row.policy_version,
                "sha256": row.policy_sha256,
                "accepted_at": row.accepted_at,
                "policy": row.policy_snapshot,
            }
            for row in acknowledgements
        ],
        "account_history": [
            {
                "account_id": row.account_id,
                "action": row.action,
                "version": row.account_version,
                "at": row.created_at,
            }
            for row in history
        ],
        "ledgers": ledgers,
        "capabilities": {"positions": True, "trades": True, "automatic_dividends": False},
    }
