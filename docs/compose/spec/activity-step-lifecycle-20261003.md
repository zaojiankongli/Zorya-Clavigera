# 自主一步 R3：重试、启动恢复与并发归属（2026-10-03）

接[单步执行设计](companion-step-runtime-design-20260929.md) §12 的 **R3** 子切片：
「撤权/锁定/重启/前台抢占屏障测试与投影收敛」。
承接 [R1](activity-step-runtime-20261003.md)（幂等与原子提交）与
[R2](activity-model-budget-20261003.md)（受限端口与原子预算）。

**本片交付的是"同一个 step 只能被一个执行者拥有"这条产权线。**
R1/R2 让一步做得成、做得起；R3 让两个想抢它的人里只有一个能成。

## [S1] Problem

R1 遗留一个真实缺口：**失败的 step 无法重来**。
`recover_interrupted()` 从 R1 起就写好了，但从未在 `app.py` 里调用过——
一条不会运行的恢复代码等于没有恢复代码，重启后所有在途 attempt 永远停在那里。

同时 R1 的 `cancel()` 只有单向语义：取消之后这个 step 就成了孤儿。
用户会合理地期待"刚才那步重试一次"，而设计 §9 要求 `project.step.retry`
带 `expected_attempt_id` 校验——**不是为了刁难调用方，而是因为没有它，
两个客户端各开一个 attempt、同一份工作被计费两次。**

## [S2] Design

### 启动即对账（`app.py`）

```python
recovered_steps = await steps.recover_interrupted()
```

放在模型执行器注册之后、任何客户端或心跳能观察之前。分类两种：

- `queued` → `cancelled` 并**释放预算**：从未派发，预留确实可退；
- `dispatched`/`running` → `interrupted` 且**预算转 unknown**：
  可能已计费，唯一安全读法是继续占用。

**只分类，不恢复。** "恢复"意味着重发一个结果无人知晓的请求。

### retry 的三条规则

`ActivityStepService.retry(project_id, step_id, *, expected_attempt_id, retry_key)`：

1. **只有 failed/interrupted 可重试。** 已成功 → 返回已提交回执（RT-02，
   不是重新执行）；**cancelled 永不复活**——用户说了停，新授权不能撤销这个决定。
2. **输入冻结。** 重试沿用 step 行里已存的 `input_refs_json` 与
   `expected_project_revision`。要改输入就是新 step、新成本，不是重试。
   测试用 `evidence-1` 是否仍在库里钉住这一点。
3. **必须指名所见的 attempt。** `expected_attempt_id` 与库里的最新 attempt
   不符 → `stale_attempt`（retryable）。这让并发重试里**后到的那一个必然失败**，
   而不是一个开新 attempt、一个开旧 attempt。

`retry_key` 写进新 attempt 的 `reason_code`（`retry:<key>`），
重放同一个 key 会找到它并返回，不会再开一个 attempt。

### 谁拥有"并发正确"这个属性

不靠进程内锁，**靠数据库**：0032 的 partial unique index
（`WHERE phase IN (queued,reserved,dispatched,running)`）保证一个 step 至多一个
在途 attempt。测试用 `asyncio.gather` 并发两个 retry 打到同一个 attempt 上，
断言 attempt 数从 1 变成 2（不是 3）且只写出一个版本。

## [S3] Scope / Out of Scope

**做**：`project.step.retry`（服务 + IPC + 协议）、启动对账接线、
并发归属测试（10 条）。

**不做**：前台抢占接线（`runs.has_active_run` 与 step 派发的协调器顺序，
见 design §6.2，仍属 R3 未完成部分）、`project.step.state` **事件推送**
（当前仍是请求/响应式快照）、UI、锁库期间的投影清理。
`recover_interrupted()` 仍未处理"锁库导致状态无法落盘"的场景。

## [S4] Files

- `core/src/sora/application/activity_execution.py`：`retry()`；
- `core/src/sora/app.py`：启动对账接线 + 日志；
- `core/src/sora/protocol/messages.py`：`project.step.retry`；
- `core/src/sora/ipc/server.py`：retry handler；
- `packages/protocol/src/envelope.ts` + `schemas/` + `fixtures/`：已重生成；
- `tests/test_activity_step_lifecycle.py`（新，10 条）。

