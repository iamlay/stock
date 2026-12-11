from fastapi.testclient import TestClient

from app.db.session import get_session
from app.main import app

client = TestClient(app)


def test_healthz() -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "stocklab-api"


def test_market_overview_demo_without_data(session) -> None:
    app.dependency_overrides[get_session] = lambda: session
    try:
        response = client.get("/api/v1/market/overview")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["demo"] is True
    assert body["etf_count"] == 0
    assert body["turnover_billion"] is None


def test_plans_use_ezfpy_checkout() -> None:
    response = client.get("/api/v1/plans")
    assert response.status_code == 200
    plans = response.json()
    assert len(plans) == 4
    by_id = {plan["id"]: plan for plan in plans}

    monthly = by_id["standard-monthly"]
    assert monthly["purchasable"] is True
    assert monthly["price_cny"] == 10.0
    assert monthly["duration_days"] == 30
    assert monthly["purchase_channel"] == "ezfpy"
    assert monthly["apple_product_id"] == "com.stocklab.sub.monthly"
    assert monthly["is_auto_renewable"] is True

    quarterly = by_id["standard-quarterly"]
    assert quarterly["purchasable"] is True
    assert quarterly["price_cny"] == 25.0
    assert quarterly["duration_days"] == 90
    assert quarterly["apple_product_id"] == "com.stocklab.sub.quarterly"

    yearly = by_id["standard-yearly"]
    assert yearly["purchasable"] is True
    assert yearly["price_cny"] == 90.0
    assert yearly["duration_days"] == 365
    assert yearly["apple_product_id"] == "com.stocklab.sub.yearly"

    assert all(plan["purchase_channel"] != "wechat" for plan in plans)


def test_openapi_is_served() -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    assert "/api/v1/market/overview" in schema["paths"]
