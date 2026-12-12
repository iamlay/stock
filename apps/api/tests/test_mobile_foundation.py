from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient

from app.db.models import (
    DevicePushToken,
    RefreshToken,
    User,
    UserNotification,
    WatchlistItem,
)
from app.db.session import get_session
from app.main import app
from app.security import create_action_token, hash_password, hash_refresh_token
from app.services.apple_auth import AppleAuthError, verify_apple_identity_token
from app.settings import settings


def _make_verified_user(
    session,
    *,
    email: str = "mobile@example.com",
    password: str = "StrongPass123!",
    role: str = "member",
) -> User:
    user = User(
        email=email,
        password_hash=hash_password(password),
        email_verified_at=datetime.now(UTC),
        role=role,
        plan="free",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_login_issues_refresh_token_and_rotates(session):
    _make_verified_user(session)
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            login_resp = client.post(
                "/api/v1/auth/login/email",
                json={
                    "email": "mobile@example.com",
                    "password": "StrongPass123!",
                    "device_id": "ios-device-001",
                    "device_name": "iPhone 16 Pro",
                },
            )
            assert login_resp.status_code == 200
            body = login_resp.json()
            assert body["access_token"]
            assert body["refresh_token"]
            assert body["expires_in"] == settings.jwt_ttl_minutes * 60

            old_refresh = body["refresh_token"]
            refresh_resp = client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": old_refresh, "device_id": "ios-device-001"},
            )
            assert refresh_resp.status_code == 200
            refreshed = refresh_resp.json()
            assert refreshed["access_token"]
            assert refreshed["refresh_token"] != old_refresh

            # Inside grace window (30s), retried request succeeds cleanly.
            retry_resp = client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": old_refresh, "device_id": "ios-device-001"},
            )
            assert retry_resp.status_code == 200

            # Outside grace window, revoked refresh token is rejected.
            old_row = session.query(RefreshToken).filter_by(
                token_hash=hash_refresh_token(old_refresh)
            ).one()
            old_row.revoked_at = datetime.now(UTC) - timedelta(seconds=120)
            session.commit()

            stale_resp = client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": old_refresh},
            )
            assert stale_resp.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_logout_revokes_device_and_all_devices(session):
    _make_verified_user(session)
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            r1 = client.post(
                "/api/v1/auth/login/email",
                json={
                    "email": "mobile@example.com",
                    "password": "StrongPass123!",
                    "device_id": "dev-a",
                },
            ).json()
            r2 = client.post(
                "/api/v1/auth/login/email",
                json={
                    "email": "mobile@example.com",
                    "password": "StrongPass123!",
                    "device_id": "dev-b",
                },
            ).json()

            # Register push token for dev-a, then logout dev-a.
            reg = client.post(
                "/api/v1/devices/push-token",
                json={
                    "device_id": "dev-a",
                    "push_token": "a" * 64,
                    "environment": "sandbox",
                },
                headers={"Authorization": f"Bearer {r1['access_token']}"},
            )
            assert reg.status_code == 200

            out_a = client.post(
                "/api/v1/auth/logout",
                json={"refresh_token": r1["refresh_token"], "device_id": "dev-a"},
                headers={"Authorization": f"Bearer {r1['access_token']}"},
            )
            assert out_a.status_code == 200
            assert session.query(DevicePushToken).filter_by(device_id="dev-a").count() == 0

            # dev-a refresh token is revoked immediately (replaced_by_hash is None -> no grace).
            assert (
                client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": r1["refresh_token"]}
                ).status_code
                == 401
            )
            # dev-b still works until all_devices logout.
            out_all = client.post(
                "/api/v1/auth/logout",
                json={"all_devices": True},
                headers={"Authorization": f"Bearer {r2['access_token']}"},
            )
            assert out_all.status_code == 200
            assert (
                client.get(
                    "/api/v1/me",
                    headers={"Authorization": f"Bearer {r2['access_token']}"},
                ).status_code
                == 401
            )
            assert (
                client.post(
                    "/api/v1/auth/refresh", json={"refresh_token": r2["refresh_token"]}
                ).status_code
                == 401
            )
    finally:
        app.dependency_overrides.clear()


def test_reset_password_revokes_existing_refresh_tokens(session):
    user = _make_verified_user(session)
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            login_body = client.post(
                "/api/v1/auth/login/email",
                json={"email": "mobile@example.com", "password": "StrongPass123!"},
            ).json()
            reset_token = create_action_token(user, "reset_password", 30)
            res = client.post(
                "/api/v1/auth/reset-password",
                json={"token": reset_token, "password": "NewPassword456!"},
            )
            assert res.status_code == 200
            assert (
                client.post(
                    "/api/v1/auth/refresh",
                    json={"refresh_token": login_body["refresh_token"]},
                ).status_code
                == 401
            )
    finally:
        app.dependency_overrides.clear()


