"""风控尺：超额拦截、日损硬闸与告警写库。"""
from __future__ import annotations

import hashlib
from datetime import date

from app.config import Config
from app.db import rows_to_list

from services import 规则 as rule_svc

# 骨签：本次硬闸改动的统一指纹，贯穿告警、只读旁路与日结说明。
GATE_TAG = "quant-05-日损硬闸"
TOUCHED = "已触线"
UNTOUCHED = "未触线"
TOUCH_REJECT_TEXT = "日损触线拒新"


def list_alerts(conn, only_open: bool = True) -> list[dict]:
    sql = "SELECT id, 级别, 类别, 摘要, 详情, 已处置, 产生时间 FROM 风控告警"
    if only_open:
        sql += " WHERE 已处置=0"
    sql += " ORDER BY id DESC"
    return rows_to_list(conn.execute(sql))


def raise_alert(conn, level: str, category: str, summary: str, detail: str = "") -> dict:
    conn.execute(
        """INSERT INTO 风控告警 (级别, 类别, 摘要, 详情) VALUES (?,?,?,?)""",
        (level, category, summary, detail),
    )
    aid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    row = conn.execute("SELECT * FROM 风控告警 WHERE id=?", (aid,)).fetchone()
    return {k: row[k] for k in row.keys()}


def dismiss_alert(conn, alert_id: int) -> bool:
    cur = conn.execute("UPDATE 风控告警 SET 已处置=1 WHERE id=?", (alert_id,))
    return cur.rowcount > 0


def max_daily_loss_limit(conn) -> float:
    """日损线来自规则键值 max_daily_loss。"""
    return float(rule_svc.get_rule(conn, "max_daily_loss", str(Config.MAX_DAILY_LOSS)))


def intraday_realized(conn, day: str) -> float:
    return float(
        conn.execute(
            """SELECT COALESCE(SUM(浮盈),0) s FROM 仿真仓位 WHERE 状态='已平'
               AND date(开仓时间)=date(?)""",
            (day,),
        ).fetchone()["s"]
    )


def intraday_floating(conn) -> float:
    return float(
        conn.execute(
            "SELECT COALESCE(SUM(浮盈),0) s FROM 仿真仓位 WHERE 状态='持仓'"
        ).fetchone()["s"]
    )


def intraday_fees(conn, day: str) -> float:
    return float(
        conn.execute(
            """SELECT COALESCE(SUM(手续费),0) s FROM 仿真成交
               WHERE date(成交时间)=date(?)""",
            (day,),
        ).fetchone()["s"]
    )


def intraday_net_pnl(conn, day: str | None = None) -> float:
    """当日净盈亏，口径与盈亏日结完全一致：实现 + 浮动 - 手续费。"""
    day = day or date.today().isoformat()
    return (
        intraday_realized(conn, day)
        + intraday_floating(conn)
        - intraday_fees(conn, day)
    )


def evaluate_daily_loss(conn, day: str | None = None) -> dict:
    """日损裁决（单一事实源）：净亏达到日损线即触线（含等于）。"""
    day = day or date.today().isoformat()
    net = intraday_net_pnl(conn, day)
    limit = max_daily_loss_limit(conn)
    touched = net <= -limit
    return {
        "day": day,
        "net": round(net, 2),
        "limit": limit,
        "touched": touched,
        "status": TOUCHED if touched else UNTOUCHED,
    }


def check_order_guard(conn, symbol_id: int, offset: str, lots: int, open_lots: int) -> dict:
    max_lots = int(rule_svc.get_rule(conn, "max_lots", str(Config.MAX_POSITION_LOTS)))
    if offset == "开" and open_lots + lots > max_lots:
        return {
            "ok": False,
            "code": "max_lots",
            "message": f"超过单品种上限 {max_lots} 手（当前 {open_lots}）",
        }
    # 日损硬闸只锁“新开”，平仓（减仓止损）始终放行。
    if offset == "开":
        verdict = evaluate_daily_loss(conn)
        if verdict["touched"]:
            return {
                "ok": False,
                "code": "daily_loss",
                "message": (
                    f"{TOUCH_REJECT_TEXT}：当日净亏 {verdict['net']:.2f} 已触日损线 "
                    f"{verdict['limit']:.2f}，禁止新开"
                ),
                "verdict": verdict,
            }
    return {"ok": True}


