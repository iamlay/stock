from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.db.models import AppleSubscription, PaymentOrder, User
from app.db.session import get_session
from app.main import app
from app.security import create_access_token, hash_password
from app.services.apple_iap import apple_account_token_for_user, user_id_from_apple_account_token
from app.settings import settings


def _make_unsigned_jws(payload: dict) -> str:
    header = {"alg": "ES256", "x5c": []}

    def enc(d: dict) -> str:
        return (
            base64.urlsafe_b64encode(json.dumps(d, separators=(",", ":")).encode("utf-8"))
            .rstrip(b"=")
            .decode("ascii")
        )

    return f"{enc(header)}.{enc(payload)}.c2lnbmF0dXJl"


def _make_user(session, email: str) -> User:
    user = User(
        email=email,
        password_hash=hash_password("StrongPass123!"),
        email_verified_at=datetime.now(UTC),
        role="member",
        plan="free",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


def test_apple_account_token_roundtrip():
    for uid in (1, 42, 999999):
        token = apple_account_token_for_user(uid)
        assert user_id_from_apple_account_token(token) == uid
    assert user_id_from_apple_account_token("not-a-uuid") is None
    assert user_id_from_apple_account_token("00000000-0000-4000-8000-000000000000") is None


def test_apple_iap_verify_idempotency_cross_account_and_refund(session):
    alice = _make_user(session, "alice-iap@example.com")
    bob = _make_user(session, "bob-iap@example.com")
    exp_dt = datetime.now(UTC) + timedelta(days=30)

    tx_jws = _make_unsigned_jws(
        {
            "transactionId": "2000000123456789",
            "originalTransactionId": "2000000123456789",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_monthly_product_id,
            "type": "Auto-Renewable Subscription",
            "environment": "Sandbox",
            "purchaseDate": _ms(datetime.now(UTC)),
            "expiresDate": _ms(exp_dt),
            "appAccountToken": apple_account_token_for_user(alice.id),
        }
    )

    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            alice_headers = {"Authorization": f"Bearer {create_access_token(alice)}"}
            bob_headers = {"Authorization": f"Bearer {create_access_token(bob)}"}

            # 1. First verify activates monthly auto-renewable subscription and records ¥10 order.
            r1 = client.post(
                "/api/v1/billing/apple/verify",
                json={"signed_transaction": tx_jws},
                headers=alice_headers,
            )
            assert r1.status_code == 200
            body1 = r1.json()
            assert body1["verified"] is True
            assert body1["duplicate"] is False
            assert body1["product"] == "standard-monthly"
            assert body1["duration_days"] == 30
            assert body1["is_auto_renewable"] is True
            assert body1["subscription_status"] == "active"
            assert body1["auto_renew_enabled"] is True

            session.refresh(alice)
            first_expires = alice.plan_expires_at
            assert alice.plan == "member"
            order = session.query(PaymentOrder).filter_by(
                platform="apple_iap", external_order_id="2000000123456789"
            ).one()
            assert order.amount == Decimal("10.00")
            assert order.product == "standard-monthly"
            assert order.status == "delivered"

            sub = session.query(AppleSubscription).filter_by(
                original_transaction_id="2000000123456789"
            ).one()
            assert sub.user_id == alice.id
            assert sub.status == "active"
            assert sub.auto_renew_enabled is True

            # 2. Duplicate verify by same user is idempotent.
            r2 = client.post(
                "/api/v1/billing/apple/verify",
                json={"signed_transaction": tx_jws},
                headers=alice_headers,
            )
            assert r2.status_code == 200
            assert r2.json()["duplicate"] is True
            session.refresh(alice)
            assert alice.plan_expires_at == first_expires

            # 3. Another user cannot replay the same Apple transactionId.
            r3 = client.post(
                "/api/v1/billing/apple/verify",
                json={"signed_transaction": tx_jws},
                headers=bob_headers,
            )
            assert r3.status_code == 409

            # 4. Apple Server Notification V2 REFUND revokes order, subscription & membership.
            notif_jws = _make_unsigned_jws(
                {
                    "notificationType": "REFUND",
                    "data": {"signedTransactionInfo": tx_jws},
                }
            )
            n1 = client.post(
                "/api/v1/billing/apple/notifications",
                json={"signedPayload": notif_jws},
            )
            assert n1.status_code == 200
            assert n1.json() == {
                "received": True,
                "notification_type": "REFUND",
                "handled": True,
            }
            session.refresh(alice)
            session.refresh(order)
            session.refresh(sub)
            assert order.status == "refunded"
            assert sub.status == "refunded"
            assert sub.auto_renew_enabled is False
            assert alice.plan == "free"
            assert alice.plan_expires_at is None

            # 5. Repeated refund webhook is idempotent.
            n2 = client.post(
                "/api/v1/billing/apple/notifications",
                json={"signedPayload": notif_jws},
            )
            assert n2.status_code == 200
            assert n2.json()["handled"] is False
    finally:
        app.dependency_overrides.clear()


def test_apple_iap_quarterly_and_yearly_verify_and_exact_refund(session):
    alice = _make_user(session, "tiers-iap@example.com")
    # Give Alice 200 existing days from Web so partial refund deduction is observable.
    alice.plan = "member"
    alice.plan_expires_at = datetime.now(UTC) + timedelta(days=200)
    session.commit()

    quarterly_exp = datetime.now(UTC) + timedelta(days=90)
    quarterly_tx = _make_unsigned_jws(
        {
            "transactionId": "5000000101",
            "originalTransactionId": "5000000101",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_quarterly_product_id,
            "type": "Auto-Renewable Subscription",
            "environment": "Production",
            "expiresDate": _ms(quarterly_exp),
        }
    )
    yearly_exp = datetime.now(UTC) + timedelta(days=365)
    yearly_tx = _make_unsigned_jws(
        {
            "transactionId": "5000000202",
            "originalTransactionId": "5000000202",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_yearly_product_id,
            "type": "Auto-Renewable Subscription",
            "environment": "Production",
            "expiresDate": _ms(yearly_exp),
        }
    )

    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {create_access_token(alice)}"}

            # Verify quarterly (¥25, 90d) - does not shorten existing 200d Web entitlement.
            rq = client.post(
                "/api/v1/billing/apple/verify",
                json={"signed_transaction": quarterly_tx},
                headers=headers,
            )
            assert rq.status_code == 200
            assert rq.json()["product"] == "standard-quarterly"
            assert rq.json()["duration_days"] == 90
            q_order = session.query(PaymentOrder).filter_by(external_order_id="5000000101").one()
            assert q_order.amount == Decimal("25.00")
            assert q_order.product == "standard-quarterly"
            session.refresh(alice)
            assert alice.plan_expires_at.replace(tzinfo=UTC) > datetime.now(UTC) + timedelta(
                days=195
            )

            # Verify yearly (¥90, 365d) - extends entitlement to ~365d.
            ry = client.post(
                "/api/v1/billing/apple/verify",
                json={"signed_transaction": yearly_tx},
                headers=headers,
            )
            assert ry.status_code == 200
            assert ry.json()["product"] == "standard-yearly"
            assert ry.json()["duration_days"] == 365
            y_order = session.query(PaymentOrder).filter_by(external_order_id="5000000202").one()
            assert y_order.amount == Decimal("90.00")
            session.refresh(alice)
            before_refund = alice.plan_expires_at.replace(tzinfo=UTC)
            assert before_refund > datetime.now(UTC) + timedelta(days=360)

            # Refund quarterly deducts 90 days (not 30 days!).
            ref_q = _make_unsigned_jws(
                {"notificationType": "REFUND", "data": {"signedTransactionInfo": quarterly_tx}}
            )
            res = client.post("/api/v1/billing/apple/notifications", json={"signedPayload": ref_q})
            assert res.status_code == 200
            assert res.json()["handled"] is True
            session.refresh(alice)
            after_refund = alice.plan_expires_at.replace(tzinfo=UTC)
            assert abs((before_refund - after_refund).days - 90) <= 1
    finally:
        app.dependency_overrides.clear()


def test_apple_subscription_lifecycle_webhooks_renew_upgrade_cancel_expire(session):
    alice = _make_user(session, "sub-lifecycle@example.com")
    token = apple_account_token_for_user(alice.id)
    now = datetime.now(UTC)

    # 1. SUBSCRIBED webhook arrives BEFORE client /verify, resolved via appAccountToken.
    tx1 = _make_unsigned_jws(
        {
            "transactionId": "6000001",
            "originalTransactionId": "6000001",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_monthly_product_id,
            "type": "Auto-Renewable Subscription",
            "environment": "Sandbox",
            "expiresDate": _ms(now + timedelta(days=30)),
            "appAccountToken": token,
        }
    )
    ren1 = _make_unsigned_jws(
        {
            "originalTransactionId": "6000001",
            "productId": settings.ios_member_monthly_product_id,
            "autoRenewProductId": settings.ios_member_monthly_product_id,
            "autoRenewStatus": 1,
        }
    )

    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            r_sub = client.post(
                "/api/v1/billing/apple/notifications",
                json={
                    "signedPayload": _make_unsigned_jws(
                        {
                            "notificationType": "SUBSCRIBED",
                            "subtype": "INITIAL_BUY",
                            "data": {
                                "signedTransactionInfo": tx1,
                                "signedRenewalInfo": ren1,
                            },
                        }
                    )
                },
            )
            assert r_sub.status_code == 200
            assert r_sub.json()["handled"] is True
            session.refresh(alice)
            assert alice.plan == "member"
            sub = session.query(AppleSubscription).filter_by(
                original_transaction_id="6000001"
            ).one()
            assert sub.user_id == alice.id
            assert sub.status == "active"
            assert sub.auto_renew_enabled is True

            # 2. DID_RENEW extends subscription & writes a new PaymentOrder.
            tx2 = _make_unsigned_jws(
                {
                    "transactionId": "6000002",
                    "originalTransactionId": "6000001",
                    "bundleId": settings.ios_bundle_id,
                    "productId": settings.ios_member_monthly_product_id,
                    "type": "Auto-Renewable Subscription",
                    "environment": "Sandbox",
                    "expiresDate": _ms(now + timedelta(days=60)),
                }
            )
            r_ren = client.post(
                "/api/v1/billing/apple/notifications",
                json={
                    "signedPayload": _make_unsigned_jws(
                        {
                            "notificationType": "DID_RENEW",
                            "data": {"signedTransactionInfo": tx2, "signedRenewalInfo": ren1},
                        }
                    )
                },
            )
            assert r_ren.status_code == 200
            assert r_ren.json()["handled"] is True
            session.refresh(alice)
            assert alice.plan_expires_at.replace(tzinfo=UTC) >= now + timedelta(days=59)
            assert (
                session.query(PaymentOrder)
                .filter_by(platform="apple_iap", external_order_id="6000002")
                .count()
                == 1
            )

            # 3. DID_CHANGE_RENEWAL_PREF UPGRADE -> yearly.
            tx3 = _make_unsigned_jws(
                {
                    "transactionId": "6000003",
                    "originalTransactionId": "6000001",
                    "bundleId": settings.ios_bundle_id,
                    "productId": settings.ios_member_yearly_product_id,
                    "type": "Auto-Renewable Subscription",
                    "environment": "Sandbox",
                    "expiresDate": _ms(now + timedelta(days=365)),
                }
            )
            ren_up = _make_unsigned_jws(
                {
                    "originalTransactionId": "6000001",
                    "productId": settings.ios_member_yearly_product_id,
                    "autoRenewProductId": settings.ios_member_yearly_product_id,
                    "autoRenewStatus": 1,
                }
            )
            r_up = client.post(
                "/api/v1/billing/apple/notifications",
                json={
                    "signedPayload": _make_unsigned_jws(
                        {
                            "notificationType": "DID_CHANGE_RENEWAL_PREF",
                            "subtype": "UPGRADE",
                            "data": {"signedTransactionInfo": tx3, "signedRenewalInfo": ren_up},
                        }
                    )
                },
            )
            assert r_up.status_code == 200
            assert r_up.json()["handled"] is True
            session.refresh(sub)
            assert sub.plan_id == "standard-yearly"
            assert sub.product_id == settings.ios_member_yearly_product_id

            # 4. DID_CHANGE_RENEWAL_STATUS AUTO_RENEW_DISABLED.
            ren_off = _make_unsigned_jws(
                {
                    "originalTransactionId": "6000001",
                    "autoRenewStatus": 0,
                }
            )
            r_off = client.post(
                "/api/v1/billing/apple/notifications",
                json={
                    "signedPayload": _make_unsigned_jws(
                        {
                            "notificationType": "DID_CHANGE_RENEWAL_STATUS",
                            "subtype": "AUTO_RENEW_DISABLED",
                            "data": {"signedRenewalInfo": ren_off},
                        }
                    )
                },
            )
            assert r_off.status_code == 200
            session.refresh(sub)
            assert sub.auto_renew_enabled is False

            # 5. DID_FAIL_TO_RENEW GRACE_PERIOD.
            r_fail = client.post(
                "/api/v1/billing/apple/notifications",
                json={
                    "signedPayload": _make_unsigned_jws(
                        {
                            "notificationType": "DID_FAIL_TO_RENEW",
                            "subtype": "GRACE_PERIOD",
                            "data": {"signedTransactionInfo": tx3},
                        }
                    )
                },
            )
            assert r_fail.status_code == 200
            session.refresh(sub)
            assert sub.status == "grace_period"

            # 6. EXPIRED does NOT clobber unexpired membership days, but marks sub expired.
            r_exp = client.post(
                "/api/v1/billing/apple/notifications",
                json={
                    "signedPayload": _make_unsigned_jws(
                        {
                            "notificationType": "EXPIRED",
                            "data": {"signedTransactionInfo": tx3},
                        }
                    )
                },
            )
            assert r_exp.status_code == 200
            session.refresh(sub)
            session.refresh(alice)
            assert sub.status == "expired"
            assert alice.plan == "member"  # Still valid until expires_at > now

            # Once plan_expires_at is in the past, EXPIRED resets plan to free.
            alice.plan_expires_at = now - timedelta(minutes=5)
            session.commit()
            r_exp2 = client.post(
                "/api/v1/billing/apple/notifications",
                json={
                    "signedPayload": _make_unsigned_jws(
                        {
                            "notificationType": "EXPIRED",
                            "data": {"signedTransactionInfo": tx3},
                        }
                    )
                },
            )
            assert r_exp2.status_code == 200
            session.refresh(alice)
            assert alice.plan == "free"
            assert alice.plan_expires_at is None
    finally:
        app.dependency_overrides.clear()


def test_apple_iap_rejects_wrong_bundle_or_product(session):
    alice = _make_user(session, "bad-iap@example.com")
    bad_bundle = _make_unsigned_jws(
        {
            "transactionId": "90001",
            "bundleId": "com.evil.clone",
            "productId": settings.ios_member_monthly_product_id,
        }
    )
    bad_product = _make_unsigned_jws(
        {
            "transactionId": "90002",
            "bundleId": settings.ios_bundle_id,
            "productId": "com.stocklab.invalid",
        }
    )
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {create_access_token(alice)}"}
            assert (
                client.post(
                    "/api/v1/billing/apple/verify",
                    json={"signed_transaction": bad_bundle},
                    headers=headers,
                ).status_code
                == 400
            )
            assert (
                client.post(
                    "/api/v1/billing/apple/verify",
                    json={"signed_transaction": bad_product},
                    headers=headers,
                ).status_code
                == 400
            )
            session.refresh(alice)
            assert alice.plan == "free"
            assert alice.plan_expires_at is None
    finally:
        app.dependency_overrides.clear()


def test_apple_iap_legacy_30d_non_renewing_stack_and_refund(session):
    """Backward compatibility for v1.0 clients purchasing com.stocklab.member.30d."""
    alice = _make_user(session, "stack-iap@example.com")
    alice.plan = "member"
    alice.plan_expires_at = datetime.now(UTC) + timedelta(days=60)
    session.commit()

    tx_jws = _make_unsigned_jws(
        {
            "transactionId": "3000000999",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_legacy_product_id,
            "type": "Non-Renewing Subscription",
            "environment": "Production",
        }
    )
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {create_access_token(alice)}"}
            res = client.post(
                "/api/v1/billing/apple/verify",
                json={"signed_transaction": tx_jws},
                headers=headers,
            )
            assert res.status_code == 200
            assert res.json()["is_auto_renewable"] is False
            session.refresh(alice)
            stacked_exp = alice.plan_expires_at.replace(tzinfo=UTC)
            assert stacked_exp > datetime.now(UTC) + timedelta(days=85)

            notif_jws = _make_unsigned_jws(
                {"notificationType": "REVOKE", "data": {"signedTransactionInfo": tx_jws}}
            )
            assert (
                client.post(
                    "/api/v1/billing/apple/notifications",
                    json={"signedPayload": notif_jws},
                ).status_code
                == 200
            )
            session.refresh(alice)
            assert alice.plan == "member"
            deducted_exp = alice.plan_expires_at.replace(tzinfo=UTC)
            assert abs((stacked_exp - deducted_exp).days - 30) <= 1
    finally:
        app.dependency_overrides.clear()


def test_apple_guest_verify_unlocks_member_endpoints_without_registration(session):
    now = datetime.now(UTC)
    active_tx = _make_unsigned_jws(
        {
            "transactionId": "7000001",
            "originalTransactionId": "7000001",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_yearly_product_id,
            "type": "Auto-Renewable Subscription",
            "environment": "Sandbox",
            "expiresDate": _ms(now + timedelta(days=365)),
        }
    )
    expired_tx = _make_unsigned_jws(
        {
            "transactionId": "7000002",
            "originalTransactionId": "7000002",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_monthly_product_id,
            "type": "Auto-Renewable Subscription",
            "environment": "Sandbox",
            "expiresDate": _ms(now - timedelta(hours=1)),
        }
    )
    revoked_tx = _make_unsigned_jws(
        {
            "transactionId": "7000003",
            "originalTransactionId": "7000003",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_monthly_product_id,
            "type": "Auto-Renewable Subscription",
            "environment": "Sandbox",
            "expiresDate": _ms(now + timedelta(days=30)),
            "revocationDate": _ms(now - timedelta(minutes=5)),
        }
    )

    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            # Without auth or guest token, member tools still return 401.
            assert client.get("/api/v1/stocks/grid").status_code == 401

            # Expired and revoked guest transactions are rejected.
            assert (
                client.post(
                    "/api/v1/billing/apple/verify-guest",
                    json={"signed_transaction": expired_tx},
                ).status_code
                == 400
            )
            assert (
                client.post(
                    "/api/v1/billing/apple/verify-guest",
                    json={"signed_transaction": revoked_tx},
                ).status_code
                == 400
            )

            # Active guest StoreKit transaction returns anonymous entitlement token (no login!).
            res = client.post(
                "/api/v1/billing/apple/verify-guest",
                json={"signed_transaction": active_tx},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["verified"] is True
            assert body["product"] == "standard-yearly"
            assert body["duration_days"] == 365
            assert body["entitlement_token"]

            guest_headers = {"X-Apple-Entitlement": body["entitlement_token"]}
            assert client.get("/api/v1/stocks/grid", headers=guest_headers).status_code == 200
            assert client.get("/api/v1/stocks/bollinger", headers=guest_headers).status_code == 200
            assert client.get("/api/v1/stocks/financials", headers=guest_headers).status_code == 200

            # Invalid guest header stays blocked.
            assert (
                client.get(
                    "/api/v1/stocks/grid",
                    headers={"X-Apple-Entitlement": "invalid.jwt.token"},
                ).status_code
                == 401
            )
    finally:
        app.dependency_overrides.clear()
