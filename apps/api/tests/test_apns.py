from __future__ import annotations

from datetime import UTC, datetime

from app.db.models import DevicePushToken, User
from app.services.apns import (
    ApnsSendResult,
    build_apns_payload,
    dispatch_user_alert_pushes,
    send_apns_push,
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
