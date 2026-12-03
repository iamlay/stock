from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.db.models import PaymentOrder, User
from app.db.session import get_session
from app.main import app
from app.security import create_access_token, hash_password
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


def test_apple_iap_verify_idempotency_cross_account_and_refund(session):
    alice = _make_user(session, "alice-iap@example.com")
    bob = _make_user(session, "bob-iap@example.com")

    tx_jws = _make_unsigned_jws(
        {
            "transactionId": "2000000123456789",
            "originalTransactionId": "2000000123456789",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_product_id,
            "environment": "Sandbox",
            "purchaseDate": 1764720000000,
        }
    )

    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            alice_headers = {"Authorization": f"Bearer {create_access_token(alice)}"}
            bob_headers = {"Authorization": f"Bearer {create_access_token(bob)}"}

            # 1. First verify activates 30-day membership and records ¥12 order.
            r1 = client.post(
                "/api/v1/billing/apple/verify",
                json={"signed_transaction": tx_jws},
                headers=alice_headers,
            )
            assert r1.status_code == 200
            body1 = r1.json()
            assert body1["verified"] is True
            assert body1["duplicate"] is False
            assert body1["duration_days"] == 30

            session.refresh(alice)
            first_expires = alice.plan_expires_at
            assert alice.plan == "member"
            order = session.query(PaymentOrder).filter_by(
                platform="apple_iap", external_order_id="2000000123456789"
            ).one()
            assert order.amount == Decimal("12.00")
            assert order.status == "delivered"

            # 2. Duplicate verify by same user is idempotent (does not add another 30 days).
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

            # 4. Apple Server Notification V2 REFUND revokes order & deducts membership.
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
            assert order.status == "refunded"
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


def test_apple_iap_rejects_wrong_bundle_or_product(session):
    alice = _make_user(session, "bad-iap@example.com")
    bad_bundle = _make_unsigned_jws(
        {
            "transactionId": "90001",
            "bundleId": "com.evil.clone",
            "productId": settings.ios_member_product_id,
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
            # Ensure untouched membership
            session.refresh(alice)
            assert alice.plan == "free"
            assert alice.plan_expires_at is None
    finally:
        app.dependency_overrides.clear()


def test_apple_iap_refund_partial_deduction_when_stacked(session):
    alice = _make_user(session, "stack-iap@example.com")
    alice.plan = "member"
    alice.plan_expires_at = datetime.now(UTC) + timedelta(days=60)
    session.commit()

    tx_jws = _make_unsigned_jws(
        {
            "transactionId": "3000000999",
            "bundleId": settings.ios_bundle_id,
            "productId": settings.ios_member_product_id,
            "environment": "Production",
        }
    )
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {create_access_token(alice)}"}
            assert (
                client.post(
                    "/api/v1/billing/apple/verify",
                    json={"signed_transaction": tx_jws},
                    headers=headers,
                ).status_code
                == 200
            )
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
