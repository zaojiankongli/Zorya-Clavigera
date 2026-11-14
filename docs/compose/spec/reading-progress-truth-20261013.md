---
feature: reading-progress-truth
status: implemented
updated: 2026-10-13
implementation-baseline: 1f009b1
implementation-state: verified-full-suite
---

# §17 第一条：让「读完了」与「写完了」在账上不是同一件事

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life-v1 §17](../../spec/goals-life-v1.md) 第 1 条验收 +
[§9](../../spec/goals-life-v1.md) 「没有材料、模型或工具时，她可以暂停，
而不是编造『已经读完』」。

precedent：生活轴四片 Needs(§2)/Agenda(§7)/Energy(§8)/Outcome(§12) 已落。

## 1. 先跑一次审计，别先写设计

§17 五条验收逐条查过，四条已有覆盖（`waiting`/暂停恢复见
`test_shared_project_lifecycle.py`，低 connection 见 needs 片，自主一步见
`test_activity_autonomy.py`）。第一条**没有任何测试**，
`grep READING_KIND tests/` 零命中。于是动代码前先跑了一次探针，
用**真执行器**分别跑 `reading` 与 `story` 两种步，比对账上留下什么。

读数（`reading` vs `story`）：

| | reading | story |
|---|---|---|
| phase | succeeded | succeeded |
| artifact kind | `note` | `note` |
| content | 模型产物 | 模型产物 |
| §12 outcome | `artifact_created` | `artifact_created` |

**两条记录逐字相同。** 账上无法区分「她整理了一份材料」和「她写了一段
故事」——`activity_kind` 停在 step 行，**没有流进产物**。

## 2. 缺陷的确切位置

`_commit_success` 把 artifact kind **写死**：

```python
_actor, _status, artifact_kind = validate_contribution(
    ..., kind="note", registry=self._registry)   # activity_execution.py:1371
```

`validate_contribution` 因此每次都返回 `note`，
`kind: artifact_kind.id`（:1527/:1549）忠实地把这个常量写进两张表。
`DEFAULT_PROJECT_ARTIFACT_REGISTRY` 里的 `story`/`outline`/`decision`
三个 kind **在自动步这条路上永远用不到**。

后果正是 §17 第一条禁止的那件事：系统没有能力表达「这次没有读任何材料」，
于是「读完一章」与「随手记一笔」在账上等价。§9 要求的是**没有材料时可以
暂停**，而当前实现连「暂停」和「完成」都分不出来。

## 3. 契约

### 3.1 activity kind → artifact kind 映射（显式、有向、可审计）

新增 `application/activity_kinds.py`：

```python
ARTIFACT_KIND_FOR_ACTIVITY: dict[str, str] = {
    "reading": "note",
    "story": "story",
    "memory_curation": "note",
}
```

- **显式白名单**，不是 `getattr`/前缀推断：新增 activity kind 时若不登记，
  `_commit_success` 抛 `StepError("invalid_request", ...)`——**fail-closed**，
  一个没登记的 kind 不会静默落成 `note`。
- `reading → note` 是**有意**的：一份材料理解确实是一种笔记。关键不在于
  换个标签，而在于 **`reading` 与 `story` 不再相同**。

### 3.2 「读完」需要材料

§17 第一条的真正内核是**不能凭空增加阅读进度**。本片加一道
**材料存在性检查**：`reading` 步在 `_material_for` 交出空材料时，
**不执行**，步以 `blocked` 收尾（reason 走既有 reason 集），**不写产物**。

- `_material_for` 目前在空项目时返回「（这个项目还没有内容）」这种
  **占位文本**（:210）——把占位文本喂给模型，模型就会对着空气写读后感。
  这就是「编造『已经读完』」的实际发生路径。
- 修法：**空材料即无可读**，返回 `None` 而不是占位字符串。

### 3.3 不做

- 不改 `phase` 语义、不动事务不变量（沿用 §12 片的结论）。
- 不接 §12 下游消费。
- 不新增表、不加迁移（`kind` 列已由 `_ensure_column` 既有路径存在）。
- 不让 Activity 宣布人格成长（§12 原话）。

## 4. 验证计划（预注册数字）

1. `tests/test_reading_progress.py`：
   - **核心回归**：`reading` 与 `story` 两步的产物 kind **不再相同**；
   - 产物 kind **逐字等于**映射表登记的值（不是「不再是 note」这种弱断言）；
   - 未登记的 activity kind **fail-closed**（抛错，不静默落 note）；
   - **空材料 reading 步不写产物**，步终局非 succeeded；
   - 有材料 reading 步正常成功；
   - `memory_curation`（本地执行器）kind 不回归。
2. 既有回归：`test_activity_step_runtime`、`test_activity_step_lifecycle`、
   `test_activity_step_ipc`、`test_shared_project_lifecycle`、
   `test_architecture_layers`、`test_ipc_dispatch`、`test_ddl_single_source`、
   `test_adr_tables`。
3. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移计数仍 42）→ `generate_protocol.py` 零漂移 → `perf_all.py --quick`。

