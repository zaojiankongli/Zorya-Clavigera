# B4 R10：诊断面必须报告"正在生效的配置"（2026-10-04）

一片自我修正。R9 我刚做完 `autonomy.status`，这一轮就发现**它会撒谎**。

## [S1] Problem

R9 的诊断处理器这样取配置：

```python
policy = autonomy_policy_from_env()      # ← 每次请求重新读环境
budget = autonomy_budget_limits()
```

而真正在跑的是启动时捕获的那一份：

```python
app.py:355   autonomy_policy = autonomy_policy_from_env()      # 只读一次
app.py:201   budget_limits=autonomy_budget_limits()            # 只读一次
```

两者会分叉。改了环境（编辑 `.env`、重载配置）之后，
**诊断面会报告一份没有任何东西在用的策略** —— 而它给出的语气毫无犹豫。

一个回答了另一个问题的诊断面，比没有诊断面更糟：用户会照着它去调参数，
而那些参数对正在运行的行为毫无影响。

## [S2] Fix

配置的**生效副本**挂到 `CoreContext` 上（构造函数可传），
诊断面只读那一份。`app.py` 在启动捕获的同一处把它 publish 出去：

```python
ctx.autonomy_policy = autonomy_policy      # 心跳闭包持有的正是这个对象
ctx.autonomy_budget  = autonomy_budget
```

顺带修掉一个小的浪费：`autonomy_budget_limits()` 原本在 `app.py` 里被调用两次
（一次给 step service、一次给我新加的变量），现在算一次传两处 ——
两次调用之间理论上可以不同，而"预算有两个数字"是个没人需要的可能性。

### 上下文没捕获策略时，明确拒绝而不是猜

一个从未捕获策略的上下文（最小构造、测试、工具）**没有可描述的运行态自治**。
此时回 `unavailable` 并说明"policy not captured"，
而不是重新读一次环境报一个看起来很像观测的猜测。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `test_autonomy_diagnostic.py` | **14 passed**（新增 2 条） |
| 新增：未捕获策略的上下文**拒绝而不是猜** | 回 `unavailable` + `not captured` |
| 新增：**改环境后诊断不变** | 设 `SORA_AUTONOMY_ENABLED=0` / `START=23` / `END=23` 之后，诊断仍报启动时的 `enabled=True` / `6` / `7` 与启动时的预算 `11/2222/3333` |
| ↑ 有效性反证 | 把处理器改回"每次读环境"重跑 → **3 failed**（含上面那条）；恢复后 14 passed（备份 + md5 校验） |
| 两条旧测试按新契约更新 | 上下文必须 publish 策略；`enabled is False` 现在被**明确断言**而不是只断言"是个 bool" |
| `ruff` / `acceptance_smoke` / `doc_claims` / `eval_shared_project_lifecycle` | 全绿 / OK / OK / 13/13 |
| 全量 `uv run pytest -q` | **1671 tests / 0 failed / 12 skipped**（junit 精确统计） |

## [S8] 一件我没有擅自做的事

我在 R9 的遗留里写过"`autonomy.status` 是只读的，**没有写入口**，
开关/预算仍需环境变量 + 重启"，并把它归为"Core 之外"。

查了设计文档，这个归类是**错的**——
`life-heartbeat-20260929.md:75` 写着：

> `SORA_AUTONOMY_ENABLED` 未做 IPC/设置页暴露（**等 B4 的产品口径一起做**）

所以它既不是"Core 之外"，也不是漏做，而是**明确等一个产品决定**。
这属于会导出完全不同结果的分歧（见 §S9-A），我不替用户定。

留在这里的，是做那个决定需要的两件事：

### 需要决定的

自治开关应该是**启动级运行参数**（保持现状）还是**用户可调**（加写入口）？

### 无论选哪条，实现上都已经清楚的约束

1. **不能是"立即生效"就完事。** 自治一步可能正在飞；
   改开关必须决定它是被**打断**（走已有的抢占路径）还是**跑完再停止派发**。
2. **改预算要考虑在途占用。** 预算账本是按 `(scope, period)` 预留的；
   把上限调到低于当前已预留量，语义必须是"不再新增"，不是"回退已发生的"。
3. **必须留证据。** 现成的先例是同意门
   （`project.companion.consent`：写账本、带 `source_evidence_id`、grant/revoke 是事件）。
   自治开关若可调，应与它同构 —— 否则"她为什么开始自己做事了"无法回答。
4. **默认仍然是关。** 无论加不加写入口，B4.1 的默认值不动。

## [S9] Limitations / not accepted

- 本片**没有**加写入口（见 §S8，那是产品决定）。
- `available_kinds` 仍是"已注册执行器"，不是"有无可用 Provider"，刻意不合并。
- 锁库顺序修正仍只在 IPC 路径；直接调 `vault_service.lock()` 不经协调器。
- B4 其余遗留：seq 不跨重启连续（有意）；补发按查询非订阅；无 checkpoint；
  分享呈现层未做；锁库不取消远端请求。
- 真模型、干净机、原生双窗、签名验收（F1/F2）未做；真 Provider 评测仍 SKIP。
