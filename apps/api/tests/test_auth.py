import httpx
from fastapi.testclient import TestClient

from app.db.session import get_session
from app.main import app
from app.services import sms as sms_service
from app.settings import settings


def _client(session) -> TestClient:
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


def test_phone_login_flow(session) -> None:
    client = _client(session)
    try:
        sent = client.post("/api/v1/auth/sms-code", json={"phone": "13800138000"})
        assert sent.status_code == 200
        code = sent.json()["dev_code"]
        assert code is not None and len(code) == 6

        login = client.post(
            "/api/v1/auth/login",
            json={"phone": "13800138000", "code": code},
        )
        assert login.status_code == 200
        body = login.json()
        assert body["token_type"] == "bearer"
        assert body["user"]["phone"] == "13800138000"

        me = client.get(
            "/api/v1/me",
            headers={"Authorization": f"Bearer {body['access_token']}"},
        )
        assert me.status_code == 200
        assert me.json()["phone"] == "13800138000"
    finally:
        app.dependency_overrides.clear()


def test_wrong_code_is_rejected(session) -> None:
    client = _client(session)
    try:
        sent = client.post("/api/v1/auth/sms-code", json={"phone": "13900139000"})
        code = sent.json()["dev_code"]
        wrong = "000001" if code != "000001" else "000002"
        response = client.post(
            "/api/v1/auth/login",
            json={"phone": "13900139000", "code": wrong},
        )
        assert response.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_invalid_phone_is_rejected(session) -> None:
    client = _client(session)
    try:
        response = client.post("/api/v1/auth/sms-code", json={"phone": "12345"})
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_me_requires_token(session) -> None:
    client = _client(session)
    try:
        assert client.get("/api/v1/me").status_code == 401
        assert (
            client.get("/api/v1/me", headers={"Authorization": "Bearer broken"}).status_code
            == 401
        )
    finally:
        app.dependency_overrides.clear()


def test_spug_sms_delivery_and_login_in_prod_mode(session, monkeypatch) -> None:
    captured: dict[str, object] = {}

    class _FakeResponse:
        status_code = 200
        text = '{"code": 200, "msg": "ok"}'

        def json(self) -> dict[str, object]:
            return {"code": 200, "msg": "ok"}

    def _fake_get(url: str, *, params: dict[str, str], headers: dict[str, str], timeout: float):
        captured["url"] = url
        captured["params"] = params
        captured["timeout"] = timeout
        return _FakeResponse()

    monkeypatch.setattr(settings, "auth_dev_mode", False)
    monkeypatch.setattr(settings, "sms_provider", "spug")
    monkeypatch.setattr(settings, "spug_sms_url", "https://push.spug.cc/sms/fake-token")
    monkeypatch.setattr(sms_service.httpx, "get", _fake_get)

    client = _client(session)
    try:
        sent = client.post("/api/v1/auth/sms-code", json={"phone": "13712345678"})
        assert sent.status_code == 200
        body = sent.json()
        assert body["sent"] is True
        assert body["expires_in"] == 300
        assert body["dev_code"] is None

        assert captured["url"] == "https://push.spug.cc/sms/fake-token"
        params = captured["params"]
        assert isinstance(params, dict)
        assert params["to"] == "13712345678"
        assert params["number"] == "5"
        assert len(params["code"]) == 6

        # Immediate second send hits the 60s cooldown.
        again = client.post("/api/v1/auth/sms-code", json={"phone": "13712345678"})
        assert again.status_code == 429

        # Delivered code logs in cleanly.
        login = client.post(
            "/api/v1/auth/login",
            json={"phone": "13712345678", "code": params["code"]},
        )
        assert login.status_code == 200
        assert login.json()["user"]["phone"] == "13712345678"
    finally:
        app.dependency_overrides.clear()


def test_spug_sms_errors_and_unconfigured_return_503(session, monkeypatch) -> None:
    monkeypatch.setattr(settings, "auth_dev_mode", False)
    monkeypatch.setattr(settings, "sms_provider", "none")
    monkeypatch.setattr(settings, "spug_sms_url", "")

    client = _client(session)
    try:
        # Unconfigured provider -> 503.
        resp = client.post("/api/v1/auth/sms-code", json={"phone": "13611110001"})
        assert resp.status_code == 503

        # Spug business error (code != 200) -> 503.
        monkeypatch.setattr(settings, "sms_provider", "spug")
        monkeypatch.setattr(settings, "spug_sms_url", "https://push.spug.cc/sms/fake-token")

        class _RejectedResponse:
            status_code = 200
            text = '{"code": 400, "msg": "balance insufficient"}'

            def json(self) -> dict[str, object]:
                return {"code": 400, "msg": "balance insufficient"}

        monkeypatch.setattr(sms_service.httpx, "get", lambda *a, **kw: _RejectedResponse())
        rejected = client.post("/api/v1/auth/sms-code", json={"phone": "13611110002"})
        assert rejected.status_code == 503

        # Network error -> 503.
        def _boom(*args, **kwargs):
            raise httpx.ConnectError("network down")

        monkeypatch.setattr(sms_service.httpx, "get", _boom)
        net_err = client.post("/api/v1/auth/sms-code", json={"phone": "13611110003"})
        assert net_err.status_code == 503
    finally:
        app.dependency_overrides.clear()
