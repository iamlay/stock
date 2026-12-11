from __future__ import annotations

from datetime import UTC, datetime, timedelta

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
