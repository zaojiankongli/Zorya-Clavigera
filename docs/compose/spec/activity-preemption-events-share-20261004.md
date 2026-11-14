# 自主一步收尾：前台抢占、事件推送与分享决策（2026-10-04）

一次性补齐 B4 剩下的三块语义。前两块各自成片，第三块是接线。
[R4](activity-autonomy-20261004.md) 的遗留清单里，这三条排在最前面。

---

## 第一部分：前台抢占与在途中断

见 [activity-preemption-20261004.md](activity-preemption-20261004.md)（独立切片记录）。

一句话：`StepCoordinator` 提升取消代次，授权戳携带代次，
派发前与提交前各查一次；被抢占的付费调用**不写入数据库但保留费用**，
项目**仍 active**，相位是 `interrupted` 而非 `failed`。

---

## 第二部分：`project.step.state` 事件推送

### 问题

R3 起 `project.step.state` 就只是命令的返回值。这对"用户点一下、等结果"是对的，
但 R4 之后最常见的一步是**心跳发起、没人等待**的——
回复给谁？**谁都不知道她做完了事。**

### 做法

`ActivityStepService.publish()` 在 attempt 到达终态时广播
`project.step.state`，经 `CoreContext.emit` 推到所有已认证窗口。
接线在 `CoreContext` 构造之后（`set_emitter`），因为广播器就是 ctx 自己。

三条边界都是刻意选的：

- **只广播终态。** 没人要求的一步不需要 `queued`/`dispatched` 噪音；
  有意义的时刻是"做完了"或"被叫停了"。失败也算终态，带 reason。
- **不是重放日志。** 载荷里带 `terminal: true`，**不带** seq/backfill 语义。
  错过的客户端用 `project.step.get` 重查。假装有重放会让客户端误以为自己
  什么都看到了。
- **监听器坏了不影响产物。** `publish` 吞掉异常；
  一步的真相不依赖谁的 socket 是健康的。

---

## 第三部分：C4 分享决策（B4.7）

### 问题

设计 B4.7：「每次主动动作保留简短理由/消耗/结果，但不必立即弹窗；
**完成后由既有 C4 决定何时分享，而非必然弹窗**。」

R4 之前这句话无法实现，因为**完成的东西根本不是一个候选**——
C4 的仲裁门只管候选，没有对象可管。

### 做法

成功的自主 step 结束后，`_propose_share()` 把它变成一个
`autonomy_step_completed` 候选，载荷带 step_id / project_id /
activity_kind / **artifact_id** / attempt_no，并保留 `source_evidence_id`。

关键区分：**创建候选 ≠ 呈现给用户。**
候选处于 `proposed`，只有 C4 的仲裁（免打扰、展示预算、过期）能把它推进注意力。
直接把结果写进对话流，等于每一步都打断一次——那正是 B4.7 点名要避免的。

同时它在执行面上是惰性的：`run_autonomous_step` 只执行
`project_next_step_stalled`，所以分享候选不会被当成工作再跑一遍。
失败的 step 不产生分享候选——**没东西可分享不是新闻**。

TTL 一天：用户离开一天回来还找得到，两周前的"她做完了"不算新闻。

---

## [S4] Files（本轮三部分合计）

- `core/src/sora/application/activity_execution.py`：`StepCoordinator`、
  `PHASE_FOR_REASON`、`AuthorityStamp.cancellation_generation`、
  `_stamp_permitted()`、`set_emitter()` / `publish()`、两处抢占检查；
- `core/src/sora/application/activity_autonomy.py`：`COMPLETED_STEP_KIND`、
  `_propose_share()`；
- `core/src/sora/runtime/runs.py`：`step_coordinator` 参数 + 用户回合失效；
- `core/src/sora/ipc/server.py`：`CoreContext.step_coordinator` + 锁定 `close=True`；
- `core/src/sora/app.py`：装配协调器与 emitter；
- `tests/test_activity_preemption.py`（新，11 条）、
  `tests/test_activity_step_events.py`（新，6 条）、
  `tests/test_activity_step_ipc.py`（新，5 条，走真实 WebSocket）、
  `tests/test_activity_autonomy.py`（扩到 17 条）。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `test_activity_preemption.py` | **11 passed**（详见抢占切片 §S7） |