def test_delete_me_cleans_workspace_and_allows_reregister(session):
    user = _make_verified_user(session)
    session.add(WatchlistItem(user_id=user.id, code="510300", group_name="默认"))
    session.add(
        UserNotification(
            user_id=user.id,
            type="price",
            code="510300",
            title="t",
            body="b",
            dedupe_key="k1",
        )
    )
    session.add(
        DevicePushToken(
            user_id=user.id,
            device_id="ios-1",
            platform="ios",
            push_token="b" * 64,
            environment="production",
        )
    )
    session.commit()

    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            login_body = client.post(
                "/api/v1/auth/login/email",
                json={"email": "mobile@example.com", "password": "StrongPass123!"},
            ).json()
            headers = {"Authorization": f"Bearer {login_body['access_token']}"}

            # Wrong confirm text rejected
            bad_confirm = client.request(
                "DELETE",
                "/api/v1/me",
                json={"password": "StrongPass123!", "confirm_text": "nope"},
                headers=headers,
            )
            assert bad_confirm.status_code == 400

            # Wrong password rejected
            bad_pw = client.request(
                "DELETE",
                "/api/v1/me",
                json={"password": "WrongPassword!", "confirm_text": "DELETE"},
                headers=headers,
            )
            assert bad_pw.status_code == 401

            # Valid deletion succeeds
            ok = client.request(
                "DELETE",
                "/api/v1/me",
                json={"password": "StrongPass123!", "confirm_text": "注销"},
                headers=headers,
            )
            assert ok.status_code == 200
            assert ok.json() == {"deleted": True}

            # Token and refresh token are invalidated immediately
            assert client.get("/api/v1/me", headers=headers).status_code == 401
            assert (
                client.post(
                    "/api/v1/auth/refresh",
                    json={"refresh_token": login_body["refresh_token"]},
                ).status_code
                == 401
            )

            # Personal workspace rows cleaned and user anonymized
            session.refresh(user)
            assert user.status == "deleted"
            assert user.email is None
            assert session.query(WatchlistItem).filter_by(user_id=user.id).count() == 0
            assert session.query(UserNotification).filter_by(user_id=user.id).count() == 0
            assert session.query(DevicePushToken).filter_by(user_id=user.id).count() == 0
            assert session.query(RefreshToken).filter_by(user_id=user.id).count() == 0
    finally:
        app.dependency_overrides.clear()


