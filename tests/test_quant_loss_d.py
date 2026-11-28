# -*- coding: utf-8 -*-
"""日损硬闸边界：触线后只拒新开，平仓（减仓止损）仍放行；max_lots 旧闸不受影响。"""
import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    await client.post("/api/login", json={"username": "admin", "password": "123456"})


async def _sid(client):
    return (await (await client.get("/api/symbols")).get_json())["items"][0]["id"]


async def test_close_allowed_after_touch_and_max_lots_still_blocks(client):
    await _login(client)
    sid = await _sid(client)
    await client.put("/api/rules/max_daily_loss", json={"value": "100", "note": "日损硬闸"})

    # 开多再压价平掉，制造确定亏损并触线，且无残余浮动对冲。
    assert (await (await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 1, "price": 100.0},
    )).get_json())["ok"] is True
    assert (await (await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "平", "lots": 1, "price": 1.0},
    )).get_json())["ok"] is True

    # 触线后新开被拒。
    rej = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 1, "price": 100.0},
    )
    assert rej.status_code == 400
    assert "触线拒新" in (await rej.get_json())["error"]

    # 平仓请求必须越过日损硬闸：风控不拦，仅因已无持仓返回业务错误（非 risk 拦截）。
    close = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "平", "lots": 1, "price": 1.0},
    )
    cbody = await close.get_json()
    assert close.status_code == 400
    assert cbody.get("risk") is not True
    assert "触线拒新" not in (cbody.get("error") or "")

    # 旁路仅记录被拒的那一笔新开，平仓不入旁路。
    shadow = (await (await client.get("/api/risk/rejected-orders")).get_json())["items"]
    assert len(shadow) == 1
    assert shadow[0]["开平"] == "开"


async def test_max_lots_guard_unaffected(client):
    await _login(client)
    sid = await _sid(client)
    # 不触日损（用大阈值），只压手数上限。
    await client.put("/api/rules/max_daily_loss", json={"value": "99999999"})
    await client.put("/api/rules/max_lots", json={"value": "1"})
    ok = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 1, "price": 100.0},
    )
    assert (await ok.get_json())["ok"] is True
    over = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 1, "price": 100.0},
    )
    body = await over.get_json()
    assert over.status_code == 400
    assert body["ok"] is False
    # 手数超限走旧文案，不标日损触线。
    assert "触线拒新" not in body["error"]
