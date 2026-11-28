# -*- coding: utf-8 -*-
"""失败测乙（quant-05-日损硬闸）：盈亏把超限影误标未触线绿，这支再红。

锚定盈亏服务：触线拒新后，日结必须把当日标为“已触线”，
超限只读旁路不得被计入仿真簿的浮盈/成交而伪造绿盘；
未触线的干净交易日仍须保持“未触线”，分类器双向不得错标。
"""
import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def _symbol_id(client):
    items = (await (await client.get("/api/symbols")).get_json())["items"]
    return items[0]["id"]


async def _make_loss_touch_line(client, sid):
    opened = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 1, "price": 100.0},
    )
    assert (await opened.get_json()).get("ok") is True
    closed = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "平", "lots": 1, "price": 1.0},
    )
    assert (await closed.get_json()).get("ok") is True


async def test_settlement_marks_touched_day_red_and_keeps_shadow_out_of_pnl(client):
    await _login(client)
    sid = await _symbol_id(client)
    await client.put("/api/rules/max_daily_loss", json={"value": "100", "note": "日损硬闸"})
    await _make_loss_touch_line(client, sid)

    # 触线后新开，被拒。
    rej = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 2, "price": 100.0},
    )
    assert rej.status_code == 400

    # 显式再日结一次（幂等），触线标记不得被覆盖丢失。
    settle = await client.post("/api/pnl/settle", json={})
    assert settle.status_code == 200
    settled = await settle.get_json()
    # 日结行必须诚实标红：已触线，而不是误标“未触线”绿。
    assert settled.get("日损触线") in (1, "1", True)
    assert "触线拒新" in (settled.get("触线说明") or "")

    rows = (await (await client.get("/api/pnl/daily")).get_json())["items"]
    today = rows[0]
    assert today.get("日损触线") in (1, "1", True)

    # 超限只读旁路：状态为已触线，绝不能标成未触线。
    shadow = (await (await client.get("/api/risk/rejected-orders")).get_json())["items"]
    assert shadow, "超限单必须沉入只读旁路"
    assert all(r["触线状态"] == "已触线" for r in shadow)

    # 旁路不得污染现行簿：无此成交、无此持仓，浮盈不被伪造。
    trades = (await (await client.get("/api/sim/trades")).get_json())["items"]
    positions = (await (await client.get("/api/sim/positions")).get_json())["items"]
    assert positions == []
    # 被拒的 2 手新单不得出现在成交簿（仅保留此前的一开一平两条）。
    assert all(not (t["开平"] == "开" and t["手数"] == 2) for t in trades)
    shadow_fingerprints = {r["指纹"] for r in shadow}
    assert all(t["回执号"] not in shadow_fingerprints for t in trades)

    # 联查分轨：rejected 段里的单子（指纹）不得在 live 段（回执号）出现。
    joined = (await (await client.get("/api/risk/order-tracks")).get_json())
    live_tickets = {t["回执号"] for t in joined["live"]}
    rejected_prints = {r["指纹"] for r in joined["rejected"]}
    assert live_tickets.isdisjoint(rejected_prints)


async def test_clean_day_stays_untouched_green(client):
    """控制组：没有触线的干净交易日，分类器必须保持未触线（不得乱标红）。"""
    await _login(client)
    # 用一个显式的干净交易日做日结（当日无任何成交、净亏为 0）。
    clean_day = "2099-01-01"
    settle = await client.post("/api/pnl/settle", json={"trade_day": clean_day})
    assert settle.status_code == 200
    row = await settle.get_json()
    assert row.get("交易日") == clean_day
    assert row.get("日损触线") in (0, "0", False, None)
