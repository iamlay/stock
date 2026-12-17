from __future__ import annotations

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from app.api.v1 import admin as admin_api
from app.db.models import AdminAuditLog, DevicePushToken, User
from app.db.session import get_session
from app.main import app
from app.security import create_access_token
from app.services import apns as apns_service
from app.services.apns import (
    ApnsSendResult,
    build_apns_payload,
    dispatch_user_alert_pushes,
    probe_apns_environment,
    send_apns_push,
    send_user_test_pushes,
)
from app.settings import settings


class _FakeResponse:
    def __init__(self, status_code: int, body: dict | None = None):
        self.status_code = status_code
        self._body = body or {}

    def json(self) -> dict:
        return self._body


class _FakeClient:
    def __init__(self, response: _FakeResponse):
        self.response = response
        self.calls: list[dict] = []

    def post(self, url: str, *, json: dict, headers: dict, timeout: float):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        return self.response


def test_build_apns_payload_structure():
    payload = build_apns_payload(
        title="红利ETF 今日下跌 5.20%",
        body="触发阈值 5%",
        route="/etf/510880",
        badge=3,
    )
    assert payload["aps"]["alert"]["title"] == "红利ETF 今日下跌 5.20%"
    assert payload["aps"]["badge"] == 3
    assert payload["route"] == "/etf/510880"


def test_send_apns_push_handles_success_and_410():
    ok_client = _FakeClient(_FakeResponse(200))
    ok = send_apns_push(
        device_token="tok-1",
        environment="sandbox",
        payload={"aps": {"alert": "hi"}},
        auth_jwt="signed-jwt",
        http_client=ok_client,
    )
    assert ok.ok is True
    assert ok.invalid_token is False
    assert ok_client.calls[0]["url"] == "https://api.sandbox.push.apple.com/3/device/tok-1"
    assert ok_client.calls[0]["headers"]["apns-topic"] == settings.ios_bundle_id
    assert int(ok_client.calls[0]["headers"]["apns-expiration"]) > 0

    gone_client = _FakeClient(_FakeResponse(410, {"reason": "Unregistered"}))
    gone = send_apns_push(
        device_token="tok-dead",
        environment="production",
        payload={"aps": {"alert": "hi"}},
        auth_jwt="signed-jwt",
        http_client=gone_client,
    )
    assert gone.ok is False
    assert gone.invalid_token is True
    assert gone.reason == "Unregistered"


def test_dispatch_removes_invalid_tokens_and_counts_success(session):
    user = User(
        email="push@example.com",
        email_verified_at=datetime.now(UTC),
        role="member",
        plan="free",
    )
    session.add(user)
    session.flush()
    session.add_all(
        [
            DevicePushToken(
                user_id=user.id,
                device_id="good-dev",
                platform="ios",
                push_token="a" * 64,
                environment="production",
            ),
            DevicePushToken(
                user_id=user.id,
                device_id="dead-dev",
                platform="ios",
                push_token="b" * 64,
                environment="sandbox",
            ),
        ]
    )
    session.commit()

    def fake_sender(*, device_token: str, environment: str, payload: dict) -> ApnsSendResult:
        if device_token.startswith("a"):
            return ApnsSendResult(ok=True, status_code=200)
        return ApnsSendResult(ok=False, status_code=410, invalid_token=True, reason="Unregistered")

    sent = dispatch_user_alert_pushes(
        session,
        user_id=user.id,
        title="提醒",
        body="内容",
        badge=2,
        sender=fake_sender,
    )
    session.commit()

    assert sent == 1
    remaining = session.query(DevicePushToken).filter_by(user_id=user.id).all()
    assert len(remaining) == 1
    assert remaining[0].device_id == "good-dev"


def _admin_client(session) -> TestClient:
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


def _auth_headers(session, *, phone: str, role: str) -> tuple[User, dict[str, str]]:
    user = User(phone=phone, role=role, plan="free")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user, {"Authorization": f"Bearer {create_access_token(user)}"}


def test_probe_apns_environment_interprets_apple_responses():
    def bad_token_sender(**kwargs):
        return ApnsSendResult(
            ok=False, status_code=400, invalid_token=True, reason="BadDeviceToken"
        )

    ok_probe = probe_apns_environment("production", auth_jwt="jwt", sender=bad_token_sender)
    assert ok_probe.auth_ok is True
    assert ok_probe.status_code == 400
    assert ok_probe.reason == "BadDeviceToken"

    def rejected_sender(**kwargs):
        return ApnsSendResult(
            ok=False, status_code=403, invalid_token=False, reason="InvalidProviderToken"
        )

    bad_probe = probe_apns_environment("sandbox", auth_jwt="jwt", sender=rejected_sender)
    assert bad_probe.auth_ok is False
    assert bad_probe.status_code == 403
    assert bad_probe.reason == "InvalidProviderToken"

    def broken_sender(**kwargs):
        raise RuntimeError("h2 missing")

    err_probe = probe_apns_environment("sandbox", auth_jwt="jwt", sender=broken_sender)
    assert err_probe.auth_ok is False
    assert err_probe.error == "RuntimeError: h2 missing"


