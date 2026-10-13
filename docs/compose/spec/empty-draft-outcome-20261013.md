---
feature: empty-draft-outcome
status: implemented
updated: 2026-10-13
implementation-baseline: 59b7c34
implementation-state: verified
---

# 空草稿不是故障：`virtual` 缺的不是 kind，是一个诚实的终局

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §6](../../spec/goals-life-v1.md) 的 `virtual`、
[§12](../../spec/goals-life-v1.md) 的结果分类、[§17](../../spec/goals-life-v1.md)
第五条。

## 1. 本片原本要找的东西

上一片把 §6 的 `shared` 做完，只剩 `virtual` 未返回，注释写的是
「没有对应的 activity kind」。本片照这个思路去实现 `virtual`，
**查出的是另一个问题**，而且它比「少一个 kind」更值得修。

## 2. 探针读数：一件正确的事现在长成一桩故障

§6 说 `virtual` 是「休息、发呆等叙事状态，**不声称外部成果**」。
要让它成为可能，必须先回答：**一个什么都不产出的步，账上怎么写？**

`activity_execution.py` 的现值（:1316-1320）：

```python
if not draft or not draft.strip():
    # An empty answer is still a request that was sent and paid for.
    if self._budget is not None:
        await self._budget.mark_unknown(attempt_id=attempt_id)
    return await self._fail(attempt_id, step_id, "provider_failed", "empty draft")
```

**空草稿 → `provider_failed`。** 也就是说：

- 「她休息了一会儿，什么都没产出」与「模型返回了空」在账上**完全相同**；
- 前者是**正确行为**（§6 明说不声称外部成果），后者是**真故障**；
- §12 的分类因此必然把两者都读成 `no_meaningful_progress`——
  这正是我自己的 §12 片里写下的纪律所要防的事：
  **「不知道」与「没产出」不能是同一个断言**。

顺带一个事实核查：`life_recent` 只读 `pa.author='companion'` 且必须有
产物行，所以 `virtual` 步**天然不会**被当成「她最近完成的事」——
那一半是对的，不需要额外加固。

## 3. 契约

### 3.1 空草稿与「执行器声明无产物」分开

两步走，先做第一步（本片），第二步留接口：

- **本片**：空草稿仍记为终局，但 reason 从 `provider_failed` 改为
  `empty_draft`，phase 仍为 `failed`。
  **不改 phase**（在途 partial unique index 依赖这组值，本会话已两次
  撞到这条），只把 reason 说准。
- **接口**：`ActivityStepExecutor` 增加可选的 `produces_nothing() -> bool`，
  默认 `False`。返回 `True` 的执行器，其空草稿记 reason
  `no_output_expected`，phase 为 `cancelled`（**「未尝试产出」**，
  与 `privacy_locked` 同一族，见下）。

### 3.2 新 reason 进闭集与 §12 判读

`STEP_REASONS` 加 `empty_draft` 与 `no_output_expected`；
`activity_outcome.py` 的判据相应更新：

- `empty_draft` → **仍是** `no_meaningful_progress`（真故障：
  模型被调用却没给东西）；
- `no_output_expected` → **`blocked`**? 不，**更该是**
  `no_meaningful_progress` 的一个**新子类**？——§12 的七项闭集是契约，
  **本片不新增第七之外的类别**。所以：
  `no_output_expected` 归 `blocked`（外部约束族），并在
  `classify_attempt` 的返回里加一个 `expected_no_output: bool`，
  让读者能区分「被挡住」与「本来就没打算产出」。

**这一条是本片最容易被做错的地方**：把 `no_output_expected` 塞进
`no_meaningful_progress` 看起来最省事，但它会让「她休息了」读成
「她没进展」——而休息**就是**没进展，区别在于**这不是故障**。
`blocked` + `expected_no_output` 是当前闭集下最诚实的表达。

### 3.3 不做

- **不实现 `virtual` kind 本身**：那是另一种活动形态（休息活动），
  需要产品与 schema 决定。本片只把「什么都不产出」这件事的账做对，
  **不假装 `virtual` 已可用**。
- 不改 phase 值域。
- 不加列、不加迁移。
- 不动预算记账语义（`mark_unknown` 保留：钱确实花了）。

## 4. 验证计划（预注册数字）

1. `tests/test_empty_draft_outcome.py`：
   - **核心回归**：空草稿的 reason 是 `empty_draft` 而非
     `provider_failed`（真故障不该被说成别的东西）；
   - 声明 `produces_nothing()` 的执行器，空草稿记
     `no_output_expected`，phase `cancelled`；
   - **非空草稿完全不受影响**（reason 仍是 `completed`）；
   - `empty_draft` 与 `no_output_expected` 都在 `STEP_REASONS`；
   - §12 判读：`empty_draft` → `no_meaningful_progress`；
     `no_output_expected` → `blocked` 且 `expected_no_output is True`；
   - **`blocked` 的其余成员 `expected_no_output is False`**（新字段
     没有把所有 blocked 都染上）；
   - 预算仍是 `mark_unknown`（钱花了就是花了）。
