from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.plans import PLAN_BY_ID, PLANS
from app.db import get_session
from app.db.models import AdminAuditLog, AppleSubscription, PaymentOrder, User
from app.security import create_apple_guest_token, get_current_user
from app.services.apple_iap import (
    AppleIAPConflictError,
    AppleIAPError,
    decode_apple_jws,
    parse_renewal_jws,
    parse_transaction_jws,
    resolve_user_for_apple_event,
    revoke_apple_order,
    sync_apple_subscription,
)
from app.services.membership import activate_membership
from app.services.rate_limit import check_rate_limit, client_ip, rate_limit_key
from app.services.return_paths import safe_return_path
from app.settings import settings

router = APIRouter(prefix="/billing", tags=["billing"])

PAYMENT_TYPES = {"alipay", "wxpay", "qqpay"}


class CheckoutIn(BaseModel):
    plan_id: str
    next_path: str | None = Field(default=None, max_length=2048)
    payment_type: str = Field(default="alipay")


class CheckoutOut(BaseModel):
    order_no: str
    amount: float
    pay_url: str
    method: str = "POST"
    fields: dict[str, str]


class OrderStatusOut(BaseModel):
    order_no: str
    status: str
    product: str
    amount: float
    paid_at: str | None
    delivered_at: str | None
    plan_expires_at: str | None


class AppleVerifyIn(BaseModel):
    signed_transaction: str = Field(min_length=20, max_length=16384)


class AppleVerifyOut(BaseModel):
    verified: bool
    duplicate: bool = False
    order_no: str
    transaction_id: str
    product: str
    duration_days: int
    plan_expires_at: str | None
    is_auto_renewable: bool = False
    subscription_status: str | None = None
    auto_renew_enabled: bool | None = None


class AppleGuestVerifyOut(BaseModel):
    verified: bool
    transaction_id: str
    original_transaction_id: str
    product: str
    duration_days: int
    plan_expires_at: str
    entitlement_token: str
    is_auto_renewable: bool = True


class AppleNotificationIn(BaseModel):
    signedPayload: str = Field(min_length=20, max_length=32768)


class AppleNotificationOut(BaseModel):
    received: bool
    notification_type: str
    handled: bool


def _order_no() -> str:
    return "SL" + datetime.now(UTC).strftime("%Y%m%d%H%M%S") + secrets.token_hex(3).upper()


def sign_params(params: dict[str, str], key: str) -> str:
    """EasyPay MD5 sign: ASCII sort, drop sign/sign_type, append merchant key."""
    cleaned = {
        name: value
        for name, value in params.items()
        if name not in {"sign", "sign_type"} and value is not None and value != ""
    }
    query = "&".join(f"{name}={cleaned[name]}" for name in sorted(cleaned))
    return hashlib.md5(f"{query}{key}".encode()).hexdigest()


def verify_sign(params: dict[str, str], key: str) -> bool:
    received = params.get("sign", "").lower()
    if not received:
        return False
    return sign_params(params, key) == received


def _return_url(order_no: str, next_path: str | None = None) -> str:
    base = settings.ezfpy_return_url or f"{settings.frontend_url.rstrip('/')}/account"
    url = urlsplit(base)
    query = [(key, value) for key, value in parse_qsl(url.query, keep_blank_values=True)
             if key not in {"payment", "order", "next"}]
    query.extend([("payment", "return"), ("order", order_no),
                  ("next", safe_return_path(next_path))])
    return urlunsplit((url.scheme, url.netloc, url.path, urlencode(query), url.fragment))


def _notify_url(request: Request) -> str:
    if settings.ezfpy_notify_url:
        return settings.ezfpy_notify_url
    return f"{str(request.base_url).rstrip('/')}/api/v1/billing/notify"


