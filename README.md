# 衡尺盘模拟研究台（cc-quant-lab）

离线量化交易研究产品线，不接真实交易所 API。

## 技术栈

- 后端：Quart + Hypercorn（ASGI）
- 前端：`frontend/` 目录 Vue 3 CDN 单页，Hash 路由，视图模块在 `frontend/js/pages/`
- 端口：**8800**
- 登录：**admin** / **123456**（Cookie：`hengchi_session`）

## 主链

1. 装载品种与 K 线样本  
2. 登记策略参数匣  
3. 跑回测批（权益点入库）  
4. 仿真开平仓  
5. 风控尺拦截超额  
6. 盈亏日结  

## 日损硬闸（quant-05-日损硬闸）

- 日损线取规则键值 `max_daily_loss`；当日净盈亏（实现 + 浮动 − 手续费，口径与日结一致）净亏达到该线即触线，**含等于**（`<=`）。
- 触线后只拒「新开」，平仓减仓始终放行；风控裁决与开平写入在同一立即写事务（`BEGIN IMMEDIATE`）内同票完成，双会话并发新开串行裁决，杜绝双开各留新仓。
- 被拒超限单不进仿真成交簿，沉入只读旁路表 `超限拒单`（冻指纹去重，标记 `触线状态=已触线`、骨签 `quant-05-日损硬闸`）。
- 触线记录跨表双写同票：`风控告警`（级别=拦截，文案含「触线拒新」）与 `盈亏日结` 行的 `日损触线/触线说明`。
- 两套读法严禁并轨：`GET /api/risk/rejected-orders` 只读旁路，`GET /api/risk/order-tracks` 分轨返回 `live`（现行安全段）与 `rejected`（只读旁路）。

## 本地运行

```bash
cd backend
pip install -r requirements.txt
hypercorn app.main:app --bind 0.0.0.0:8800
```

浏览器打开 http://127.0.0.1:8800/login

## Docker

```bash
docker compose up --build
```

## 测试

```bash
cd backend
pip install -r requirements.txt
pytest ../tests -q
```