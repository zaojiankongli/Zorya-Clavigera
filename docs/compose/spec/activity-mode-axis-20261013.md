---
feature: activity-mode-axis
status: implemented
updated: 2026-10-13
implementation-baseline: 632d950
implementation-state: verified
---

# §6 Activity mode：不是加一列，是把已有事实命名出来

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §6](../../spec/goals-life-v1.md)，§16 把它列为首版交付项
（「四种 Activity mode」）。

## 1. 先核实现状：mode 轴完全不存在

`grep -n '\bmode\b' core/src/sora` 共 **74 处命中，全部无关**：
vault（convenience/privacy）、copresence（focus/…）、Pydantic
`model_dump(mode=…)`、retrieval trace、SQLite `open(mode=…)`。
`activity_steps` 上没有任何列表达它，§6 列出的
`resume_token` / `last_progress_at` / `blockers` / `next_actions` 四列也
一个都没有。

**所以这不是「做粗了」，是整条轴没建。** 但直接建列会犯一个具体错误，
§2 说明。

## 2. 为什么不加一列（本片的核心判断）

`mode` 的四个值里，有两个**已经是执行器的事实**，只是没有被命名：

探针用 AST 读两个执行器的 `run`（不是子串搜源码注释）：

| | `LocalCurationExecutor.run` | `ModelStepExecutor.run` |
|---|---|---|
| `self._model` | 否 | **是** |
| `.stream(` | 否 | **是** |
| `max_output_tokens` | 否 | **是** |
| `tools=` | 否 | **是** |

§6 对 `cognitive` 的定义是「**实际调用模型才推进**」。
而「是否调用模型」**不是一个人该去填的字段，是执行器本身的性质**。

因此：

- 加一列 → 会**立刻腐坏**：把 `model_step` 标成 `cognitive` 之后，
  任何人改一行代码让它不调模型，这一列仍然说 `cognitive`。**一个能被
  说谎的字段不如没有**——这正是 §12 那七项分类反复强调的（判据必须
  来自已写入的事实，不能靠人填）。
- 派生 → 模式**永远等于执行器当前的行为**，改代码就跟着改。

## 3. 契约

### 3.1 `mode_of(activity_kind)`，由执行器注册表派生

新增 `application/activity_modes.py`：

```python
ACTIVITY_MODES = frozenset({"virtual", "cognitive", "tool_backed", "shared"})

def mode_for(activity_kind: str) -> str:
    """§6's mode for a kind, derived from what the executor actually does."""
```

判据**只有两条，且都可机械核对**：

- 执行器持有 model port 且会 `stream(...)` → `cognitive`；
- 否则 → `tool_backed`。

`virtual`（休息、发呆）与 `shared`（等待或包含用户贡献）**当前没有
对应 kind**，因此**不被返回**。与 §12 处理「无消费者的类别」同一手法：
闭集声明完整，当前覆盖范围另行标注，**不假装四类都实现了**。

### 3.2 单一真源

判据必须在**执行器自己**上核对，而不是在 mode 模块里重抄一份
「哪些 kind 用模型」——那正是上一片 `activity_kinds.py` 的同类问题，
而本片要比它多走一步：**声明 + 结构 pin**。

`tests/` 里一条用例断言：每个已注册 executor 的 `mode_for` 结果与其
`run` 的 AST 事实一致。将来有人给 `LocalCurationExecutor` 接上模型
而忘了改 mode，**这条用例会红**。

### 3.3 读面

`project.step.list` / `step.state` 的每行带 `mode`。
`life_recent` 的 prompt 贡献者**不因此改口径**——它已经要求真实产物
并禁止外推（contributors.py:77-82），加 mode 只会多花预算。

### 3.4 不做

- **不加列、不加迁移**（§2）。
- **不实现 `virtual` / `shared` 两种 kind**：它们需要新的活动形态
  （休息活动、含用户贡献的共同活动），那是产品与 schema 决策。
- **不实现 §6 其余四列**（`resume_token` / `last_progress_at` /
  `blockers` / `next_actions`）。
- 不改 `activity_kinds`（产物 kind 与 mode 是两个正交轴，勿混）。

## 4. 验证计划（预注册数字）

1. `tests/test_activity_modes.py`：
   - 四值闭集声明完整；
   - `memory_curation` → `tool_backed`（不调模型）；
   - `story` / `reading` → `cognitive`（调模型）；
   - **结构 pin**：逐个已注册 executor，用 AST 核对其 `run` 是否触达
     `self._model`/`.stream(`，与 `mode_for` 的返回值**必须一致**；
   - 未注册 kind **fail-closed**（与 `activity_kinds` 同一纪律）；
   - **`virtual` / `shared` 当前不被返回**（不被假装已实现）；
   - 读面 `project.step.list` 每行带 `mode`（真 WS）。
2. **负对照**：把 `memory_curation` 的 mode 改成 `cognitive` →
   结构 pin 转红。
