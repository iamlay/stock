from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from app.db.models import (
    AdminAuditLog,
    BacktestRun,
    DevicePushToken,
    PaymentOrder,
    PortfolioAccount,
    PortfolioPrivacyAcceptance,
    RedeemCode,
    RefreshToken,
    User,
    UserNotification,
    WatchlistItem,
)
from app.db.session import get_session
from app.main import app
from app.security import create_access_token, hash_password, hash_refresh_token


def _client(session) -> TestClient:
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


def _headers(session, role: str = "admin") -> dict[str, str]:
    user = User(phone=f"135{role[:4]:0<8}"[:11], role=role, plan="free")
    session.add(user)
    session.commit()
    session.refresh(user)
    return {"Authorization": f"Bearer {create_access_token(user)}"}


def test_admin_generates_and_lists_codes(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        created = client.post(
            "/api/v1/admin/redeem-codes",
            json={"count": 2, "days": 30, "channel": "test", "plan": "member"},
            headers=headers,
        )
        assert created.status_code == 200
        body = created.json()
        assert len(body["codes"]) == 2
        assert len({item["code"] for item in body["codes"]}) == 2

        listed = client.get("/api/v1/admin/redeem-codes", headers=headers)
        assert listed.status_code == 200
        data = listed.json()
        assert data["stats"]["total"] == 2
        assert data["stats"]["issued"] == 2

        code = body["codes"][0]["code"]
        revoked = client.post(
            f"/api/v1/admin/redeem-codes/{code}/revoke", headers=headers
        )
        assert revoked.status_code == 200
        assert revoked.json()["status"] == "revoked"
    finally:
        app.dependency_overrides.clear()


def test_admin_requires_admin_role(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session, role="member")
        response = client.get("/api/v1/admin/redeem-codes", headers=headers)
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_admin_export_csv(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        client.post(
            "/api/v1/admin/redeem-codes",
            json={"count": 1, "days": 7, "channel": "test"},
            headers=headers,
        )
        response = client.get("/api/v1/admin/redeem-codes/export", headers=headers)
        assert response.status_code == 200
        assert "text/csv" in response.headers["content-type"]
        assert "SL" in response.text
    finally:
        app.dependency_overrides.clear()


def test_admin_pagination_and_batch_filter(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        created = client.post(
            "/api/v1/admin/redeem-codes",
            json={"count": 3, "days": 30, "channel": "batch-test"},
            headers=headers,
        ).json()
        batch_id = created["batch_id"]

        first = client.get(
            "/api/v1/admin/redeem-codes?page=1&page_size=2", headers=headers
        ).json()
        assert first["total"] == 3
        assert len(first["items"]) == 2

        second = client.get(
            "/api/v1/admin/redeem-codes?page=2&page_size=2", headers=headers
        ).json()
        assert len(second["items"]) == 1

        filtered = client.get(
            f"/api/v1/admin/redeem-codes?batch_id={batch_id}", headers=headers
        ).json()
        assert filtered["total"] == 3

        batches = client.get("/api/v1/admin/redeem-codes/batches", headers=headers).json()
        assert any(item["batch_id"] == batch_id for item in batches)
    finally:
        app.dependency_overrides.clear()


def test_admin_audit_log_records_generate(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        client.post(
            "/api/v1/admin/redeem-codes",
            json={"count": 1, "days": 7, "channel": "audit"},
            headers=headers,
        )
        logs = client.get("/api/v1/admin/audit-logs", headers=headers).json()
        assert logs["total"] >= 1
        assert logs["items"][0]["action"] == "generate_codes"
    finally:
        app.dependency_overrides.clear()


def test_order_creates_code_and_refund_revokes(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        created = client.post(
            "/api/v1/admin/orders",
            json={
                "platform": "zhishixingqiu",
                "external_order_id": "EXT-001",
                "buyer_phone": "13800138000",
                "amount": 199,
                "days": 365,
                "product": "member-365",
            },
            headers=headers,
        )
        assert created.status_code == 200
        order = created.json()
        assert order["amount"] == 199
        assert order["code"].startswith("SL")
        assert order["status"] == "delivered"

        listed = client.get("/api/v1/admin/orders", headers=headers).json()
        assert listed["total"] == 1
        assert listed["revenue"] == 199
        assert listed["items"][0]["external_order_id"] == "EXT-001"

        refunded = client.post(
            f"/api/v1/admin/orders/{order['order_no']}/refund", headers=headers
        )
        assert refunded.status_code == 200
        assert refunded.json()["status"] == "refunded"

        codes = client.get(
            f"/api/v1/admin/redeem-codes?batch_id={order['order_no']}", headers=headers
        ).json()
        assert codes["items"][0]["status"] == "revoked"
    finally:
        app.dependency_overrides.clear()


def test_admin_can_search_ban_and_grant_membership(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        target = User(
            phone="13700000000",
            email="member@example.com",
            role="member",
            plan="free",
            email_verified_at=datetime.now(UTC),
        )
        session.add(target)
        session.commit()
        session.refresh(target)
        target_token = create_access_token(target)

        listed = client.get(
            "/api/v1/admin/users?q=member", headers=headers
        )
        assert listed.status_code == 200
        assert listed.json()["total"] == 1

        granted = client.patch(
            f"/api/v1/admin/users/{target.id}",
            json={"plan": "member", "days": 30},
            headers=headers,
        )
        assert granted.status_code == 200
        assert granted.json()["plan"] == "member"
        assert granted.json()["plan_expires_at"]

        banned = client.patch(
            f"/api/v1/admin/users/{target.id}",
            json={"status": "banned"},
            headers=headers,
        )
        assert banned.status_code == 200
        assert banned.json()["status"] == "banned"

        blocked = client.get(
            "/api/v1/me",
            headers={"Authorization": f"Bearer {target_token}"},
        )
        assert blocked.status_code == 401

        unbanned = client.patch(
            f"/api/v1/admin/users/{target.id}",
            json={"status": "active"},
            headers=headers,
        )
        assert unbanned.json()["status"] == "active"

        revoked = client.patch(
            f"/api/v1/admin/users/{target.id}",
            json={"plan": "free"},
            headers=headers,
        )
        assert revoked.json()["plan"] == "free"
        assert revoked.json()["plan_expires_at"] is None
    finally:
        app.dependency_overrides.clear()


def test_admin_user_detail_aggregates(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        target = User(
            phone="13600000000",
            email="detail@example.com",
            role="member",
            plan="free",
            email_verified_at=datetime.now(UTC),
        )
        session.add(target)
        session.commit()
        session.refresh(target)

        order = client.post(
            "/api/v1/admin/orders",
            json={
                "platform": "manual",
                "buyer_phone": target.phone,
                "amount": 99,
                "days": 365,
                "product": "member-365",
            },
            headers=headers,
        ).json()

        backtest = BacktestRun(
            user_id=target.id,
            code="510300",
            strategy="dual-ma",
            params={},
            initial_cash=100000,
            status="success",
            metrics={"total_return": 12.5},
            result={
                "code": "510300",
                "strategy": "dual-ma",
                "equity": [],
                "trades": [{"side": "buy"}, {"side": "sell"}],
            },
        )
        session.add(backtest)
        session.commit()
        session.refresh(backtest)
        detail = client.get(f"/api/v1/admin/users/{target.id}", headers=headers)
        assert detail.status_code == 200
        body = detail.json()
        assert body["user"]["email"] == "detail@example.com"
        assert len(body["orders"]) == 1
        assert body["orders"][0]["order_no"] == order["order_no"]
        assert len(body["codes"]) == 1
        assert body["codes"][0]["code"] == order["code"]
        assert len(body["backtests"]) == 1
        assert body["backtests"][0]["total_return"] == 12.5
        assert body["backtests"][0]["trades"] == 2
        assert body["orders_total"] == 1
        assert body["codes_total"] == 1
        assert body["backtests_total"] == 1

        run = client.get(
            f"/api/v1/admin/users/{target.id}/backtests/{backtest.id}",
            headers=headers,
        )
        assert run.status_code == 200
        assert run.json()["result"]["code"] == "510300"
    finally:
        app.dependency_overrides.clear()


def test_admin_order_links_by_email(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        target = User(
            email="buyer@example.com",
            role="member",
            plan="free",
            email_verified_at=datetime.now(UTC),
        )
        session.add(target)
        session.commit()
        session.refresh(target)

        order = client.post(
            "/api/v1/admin/orders",
            json={
                "platform": "manual",
                "buyer_email": "buyer@example.com",
                "amount": 88,
                "days": 30,
                "product": "member-30",
            },
            headers=headers,
        )
        assert order.status_code == 200
        body = order.json()
        assert body["buyer_email"] == "buyer@example.com"
        assert body["user_id"] == target.id

        detail = client.get(f"/api/v1/admin/users/{target.id}", headers=headers)
        assert detail.json()["orders_total"] == 1
    finally:
        app.dependency_overrides.clear()


def test_admin_user_orders_paginate(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        target = User(
            phone="13500000000",
            email="paging@example.com",
            role="member",
            plan="free",
            email_verified_at=datetime.now(UTC),
        )
        session.add(target)
        session.commit()
        session.refresh(target)
        for index in range(3):
            session.add(
                PaymentOrder(
                    order_no=f"SO-PAGE-{index}",
                    platform="manual",
                    buyer_phone=target.phone,
                    user_id=target.id,
                    product="member-365",
                    amount=99,
                    status="delivered",
                )
            )
        session.commit()

        first = client.get(
            f"/api/v1/admin/users/{target.id}/orders?page=1&page_size=2",
            headers=headers,
        ).json()
        assert first["total"] == 3
        assert len(first["items"]) == 2

        second = client.get(
            f"/api/v1/admin/users/{target.id}/orders?page=2&page_size=2",
            headers=headers,
        ).json()
        assert len(second["items"]) == 1
    finally:
        app.dependency_overrides.clear()


def test_admin_can_reset_user_password_and_revoke_sessions(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        target = User(
            email="resetme@example.com",
            password_hash=hash_password("OldPassword123!"),
            role="member",
            plan="free",
            email_verified_at=datetime.now(UTC),
        )
        session.add(target)
        session.commit()
        session.refresh(target)

        login_resp = client.post(
            "/api/v1/auth/login/email",
            json={"email": "resetme@example.com", "password": "OldPassword123!"},
        )
        assert login_resp.status_code == 200
        old_access = login_resp.json()["access_token"]
        old_refresh = login_resp.json()["refresh_token"]

        reset_resp = client.post(
            f"/api/v1/admin/users/{target.id}/reset-password",
            json={"password": "NewPassword456!"},
            headers=headers,
        )
        assert reset_resp.status_code == 200
        assert reset_resp.json() == {
            "user_id": target.id,
            "email": "resetme@example.com",
            "reset": True,
        }

        # Old access token and refresh token are invalidated immediately.
        assert (
            client.get("/api/v1/me", headers={"Authorization": f"Bearer {old_access}"}).status_code
            == 401
        )
        assert (
            client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh}).status_code
            == 401
        )

        # Old password fails, new password succeeds.
        assert (
            client.post(
                "/api/v1/auth/login/email",
                json={"email": "resetme@example.com", "password": "OldPassword123!"},
            ).status_code
            == 401
        )
        new_login = client.post(
            "/api/v1/auth/login/email",
            json={"email": "resetme@example.com", "password": "NewPassword456!"},
        )
        assert new_login.status_code == 200

        # Audit log records action without storing plaintext password.
        audit = session.query(AdminAuditLog).filter_by(action="reset_password").first()
        assert audit is not None
        assert audit.target_id == str(target.id)
        assert "NewPassword456!" not in str(audit.detail)
    finally:
        app.dependency_overrides.clear()


def test_admin_reset_password_validation_and_guards(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        phone_only = User(phone="13900001111", role="member", plan="free")
        deleted_user = User(
            email="gone@example.com",
            role="member",
            plan="free",
            status="deleted",
        )
        session.add_all([phone_only, deleted_user])
        session.commit()
        session.refresh(phone_only)
        session.refresh(deleted_user)

        # Phone-only user cannot set email login password.
        resp_phone = client.post(
            f"/api/v1/admin/users/{phone_only.id}/reset-password",
            json={"password": "NewPassword456!"},
            headers=headers,
        )
        assert resp_phone.status_code == 400

        # Deleted user cannot reset password.
        resp_deleted = client.post(
            f"/api/v1/admin/users/{deleted_user.id}/reset-password",
            json={"password": "NewPassword456!"},
            headers=headers,
        )
        assert resp_deleted.status_code == 400

        # Blank password rejected.
        email_user = User(
            email="valid@example.com",
            password_hash=hash_password("OldPassword123!"),
            role="member",
            plan="free",
            email_verified_at=datetime.now(UTC),
        )
        session.add(email_user)
        session.commit()
        session.refresh(email_user)

        resp_blank = client.post(
            f"/api/v1/admin/users/{email_user.id}/reset-password",
            json={"password": "        "},
            headers=headers,
        )
        assert resp_blank.status_code == 400

        # Too-short password rejected by validation.
        resp_short = client.post(
            f"/api/v1/admin/users/{email_user.id}/reset-password",
            json={"password": "short"},
            headers=headers,
        )
        assert resp_short.status_code == 422

        # Missing user returns 404.
        resp_missing = client.post(
            "/api/v1/admin/users/999999/reset-password",
            json={"password": "NewPassword456!"},
            headers=headers,
        )
        assert resp_missing.status_code == 404

        # Non-admin returns 403.
        member_headers = _headers(session, role="member")
        resp_forbidden = client.post(
            f"/api/v1/admin/users/{email_user.id}/reset-password",
            json={"password": "NewPassword456!"},
            headers=member_headers,
        )
        assert resp_forbidden.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_admin_can_delete_user_and_clean_workspace_preserving_audit_records(session) -> None:
    client = _client(session)
    try:
        headers = _headers(session)
        now = datetime.now(UTC)
        target = User(
            phone="13811112222",
            email="remove@example.com",
            password_hash=hash_password("StrongPass123!"),
            role="member",
            plan="member",
            email_verified_at=now,
        )
        session.add(target)
        session.commit()
        session.refresh(target)
        target_id = target.id
        target_token = create_access_token(target)

        # Populate personal workspace rows + financial/audit rows.
        acceptance = PortfolioPrivacyAcceptance(
            id="acc-1",
            user_id=target_id,
            policy_version="v1",
            policy_sha256="a" * 64,
            policy_snapshot={"text": "ok"},
            accepted_at=now,
        )
        session.add(acceptance)
        session.flush()
        session.add(
            PortfolioAccount(
                id="pa-1",
                user_id=target_id,
                name="主账户",
                currency="CNY",
                privacy_acceptance_id="acc-1",
                created_at=now,
                updated_at=now,
            )
        )
        session.add(WatchlistItem(user_id=target_id, code="510300"))
        session.add(
            UserNotification(
                user_id=target_id,
                type="price",
                code="510300",
                title="提醒",
                body="测试",
                dedupe_key="k1",
            )
        )
        session.add(
            DevicePushToken(
                user_id=target_id,
                device_id="dev-1",
                platform="ios",
                push_token="tok-1",
            )
        )
        raw_refresh = "r" * 40
        session.add(
            RefreshToken(
                user_id=target_id,
                token_hash=hash_refresh_token(raw_refresh),
                expires_at=now + timedelta(days=30),
            )
        )
        order = PaymentOrder(
            order_no="SO-DEL-001",
            platform="manual",
            buyer_email="remove@example.com",
            user_id=target_id,
            product="member-365",
            amount=199,
            status="delivered",
        )
        session.add(order)
        session.flush()
        code = RedeemCode(
            code="SLDELETE0001",
            plan="member",
            duration_days=365,
            bound_user_id=target_id,
            redeemed_by=target_id,
            order_id=order.id,
            status="redeemed",
        )
        run = BacktestRun(
            user_id=target_id,
            code="510300",
            strategy="dual-ma",
            params={},
            initial_cash=100000,
            status="success",
            metrics={},
            result={},
        )
        session.add_all([code, run])
        session.commit()

        resp = client.delete(f"/api/v1/admin/users/{target_id}", headers=headers)
        assert resp.status_code == 200
        assert resp.json() == {"user_id": target_id, "deleted": True}

        # User is gone from DB and admin list; old tokens are rejected.
        assert session.get(User, target_id) is None
        assert (
            client.get(
                "/api/v1/me", headers={"Authorization": f"Bearer {target_token}"}
            ).status_code
            == 401
        )
        assert (
            client.post("/api/v1/auth/refresh", json={"refresh_token": raw_refresh}).status_code
            == 401
        )
        listed = client.get("/api/v1/admin/users?q=remove@example.com", headers=headers).json()
        assert listed["total"] == 0

        # Personal workspace rows deleted.
        assert session.query(WatchlistItem).filter_by(user_id=target_id).count() == 0
        assert session.query(UserNotification).filter_by(user_id=target_id).count() == 0
        assert session.query(DevicePushToken).filter_by(user_id=target_id).count() == 0
        assert session.query(RefreshToken).filter_by(user_id=target_id).count() == 0
        assert session.query(PortfolioAccount).filter_by(user_id=target_id).count() == 0
        assert session.query(PortfolioPrivacyAcceptance).filter_by(user_id=target_id).count() == 0

        # Financial and backtest rows preserved with detached user_id.
        session.expire_all()
        saved_order = session.get(PaymentOrder, order.id)
        assert saved_order is not None and saved_order.user_id is None
        saved_code = session.get(RedeemCode, "SLDELETE0001")
        assert (
            saved_code is not None
            and saved_code.bound_user_id is None
            and saved_code.redeemed_by is None
        )
        saved_run = session.get(BacktestRun, run.id)
        assert saved_run is not None and saved_run.user_id is None

        # Audit log recorded.
        audit = session.query(AdminAuditLog).filter_by(action="delete_user").first()
        assert audit is not None
        assert audit.target_id == str(target_id)
        assert audit.detail["email"] == "remove@example.com"
    finally:
        app.dependency_overrides.clear()


def test_admin_delete_user_guards(session) -> None:
    client = _client(session)
    try:
        now = datetime.now(UTC)
        admin1 = User(
            phone="13500000001",
            email="a1@example.com",
            role="admin",
            plan="member",
            email_verified_at=now,
        )
        admin2 = User(
            phone="13500000002",
            email="a2@example.com",
            role="admin",
            plan="member",
            email_verified_at=now,
        )
        member = User(
            phone="13500000003",
            email="m1@example.com",
            role="member",
            plan="free",
            email_verified_at=now,
        )
        session.add_all([admin1, admin2, member])
        session.commit()
        session.refresh(admin1)
        session.refresh(admin2)
        session.refresh(member)

        admin_headers = {"Authorization": f"Bearer {create_access_token(admin1)}"}
        member_headers = {"Authorization": f"Bearer {create_access_token(member)}"}

        # Cannot delete self.
        assert (
            client.delete(
                f"/api/v1/admin/users/{admin1.id}", headers=admin_headers
            ).status_code
            == 400
        )
        # Cannot delete another admin.
        assert (
            client.delete(
                f"/api/v1/admin/users/{admin2.id}", headers=admin_headers
            ).status_code
            == 400
        )
        # Non-existent user returns 404.
        assert client.delete("/api/v1/admin/users/999999", headers=admin_headers).status_code == 404
        # Non-admin cannot delete users.
        assert (
            client.delete(
                f"/api/v1/admin/users/{member.id}", headers=member_headers
            ).status_code
            == 403
        )
    finally:
        app.dependency_overrides.clear()