| `test_activity_step_events.py` | **6 passed**：完成时广播到每个窗口（含 trigger=autonomous）；**只广播终态**（失败也广播并带 reason）；**监听器抛异常不影响产物**；重放不产生第二个产物；取消排队中的 step 也会广播；**未接广播器时静默且正常** |
| `test_activity_step_ipc.py` | **5 passed**：execute/get/cancel **经真实 WebSocket 可达**；retry 可达且带 reason code；**companion 步缺来源证据经 IPC 也被拒**（守卫无法被客户端绕过）；未装配运行时回 `unavailable` 而非崩溃；畸形载荷回 `invalid_request` |
| `test_activity_autonomy.py` | **17 passed**（新增：完成的工作成为候选且**处于 proposed 而非已呈现**、带 artifact_id 与来源、**下一轮不会执行它**；失败的工作不产生分享候选；"一步/tick"测试改为按 kind 计数） |
| B4 六组 + vault/对话/网关/生命线/生产者/仲裁/同意门回归 | **191 passed** |
| `acceptance_smoke.py`（自治关 / 开） | 两种状态均 **ACCEPT_SMOKE_OK** |
| `eval_shared_project_lifecycle.py` / `doc_claims.py` | **13/13 PASS** / **DOC_CLAIMS_OK** |
| `ruff check src ../tests scripts ../scripts` | All checks passed |
| 全量 `uv run pytest -q` | **1616 tests / 3 failed / 12 skipped**（junit 精确统计）。3 条失败仍是既有的 C1 评测问题（`expected 15 cases, parsed 8`） |

### 过程中被抓到的三处，其中一处是我早先的错误结论

1. **`CoreContext` 接受 `steps` 参数却从未 `self.steps = steps`。**
   于是 `project.step.*` 每一条命令都会抛 `AttributeError`——
   **而 R1 的验证里我写的是"三条 IPC 命令已接线"。那句话是错的。**

   为什么没被发现：所有 step 测试都直接调 service，而"枚举里有这个值"
   加"handler 分支存在"从外面看都像接线好了。是本轮给 Vault 锁定加
   `ctx.step_coordinator` 引用时触发了同一处缺赋值，被
   `test_vault_lock_service::test_ws_vault_status_unlock_lock_flow` 抓到。
   **一个新增引用暴露了一个既有的空洞。**

   修复：补 `self.steps` 与 `self.step_coordinator` 赋值，
   并新增 `test_activity_step_ipc.py` 走**真实 WebSocket 通道**，
   把"不可达的命令不算接线"固定住。

   **教训：声称"已接线"必须有走真实传输的测试，否则那只是看起来像接线。**

2. **"派发前被拦"这条性质，第一版测试是假的**（详见抢占切片 §S7）。
3. **"一步/tick"测试因分享候选而失败**（`assert 3 == 2`）。
   这不是回归而是新增行为：完成的工作现在也是候选。改为按 kind 计数，
   并单独写了一条测试说明分享候选**不算待执行的工作**——
   断言"总数"会把两个语义不同的东西混在一起。

## [S8] Limitations / not accepted

- **抢占不取消网络请求**，只拒绝结果（设计有意如此，但一次被抢占的调用
  仍会跑完并计费）。
- **事件不是重放日志**：无 seq 连续性、无断线补发。客户端需重查。
- **分享候选只到"被 C4 仲裁"为止**：真正决定"什么时候说、说多少"的
  呈现层（UI）未做；本片保证的是"不必弹窗"。
- **锁库三步只做第一步**（失效）；取消与卸载密钥属 Vault 层。
- **不宣称有 checkpoint**：被抢占的生成结果全丢。
- 自治开关与预算**仍无 UI 暴露**（环境变量，启动级决定）。
- 真模型、干净机、原生双窗、签名照旧未验收。C1 评测的
  `expected 15 cases, parsed 8` 仍是接手前既有问题。