3. 既有回归：`test_activity_kinds` 相关、`test_reading_progress`、
   `test_retry_adaptation`、`test_activity_step_ipc`、
   `test_architecture_layers`、`test_adr_tables`、`test_ddl_single_source`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 43）→ `perf_all.py`（**完整 25 步**，不只 `--quick`）。

## 5. 风险

- **派生模式会随代码变**：这正是要的，但它意味着 mode **不是数据**，
  不能用来回答「当时那次是不是 cognitive」。要回答那个问题需要记录，
  属另一片。写进 docstring。
- **`tool_backed` 目前名不副实**：`memory_curation` 不调模型，但**也不
  调工具**。它是本机纯计算。诚实的名字或许是 `local`，但 §6 的闭集里
  没有——本片**沿用 spec 的词**，并把这个落差写进 docstring 与 §6，
  不擅自改名。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| mode 派生 | `application/activity_modes.py`（新文件）：`ACTIVITY_MODES` / `SUPPORTED_MODES` / `MODE_FOR_ACTIVITY` / `mode_for` |
| 读面下发 | `StepSnapshot.to_dict()` 带 `mode`（`_mode_or_none` 兜底） |
| 测试 | `tests/test_activity_modes.py`（10） |
| 跟进 | `test_activity_step_runtime.py` 的安全 pin 键集加 `mode` |

### 6.2 一处真回归，被一条安全 pin 当场抓住

加 `mode` 键后 `test_the_snapshot_never_leaks_the_authority_stamp` **转红**——
它断言的是**精确键集**，存在的目的就是拦住任何可能被下发的 stamp。

这不是「测试太严」：该用例的注释写着「The stamp is a runtime guard; a
client must not be able to hold it」，精确键集正是它的手段。因此我把
`mode` **显式加进键集**而不是放宽断言——放宽就等于移除这道 pin。
同时确认 `mode` 不携带任何权限：它由 kind 派生，而 kind 已在 payload 里。

### 6.3 两处实现时的判断

1. **读面不抛错**：写路径对未注册 kind fail-closed（`normalize` 拒绝），
   但**读**一行别的路径或旧版本写的记录不能因此崩。`_mode_or_none` 返回
   `None`——「未声明」与「答错了」是两件事。
2. **不碰 `life_recent`**：它已经要求真实产物并禁止外推
   （contributors.py:77-82），加 mode 只会多花预算而不增真。

### 6.4 Verification

- `tests/test_activity_modes.py` **10 passed**：
  四值闭集与 §6 逐字一致；**`SUPPORTED_MODES` 只有两个**，
  `virtual`/`shared` **声明但不被返回**；两张表描述同一套 kind（不漂移）；
  未注册 kind **抛错而非兜底**；
  **结构 pin**——逐个已注册 executor，用 AST 核对其 `run` 是否触达
  `_model`/`.stream(`，与 `mode_for` 的返回值必须一致（`memory_curation`
  → `tool_backed`，`story`/`reading` → `cognitive`）；
  步行同时带 `activity_kind` 与 `mode` 且两者独立；
  未注册 kind 的步读出 `mode=None` 而不抛错；
  **两轴正交**——`reading` 与 `memory_curation` 共享产物 kind `note`
  却**不共享 mode**（合并两表会掩盖这个差别）。
- 定向 **85 passed**：上表 + `test_reading_progress`、
  `test_retry_adaptation`、`test_activity_step_ipc`、
  `test_activity_step_runtime`、`test_activity_outcome`、
  `test_architecture_layers`、`test_ipc_dispatch`、`test_adr_tables`、
  `test_ddl_single_source`。
- **负对照**：把 `memory_curation` 的 mode 改成 `cognitive` → **3 条转红**，
  其中结构 pin 的报错直接指出「`LocalCurationExecutor.run` reaches a model
  port = False」。恢复后 10 passed。
- 全量 pytest：见 §6.6。

### 6.5 未做（明确不冒充）

- **`virtual` / `shared` 两种 kind 不存在**，故 mode 不返回它们。
  实现它们需要新的活动形态（休息活动、含用户贡献的共同活动），
  是产品与 schema 决策。
- **§6 其余四列未实现**：`resume_token` / `last_progress_at` /
  `blockers` / `next_actions`。
- **mode 不是数据**：它随代码变，因此**无法回答「当时那次是不是
  cognitive」**。要回答那个问题必须记录，属另一片。写进 docstring。
- **不加列、不加迁移**（迁移仍 43）。

### 6.6 末道门

- 全量 pytest **2249 passed / 10 skipped / 3 xfailed**（997s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **43**，本片不建表）。
- `shell_build.py` **SHELL_BUILD_OK**。
- `perf_all.py`（**完整 25 步**，不只 `--quick`）**PERF_ALL_OK**。
- 协议未改动，故无需重生成。