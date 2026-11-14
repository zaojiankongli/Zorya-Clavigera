# 自主一步 R5：前台抢占与在途中断（2026-10-04）

补齐 [R3](activity-step-lifecycle-20261003.md) 与
[R4](activity-autonomy-20261004.md) 都明确列为遗留的那一条：
**design §6.2 / B4.3 的"用户回合优先于自主任务"此前只做到"忙时��发起"，
没有做到"已在跑的被中断"。**

## [S1] Problem

R4 之后的状态是：心跳在用户发言时**不开始**新的自主工作。但已经派发出去的
step 仍在跑，它会写出一个产物、推进一次 revision——**而用户此刻正在说话**。

危险不在于浪费一次请求，而在于**那次产出会在用户眼前凭空出现**：
她刚说完一句话，系统就替她把一段文字落进她的小说里，而用户完全不知情。
这与"免打扰"（C4）和"未投递不遗忘"是同一条边界的两端。

设计已经给了答案，只是还没接线：

- §4.3 授权戳要含 **cancellation_generation**（本次运行取消/抢占代次）；
- §6.2 **失效先于取消、取消先于卸载密钥**，且"不能持 gate 等待网络取消完成；
  取消是尽力的，结果提交防线必须独立有效"；
- §5 触发表：前台用户发言抢占 → attempt 记 **interrupted**、记录 user_turn、
  项目 **仍 active**、已派发费用不返还。

## [S2] Design

### StepCoordinator：只管顺序，不管别的

新增 `StepCoordinator`（在 `activity_execution.py` 内，紧邻授权戳）：

```python
generation      # 抢占代次
closing         # 锁库闸门
invalidate(reason, close=False)   # 提升代次
permits(stamp) -> bool           # stamp 是否仍然有效
gate() -> asyncio.Lock           # 短临界区
```

它**不持有任何人格状态**，不是第二个事实源。设计上刻意保持笨：
只做两件事——发一个短临界区让"读代次再派发"与"提升代次"互斥，
以及提供一个比较函数。

**关键取舍：它不取消网络调用。**
取消一个已经发出去的 HTTP 请求既不可靠（provider 可能已计费）也不是重点；
重点是**结果不许落地**。所以"取消"只是提升代次，
防线在提交路径上重新读代次——这正是 §6.2 那句"取消是尽力的，
结果提交防线必须独立有效"的落地方式。

### 所有能撤回权限的入口都走同一个协调器

| 入口 | 接线 | 效果 |
| --- | --- | --- |
| 用户回合开始 | `runs.py` `_send`（与既有 `preempt_pending` 并列） | `invalidate("user_turn")` |
| Vault 锁定 | IPC `VAULT_LOCK` | `invalidate("vault_lock", close=True)` |
| 同意撤销 | 已有同意 id 比对（0032/INV-03） | 无需新增代次 |

同意撤销**没有**走代次：它已经有更强的机制——提交前重读账本最新行 id，
撤权再重授会产生新 id（R1 已测）。再加一层代次是重复的门。

`close=True` 与单纯提升代次的区别：锁库时代次可能恰好匹配，
但密钥正在消失，所以 `closing` 让**任何** stamp 都不过关。

### 两处检查

1. **派发前**（`_run_attempt` 里，预算预留之后、dispatched 转换之前）：
   代次已动 → `foreground_preempted` 且**释放预算**（没派发就没花费）。
2. **提交前**（`_commit_success` 的事务内、写入产物之前）：
   代次已动 → `foreground_preempted`，预算转 **unknown**（可能已计费）。

派发前那处的价值是"她根本没开始"而不是"她开始了再扔掉"——
后者已经付过钱了。

### 相位语义修正

新增 `PHASE_FOR_REASON`，把 reason code 映射到终态相位：

```text
cancelled          → cancelled
foreground_preempted → interrupted
privacy_locked     → cancelled
consent_required   → cancelled
（其余）            → failed
```

`interrupted` 与 `failed` 的区别是**承诺不同**：
前者是"可能已经付过钱，但它没有成为事实"，后者是"它没做成功"。
把被抢占的付费调用显示成 failed，会让它看起来像 bug。

> 这条映射**改了 R1 的一条断言**：撤权竞争原本断言 `failed`，
> 现按设计 §5 改为 `cancelled`（用户说停 ≠ 没做成功）。已在测试里注明原因。

## [S3] Scope / Out of Scope

**做**：StepCoordinator、cancel 代次进授权戳、派发前/提交前两处检查、
相位映射、runs.py 与 Vault 锁定的接线、11 条测试。

