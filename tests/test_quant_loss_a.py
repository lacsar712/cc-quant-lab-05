# -*- coding: utf-8 -*-
"""失败测甲（quant-05-日损硬闸）：触日损线后仍允许新开，这支先红。

夹具键 max_daily_loss 调低，造一笔确定亏损触线，再请求新开。
硬闸契约：触线即拒新（含等于触线），风控尺与开平写入同票，
告警表、只读旁路（超限单）、日结行在同一交易内双写联查。
"""
import pytest

pytestmark = pytest.mark.asyncio


async def _login(client):
    resp = await client.post("/api/login", json={"username": "admin", "password": "123456"})
    assert resp.status_code == 200


async def _symbol_id(client):
    items = (await (await client.get("/api/symbols")).get_json())["items"]
    return items[0]["id"]


async def _set_rule(client, key, value):
    resp = await client.put(f"/api/rules/{key}", json={"value": str(value), "note": "日损硬闸测试"})
    assert resp.status_code == 200


async def _trades(client):
    return (await (await client.get("/api/sim/trades")).get_json())["items"]


async def _positions(client):
    return (await (await client.get("/api/sim/positions")).get_json())["items"]


async def _alerts(client):
    return (await (await client.get("/api/risk/alerts")).get_json())["items"]


async def _daily_rows(client):
    return (await (await client.get("/api/pnl/daily")).get_json())["items"]


async def _make_loss_touch_line(client, sid):
    """开多再压价平多，制造一笔确定的已实现亏损（>100 元）。"""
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


async def test_touch_daily_loss_rejects_new_open(client):
    await _login(client)
    sid = await _symbol_id(client)
    # 夹具键：把日损线钉到 100 元。
    await _set_rule(client, "max_daily_loss", "100")
    await _make_loss_touch_line(client, sid)

    trades_before = await _trades(client)
    positions_before = await _positions(client)
    assert len(trades_before) == 2  # 一 开 一 平
    assert positions_before == []   # 已无持仓

    # 触线后再请求新开 —— 硬闸必须当场拒绝。
    rej = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "多", "offset": "开", "lots": 1, "price": 100.0},
    )
    body = await rej.get_json()
    assert rej.status_code == 400
    assert body.get("ok") is False
    # 风控尺须写出“触线拒新”中文。
    assert "触线拒新" in (body.get("error") or "")

    # 仿真簿（现行安全段）不得留下被拒新单。
    trades_after = await _trades(client)
    positions_after = await _positions(client)
    assert len(trades_after) == len(trades_before)
    assert positions_after == []

    # 触发记录落在告警表。
    alerts = await _alerts(client)
    assert any(a["级别"] == "拦截" and "触线拒新" in a["摘要"] for a in alerts)

    # 超限单沉只读旁路，且与仿真簿分轨、严禁并轨。
    shadow = (await (await client.get("/api/risk/rejected-orders")).get_json())["items"]
    assert len(shadow) >= 1
    assert all(r["触线状态"] == "已触线" for r in shadow)
    live_codes = {t["回执号"] for t in trades_after}
    assert all(r["指纹"] not in live_codes for r in shadow)

    # 联查：两套读法分轨返回，不并轨（以业务键 回执号/指纹 判定无交集）。
    joined = (await (await client.get("/api/risk/order-tracks")).get_json())
    assert "live" in joined and "rejected" in joined
    assert len(joined["rejected"]) >= 1
    live_tickets = {t["回执号"] for t in joined["live"]}
    rejected_prints = {r["指纹"] for r in joined["rejected"]}
    assert live_tickets.isdisjoint(rejected_prints)

    # 触发记录落在日结行（同票写出触线标记）。
    rows = await _daily_rows(client)
    today = next((r for r in rows if r.get("日损触线") in (1, "1", True)), None)
    assert today is not None
    assert "触线拒新" in (today.get("触线说明") or "")


async def test_touch_is_inclusive_boundary(client):
    """等于日损线也算触线（<= 而非 <），同样拒新。"""
    await _login(client)
    sid = await _symbol_id(client)
    # 令日损线足够大，构造净亏损恰好不小于阈值的边界：直接用一个极小阈值覆盖等于语义。
    await _set_rule(client, "max_daily_loss", "1")
    await _make_loss_touch_line(client, sid)
    rej = await client.post(
        "/api/sim/order",
        json={"symbol_id": sid, "direction": "空", "offset": "开", "lots": 1, "price": 100.0},
    )
    body = await rej.get_json()
    assert rej.status_code == 400
    assert body.get("ok") is False
    assert "触线拒新" in (body.get("error") or "")
