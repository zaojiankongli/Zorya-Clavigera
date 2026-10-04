# B4 R9：锁库顺序修正与自治诊断面（2026-10-04）

两件事，都是把"我早就写进遗留清单的那句话"当真之后发现的。

---

## 第一部分：锁库顺序被写反了

### 问题

设计 §6.2 规定锁库顺序：**失效 → 取消 → 卸载密钥**。
R5 我加了第一步（代次失效 + `close=True`），但代码实际是：

```python
status = await ctx.vault_service.lock(...)        # ← 先卸载密钥（VMK 置 None）
...
await ctx.step_coordinator.invalidate(..., close=True)   # ← 后关闸门
```

**后两步被我写反了。** 两次 `await` 之间存在一个窗口：
VMK 已经不在内存里，但闸门还开着 —— 此时一个 generation 恰好匹配的
授权戳仍然有效，那个窗口里被派发的 step 会**拿着一把已经不存在的钥匙被授权**，
最终以一个令人困惑的 provider 错误收场，而不是一次干净的拒绝。

顺带查明：`vault.lock()` 里的 `self._vmk = None` **本来就正确**，
所以我此前写的"锁库三步只做第一步"是错的 —— 第三步早就存在，
真正的问题是我把 2、3 的次序颠倒了。（Python 无法安全擦除不可变 `bytes`，
那是语言限制，不该绕。）

### 修法

把失效提到 `lock()` 之前。副作用是**故障即关闭（fail-closed）**：
若 `lock()` 随后抛错，闸门已经关上，下一次解锁必须是一个明确动作，
而不是一次失败调用的副产品。

### 为什么测试要断言"顺序"而不是"结果"

两种顺序跑完之后** vault 都是锁着的、闸门都是关着的** ——
只断言终态的测试抓不到这个 bug。所以测试记录**调用序列**。

**有效性反证**：把顺序改回错误版本重跑 →
`AssertionError: 顺序错了：['unload', 'invalidate']`，2 failed / 2 passed。
恢复后 4 passed。（备份 + md5 校验 + 恢复。）

---

## 第二部分：`autonomy.status` —— 让"她怎么从不自己做事"可回答

### 问题

自治开关与预算只存在于**启动时读一次的环境变量**里，
心跳把每次 tick 的结果吞掉。于是这个功能最常见的抱怨**无法回答**：
想知道她为什么不自己做事，只能去翻源码。

而 tick 明明有 **11 种**拒绝原因（`disabled` / `outside_allowed_hours` /
`vault_sealed` / `busy` / `pending_tools` / `consent_required` /
`no_candidate` / `arbiter_denied` / `project_not_active` /
`budget_exhausted` / `executed`），**一个都看不到**。

### 做法

`diagnose()` 报告**每一道闸门**的状态（不只是失败的那道），
并把 `blocked_by`（按评估顺序第一个未通过的）单独给出 ——
先修它之前的都是白修。`actionable` 只包含**用户能改的**原因：
`busy` 是关于最后一秒的事实，不是设置。

心跳把上次 tick 的 reason 记在 `ctx.autonomy_last_reason`（best-effort，
绝不因为记账失败而让 tick 失败）。`None` 表示"还没 tick 过"，
与"tick 了但拒绝了"是**两件事** —— 混为一谈会让人去追一个不存在的 bug。

### 一处我被代码纠正的假设

我最初写了一条测试断言"未配置 Provider 时 `available_kinds == []`"。
**它错了**：`memory_curation` 本来就默认注册，
所以零 Provider 的默认装配是**能干活**的，不是惰性的。

这条纠正比原断言更有价值 —— 它说明"配置正确"与"能工作"在默认状态下是一致的，
而 `no_executor` 是一个需要**特意构造**的状态（清空注册表）才成立的分支。
两条测试都改了：一条断言默认可用，一条断言清空后确实报 `no_executor`。

## [S4] Files

- `core/src/sora/ipc/server.py`：锁库顺序、`autonomy.status` 处理器、
  `CoreContext.autonomy_last_reason`；
- `core/src/sora/application/activity_autonomy.py`：`diagnose()`、
  `DECLINE_REASONS`、`ACTIONABLE_REASONS`；
- `core/src/sora/app.py`：心跳记录 tick reason；
- `core/src/sora/protocol/messages.py` + 生成物：`AUTONOMY_STATUS`；
- `tests/test_vault_lock_order.py`（新，4 条）、
  `tests/test_autonomy_diagnostic.py`（新，12 条）。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `test_vault_lock_order.py` | **4 passed**：**调用序列是 `['invalidate', 'unload']`**；封库后同代次戳也拒；**`lock()` 抛错时闸门仍关**（fail-closed）；**无关的失效不会重开闸门** |
| ↑ 有效性反证 | 顺序改回错误版本 → **2 failed**，`顺序错了：['unload', 'invalidate']`；恢复后 4 passed |
| `test_autonomy_diagnostic.py` | **12 passed**：**每道闸门都报告**（不只是失败那道）；**`blocked_by` 是评估顺序上第一个**；**零 Provider 默认其实能干活**（本地 curation 已注册）；**清空注册表后报 `no_executor`**；窗口外报 `outside_allowed_hours`；**"还没 tick"≠"被拒绝"**；**`busy` 不算可操作项而 `disabled` 算**；**理由词表与 tick 实际产出一致**（多出的只有 `no_executor`，且注明为何）；命令经真实 WebSocket 可达且带 policy + budget；**自治关闭时也能问**（最重要的时候能问）；未装配运行时回 `unavailable`；对每一 reason 都不抛异常 |
| 相关回归（锁库/抢占/自治/seq/deadline） | **50 passed** |
| `ruff` / `acceptance_smoke` / `doc_claims` | All checks passed / OK / OK |
| 全量 `uv run pytest -q` | **1669 tests / 0 failed / 12 skipped**（junit 精确统计）。锁库顺序修正后单独跑过一次：1657 / 0 failed |

## [S8] 两条审计的**负结果**（也是结果）

按上轮的方法挨个查了"我以为已经做了"的声明：

1. **`recover_interrupted` 有没有被真正调用？** 有 —— `app.py:213` 在启动时调用。
2. **它有没有被真实重启场景测过？** 有 —— `test_activity_step_lifecycle.py`
   用 `service_b`、`test_activity_step_runtime.py` 用 `fresh` 造了第二个实例。

两条都成立。**没有制造不存在的缺口**，也没有为"看起来严谨"而加测试。

## [S9] Limitations / not accepted

- **`autonomy.status` 是只读的诊断面**，**不含写入口**。
  开关与预算仍只能靠环境变量 + 重启（真正的 UI/设置页仍待做）。
- `available_kinds` 报告当前注册的**执行器**，不是"有无可用 Provider"；
  两者不同，且本片不合并（合并会需要第二份 Provider 状态）。
- 锁库**仍不取消远端请求**；`close=True` 拒绝的是结果与新派发。
- 顺序修正只在 **IPC 锁库路径**上；直接调用 `vault_service.lock()`
  的其他调用方不经过协调器（目前没有其他调用方）。
- B4 其余遗留：seq 不跨重启连续（有意）；补发按查询非订阅；
  自治开关无写入口；无 checkpoint；分享呈现层未做。
- 真模型、干净机、原生双窗、签名验收（F1/F2）未做；真 Provider 评测仍 SKIP。