## 5. 风险

- **改动 `_material_for` 的返回值会影响 story 步**：story 也用它取上下文。
  因此改为「返回 `None` 仅当**调用方按 kind 决定是否可空**」，story 保持
  现有行为（空项目也给占位文本），只有 reading 把空材料当阻断。
  **这条不写清楚就会把 story 一起改坏**——测试要同时固定两边。
- **fail-closed 可能挡住新 kind**：这是有意的（§3.1），但注册表必须
  好找，否则下一个开发者会以为系统坏了。写进 docstring 与 spec。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| activity→产物 kind 映射 | `core/src/sora/application/activity_kinds.py`（新文件） |
| 提交期查表（替掉写死的 `"note"`） | `activity_execution.py::_commit_success` |
| 空材料拒绝 | `activity_model_step.py::NoMaterialToWorkOn` + `_material_for` 返回 `None` |
| reason 词表 | `STEP_REASONS` 加 `no_material`；`PHASE_FOR_REASON` 映到 `cancelled` |
| §12 判读 | `activity_outcome.py::BLOCKED_REASONS` 加 `no_material` |
| 测试 | `tests/test_reading_progress.py`（11） |

### 6.2 三处预案之外的判断

1. **`blocked` 不是合法 phase，被当场拦下**：我第一版把 `no_material` 映成
   `blocked`（想让它在 §12 读成 blocked）。写完才查 schema：`phase` 有
   `CHECK (phase IN (...))`，合法值里**没有** `blocked`，且
   `ux_activity_attempts_live` 的 partial unique index 依赖这组精确取值。
   改映 `cancelled`——它和 `privacy_locked` 一样是**「未尝试」**的承诺，
   没有可重试的东西也没有要结算的账。「blocked」这个词属于 §12 的
   **结果**词汇表，不属于 phase。**门禁（schema CHECK）又一次比我的直觉准。**
2. **空材料拒绝必须发生在调用之前**：`NoMaterialToWorkOn` 在 `run()` 的
   `self._model.stream(...)` **之前**抛出。测试因此可以断言
   `model.calls == 0`——既不花钱，也不可能留下一个后人当成「她读过」的
   产物。若放到调用后，就变成「读了空气并留下读后感」，正是 §17 要禁的。
3. **story 不受牵连，且这一点单独固定**：`_material_for` 改成返回
   `None`，但只有 reading 把它当阻断；story 仍拿占位文本从空白起笔。
   有一条用例专门断言 story 能在空项目上成功——没有它，一次「顺手收紧」
   就会静悄悄地砍掉「她能从零写起」这个真实能力。

### 6.3 负对照（改了门才知道门真的在守）

从 `ARTIFACT_KIND_FOR_ACTIVITY` 删掉 `"story": "story"` 一行后
**3 条用例转红**（`test_every_model_kind_has_a_declared_artifact_kind`、
`..._reading_step_and_a_story_step_are_no_longer_the_same_row`、
`..._story_step_may_still_open_from_an_empty_project`），移除后恢复。
这三条因此是真的在固定映射表，不是在复述实现。

### 6.4 Verification

- `tests/test_reading_progress.py` **11 passed**：
  两个 model kind 都有登记；未登记 kind **抛错而非兜底**；
  **核心回归**——reading 与 story 的产物 kind **逐字等于各自声明值**
  且互不相同（不是「不再是 note」这种弱断言，两者一起变成第三个值也过不了）；
  空项目 reading 步 **不成功、无产物、模型调用次数为 0**、
  `reason_code == "no_material"`、artifact 表按 kind 计数为 0；
  有材料 reading 步正常成功；
  **story 仍能在空项目上开笔**；占位文本不会进任何 prompt；
  `_material_for({})` 返回 `None`。
- 定向 **73 passed**：上表 + `test_activity_step_runtime`、
  `test_activity_step_lifecycle`、`test_activity_step_ipc`、
  `test_activity_outcome`、`test_shared_project_lifecycle`、
  `test_architecture_layers`。
- **全量 pytest 2170 passed / 10 skipped / 3 xfailed**（509s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**，**迁移计数仍为 42**（不建表）。
- **壳无改动、无需重编**：`grep note shell/src` 全是 CSS 类名与
  `save_note` 工具名，**没有任何地方读产物 kind 的值**。
- `perf_all.py --quick`：见 §6.6。

### 6.5 未做（明确不冒充）

- **真实 Provider 下 reading 的理解质量未测**：本片只保证「没有材料就不
  产生进度」这条结构纪律，**不**声称她读得好。材料够时的理解质量属 F1。
- **§17 其余四条**只做了审计（已有覆盖），未新增用例。
- **shell 侧没显示产物种类**：kind 已在账上，UI 不呈现（D2）。

### 6.6 末道门

- `perf_all.py --quick` **PERF_ALL_OK**（8 步 20.4s），
  其中 `lint_scripts` / `doc_claims` / `protocol_drift` 三道工具门均 `ok`。
- 协议未改动（本片不碰 `packages/protocol`），故无需重生成。