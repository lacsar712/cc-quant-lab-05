# -*- coding: utf-8 -*-
"""争用失败测丙（quant-05-日损硬闸）：触线双开各留新仓，这支也红。

双会话在同一触线状态下并发新开。硬闸须以写事务锁（BEGIN IMMEDIATE）
串行化裁决：两笔新开都被拒，仿真簿零新仓，超限旁路留两笔不同指纹。
"""
import asyncio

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


async def test_concurrent_double_open_after_touch_both_rejected(client):
    # 两个独立会话（独立连接，共享同一数据库）。
    from app.main import app

    client_b = app.test_client()
    async with client_b:
        await _login(client)
        await _login(client_b)
        sid = await _symbol_id(client)
        await client.put("/api/rules/max_daily_loss", json={"value": "100", "note": "日损硬闸"})
        await _make_loss_touch_line(client, sid)

        baseline_trades = (await (await client.get("/api/sim/trades")).get_json())["items"]
        assert len(baseline_trades) == 2

        async def open_order(c, lots):
            return await c.post(
                "/api/sim/order",
                json={
                    "symbol_id": sid,
                    "direction": "多",
                    "offset": "开",
                    "lots": lots,
                    "price": 100.0,
                },
            )

        # 双会话顶损并发新开。
        resp_a, resp_b = await asyncio.gather(
            open_order(client, 3),
            open_order(client_b, 4),
        )
        body_a, body_b = await resp_a.get_json(), await resp_b.get_json()
        assert resp_a.status_code == 400 and body_a.get("ok") is False
        assert resp_b.status_code == 400 and body_b.get("ok") is False
        assert "触线拒新" in (body_a.get("error") or "")
        assert "触线拒新" in (body_b.get("error") or "")

        # 仿真簿零新仓、零新增成交。
        positions = (await (await client.get("/api/sim/positions")).get_json())["items"]
        trades = (await (await client.get("/api/sim/trades")).get_json())["items"]
        assert positions == []
        assert len(trades) == 2

        # 只读旁路留两笔，且指纹互不相同（冻超限指纹，双写不合并）。
        shadow = (await (await client.get("/api/risk/rejected-orders")).get_json())["items"]
        touched = [r for r in shadow if r["触线状态"] == "已触线"]
        assert len(touched) == 2
        fingerprints = {r["指纹"] for r in touched}
        assert len(fingerprints) == 2
        rejected_lots = sorted(r["手数"] for r in touched)
        assert rejected_lots == [3, 4]

        # 两笔触线拦截告警。
        alerts = (await (await client.get("/api/risk/alerts")).get_json())["items"]
        block_alerts = [a for a in alerts if a["级别"] == "拦截" and "触线拒新" in a["摘要"]]
        assert len(block_alerts) == 2

        # 日结行触线标记仍在（同票一致）。
        rows = (await (await client.get("/api/pnl/daily")).get_json())["items"]
        assert any(r.get("日损触线") in (1, "1", True) for r in rows)