def test_send_user_test_pushes_respects_prune_and_device_filter(session):
    user = User(phone="13800001111", role="member", plan="free")
    session.add(user)
    session.flush()
    session.add_all(
        [
            DevicePushToken(
                user_id=user.id,
                device_id="iphone-ok",
                platform="ios",
                push_token="1" * 64,
                environment="production",
            ),
            DevicePushToken(
                user_id=user.id,
                device_id="iphone-gone",
                platform="ios",
                push_token="2" * 64,
                environment="sandbox",
            ),
        ]
    )
    session.commit()

    def fake_sender(*, device_token: str, environment: str, payload: dict) -> ApnsSendResult:
        if device_token.startswith("1"):
            return ApnsSendResult(ok=True, status_code=200)
        return ApnsSendResult(
            ok=False, status_code=410, invalid_token=True, reason="Unregistered"
        )

    # Default prune_invalid=False keeps dead token for inspection.
    results, pruned = send_user_test_pushes(
        session,
        user_id=user.id,
        title="Test",
        body="Body",
        sender=fake_sender,
    )
    assert pruned == 0
    assert len(results) == 2
    assert {r.device_id: r.ok for r in results} == {"iphone-ok": True, "iphone-gone": False}
    assert all("..." in r.token_prefix for r in results)
    assert session.query(DevicePushToken).filter_by(user_id=user.id).count() == 2

    # Filtering by device_id sends only to that device.
    only_one, _ = send_user_test_pushes(
        session,
        user_id=user.id,
        title="Test",
        body="Body",
        device_id="iphone-ok",
        sender=fake_sender,
    )
    assert [r.device_id for r in only_one] == ["iphone-ok"]

    # prune_invalid=True removes invalid tokens.
    _, pruned_after = send_user_test_pushes(
        session,
        user_id=user.id,
        title="Test",
        body="Body",
        prune_invalid=True,
        sender=fake_sender,
    )
    session.commit()
    assert pruned_after == 1
    assert session.query(DevicePushToken).filter_by(user_id=user.id).count() == 1


def test_admin_apns_endpoints_require_admin_role(session):
    client = _admin_client(session)
    try:
        _, member_headers = _auth_headers(session, phone="13900001111", role="member")
        assert client.post("/api/v1/admin/apns/probe", headers=member_headers).status_code == 403
        assert (
            client.post("/api/v1/admin/apns/test-push", json={}, headers=member_headers).status_code
            == 403
        )
    finally:
        app.dependency_overrides.clear()


