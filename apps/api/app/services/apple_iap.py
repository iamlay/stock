from __future__ import annotations

import base64
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.plans import PLAN_BY_ID, resolve_apple_plan
from app.db.models import AdminAuditLog, AppleSubscription, PaymentOrder, User
from app.services.membership import activate_membership, lock_user
from app.settings import settings

_APPLE_TOKEN_SALT = b"stocklab-apple-account-token-v1"


class AppleIAPError(ValueError):
    """Raised when an Apple StoreKit 2 JWS transaction or notification is invalid."""


class AppleIAPConflictError(AppleIAPError):
    """Raised when an Apple transaction or subscription belongs to another user."""


@dataclass(frozen=True)
class AppleTransactionClaims:
    transaction_id: str
    original_transaction_id: str
    bundle_id: str
    product_id: str
    plan_id: str
    duration_days: int
    is_auto_renewable: bool
    environment: str
    purchase_date_ms: int | None
    expires_date_ms: int | None
    revocation_date_ms: int | None
    app_account_token: str | None
    product_type: str | None
    raw: dict[str, Any]

    @property
    def expires_at(self) -> datetime | None:
        if self.expires_date_ms is None:
            return None
        return datetime.fromtimestamp(self.expires_date_ms / 1000.0, tz=UTC)


@dataclass(frozen=True)
class AppleRenewalClaims:
    original_transaction_id: str
    product_id: str | None
    auto_renew_product_id: str | None
    auto_renew_status: int | None
    expiration_intent: int | None
    raw: dict[str, Any]


def apple_account_token_for_user(user_id: int) -> str:
    """Return a stable, valid RFC-4122 UUID bound to user_id for StoreKit appAccountToken."""
    if user_id <= 0 or user_id >= 2**32:
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"stocklab.user.{user_id}"))
    digest = hashlib.sha256(_APPLE_TOKEN_SALT + user_id.to_bytes(8, "big")).digest()
    raw = bytearray(digest[:16])
    raw[6] = (raw[6] & 0x0F) | 0x40
    raw[8] = (raw[8] & 0x3F) | 0x80
    mask = hashlib.sha256(_APPLE_TOKEN_SALT + b":mask:" + bytes(raw[:12])).digest()[:4]
    uid_bytes = user_id.to_bytes(4, "big")
    for idx in range(4):
        raw[12 + idx] = uid_bytes[idx] ^ mask[idx]
    return str(uuid.UUID(bytes=bytes(raw)))


def user_id_from_apple_account_token(token: str | None) -> int | None:
    """Recover and integrity-check user_id from an appAccountToken UUID in O(1)."""
    if not token:
        return None
    try:
        parsed = uuid.UUID(token.strip())
    except (ValueError, AttributeError):
        return None
    raw = parsed.bytes
    mask = hashlib.sha256(_APPLE_TOKEN_SALT + b":mask:" + raw[:12]).digest()[:4]
    candidate = int.from_bytes(bytes(raw[12 + idx] ^ mask[idx] for idx in range(4)), "big")
    if candidate <= 0:
        return None
    if apple_account_token_for_user(candidate) != str(parsed):
        return None
    return candidate


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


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
    resolved = resolve_apple_plan(product_id)
    if resolved is None:
        raise AppleIAPError("不支持的 App Store 商品 ID")
    plan, configured_auto_renewable = resolved
    if settings.env == "production" and environment.lower() == "xcode":
        raise AppleIAPError("生产环境不接受本地 Xcode 测试交易")

    product_type_raw = payload.get("type")
    product_type = str(product_type_raw).strip() if product_type_raw else None
    if product_type == "Auto-Renewable Subscription":
        is_auto = True
    elif product_type == "Non-Renewing Subscription":
        is_auto = False
    else:
        is_auto = configured_auto_renewable

    revocation_ms = payload.get("revocationDate")
    purchase_ms = payload.get("purchaseDate")
    expires_ms = payload.get("expiresDate")
    app_token_raw = payload.get("appAccountToken")
    app_token = str(app_token_raw).strip() if app_token_raw else None

    return AppleTransactionClaims(
        transaction_id=transaction_id,
        original_transaction_id=original_tx_id,
        bundle_id=bundle_id,
        product_id=product_id,
        plan_id=plan.id,
        duration_days=plan.duration_days,
        is_auto_renewable=is_auto,
        environment=environment,
        purchase_date_ms=int(purchase_ms) if purchase_ms is not None else None,
        expires_date_ms=int(expires_ms) if expires_ms is not None else None,
        revocation_date_ms=int(revocation_ms) if revocation_ms is not None else None,
        app_account_token=app_token,
        product_type=product_type,
        raw=payload,
    )


def parse_renewal_jws(
    signed_renewal: str,
    *,
    verify_signature: bool | None = None,
) -> AppleRenewalClaims:
    payload = decode_apple_jws(signed_renewal, verify_signature=verify_signature)
    original_tx_id = str(payload.get("originalTransactionId") or "").strip()
    if not original_tx_id:
        raise AppleIAPError("缺少 Apple originalTransactionId")
    auto_renew_status = payload.get("autoRenewStatus")
    expiration_intent = payload.get("expirationIntent")
    return AppleRenewalClaims(
        original_transaction_id=original_tx_id,
        product_id=str(payload.get("productId")).strip() if payload.get("productId") else None,
        auto_renew_product_id=(
            str(payload.get("autoRenewProductId")).strip()
            if payload.get("autoRenewProductId")
            else None
        ),
        auto_renew_status=int(auto_renew_status) if auto_renew_status is not None else None,
        expiration_intent=int(expiration_intent) if expiration_intent is not None else None,
        raw=payload,
    )