def _reject_fingerprint(symbol_id: int, direction: str, offset: str, lots: int, price, day: str) -> str:
    raw = f"{GATE_TAG}|{day}|{symbol_id}|{direction}|{offset}|{lots}|{price}"
    return "RJ" + hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def record_rejected_order(
    conn,
    *,
    symbol_id: int,
    symbol_code: str,
    direction: str,
    offset: str,
    lots: int,
    price,
    reason: str,
    day: str | None = None,
) -> dict:
    """超限单沉只读旁路（冻指纹去重），与仿真成交簿分轨。"""
    day = day or date.today().isoformat()
    fingerprint = _reject_fingerprint(symbol_id, direction, offset, lots, price, day)
    conn.execute(
        """INSERT INTO 超限拒单
               (指纹, 品种_id, 品种代码, 方向, 开平, 手数, 请求价, 拒因, 触线状态, 骨签)
           VALUES (?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(指纹) DO UPDATE SET 产生时间=datetime('now')""",
        (
            fingerprint,
            symbol_id,
            symbol_code,
            direction,
            offset,
            int(lots),
            None if price is None else float(price),
            reason,
            TOUCHED,
            GATE_TAG,
        ),
    )
    row = conn.execute("SELECT * FROM 超限拒单 WHERE 指纹=?", (fingerprint,)).fetchone()
    return {k: row[k] for k in row.keys()}


def list_rejected_orders(conn, limit: int = 100) -> list[dict]:
    """只读旁路读法：仅读超限拒单，不与仿真簿并轨。"""
    cur = conn.execute(
        """SELECT id, 指纹, 品种_id, 品种代码, 方向, 开平, 手数, 请求价, 拒因,
                  触线状态, 骨签, 产生时间
           FROM 超限拒单 ORDER BY id DESC LIMIT ?""",
        (limit,),
    )
    return rows_to_list(cur)


def list_order_tracks(conn, trade_limit: int = 80, reject_limit: int = 100) -> dict:
    """联查但分轨：live 现行安全段 + rejected 只读旁路，两套读法严禁并轨。"""
    return {
        "live": _list_live_trades(conn, trade_limit),
        "rejected": list_rejected_orders(conn, reject_limit),
    }


def _list_live_trades(conn, limit: int) -> list[dict]:
    cur = conn.execute(
        """SELECT t.id, t.品种_id, t.方向, t.开平, t.手数, t.成交价, t.手续费,
                  t.成交时间, t.回执号, s.代码
           FROM 仿真成交 t JOIN 品种 s ON s.id = t.品种_id
           ORDER BY t.id DESC LIMIT ?""",
        (limit,),
    )
    return rows_to_list(cur)


def scan_portfolio_risk(conn) -> list[dict]:
    alerts = []
    pos = conn.execute(
        "SELECT 品种_id, SUM(手数) lots FROM 仿真仓位 WHERE 状态='持仓' GROUP BY 品种_id"
    ).fetchall()
    max_lots = int(rule_svc.get_rule(conn, "max_lots", "50"))
    for p in pos:
        if p["lots"] >= max_lots * 0.9:
            item = raise_alert(
                conn,
                "预警",
                "仓位集中",
                f"品种#{p['品种_id']} 持仓 {p['lots']} 手接近上限",
            )
            alerts.append(item)
    float_pnl = conn.execute(
        "SELECT COALESCE(SUM(浮盈),0) s FROM 仿真仓位 WHERE 状态='持仓'"
    ).fetchone()["s"]
    if float_pnl < -20000:
        item = raise_alert(
            conn,
            "预警",
            "浮动亏损",
            f"组合浮亏 {float_pnl:.2f} 元，请减仓",
        )
        alerts.append(item)
    return alerts
