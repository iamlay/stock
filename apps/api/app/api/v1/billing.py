from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.plans import LEGACY_PLANS, PLANS
from app.db import get_session
from app.db.models import PaymentOrder, User
from app.security import get_current_user
from app.services.apple_iap import (
    AppleIAPError,
    decode_apple_jws,
    parse_transaction_jws,
    revoke_apple_order,
)
from app.services.membership import activate_membership
from app.services.rate_limit import check_rate_limit, rate_limit_key
from app.services.return_paths import safe_return_path
from app.settings import settings

router = APIRouter(prefix="/billing", tags=["billing"])

PLAN_BY_ID = {plan.id: plan for plan in [*PLANS, *LEGACY_PLANS]}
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
    plan = PLANS[0]
    if existing is not None:
        if existing.user_id != user.id:
            raise HTTPException(status_code=409, detail="该笔 App Store 交易已绑定其他账号")
        if existing.status == "refunded":
            raise HTTPException(status_code=400, detail="该笔 App Store 交易已退款")
        return AppleVerifyOut(
            verified=True,
            duplicate=True,
            order_no=existing.order_no,
            transaction_id=claims.transaction_id,
            product=existing.product,
            duration_days=plan.duration_days,
            plan_expires_at=user.plan_expires_at.isoformat() if user.plan_expires_at else None,
        )

    now = datetime.now(UTC)
    activate_membership(session, user, days=plan.duration_days, now=now, source="apple_iap")
    order = PaymentOrder(
        order_no=_order_no(),
        platform="apple_iap",
        external_order_id=claims.transaction_id,
        user_id=user.id,
        buyer_email=user.email,
        buyer_phone=user.phone,
        product=plan.id,
        amount=Decimal(str(settings.ios_member_price_cny)),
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
    handled = False
    if notification_type in {"REFUND", "REVOKE"}:
        data = envelope.get("data") or {}
        signed_tx = data.get("signedTransactionInfo") if isinstance(data, dict) else None
        if isinstance(signed_tx, str) and signed_tx:
            try:
                tx = parse_transaction_jws(signed_tx)
            except AppleIAPError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            handled = revoke_apple_order(
                session,
                transaction_id=tx.transaction_id,
                duration_days=PLANS[0].duration_days,
                reason=notification_type,
                raw_event=envelope,
            )
            session.commit()

    return AppleNotificationOut(
        received=True,
        notification_type=notification_type,
        handled=handled,
    )
