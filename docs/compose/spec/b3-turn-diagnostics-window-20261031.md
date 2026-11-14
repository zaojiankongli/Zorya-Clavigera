# B3 后续 · 让观察总线真的有消费者

> 上一片：`b3-turn-observation-20261031.md`（总线形态完成、**零订阅者**）
> 本片：把"形态完成、能力未上线"补成"有一个真实消费者，且能从界面读到"

## 1. 上一片留下的问题

B3 的诚实清单第一条写着："生产里 `DEFAULT_TURN_OBSERVATIONS.subscribers` 还是空的"。
一个没有订阅者的总线不是能力，是设计。本片就是补这一条。

同时发现第二件同样的事：`runtime_timing_sink` 在生产里**从未被注入**——
每个回合都算一份 timing trace，然后丢掉。两条通道，两个没人读。

## 2. 做了什么

`core/src/sora/runtime/turn_diagnostics.py` —— 有界的近期回合窗口：

- `TurnDiagnosticsWindow`：`deque(maxlen=20)`，只存 `turn_end` 的摘要；
  **所有** moment 都计一个数（区分"在投递但还没有回合结束"与"总线死了"）
- `subscribe_to(bus)`：生产调用的就是它——只构造不订阅，正是 B3 留下的问题
- `snapshot()`：JSON 安全视图，给 `diag.get`

界面：`SettingsPanel.vue` 的诊断区新增"最近回合"摘要行 + 每个回合一行。
**"还没读到"与"窗口内 0 个回合"是两个不同的事实**，页面分开说——
把两者合并成一句话，死于无人消费的总线就会藏在一句看起来合理的中文后面。

## 3. 我在这片里犯的两个错（都被门禁当场抓住）

### 3.1 进程级总线 + 可重复构造的 Core = 第二次启动就崩

第一版 `subscribe()` 对重名订阅**抛错**。但总线是**进程级**对象，而 Core 在
一个进程里会被构造多次（vault 解锁会重新组合一份上下文；测试更是构造几十次）。
于是第二次组合直接抛 `ValueError: turn observer 'diagnostics' is already subscribed`。

全量结果是 **17 红**，其中 16 条是 `test_staged_conversion` /
`test_sealed_boot_s2b` / `test_sqlcipher_encryption` ——
**症状离原因隔了三屏**。单独跑那三组是 48 条全过，正是"只有全量才红"的那种。

这是我上一片写的那条测试抓到的：

```
test_the_default_bus_starts_with_no_observers  ->  FAILED（bus 已经有 diagnostics）
```

它失败得对，但理由是错的（"必须为空"不是要保护的性质）。改成
`test_the_default_bus_accumulates_at_most_one_diagnostics_window`：
连做 5 次组合，订阅者必须仍只有 `("diagnostics",)`。

修法是让重名订阅**替换**而不是抛错，理由写进 docstring：
新的窗口才是活的，被移除的上下文留下的旧订阅者不该继续收到它永远展示不了的观察。

### 3.2 手写脚本算出的钩子数与门禁差 1

我把 `shell/` 整个扫进去（含 `dist/` 构建产物），算出 297/207；门禁扫的是
`shell/src/`，是 295/206。构建产物里的钩子是源码的副本，不是新钩子。
最后以**门禁自己的函数**为准取数，并把这个坑写进库存文档。

## 4. 验证

| 项 | 读数 |
|---|---|
| `tests/test_turn_diagnostics.py` | **10 passed** |
| `tests/test_turn_observation.py` | **12 passed**（含新增的替换语义） |
| `test_staged_conversion` + `sealed_boot_s2b` + `sqlcipher_encryption` + 上面两片 | **48 passed** |
| `tests/test_shell_testid_inventory.py` | **4 passed**（钩子 295 / 引用 206） |
| 旅程归属 | 诊断读数后搬至 `settings-form.e2e.mjs`（旅程预算，见 b4 文档 §6.4）；`ui.e2e.mjs` 回到 36 步 |
| 全量 `uv run pytest -q` | **4101 passed, 10 skipped, 2 warnings in 1806.99s (0:30:06)**，0 failed |
| `ruff` | `All checks passed!` |

### 4.1 负对照（三个都跑了）

| 注入的缺陷 | 结果 |
|---|---|
| 删掉 `app.py` 里的 `.subscribe_to(DEFAULT_TURN_OBSERVATIONS)` | `FAILED test_production_subscribes_the_window_to_the_default_bus`（"the window is built but never subscribed; the bus is unconsumed again"） |
| `deque()` 去掉 `maxlen` | `FAILED test_the_window_is_bounded`（10 != 3） |
| `diag_get` 里把 `"turns": turn_state` 改成 `None` | e2e `UI_E2E_FAIL: the turns row is not a reading: 最近回合：还没读到` |

第三个最有价值：它证明**端到端**那条链是通的（真实 Core → 真实 WS → 真实页面），
而不只是单元测试层面自洽。

## 5. 诚实清单（未做）

- **只有 20 个回合的内存窗口**，重启即失。不是审计日志，也不是历史。
  真需要审计要另建表、另定保留策略——本片刻意没有顺手做一个"差不多够用"的表。
- **只接 `turn_end`**。`turn_begin` / `model_request` /
  `tool_result` 仍无生产调用方（总线会记录它们的计数，但没有东西发它们）。
- **`runtime_timing_sink` 仍未注入**。本片绕开了它（直接订阅总线），
  没有解决"每回合算一份 trace 然后丢掉"这件事本身；两者是否应该合并，留给单独一次决策。
- **页面只显示最近回合，不能筛选、不能导出**。
- **没有长时间运行的泄漏实测**：`maxlen` 是结构性的边界，但我没有跑一个
  上千回合的会话去观察内存曲线。
- **`snapshot()` 的 `turns_seen` 语义**是"当前窗口里有多少条"，
  不是"进程生命周期内共发生多少次"——字段名容易误读，目前靠注释说明。