**不做**：真正的网络取消（asyncio task cancellation）——设计上明确它不可靠；
Checkpoint 部分成果（设计写"可保存安全的本地检查点"，可选）；
锁库时卸载密钥的顺序（§6.2 的最后一步，Vault 层未做）；
UI 展示抢占原因。

## [S4] Files

- `core/src/sora/application/activity_execution.py`：`StepCoordinator`、
  `PHASE_FOR_REASON`、`AuthorityStamp.cancellation_generation`、
  `_stamp_permitted()`、两处检查、`_fail_in_conn` 改用相位映射；
- `core/src/sora/runtime/runs.py`：`step_coordinator` 构造参数 + 用户回合失效；
- `core/src/sora/ipc/server.py`：`CoreContext.step_coordinator` + 锁定时 `close=True`；
- `core/src/sora/app.py`：装配同一个协调器实例给 step service 与 RunController；
- `tests/test_activity_preemption.py`（新，11 条）。

## [S5] Evaluation dataset and gates

无新增 eval 数据集。判定全在单测：本片要证明的是"没写入数据库 + 没退款 + 仍可续"。

## [S6] Performance evidence

未做独立性能测量。协调器是进程内计数器，比较是 O(1)；
抢占本身不写库——只有下一次尝试的终态写一行。
**未做 50000 行规模审查**——本片不改保留策略，不触发该门槛。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `uv run pytest -c pytest.ini ../tests/test_activity_preemption.py` | **11 passed**：代次随授权戳往返；**旧戳（无该字段）永不视为有效**（默认 -1）；**封库对同代次戳也拒**；提升代次使早先的戳失效且 `closing=False`；**被抢占的付费调用不写入数据库且相位为 interrupted**；**被抢占的调用保留费用且记账为 unknown**；**派发前被拦则不调用执行器且预算归零**；**被抢占的 step 仍可重试成功**（代次不是毒药）；**一次抢占不影响其他 step**；无协调器时同意门仍然生效 |
| B4 六组 + 对话/生命线/生产者回归 | **99 passed** |
| `SORA_DATA_ROOT=<隔离> uv run python scripts/acceptance_smoke.py`（自治关 / 开） | 两种状态均 **ACCEPT_SMOKE_OK** |
| `uv run python scripts/eval_shared_project_lifecycle.py` | **13/13 PASS** |
| `uv run python scripts/doc_claims.py` | **DOC_CLAIMS_OK** |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| 全量 `uv run pytest -q` | 见下方补记 |

### 两条被自己的测试抓出来的东西

1. **"派发前被拦"这条性质，第一版测试是假的。** 我原本在 `execute()` 之前
   提升代次，然后期望 step 被拦——但那时代次已经是最新的，step 合法受理并
   成功。真实窗口是"受理与派发之间"，而 `execute` 把这两步连着做。
   改法是显式造一个"已受理未派发"的 attempt（走服务自己的
   `_capture_authority`，保证戳带真实代次），再提升代次，然后驱动派发。
   **教训：写不出确定性的测试，通常说明这条性质没被真正验证过。**
2. **无协调器时同意门的表现与我预期不同**：撤权后 `execute` 直接抛
   `StepError`，而不是返回一个 cancelled 快照——因为撤权在**受理时**就拦下了。
   这是对的（更早拒绝更省事），测试改成断言 `StepError`。

## [S8] Limitations / not accepted

- **不宣称实现了"取消"**：只拒绝结果，没有中断网络请求。
  设计明确这是有意的（取消尽力，提交防线独立），但意味着一次被抢占的调用
  仍会跑完并计费。
- **不宣称锁库顺序已完整**：§6.2 的"失效 → 取消 → 卸载密钥"三步里，
  本片做了第一步（失效），后两步属于 Vault 层，未做。
- **不宣称有 checkpoint**：被抢占的生成结果全丢。对 story 而言这意味着
  已生成的部分文本不保留；设计写的是"可保存"，属可选。
- **不宣称 UI 可见**：抢占原因在库里，不在界面上。
- 代次是**进程内**的：跨重启由 `runtime_instance_id` 兜底（不同进程无法复用旧戳）。
- 事件推送、C4 分享决策、UI 暴露自治开关仍待做（见 R3/R4 的遗留清单）。
- 真模型、干净机、原生双窗、签名照旧未验收。C1 评测的
  `expected 15 cases, parsed 8` 仍是接手前既有问题。