def test_admin_cannot_self_delete(session):
    _make_verified_user(session, email="admin@example.com", role="admin")
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            token = client.post(
                "/api/v1/auth/login/email",
                json={"email": "admin@example.com", "password": "StrongPass123!"},
            ).json()["access_token"]
            resp = client.request(
                "DELETE",
                "/api/v1/me",
                json={"password": "StrongPass123!", "confirm_text": "DELETE"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert resp.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_app_config_plans_and_push_token_lifecycle(session):
    _make_verified_user(session)
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            cfg = client.get("/api/v1/app/config")
            assert cfg.status_code == 200
            cfg_data = cfg.json()
            assert cfg_data["ios_min_version"] == "1.0.0"
            assert cfg_data["apple_member_product_id"] == "com.stocklab.sub.monthly"
            assert cfg_data["apple_member_product_ids"] == [
                "com.stocklab.sub.monthly",
                "com.stocklab.sub.quarterly",
                "com.stocklab.sub.yearly",
            ]
            assert cfg_data["apple_subscription_mode"] == "auto_renewable"
            assert cfg_data["ios_member_price_cny"] == 10.0
            assert cfg_data["features"]["show_redeem_entry"] is False
            assert cfg_data["features"]["registration_invite_required"] is False
            assert cfg_data["features"]["apple_sign_in_enabled"] is True

            plans = client.get("/api/v1/plans").json()
            assert len(plans) == 4
            assert plans[1]["apple_product_id"] == "com.stocklab.sub.monthly"
            assert plans[1]["ios_price_cny"] == 10.0
            assert plans[2]["apple_product_id"] == "com.stocklab.sub.quarterly"
            assert plans[2]["ios_price_cny"] == 25.0
            assert plans[3]["apple_product_id"] == "com.stocklab.sub.yearly"
            assert plans[3]["ios_price_cny"] == 90.0

            token = client.post(
                "/api/v1/auth/login/email",
                json={"email": "mobile@example.com", "password": "StrongPass123!"},
            ).json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            r1 = client.post(
                "/api/v1/devices/push-token",
                json={
                    "device_id": "iphone-main",
                    "push_token": "0123456789abcdef" * 4,
                    "environment": "production",
                },
                headers=headers,
            )
            assert r1.status_code == 200
            assert r1.json()["registered"] is True

            # Upsert updates existing device row rather than duplicating
            r2 = client.post(
                "/api/v1/devices/push-token",
                json={
                    "device_id": "iphone-main",
                    "push_token": "fedcba9876543210" * 4,
                    "environment": "sandbox",
                },
                headers=headers,
            )
            assert r2.status_code == 200
            assert session.query(DevicePushToken).count() == 1

            d = client.delete("/api/v1/devices/push-token/iphone-main", headers=headers)
            assert d.status_code == 200
            assert d.json() == {"deleted": True, "device_id": "iphone-main"}
            assert session.query(DevicePushToken).count() == 0
    finally:
        app.dependency_overrides.clear()


def _make_apple_jwt(
    *,
    sub: str = "001234.abcdef1234567890.0912",
    email: str | None = "appleuser@privaterelay.appleid.com",
    email_verified: bool | str = "true",
    aud: str | None = None,
    iss: str = "https://appleid.apple.com",
    exp_offset_seconds: int = 600,
    private_key=None,
    kid: str = "apple-key-1",
) -> str:
    now = int(datetime.now(UTC).timestamp())
    payload: dict = {
        "iss": iss,
        "aud": aud or settings.ios_bundle_id,
        "iat": now,
        "exp": now + exp_offset_seconds,
        "sub": sub,
    }
    if email is not None:
        payload["email"] = email
        payload["email_verified"] = email_verified
        payload["is_private_email"] = "true"
    if private_key is not None:
        return jwt.encode(payload, private_key, algorithm="RS256", headers={"kid": kid})
    return jwt.encode(payload, "local-dev-secret-not-verified-in-dev", algorithm="HS256")


def test_apple_sign_in_creates_verified_user_claims_trial_and_deletes_without_password(session):
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            id_token = _make_apple_jwt()
            resp = client.post(
                "/api/v1/auth/login/apple",
                json={
                    "identity_token": id_token,
                    "device_id": "iphone-apple-1",
                    "device_name": "iPhone",
                },
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["access_token"]
            assert data["refresh_token"]
            user = data["user"]
            assert user["email"] == "appleuser@privaterelay.appleid.com"
            assert user["email_verified"] is True
            assert user["has_password"] is False
            assert user["entitlements"]["trial_eligible"] is True

            # Subsequent login with same Apple sub returns the same user ID even without email.
            resp2 = client.post(
                "/api/v1/auth/login/apple",
                json={"identity_token": _make_apple_jwt(email=None)},
            )
            assert resp2.status_code == 200
            assert resp2.json()["user"]["id"] == user["id"]

            # Claiming 7-day trial succeeds immediately without email inbox link friction.
            headers = {"Authorization": f"Bearer {data['access_token']}"}
            trial_resp = client.post("/api/v1/membership/trial", headers=headers)
            assert trial_resp.status_code == 200
            trial_user = trial_resp.json()
            assert trial_user["plan"] == "trial"
            assert trial_user["is_member"] is False
            assert trial_user["entitlements"]["state"] == "trial"
            assert trial_user["entitlements"]["capabilities"]["advanced_data"] is True

            # Passwordless Apple account can self-delete cleanly with confirmation text only.
            del_resp = client.request(
                "DELETE",
                "/api/v1/me",
                json={"confirm_text": "DELETE"},
                headers=headers,
            )
            assert del_resp.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_apple_sign_in_rs256_jwks_signature_verification():
    # Deterministic 2048-bit RSA test key (two safe 1024-bit primes) for zero-dep RS256 JWK test.
    p = (1 << 1023) + 1155
    while pow(2, p - 1, p) != 1 or pow(3, p - 1, p) != 1:
        p += 2
    q = (1 << 1023) + 3579
    while q == p or pow(2, q - 1, q) != 1 or pow(3, q - 1, q) != 1:
        q += 2
    n = p * q
    e = 65537
    d = pow(e, -1, (p - 1) * (q - 1))
    key_bytes = (n.bit_length() + 7) // 8

    def b64u(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    n_b = n.to_bytes(key_bytes, "big")
    e_b = e.to_bytes(3, "big")
    jwks = {
        "keys": [
            {
                "kty": "RSA",
                "kid": "test-kid-rs256",
                "alg": "RS256",
                "use": "sig",
                "n": b64u(n_b),
                "e": b64u(e_b),
            }
        ]
    }

    now = int(datetime.now(UTC).timestamp())
    header_b64 = b64u(json.dumps({"alg": "RS256", "kid": "test-kid-rs256"}).encode("utf-8"))
    payload_b64 = b64u(
        json.dumps(
            {
                "iss": "https://appleid.apple.com",
                "aud": settings.ios_bundle_id,
                "iat": now,
                "exp": now + 600,
                "sub": "apple-sub-verified-001",
                "email": "verified@example.com",
                "email_verified": "true",
            }
        ).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    der_prefix = b"\x30\x31\x30\x0d\x06\x09\x60\x86\x48\x01\x65\x03\x04\x02\x01\x05\x00\x04\x20"
    digest_info = der_prefix + hashlib.sha256(signing_input).digest()
    em = b"\x00\x01" + (b"\xff" * (key_bytes - len(digest_info) - 3)) + b"\x00" + digest_info
    sig = pow(int.from_bytes(em, "big"), d, n).to_bytes(key_bytes, "big")
    signed = f"{header_b64}.{payload_b64}.{b64u(sig)}"

    claims = verify_apple_identity_token(signed, verify_signature=True, jwks=jwks)
    assert claims.sub == "apple-sub-verified-001"
    assert claims.email == "verified@example.com"
    assert claims.email_verified is True

    # Tampered payload must fail RS256 signature verification
    tampered_payload = b64u(
        json.dumps(
            {
                "iss": "https://appleid.apple.com",
                "aud": settings.ios_bundle_id,
                "iat": now,
                "exp": now + 600,
                "sub": "attacker-sub",
                "email": "verified@example.com",
                "email_verified": "true",
            }
        ).encode("utf-8")
    )
    with pytest.raises(AppleAuthError):
        verify_apple_identity_token(
            f"{header_b64}.{tampered_payload}.{b64u(sig)}",
            verify_signature=True,
            jwks=jwks,
        )


def test_conversion_funnel_events_and_admin_summary(session):
    _make_verified_user(session, email="user1@example.com")
    _make_verified_user(session, email="admin@example.com", role="admin")
    app.dependency_overrides[get_session] = lambda: session
    try:
        with TestClient(app) as client:
            # Anonymous visitor sees paywall twice on the same device
            for ep in ("stock_detail_grid", "stocks_tab_bollinger"):
                r = client.post(
                    "/api/v1/analytics/events",
                    json={
                        "event_name": "paywall_view",
                        "device_id": "dev-funnel-1",
                        "entry_point": ep,
                        "feature": "grid",
                    },
                )
                assert r.status_code == 200
                assert r.json()["recorded"] is True

            # Authenticated user claims trial and purchases
            user_tok = client.post(
                "/api/v1/auth/login/email",
                json={"email": "user1@example.com", "password": "StrongPass123!"},
            ).json()["access_token"]
            user_headers = {"Authorization": f"Bearer {user_tok}"}

            for ev, plan in (
                ("paywall_view", None),
                ("trial_claimed", "trial"),
                ("purchase_clicked", "standard-yearly"),
                ("purchase_succeeded", "standard-yearly"),
            ):
                res = client.post(
                    "/api/v1/analytics/events",
                    json={
                        "event_name": ev,
                        "device_id": "dev-funnel-2",
                        "entry_point": "stock_detail_grid",
                        "feature": "grid",
                        "plan_id": plan,
                    },
                    headers=user_headers,
                )
                assert res.status_code == 200

            # Non-admin rejected from admin summary
            assert (
                client.get("/api/v1/admin/analytics/funnel", headers=user_headers).status_code
                == 403
            )

            admin_tok = client.post(
                "/api/v1/auth/login/email",
                json={"email": "admin@example.com", "password": "StrongPass123!"},
            ).json()["access_token"]
            summary = client.get(
                "/api/v1/admin/analytics/funnel?days=7",
                headers={"Authorization": f"Bearer {admin_tok}"},
            )
            assert summary.status_code == 200
            body = summary.json()
            steps = {s["event_name"]: s for s in body["steps"]}
            assert steps["paywall_view"]["total_events"] == 3
            assert steps["paywall_view"]["unique_actors"] == 2
            assert steps["trial_claimed"]["unique_actors"] == 1
            assert steps["purchase_clicked"]["unique_actors"] == 1
            assert steps["purchase_succeeded"]["unique_actors"] == 1
            top_ep = body["by_entry_point"][0]
            assert top_ep["entry_point"] == "stock_detail_grid"
            assert top_ep["paywall_views"] == 2
            assert top_ep["purchases_succeeded"] == 1
    finally:
        app.dependency_overrides.clear()