@router.post("/checkout", response_model=CheckoutOut, summary="创建在线支付订单")
def checkout(
    body: CheckoutIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> CheckoutOut:
    plan = PLAN_BY_ID.get(body.plan_id)
    if plan is None or not plan.purchasable or plan.price_cny <= 0:
        raise HTTPException(status_code=400, detail="该套餐不支持在线支付")
    if body.payment_type not in PAYMENT_TYPES:
        raise HTTPException(status_code=400, detail="不支持的支付方式")
    if not settings.ezfpy_pid or not settings.ezfpy_key:
        raise HTTPException(status_code=503, detail="支付通道尚未配置")

    amount = Decimal(str(plan.price_cny))
    order = PaymentOrder(
        order_no=_order_no(),
        platform="ezfpy",
        user_id=user.id,
        buyer_email=user.email,
        buyer_phone=user.phone,
        product=plan.id,
        amount=amount,
        status="pending",
        note=plan.name,
    )
    session.add(order)
    session.commit()
    session.refresh(order)

    fields = {
        "pid": settings.ezfpy_pid,
        "type": body.payment_type,
        "out_trade_no": order.order_no,
        "notify_url": _notify_url(request),
        "return_url": _return_url(order.order_no, body.next_path),
        "name": f"StockLab {plan.name}",
        "money": f"{amount:.2f}",
        "sign_type": "MD5",
    }
    fields["sign"] = sign_params(fields, settings.ezfpy_key)
    return CheckoutOut(
        order_no=order.order_no,
        amount=float(amount),
        pay_url=f"{settings.ezfpy_base_url.rstrip('/')}/submit.php",
        fields=fields,
    )


@router.api_route(
    "/notify",
    methods=["GET", "POST"],
    summary="易支付异步回调",
    include_in_schema=False,
)
async def notify(
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> PlainTextResponse:
    if request.method == "POST":
        form = await request.form()
        params = {str(key): str(value) for key, value in form.items()}
    else:
        params = {key: value for key, value in request.query_params.items()}

    if not settings.ezfpy_key:
        return PlainTextResponse("fail", status_code=503)
    if not verify_sign(params, settings.ezfpy_key):
        return PlainTextResponse("fail", status_code=400)
    if params.get("pid") != settings.ezfpy_pid:
        return PlainTextResponse("fail", status_code=400)
    if params.get("trade_status") != "TRADE_SUCCESS":
        return PlainTextResponse("fail", status_code=400)

    order = session.scalar(
        select(PaymentOrder).where(PaymentOrder.order_no == params.get("out_trade_no"))
        .with_for_update().execution_options(populate_existing=True)
    )
    if order is None:
        return PlainTextResponse("fail", status_code=404)
    if order.platform != "ezfpy":
        return PlainTextResponse("fail", status_code=400)
    try:
        paid_amount = Decimal(params.get("money", "0"))
    except Exception:
        return PlainTextResponse("fail", status_code=400)
    if not paid_amount.is_finite() or paid_amount <= 0 or paid_amount != Decimal(str(order.amount)):
        return PlainTextResponse("fail", status_code=400)
    if order.status == "delivered":
        return PlainTextResponse("success")
    if order.status != "pending":
        return PlainTextResponse("fail", status_code=409)

    user = session.get(User, order.user_id) if order.user_id else None
    if user is None and order.buyer_email:
        user = session.scalar(
            select(User).where(User.email == order.buyer_email.lower())
        )
    if user is None:
        return PlainTextResponse("fail", status_code=404)

    plan = PLAN_BY_ID.get(order.product)
    if plan is None:
        return PlainTextResponse("fail", status_code=400)

    now = datetime.now(UTC)
    activate_membership(session, user, days=plan.duration_days, now=now, source="payment")
    order.status = "delivered"
    order.paid_at = now
    order.delivered_at = now
    order.external_order_id = params.get("trade_no")
    order.raw = params
    session.commit()
    return PlainTextResponse("success")


@router.get("/order/{order_no}", response_model=OrderStatusOut, summary="查询订单状态")
def order_status(
    order_no: str,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> OrderStatusOut:
    order = session.scalar(
        select(PaymentOrder).where(
            PaymentOrder.order_no == order_no,
            PaymentOrder.user_id == user.id,
            PaymentOrder.platform == "ezfpy",
        )
    )
    if order is None:
        raise HTTPException(status_code=404, detail="order not found")
    response.headers["Cache-Control"] = "no-store"
    return OrderStatusOut(
        order_no=order.order_no,
        status=order.status,
        product=order.product,
        amount=float(order.amount),
        paid_at=order.paid_at.isoformat() if order.paid_at else None,
        delivered_at=order.delivered_at.isoformat() if order.delivered_at else None,
        plan_expires_at=(
            user.plan_expires_at.isoformat() if user.plan_expires_at else None
        ),
    )


@router.post(
    "/apple/verify",
    response_model=AppleVerifyOut,
    summary="校验 Apple StoreKit 2 购买交易",
)
def verify_apple_purchase(
    body: AppleVerifyIn,
    session: Annotated[Session, Depends(get_session)],
    user: Annotated[User, Depends(get_current_user)],
) -> AppleVerifyOut:
    check_rate_limit(
        session,
        key=rate_limit_key("apple_verify_user", str(user.id)),
        limit=20,
        window_seconds=300,
        message="购买验证过于频繁，请稍后再试",
    )
    try:
        claims = parse_transaction_jws(body.signed_transaction)
    except AppleIAPError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if claims.revocation_date_ms is not None:
        raise HTTPException(status_code=400, detail="该笔 App Store 交易已被撤销或退款")

    existing = session.scalar(
        select(PaymentOrder)
        .where(
            PaymentOrder.platform == "apple_iap",
            PaymentOrder.external_order_id == claims.transaction_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    plan = PLAN_BY_ID.get(claims.plan_id) or PLANS[0]
    if existing is not None:
        if existing.user_id != user.id:
            raise HTTPException(status_code=409, detail="该笔 App Store 交易已绑定其他账号")
        if existing.status == "refunded":
            raise HTTPException(status_code=400, detail="该笔 App Store 交易已退款")
        existing_plan = PLAN_BY_ID.get(existing.product) or plan
        sub = session.scalar(
            select(AppleSubscription).where(
                AppleSubscription.original_transaction_id == claims.original_transaction_id
            )
        )
        return AppleVerifyOut(
            verified=True,
            duplicate=True,
            order_no=existing.order_no,
            transaction_id=claims.transaction_id,
            product=existing.product,
            duration_days=existing_plan.duration_days,
            plan_expires_at=user.plan_expires_at.isoformat() if user.plan_expires_at else None,
            is_auto_renewable=claims.is_auto_renewable,
            subscription_status=sub.status if sub is not None else None,
            auto_renew_enabled=sub.auto_renew_enabled if sub is not None else None,
        )

    now = datetime.now(UTC)
    sub: AppleSubscription | None = None
    if claims.is_auto_renewable:
        try:
            sub = sync_apple_subscription(
                session,
                user=user,
                claims=claims,
                status="active",
                now=now,
            )
        except AppleIAPConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    else:
        activate_membership(session, user, days=plan.duration_days, now=now, source="apple_iap")

    amount_value = plan.ios_price_cny if plan.ios_price_cny is not None else plan.price_cny
    order = PaymentOrder(
        order_no=_order_no(),
        platform="apple_iap",
        external_order_id=claims.transaction_id,
        user_id=user.id,
        buyer_email=user.email,
        buyer_phone=user.phone,
        product=plan.id,
        amount=Decimal(str(amount_value)),
        status="delivered",
        note=f"{plan.name} (Apple IAP {claims.environment})",
        raw=claims.raw,
        paid_at=now,
        delivered_at=now,
    )
    session.add(order)
    session.commit()
    session.refresh(user)
    return AppleVerifyOut(
        verified=True,
        duplicate=False,
        order_no=order.order_no,
        transaction_id=claims.transaction_id,
        product=order.product,
        duration_days=plan.duration_days,
        plan_expires_at=user.plan_expires_at.isoformat() if user.plan_expires_at else None,
        is_auto_renewable=claims.is_auto_renewable,
        subscription_status=sub.status if sub is not None else None,
        auto_renew_enabled=sub.auto_renew_enabled if sub is not None else None,
    )


@router.post(
    "/apple/verify-guest",
    response_model=AppleGuestVerifyOut,
    summary="免登录校验 Apple StoreKit 2 订阅并签发匿名会员令牌",
)
def verify_apple_guest_purchase(
    body: AppleVerifyIn,
    request: Request,
    session: Annotated[Session, Depends(get_session)],
) -> AppleGuestVerifyOut:
    """Verify an Apple StoreKit 2 transaction without requiring account registration (5.1.1(v))."""
    check_rate_limit(
        session,
        key=rate_limit_key("apple_guest_verify_ip", client_ip(request)),
        limit=30,
        window_seconds=300,
        message="购买验证过于频繁，请稍后再试",
    )
    try:
        claims = parse_transaction_jws(body.signed_transaction)
    except AppleIAPError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if claims.revocation_date_ms is not None:
        raise HTTPException(status_code=400, detail="该笔 App Store 交易已被撤销或退款")

    now = datetime.now(UTC)
    plan = PLAN_BY_ID.get(claims.plan_id) or PLANS[0]
    if claims.expires_at is not None:
        if claims.expires_at <= now:
            raise HTTPException(status_code=400, detail="该笔 App Store 订阅已过期")
        effective_expires = claims.expires_at
    else:
        purchase_dt = (
            datetime.fromtimestamp(claims.purchase_date_ms / 1000.0, tz=UTC)
            if claims.purchase_date_ms is not None
            else now
        )
        effective_expires = purchase_dt + timedelta(days=plan.duration_days)
        if effective_expires <= now:
            raise HTTPException(status_code=400, detail="该笔 App Store 会员已过期")

    token = create_apple_guest_token(
        original_transaction_id=claims.original_transaction_id,
        product_id=claims.product_id,
        expires_at=effective_expires,
    )
    return AppleGuestVerifyOut(
        verified=True,
        transaction_id=claims.transaction_id,
        original_transaction_id=claims.original_transaction_id,
        product=plan.id,
        duration_days=plan.duration_days,
        plan_expires_at=effective_expires.isoformat(),
        entitlement_token=token,
        is_auto_renewable=claims.is_auto_renewable,
    )


@router.post(
    "/apple/notifications",
    response_model=AppleNotificationOut,
    summary="Apple App Store Server Notifications V2 回调",
    include_in_schema=False,
)
def apple_server_notifications(
    body: AppleNotificationIn,
    session: Annotated[Session, Depends(get_session)],
) -> AppleNotificationOut:
    try:
        envelope = decode_apple_jws(body.signedPayload)
    except AppleIAPError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    notification_type = str(envelope.get("notificationType") or "UNKNOWN").upper()
    subtype = str(envelope.get("subtype") or "").upper()
    data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
    signed_tx = data.get("signedTransactionInfo") if isinstance(data, dict) else None
    signed_renewal = data.get("signedRenewalInfo") if isinstance(data, dict) else None

    tx = None
    if isinstance(signed_tx, str) and signed_tx:
        try:
            tx = parse_transaction_jws(signed_tx)
        except AppleIAPError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    renewal = None
    if isinstance(signed_renewal, str) and signed_renewal:
        try:
            renewal = parse_renewal_jws(signed_renewal)
        except AppleIAPError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    handled = False
    now = datetime.now(UTC)

    if notification_type in {"REFUND", "REVOKE"} and tx is not None:
        handled = revoke_apple_order(
            session,
            transaction_id=tx.transaction_id,
            original_transaction_id=tx.original_transaction_id,
            duration_days=tx.duration_days,
            reason=notification_type,
            raw_event=envelope,
            now=now,
        )
        session.commit()
    elif (
        notification_type in {"SUBSCRIBED", "DID_RENEW", "OFFER_REDEEMED", "RENEWAL_EXTENDED"}
        and tx is not None
    ):
        user = resolve_user_for_apple_event(
            session,
            original_transaction_id=tx.original_transaction_id,
            app_account_token=tx.app_account_token,
        )
        if user is not None:
            auto_renew = (
                renewal.auto_renew_status == 1
                if renewal is not None and renewal.auto_renew_status is not None
                else True
            )
            sync_apple_subscription(
                session,
                user=user,
                claims=tx,
                status="active",
                auto_renew_enabled=auto_renew,
                auto_renew_product_id=renewal.auto_renew_product_id if renewal else None,
                raw_event=envelope,
                now=now,
            )
            existing_order = session.scalar(
                select(PaymentOrder).where(
                    PaymentOrder.platform == "apple_iap",
                    PaymentOrder.external_order_id == tx.transaction_id,
                )
            )
            if existing_order is None:
                plan = PLAN_BY_ID.get(tx.plan_id) or PLANS[0]
                amount_value = (
                    plan.ios_price_cny if plan.ios_price_cny is not None else plan.price_cny
                )
                order = PaymentOrder(
                    order_no=_order_no(),
                    platform="apple_iap",
                    external_order_id=tx.transaction_id,
                    user_id=user.id,
                    buyer_email=user.email,
                    buyer_phone=user.phone,
                    product=plan.id,
                    amount=Decimal(str(amount_value)),
                    status="delivered",
                    note=f"{plan.name} (Apple {notification_type} {tx.environment})",
                    raw=tx.raw,
                    paid_at=now,
                    delivered_at=now,
                )
                session.add(order)
                session.add(
                    AdminAuditLog(
                        user_id=user.id,
                        action=f"apple_iap_{notification_type.lower()}",
                        target_type="payment_order",
                        target_id=order.order_no,
                        detail={
                            "transaction_id": tx.transaction_id,
                            "original_transaction_id": tx.original_transaction_id,
                            "product": plan.id,
                            "subtype": subtype,
                        },
                    )
                )
            session.commit()
            handled = True
    elif notification_type == "DID_CHANGE_RENEWAL_STATUS":
        orig_tx_id = (
            renewal.original_transaction_id
            if renewal is not None
            else (tx.original_transaction_id if tx is not None else "")
        )
        if orig_tx_id:
            sub = session.scalar(
                select(AppleSubscription)
                .where(AppleSubscription.original_transaction_id == orig_tx_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if sub is not None:
                if subtype == "AUTO_RENEW_ENABLED":
                    sub.auto_renew_enabled = True
                elif subtype == "AUTO_RENEW_DISABLED":
                    sub.auto_renew_enabled = False
                elif renewal is not None and renewal.auto_renew_status is not None:
                    sub.auto_renew_enabled = renewal.auto_renew_status == 1
                sub.raw = {**(sub.raw or {}), "last_renewal_status_event": envelope}
                session.commit()
                handled = True
    elif notification_type == "DID_CHANGE_RENEWAL_PREF":
        orig_tx_id = (
            renewal.original_transaction_id
            if renewal is not None
            else (tx.original_transaction_id if tx is not None else "")
        )
        if orig_tx_id:
            if subtype == "UPGRADE" and tx is not None:
                user = resolve_user_for_apple_event(
                    session,
                    original_transaction_id=tx.original_transaction_id,
                    app_account_token=tx.app_account_token,
                )
                if user is not None:
                    sync_apple_subscription(
                        session,
                        user=user,
                        claims=tx,
                        status="active",
                        auto_renew_product_id=(
                            renewal.auto_renew_product_id if renewal else tx.product_id
                        ),
                        raw_event=envelope,
                        now=now,
                    )
                    session.commit()
                    handled = True
            else:
                sub = session.scalar(
                    select(AppleSubscription)
                    .where(AppleSubscription.original_transaction_id == orig_tx_id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                )
                if sub is not None:
                    if renewal is not None and renewal.auto_renew_product_id:
                        sub.auto_renew_product_id = renewal.auto_renew_product_id
                    sub.raw = {**(sub.raw or {}), "last_renewal_pref_event": envelope}
                    session.commit()
                    handled = True
    elif notification_type == "DID_FAIL_TO_RENEW" and tx is not None:
        sub = session.scalar(
            select(AppleSubscription)
            .where(AppleSubscription.original_transaction_id == tx.original_transaction_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if sub is not None:
            sub.status = "grace_period" if subtype == "GRACE_PERIOD" else "billing_retry"
            sub.raw = {**(sub.raw or {}), "last_billing_failure": envelope}
            session.commit()
            handled = True
    elif notification_type in {"EXPIRED", "GRACE_PERIOD_EXPIRED"} and tx is not None:
        user = resolve_user_for_apple_event(
            session,
            original_transaction_id=tx.original_transaction_id,
            app_account_token=tx.app_account_token,
        )
        if user is not None:
            sync_apple_subscription(
                session,
                user=user,
                claims=tx,
                status="expired",
                auto_renew_enabled=False,
                raw_event=envelope,
                now=now,
            )
            session.commit()
            handled = True

    return AppleNotificationOut(
        received=True,
        notification_type=notification_type,
        handled=handled,
    )