2. **负对照**：把 reason 改回 `provider_failed` → 核心回归转红。
3. 既有回归：`test_activity_step_runtime`、`test_activity_outcome`、
   `test_reading_progress`、`test_retry_adaptation`、
   `test_activity_budget`、`test_architecture_layers`、`test_ipc_dispatch`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 43）→ `perf_all.py`（**完整 25 步**）。

## 5. 风险

- **`phase='cancelled'` 会被读成「用户取消了」**：这是闭集的限制
   （没有 `no_output` 这个相）。缓解：reason 与
   `expected_no_output` 都下发，UI 可据此区分；且**真正需要区分时
   应该加相而不是加 reason**——这一条写进 docstring，留给下一片。
- **改了 reason 可能碰到依赖它的用例**：`grep empty draft` 先查一遍。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 两个新 reason | `STEP_REASONS` 加 `empty_draft` / `no_output_expected` |
| 声明钩子 | `ActivityStepExecutor.produces_nothing()` + 两个实现类各自显式声明 |
| 相映射 | `PHASE_FOR_REASON["no_output_expected"] = "cancelled"` |
| §12 判读 | `BLOCKED_REASONS` 加 `no_output_expected`；返回 `expected_no_output` |
| 测试 | `tests/test_empty_draft_outcome.py`（9） |

### 6.2 三处实现时的判断

1. **`produces_nothing` 必须显式声明在两个类上，不能只写在 Protocol 里**。
   第一版只给了 Protocol 一个默认体，`test_the_default_path_is_unchanged`
   当场 `AttributeError`——**Protocol 的默认只对继承它的实现生效，
   而这两个类都不继承**。我原本用 `getattr(..., None)` 兜住了它，
   但那等于把默认值藏在调用点；真正的默认应该在被调用的对象上。
2. **`empty_draft` 不进 `BLOCKED_REASONS`**。这是本片最容易做错的一处：
   把两个新 reason 都塞进 blocked 最省事，但那样「模型返回了空」会读成
   「运气不好被挡住」，而它是**真故障**。
3. **不改 phase 值域**：`no_output_expected` 映到 `cancelled`（「什么都不欠」），
   与 `privacy_locked` / `no_material` 同一族。本会话已两次撞到
   「schema CHECK + 在途 partial unique index 依赖这组取值」，
   第三次不重犯。**代价写进注释**：`cancelled` 会被读成「用户取消了」，
   真要区分时应该**加相而不是加更长的 reason**。

### 6.3 Verification

- `tests/test_empty_draft_outcome.py` **9 passed**：
  **核心回归**——空草稿的 reason 是 `empty_draft` 而非 `provider_failed`；
  声明 `produces_nothing()` 的执行器空草稿记 `no_output_expected`、
  phase `cancelled`；**声明了却真的产出东西时仍然成功**（声明不是丢弃
  内容的许可）；默认路径不变（两个实现类都显式返回 `False`）；
  两个 reason 都在闭集内；**只有 `no_output_expected` 是 block**
  （`empty_draft` 与 `provider_failed` 都不是）；§12 判读把两者分开
  （`blocked` + `expected_no_output=True` / `no_meaningful_progress` +
  `False`）；**新字段不会染上其他 block**（用 `no_material` 做对照，
  且那个用例里的模型**必须不被调用**——拒绝发生在调用之前）。
- 定向 **104 passed**：上表 + `test_activity_step_runtime`、
  `test_activity_outcome`、`test_reading_progress`、`test_retry_adaptation`、
  `test_activity_budget`、`test_activity_step_events`、
  `test_activity_deadline`、`test_architecture_layers`、`test_ipc_dispatch`。
- **既有断言零回归**：`grep provider_failed tests/` 的 8 处**全部测的是
  「执行器抛异常」而非「空草稿」**——我先逐处核对过才改，没有为了绿灯
  去改别人的断言。
- **负对照**：把 reason 改回 `provider_failed` → **核心回归转红**。
- 全量 pytest **2274 passed / 10 skipped / 3 xfailed**（819s），零失败。

### 6.4 未做（明确不冒充）

- **`virtual` kind 本身仍未实现**：本片只把「什么都不产出」的账做对，
  **不假装 `virtual` 已可用**。它需要一种休息活动形态，属另一片。
- **`phase='cancelled'` 与「用户取消」不可区分**：闭集所限，
  已在注释与本节记录；真要区分应加相。
- 不改 phase 值域、不加列、不加迁移。
- 未测真实 Provider 下的空返回（F1）。

### 6.5 末道门

- 全量 pytest **2274 passed / 10 skipped / 3 xfailed**（819s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **43**，本片不建表）。
- `perf_all.py`（**完整 25 步**）**PERF_ALL_OK**。
- 协议未改动，故无需重生成。