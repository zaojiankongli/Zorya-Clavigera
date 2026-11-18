---
feature: gateway-parked-waiter
status: implemented
updated: 2026-11-17
---

# 底线：第二条不停下，按到达序排到第一个回合后面

使用者决定原话：「底线是 第二条也不停 第一条回复完开始回复第二条」
（2026-11-17）。此前的形状：第二条被 `conversation_busy`（409）拒收，
两个适配器按「重试同一请求」重投（QQ 官方每 1 秒、等满 90 秒；OneBot 每
0.15 秒、等满 30 秒）——第一个回合只要比耐心跑得久，这条消息在当前连接上
没有任何回复。

## 契约

- **收下**：`submit` 在路由已有 job 或该会话有活动回合时不再抛 409，而是
  `GatewayStore.claim_deferred` 写一条 `deferred` claim 行（`user_message_id`
  为空——还没有 Core 消息行），回执 **202、wire 状态 `pending`**——与既有
  Core 侧停车完全同形，适配器无需改码，继续轮询同一请求即可取回执。
- **按序投递**：进程内 `_parked_waiters`（有界 4096，超限挤最旧；被挤的行
  仍是持久 deferred claim，靠重推恢复）记住待投递信封。任一 job 结算收尾
  后 `_dispatch_parked` 把**每条路由最旧的**待投递请求投出去——一次一条，
  连击消息一回合一回合按到达序答完。
- **重启恢复**：适配器重推同一条信封时，若命中仍 `deferred` 且无
  `user_message_id` 的行，路由空闲即由 `submit` 直接用这份信封重投
  （`_redispatch_parked`）；Core 侧停车行（带 `user_message_id`）归作息
  闸门管，不走这条路。
- **全局上限不变**：`gateway_busy`（429）在饱和网关上仍按背压处理；
  新会话不受影响。
- **wire 契约变更**：`desktop-channel-gateway.md` 已同步（409 表中移除
  `conversation_busy` 的 unaccepted 语义，新增「第二条收下、按到达序、
  可重投恢复」一段）。

## 文件改动

| 文件 | 改动 |
|---|---|
| `core/src/sora/gateway/store.py` | `claim_deferred`（与 `claim` 同行的 deferred 变体）；`reactivate`（deferred→pending，CAS 守卫防双投） |
| `core/src/sora/gateway/service.py` | `_new_job` 任务工厂；三处 busy 分支合并为「路由忙/会话有活动回合 → `_park_waiter`」；`_redispatch_parked`；`_dispatch_parked`；每个 job 结算收尾调用投递 |
| `tests/test_gateway.py` | 背压用例改写为收下语义（202 + deferred 行 + 按序双回合）；新增重投恢复用例（清空等待表 → 路由忙时重投仍 202 → 路由空闲时同一条重投自己投出去）；真实启动回放轮询至 200（开窗后首轮为 202） |

## Verification

| 门 | 命令（`core/` 下） | 读数 |
|---|---|---|
| 网关核心 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_gateway.py ../tests/test_gateway_service_read_failures.py` | **67 passed**（含真实启动回放） |
| 通道 | `uv run python -m pytest -c pyproject.toml -q ../tests/test_onebot_channel.py` | 通过 |
| lint | `uv run ruff check <全部改动文件>` | All checks passed! |

**未跑（如实记录）**：全量 pytest、`perf_all`、`eval_all`、壳构建/e2e（本片
未动壳或协议 schema）、真机/真模型/签名/冻结。与同窗落地的文字回合开窗
（见 `human-pacing-20261015.md` §3.5/§6/§7.5）共用同一批验证。