def resolve_user_for_apple_event(
    session: Session,
    *,
    original_transaction_id: str,
    app_account_token: str | None = None,
) -> User | None:
    """Locate the owning User for an Apple Server Notification V2 event."""
    sub = session.scalar(
        select(AppleSubscription).where(
            AppleSubscription.original_transaction_id == original_transaction_id
        )
    )
    if sub is not None:
        return session.get(User, sub.user_id)

    if app_account_token:
        sub_by_token = session.scalar(
            select(AppleSubscription).where(
                AppleSubscription.app_account_token == app_account_token
            )
        )
        if sub_by_token is not None:
            return session.get(User, sub_by_token.user_id)
        decoded_uid = user_id_from_apple_account_token(app_account_token)
        if decoded_uid is not None:
            user = session.get(User, decoded_uid)
            if user is not None and user.status != "deleted":
                return user

    order = session.scalar(
        select(PaymentOrder)
        .where(
            PaymentOrder.platform == "apple_iap",
            PaymentOrder.external_order_id == original_transaction_id,
        )
        .limit(1)
    )
    if order is not None and order.user_id is not None:
        return session.get(User, order.user_id)

    return None


def sync_apple_subscription(
    session: Session,
    *,
    user: User,
    claims: AppleTransactionClaims,
    status: str = "active",
    auto_renew_enabled: bool | None = None,
    auto_renew_product_id: str | None = None,
    raw_event: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> AppleSubscription:
    """Upsert AppleSubscription and synchronize User membership expiry safely."""
    current = now or datetime.now(UTC)
    sub = session.scalar(
        select(AppleSubscription)
        .where(AppleSubscription.original_transaction_id == claims.original_transaction_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if sub is not None and sub.user_id != user.id:
        raise AppleIAPConflictError("该笔 App Store 订阅已绑定其他账号")

    effective_expires = claims.expires_at or (current + timedelta(days=claims.duration_days))
    if sub is None:
        sub = AppleSubscription(
            user_id=user.id,
            original_transaction_id=claims.original_transaction_id,
            latest_transaction_id=claims.transaction_id,
            app_account_token=claims.app_account_token or apple_account_token_for_user(user.id),
            product_id=claims.product_id,
            plan_id=claims.plan_id,
            status=status,
            auto_renew_enabled=True if auto_renew_enabled is None else auto_renew_enabled,
            auto_renew_product_id=auto_renew_product_id or claims.product_id,
            environment=claims.environment,
            expires_at=effective_expires,
            raw=raw_event if raw_event is not None else claims.raw,
        )
        session.add(sub)
    else:
        sub.latest_transaction_id = claims.transaction_id
        if claims.app_account_token:
            sub.app_account_token = claims.app_account_token
        sub.product_id = claims.product_id
        sub.plan_id = claims.plan_id
        sub.status = status
        if auto_renew_enabled is not None:
            sub.auto_renew_enabled = auto_renew_enabled
        if auto_renew_product_id is not None:
            sub.auto_renew_product_id = auto_renew_product_id
        sub.environment = claims.environment
        if claims.expires_at is not None:
            sub.expires_at = claims.expires_at
        elif sub.expires_at is None or _aware(sub.expires_at) < effective_expires:
            sub.expires_at = effective_expires
        sub.raw = {**(sub.raw or {}), **(raw_event or claims.raw)}

    # Synchronize User membership without clobbering permanent or longer Web/redeem entitlements.
    user = lock_user(session, user)
    if status == "active":
        if claims.expires_at is not None:
            existing = _aware(user.plan_expires_at)
            if user.plan == "member" and existing is None:
                pass  # Preserve permanent memberships.
            else:
                target = claims.expires_at
                if user.plan == "member" and existing is not None and existing > target:
                    target = existing
                user.plan = "member"
                user.plan_expires_at = target
                user.entitlement_source = "apple_iap"
        else:
            activate_membership(
                session, user, days=claims.duration_days, now=current, source="apple_iap"
            )
    elif status == "expired":
        existing = _aware(user.plan_expires_at)
        if user.plan == "member" and existing is not None and existing <= current:
            user.plan = "free"
            user.plan_expires_at = None

    return sub


def revoke_apple_order(
    session: Session,
    *,
    transaction_id: str,
    original_transaction_id: str | None = None,
    duration_days: int | None = None,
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

    plan = PLAN_BY_ID.get(order.product)
    effective_days = duration_days if duration_days is not None else (
        plan.duration_days if plan is not None else 30
    )

    order.status = "refunded"
    order.refunded_at = current
    order.note = f"{order.note or ''} [Apple {reason}]".strip()
    order.raw = {**(order.raw or {}), "apple_revocation": raw_event}

    # Also mark the corresponding AppleSubscription refunded/revoked if present.
    sub_query = select(AppleSubscription).where(
        AppleSubscription.latest_transaction_id == transaction_id
    )
    if original_transaction_id:
        sub_query = select(AppleSubscription).where(
            AppleSubscription.original_transaction_id == original_transaction_id
        )
    sub = session.scalar(sub_query.with_for_update().execution_options(populate_existing=True))
    if sub is not None:
        sub.status = "refunded" if reason == "REFUND" else "revoked"
        sub.auto_renew_enabled = False
        sub.raw = {**(sub.raw or {}), "apple_revocation": raw_event}

    if order.user_id is not None:
        user = session.get(User, order.user_id)
        if user is not None:
            lock_user(session, user)
            if user.plan_expires_at is not None:
                expires = _aware(user.plan_expires_at)
                assert expires is not None
                updated_expires = expires - timedelta(days=effective_days)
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
            detail={
                "transaction_id": transaction_id,
                "product": order.product,
                "reason": reason,
                "days": effective_days,
            },
        )
    )
    return True
