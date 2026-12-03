from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdminAuditLog, PaymentOrder, User
from app.services.membership import lock_user
from app.settings import settings


class AppleIAPError(ValueError):
    """Raised when an Apple StoreKit 2 JWS transaction or notification is invalid."""


@dataclass(frozen=True)
class AppleTransactionClaims:
    transaction_id: str
    original_transaction_id: str
    bundle_id: str
    product_id: str
    environment: str
    purchase_date_ms: int | None
    revocation_date_ms: int | None
    raw: dict[str, Any]


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def decode_apple_jws(signed_jws: str, *, verify_signature: bool | None = None) -> dict[str, Any]:
    """Decode and optionally cryptographically verify an Apple StoreKit 2 JWS."""
    parts = signed_jws.strip().split(".")
    if len(parts) != 3:
        raise AppleIAPError("交易凭据格式无效（需标准 3 段 JWS）")

    try:
        header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except Exception as exc:
        raise AppleIAPError("无法解析交易凭据内容") from exc

    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise AppleIAPError("交易凭据载荷格式无效")

    should_verify = (
        settings.apple_iap_verify_jws if verify_signature is None else verify_signature
    )
    if should_verify:
        x5c = header.get("x5c")
        if not isinstance(x5c, list) or not x5c:
            raise AppleIAPError("交易凭据缺少 Apple 证书链 (x5c)")
        try:
            from cryptography.x509 import load_der_x509_certificate

            leaf_cert = load_der_x509_certificate(base64.b64decode(x5c[0]))
            public_key = leaf_cert.public_key()
            verified = jwt.decode(
                signed_jws,
                public_key,
                algorithms=[str(header.get("alg") or "ES256")],
                options={"verify_aud": False},
            )
            if isinstance(verified, dict):
                payload = verified
        except Exception as exc:
            raise AppleIAPError("Apple JWS 签名校验失败") from exc

    return payload


def parse_transaction_jws(
    signed_transaction: str,
    *,
    verify_signature: bool | None = None,
) -> AppleTransactionClaims:
    payload = decode_apple_jws(signed_transaction, verify_signature=verify_signature)

    bundle_id = str(payload.get("bundleId") or "").strip()
    product_id = str(payload.get("productId") or "").strip()
    transaction_id = str(payload.get("transactionId") or "").strip()
    original_tx_id = str(payload.get("originalTransactionId") or transaction_id).strip()
    environment = str(payload.get("environment") or "Production").strip()

    if not transaction_id:
        raise AppleIAPError("缺少 Apple transactionId")
    if bundle_id != settings.ios_bundle_id:
        raise AppleIAPError("交易 Bundle ID 与当前应用不匹配")
    if product_id != settings.ios_member_product_id:
        raise AppleIAPError("不支持的 App Store 商品 ID")
    if settings.env == "production" and environment.lower() == "xcode":
        raise AppleIAPError("生产环境不接受本地 Xcode 测试交易")

    revocation_ms = payload.get("revocationDate")
    purchase_ms = payload.get("purchaseDate")
    return AppleTransactionClaims(
        transaction_id=transaction_id,
        original_transaction_id=original_tx_id,
        bundle_id=bundle_id,
        product_id=product_id,
        environment=environment,
        purchase_date_ms=int(purchase_ms) if purchase_ms is not None else None,
        revocation_date_ms=int(revocation_ms) if revocation_ms is not None else None,
        raw=payload,
    )


def revoke_apple_order(
    session: Session,
    *,
    transaction_id: str,
    duration_days: int,
    reason: str,
    raw_event: dict[str, Any],
    now: datetime | None = None,
) -> bool:
    """Idempotently mark an Apple IAP order refunded and deduct granted membership days."""
    current = now or datetime.now(UTC)
    order = session.scalar(
        select(PaymentOrder)
        .where(
            PaymentOrder.platform == "apple_iap",
            PaymentOrder.external_order_id == transaction_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if order is None or order.status == "refunded":
        return False

    order.status = "refunded"
    order.refunded_at = current
    order.note = f"{order.note or ''} [Apple {reason}]".strip()
    order.raw = {**(order.raw or {}), "apple_revocation": raw_event}

    if order.user_id is not None:
        user = session.get(User, order.user_id)
        if user is not None:
            lock_user(session, user)
            if user.plan_expires_at is not None:
                expires = (
                    user.plan_expires_at
                    if user.plan_expires_at.tzinfo is not None
                    else user.plan_expires_at.replace(tzinfo=UTC)
                )
                updated_expires = expires - timedelta(days=duration_days)
                if updated_expires <= current:
                    user.plan = "free"
                    user.plan_expires_at = None
                else:
                    user.plan_expires_at = updated_expires

    session.add(
        AdminAuditLog(
            user_id=order.user_id,
            action="apple_iap_refund",
            target_type="payment_order",
            target_id=order.order_no,
            detail={"transaction_id": transaction_id, "reason": reason, "days": duration_days},
        )
    )
    return True