## [S5] Evaluation dataset and gates

无新增 eval 数据集。本片判定全在单测。

## [S6] Performance evidence

未做独立性能测量。`retry()` 是固定语句数（1 次 step 读 + 1 次 attempt 读 +
1 次 replay 读 + 1 插入），与历史长度无关；重放查询走
`UNIQUE(step_id, attempt_no)` 与 `ux_activity_attempts_live` 索引。
**并发用例未在真实规模数据库上压测**——仓库要求竞态测试用可控屏障而不是
靠 sleep 撞运气，本片用的是真实事务 + `asyncio.gather`；
若后续把 retry 暴露给 UI，需补 50000 行规模的保留审查。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `uv run pytest -c pytest.ini ../tests/test_activity_step_lifecycle.py` | **10 passed**：失败步可重试为**恰好一个**成功（attempt_no 1→2，版本数 1）；**重放 retry_key 不开第二个 attempt** 且回执相同；指名过期 attempt 被拒（`stale_attempt`, retryable）；**并发两个 retry 只开一个 attempt、只写一个版本**；**cancelled 不可复活**；**重试后输入来源仍为原 evidence-1**；启动对账把 dispatched 判 interrupted 且**不补写作品**；queued 在重启后释放并**零产物**；失败步**跨进程仍可重试**成功；已成功步的重试**不重新执行**（执行次数不变） |
| B4 全部四组（R1+R2+R3+受控调用）连跑 **8 次** | **每次 52 passed**，无 flaky |
| `uv run pytest -c pytest.ini`（模型/对话/网关/项目/生命线邻近回归） | **126 passed**（R2 时）→ R3 后全量见下 |
| `SORA_DATA_ROOT=<隔离目录> uv run python scripts/acceptance_smoke.py` | **ACCEPT_SMOKE_OK**（启动对账接线后 Core 仍正常起） |
| `uv run python scripts/eval_shared_project_lifecycle.py` | **13/13 PASS**（未回退） |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| 全量 `uv run pytest -q` | **1577 tests / 3 failed / 12 skipped**（junit 精确统计）。3 条失败仍是既有的 C1 评测问题（`c1-memory-retrieval-quality: expected 15 cases, parsed 8`），R1 已用 `git stash` 对照证明与本系列改动无关 |

### 一条被 8 次连跑抓出来的错误断言（记下来，因为它是本片唯一的"代码没错、测试错了"）

并发用例我最初断言"恰好一个调用方拿到 succeeded"。单跑通过、组跑偶发失败——
正是仓库 AGENTS.md 警告过的 flaky 形态。查下来**代码行为是对的**：
retry 若在提交之后才到达，按 RT-02 **应该**返回已提交回执，
所以两个调用方看到 `succeeded` 是正确行为，而它们拿到的是**同一个 artifact_id**、
库里**只有一个版本**。

真正的不变量是"一个已提交产物 + 一个版本"，不是"一个调用方得到回答"。
断言写错会让正确的实现看起来 flaky——这比 flaky 本身更坏，因为它会诱导
下一个人去"修"本来正确的代码。已改为断言真实不变量，并连跑 8 次确认稳定。

## [S8] Limitations / not accepted

- **仍不宣称"她在自己做事"**：心跳仍只跑 B3 生产器，没有任何调度发起 step。
- **不宣称前台抢占已闭合**：design §6.2 要求"锁定/撤权优先于用户回合，
  用户回合优先于自主任务"。本片只做了"预算预留先于派发"与"启动即对账"，
  **`runs.has_active_run` 与 step 派发的排队顺序仍未接线**——后台生成与前台
  发言争用模型的场景尚未处理。
- **不宣称投影已收敛**：`project.step.state` 仍是请求/响应快照，
  **不是事件推送**。丢事件后靠 get 重查的语义是成立的，但 seq/重连契约未做。
- **锁库期间的中断分类未处理**：若锁库导致 attempt 状态无法落盘，
  下次解锁需要按旧 runtime session 恢复为 interrupted——本片未覆盖。
- **不宣称 exactly-once**：本地最多一次成功可验证；远端计费最多一次
  **不能**由客户端保证。
- 真模型、干净机、原生双窗、签名照旧未验收。C1 记忆检索评测的
  `expected 15 cases, parsed 8` 仍是接手前既有问题。