def test_admin_apns_probe_unconfigured_and_configured(session, monkeypatch):
    client = _admin_client(session)
    try:
        admin_user, headers = _auth_headers(session, phone="13900002222", role="admin")
        session.add(
            DevicePushToken(
                user_id=admin_user.id,
                device_id="admin-iphone",
                platform="ios",
                push_token="a" * 64,
                environment="sandbox",
            )
        )
        session.commit()

        # Case 1: unconfigured
        apns_service._TOKEN_CACHE.clear()
        monkeypatch.setattr(settings, "apns_team_id", "")
        monkeypatch.setattr(settings, "apns_key_id", "")
        monkeypatch.setattr(settings, "apns_private_key_pem", "")

        res = client.post("/api/v1/admin/apns/probe", headers=headers)
        assert res.status_code == 200
        body = res.json()
        assert body["configured"] is False
        assert "STOCKLAB_APNS_TEAM_ID" in body["missing_fields"]
        assert "STOCKLAB_APNS_KEY_ID" in body["missing_fields"]
        assert "STOCKLAB_APNS_PRIVATE_KEY_PEM" in body["missing_fields"]
        assert body["jwt_ok"] is False
        assert body["results"] == []
        assert body["registered_ios_devices"] == 1

        # Case 2: configured but JWT signing fails (e.g., malformed PEM)
        apns_service._TOKEN_CACHE.clear()
        monkeypatch.setattr(settings, "apns_team_id", "TEAM123456")
        monkeypatch.setattr(settings, "apns_key_id", "KEY1234567")
        monkeypatch.setattr(settings, "apns_private_key_pem", "not-a-valid-pem")

        def fail_jwt():
            raise ValueError("invalid PEM key")

        monkeypatch.setattr(admin_api, "build_apns_jwt", fail_jwt)
        res_jwt_err = client.post("/api/v1/admin/apns/probe", headers=headers)
        assert res_jwt_err.status_code == 200
        err_body = res_jwt_err.json()
        assert err_body["configured"] is True
        assert err_body["jwt_ok"] is False
        assert "invalid PEM key" in (err_body["jwt_error"] or "")
        assert err_body["results"] == []

        # Case 3: configured with valid JWT and mocked Apple probe response
        monkeypatch.setattr(admin_api, "build_apns_jwt", lambda: "signed-test-jwt")

        def fake_send(**kwargs):
            return ApnsSendResult(
                ok=False, status_code=400, invalid_token=True, reason="BadDeviceToken"
            )

        monkeypatch.setattr(apns_service, "send_apns_push", fake_send)
        monkeypatch.setattr(
            admin_api,
            "probe_apns_environment",
            lambda env, auth_jwt=None: probe_apns_environment(
                env, auth_jwt=auth_jwt, sender=fake_send
            ),
        )

        res2 = client.post(
            "/api/v1/admin/apns/probe",
            json={"environments": ["sandbox", "production"]},
            headers=headers,
        )
        assert res2.status_code == 200
        body2 = res2.json()
        assert body2["configured"] is True
        assert body2["missing_fields"] == []
        assert body2["jwt_ok"] is True
        assert body2["jwt_error"] is None
        assert len(body2["results"]) == 2
        assert all(item["auth_ok"] is True for item in body2["results"])
        assert session.query(AdminAuditLog).filter_by(action="apns_probe").count() == 3
    finally:
        apns_service._TOKEN_CACHE.clear()
        app.dependency_overrides.clear()


def test_admin_apns_test_push_endpoint(session, monkeypatch):
    client = _admin_client(session)
    try:
        admin_user, headers = _auth_headers(session, phone="13900003333", role="admin")
        session.add_all(
            [
                DevicePushToken(
                    user_id=admin_user.id,
                    device_id="dev-good",
                    platform="ios",
                    push_token="c" * 64,
                    environment="production",
                ),
                DevicePushToken(
                    user_id=admin_user.id,
                    device_id="dev-dead",
                    platform="ios",
                    push_token="d" * 64,
                    environment="sandbox",
                ),
            ]
        )
        session.commit()

        # Unconfigured returns 400
        monkeypatch.setattr(settings, "apns_team_id", "")
        monkeypatch.setattr(settings, "apns_key_id", "")
        monkeypatch.setattr(settings, "apns_private_key_pem", "")
        unconfigured = client.post("/api/v1/admin/apns/test-push", json={}, headers=headers)
        assert unconfigured.status_code == 400

        # Configured
        monkeypatch.setattr(settings, "apns_team_id", "TEAM123456")
        monkeypatch.setattr(settings, "apns_key_id", "KEY1234567")
        monkeypatch.setattr(settings, "apns_private_key_pem", "-----BEGIN PRIVATE KEY-----")

        # Non-existent target user returns 404
        missing_user = client.post(
            "/api/v1/admin/apns/test-push", json={"user_id": 999999}, headers=headers
        )
        assert missing_user.status_code == 404

        def fake_send(*, device_token: str, environment: str, payload: dict) -> ApnsSendResult:
            if device_token.startswith("c"):
                return ApnsSendResult(ok=True, status_code=200)
            return ApnsSendResult(
                ok=False, status_code=410, invalid_token=True, reason="Unregistered"
            )

        monkeypatch.setattr(
            admin_api,
            "send_user_test_pushes",
            lambda s, **kw: send_user_test_pushes(s, sender=fake_send, **kw),
        )

        # Default user_id targets current admin; prune_invalid=True removes dead device.
        ok = client.post(
            "/api/v1/admin/apns/test-push",
            json={"title": "Hello", "body": "World", "prune_invalid": True},
            headers=headers,
        )
        assert ok.status_code == 200
        data = ok.json()
        assert data["user_id"] == admin_user.id
        assert data["total_devices"] == 2
        assert data["sent"] == 1
        assert data["failed"] == 1
        assert data["pruned_invalid"] == 1
        assert session.query(DevicePushToken).filter_by(user_id=admin_user.id).count() == 1
        assert session.query(AdminAuditLog).filter_by(action="apns_test_push").count() == 1
    finally:
        apns_service._TOKEN_CACHE.clear()
        app.dependency_overrides.clear()
