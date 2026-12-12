from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.services import market_pulse as mp


def test_parse_sina_gold_and_tencent_indices() -> None:
    sina_body = (
        'var hq_str_gds_AU9999="797.00,0,797.00,800.98,802.49,792.00,02:30:00,'
        '789.99,801.00,10098,26.00,1.00,2026-12-12,沪金99";\n'
        'var hq_str_hf_XAU="3729.70,3682.700,3729.70,3730.05,3740.04,3641.46,'
        '05:55:00,3682.70,3683.44,0,0,0,2026-12-12,伦敦金（现货黄金）";\n'
    )
    gold_map = mp.parse_sina_gold_body(sina_body)
    assert gold_map["gds_AU9999"]["price"] == 797.0
    assert gold_map["gds_AU9999"]["change"] == 7.01
    assert gold_map["gds_AU9999"]["change_pct"] == 0.89
    assert gold_map["gds_AU9999"]["quote_time"] == "2026-12-12T02:30:00+08:00"

    assert gold_map["hf_XAU"]["price"] == 3729.7
    assert gold_map["hf_XAU"]["change"] == 47.0
    assert gold_map["hf_XAU"]["quote_time"] == "2026-12-12T05:55:00+08:00"

    tencent_body = (
        'v_sh000001="1~上证指数~000001~3629.10~3652.71~3616.70~558403534~'
        "0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~~"
        '20261211161427~-23.61~-0.65~3634.02~3604.43~3629.10/1/1~558403534~85187848~1.15";'
    )
    indices = mp.parse_tencent_indices_body(tencent_body)
    assert len(indices) == 1
    sh = indices[0]
    assert sh.code == "000001"
    assert sh.name == "上证指数"
    assert sh.price == 3629.1
    assert sh.change == -23.61
    assert sh.change_pct == -0.65
    assert sh.turnover_billion == 8518.78
    assert sh.quote_time == "2026-12-11T16:14:27+08:00"


def test_market_pulse_endpoint_uses_short_cache_and_fallback(monkeypatch) -> None:
    mp.clear_market_pulse_cache()
    calls = {"em": 0, "sina": 0, "tx": 0}

    def fake_em(secid: str, *, timeout: float = 5.0):
        calls["em"] += 1
        if secid == "118.AU9999":
            return {
                "f43": 798.5,
                "f44": 802.0,
                "f45": 792.0,
                "f46": 800.0,
                "f60": 790.0,
                "f86": 1797013800,
                "f169": 8.5,
                "f170": 1.08,
            }
        # Simulate Eastmoney failure on XAU so Sina fallback kicks in
        return None

    def fake_http(url: str, *, referer: str, encoding: str = "utf-8", timeout: float = 5.0) -> str:
        if "sinajs" in url:
            calls["sina"] += 1
            return (
                'var hq_str_hf_XAU="3735.20,3682.70,3735.20,3735.50,3742.00,3641.46,'
                '20:05:12,3682.70,3683.44,0,0,0,2026-12-12,伦敦金";'
            )
        calls["tx"] += 1
        return (
            'v_sh000001="1~上证指数~000001~3629.10~3652.71~3616.70~1~'
            "0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~0~~"
            '20261211161427~-23.61~-0.65~3634.02~3604.43~x~1~85187848~1";'
        )

    monkeypatch.setattr(mp, "_fetch_eastmoney_quote", fake_em)
    monkeypatch.setattr(mp, "_http_get_text", fake_http)

    client = TestClient(app)
    r1 = client.get("/api/v1/market/pulse")
    assert r1.status_code == 200
    body = r1.json()
    assert len(body["gold"]) == 2
    assert body["gold"][0]["code"] == "AU9999"
    assert body["gold"][0]["price"] == 798.5
    assert body["gold"][0]["unit"] == "元/克"
    assert body["gold"][0]["source"] == "eastmoney"
    assert body["gold"][1]["code"] == "XAU"
    assert body["gold"][1]["price"] == 3735.2
    assert body["gold"][1]["unit"] == "美元/盎司"
    assert body["gold"][1]["source"] == "sina"
    assert len(body["indices"]) == 1
    assert body["indices"][0]["name"] == "上证指数"

    # Second immediate call hits the 20s TTL cache without extra upstream calls
    prev_calls = dict(calls)
    r2 = client.get("/api/v1/market/pulse")
    assert r2.status_code == 200
    assert calls == prev_calls
    mp.clear_market_pulse_cache()
