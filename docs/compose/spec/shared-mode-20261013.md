---
feature: shared-mode
status: implemented
updated: 2026-10-13
implementation-baseline: 7d722c0
implementation-state: verified
---

# §6 的 shared：一个共同项目上的步，mode 却报 tool_backed

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §6](../../spec/goals-life-v1.md)。接 `activity-mode-axis-20261013.md`。

## 1. 上一片留下的缺口

`activity_modes.py` 声明 §6 四值闭集，但 `SUPPORTED_MODES` 只有
`cognitive` / `tool_backed`，并写明：

> ``shared`` — waiting on, or containing, the user's contribution. The
> *next_step* side of that exists (``project_next_steps.waiting_on``, §10) but
> it is not an activity.

那一轮我判断它「没有对应 kind，所以不返回」。**这个判断对了一半**：
`waiting_on` 是**下一步**的等待方，确实不是活动。但 §6 对 `shared` 的
定义是「**等待或包含用户贡献**」——**「包含用户贡献」那半就是活动**，
而且它已经有一个可派生的真事实。

## 2. 探针读数

真步 + 真 JOIN：

```
project owner=shared
  joined row: ('shared', 'user', 'memory_curation')
  step.mode today: 'tool_backed'      ← 应当是 shared
```

一个跑在**共同项目**上、**由用户发起**的步，mode 报 `tool_backed`。
按 §6 它至少也该带上 `shared` 的意思——UI 与日记需要据此知道
「这一步有用户的贡献在里面」。

**`shared_projects.owner` 就是那条已写入的事实**：探针的 JOIN 证明
`activity_steps.project_id → shared_projects.owner` 可达，
不需要新列（与上一片「mode 必须是派生的、不是人填的」同一纪律）。

## 3. 契约

### 3.1 `shared` 由项目归属派生

`mode_for` 扩为接受**项目归属**：

```
owner == 'shared'  -> 'shared'      （无论执行器是否调模型）
owner == 'companion' -> 既有按执行器判定
```

**为什么 shared 覆盖执行器判定而 cognitive 不覆盖**：这两个维度回答的
不是同一个问题。`cognitive` / `tool_backed` 回答「**怎么做的**」，
`shared` 回答「**谁参与的**」。前者互斥、后者正交。§6 把四个值放在一起
是排版，不是说它们互斥。

- 因此一个共同项目上的 `story` 步，`mode` 报 `shared`，
  而「它调了模型」这件事**不能因此丢**——所以 payload 同时带
  `cost`（`mode_for_activity` 的原判据），两个字段各说各的。
- 这样 `activity_modes.SUPPORTED_MODES` 变成
  `{cognitive, tool_backed, shared}`，只剩 `virtual` 不返回。

### 3.2 `virtual` 仍不返回

它需要「休息、发呆」这种**不产出任何东西的活动**。当前没有任何执行器
会产出一个「什么都没有」的结果——而那恰恰是 §6 说 `virtual`
「不声称外部成果」的原因：**没有产物，就没有「不声称」的余地**。
实现它需要一种「不写产物也不算失败」的步，属另一片。诚实留白。

### 3.3 不做

- 不加列、不加迁移（与上一片同一纪律）。
- 不实现 `virtual`。
- 不改 `project_next_steps.waiting_on` 的语义（那是 §10 的等待方，
  与活动模式是两个东西——**这一条要写清，否则下一个人会把两者合并**）。

## 4. 验证计划（预注册数字）

1. `tests/test_shared_mode.py`：
   - **核心回归**：共同项目上的步 `mode == 'shared'`（当前报
     `tool_backed`，改后报 `shared`）；
   - companion 项目上的步**不受影响**（仍按执行器判定）；
   - **正交性**：共同项目上的 `story` 步 `mode=='shared'` 而
     `cost=='cognitive'`——**两轴都还在**，没有因新增一个值而丢一个；
   - `SUPPORTED_MODES` 变成三值，且只剩 `virtual` 未覆盖；
   - 读面（`to_dict`）同时带 `mode` 与 `cost`；
   - 上一片的安全 pin 键集同步加 `cost`（不放宽断言）。
2. **负对照**：把 `shared` 分支去掉 → 核心回归转红。
3. 既有回归：`test_activity_modes`、`test_activity_step_runtime`、
   `test_reading_progress`、`test_activity_autonomy`、
   `test_shared_project_lifecycle`、`test_architecture_layers`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 43）→ `perf_all.py`（**完整 25 步**）。

## 5. 风险

- **`shared` 会盖住 `tool_backed`**：这是有意的（正交轴取其一展示），
  但**因此绝不能把执行器信息丢掉**——这就是 `cost` 字段存在的理由。
  用例专门固定住「两轴都在」。
- **旧客户端读到新值**：协议 TS 会多一个枚举值；壳目前不消费 `mode`
  （上一轮只做了 kind/reason 的标签），所以无 UI 影响。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 两轴函数 | `activity_modes.py::mode_for`（谁）/ `mode_for_activity`（怎么） |
| 覆盖范围 | `SUPPORTED_MODES` 三值，只剩 `virtual` |
| 读面 | `StepSnapshot.mode` + `.cost`，`_get_on` 里一次读 project owner |
| 测试 | `tests/test_shared_mode.py`（6）、`test_activity_modes.py` 跟进 |
| 安全 pin | `test_activity_step_runtime.py` 键集加 `cost` |

### 6.2 一处由我自己的用例抓出的设计漏洞

第一版 `mode_for` 写成：

```python
if project_owner == SHARED_PROJECT_OWNER:
    return "shared"          # ← 短路，没校验 kind
return mode_for_activity(activity_kind)
```

我写的用例（`mode_for("a_kind_nobody_registered", project_owner="shared")`
应当抛错）**当场红了**。这不是用例太严：短路意味着**一个从未登记的
kind 在共同项目上会读成一个再正常不过的共同步**——那正是本模块存在的
理由要拒绝的**静默兜底**，只不过换了个好看的值。

改法：先算 `cost`（顺带完成校验），再由 owner 覆盖。**判据先算、覆盖后置**，
顺序本身就是契约。

### 6.3 四值不是四个互斥选项（这一条是本片的核心）

`cognitive` / `tool_backed` 回答**怎么做的**，`shared` 回答**谁参与的**。
§6 把四个值排在一起是排版，不是说它们互斥。因此读面**同时下发两个字段**：

```
mode  = 谁参与的   （共同项目 -> shared）
cost  = 怎么做的   （按执行器判定）
```

若只留一个字段，新增 `shared` 就会**悄悄吞掉**模型/本地的区分——
而日记对这两件事同样需要。用例 `test_adding_shared_did_not_swallow_the_
cost_axis` 专门盯这件事。

### 6.4 Verification

- `tests/test_shared_mode.py` **6 passed**：
  **核心回归**——共同项目上的步 `mode == 'shared'`（改前报 `tool_backed`）；
  companion 项目**不受影响**（仍按执行器判定）；
  **正交性**——同一行同时带 `mode='shared'` 与 `cost='tool_backed'`，
  且 `MODE_FOR_ACTIVITY` 未被项目归属改写；
  `mode_for` 三个分支（owner=shared / 无 owner / 未知 kind **仍抛错**）；
  词表：四值闭集、`SUPPORTED_MODES` 只差 `virtual`；
  **`shared` 不在 `MODE_FOR_ACTIVITY` 里**——它是项目属性不是执行器属性，
  混进去就分不清了。
- 定向 **74 passed**：上表 + `test_activity_modes`、
  `test_activity_step_runtime`、`test_activity_step_ipc`、
  `test_reading_progress`、`test_activity_autonomy`、
  `test_shared_project_lifecycle`、`test_architecture_layers`。
- **负对照**：抽掉 `shared` 分支 → **3 条转红**。恢复后 6 passed，
  `grep 'NEGATIVE CONTROL|if False'` 零残留。
- 全量 pytest **2264 passed / 10 skipped / 3 xfailed**（616s），零失败。

### 6.5 未做（明确不冒充）

- **`virtual` 仍不返回**：它要求一种「不产出任何东西也不算失败」的步，
  当前没有这样的执行器，而 §6 说它「不声称外部成果」——**没有产物，
  就没有「不声称」的余地**。属另一片。
- **不改 `waiting_on` 语义**：那是 §10 的等待方，与活动模式是两个东西。
- 不加列、不加迁移。
- **未验证真实 Provider 下 `shared` + `cognitive` 并存**：用例在函数层
  覆盖（因为 `story` 只在配了模型时注册），真实并跑属 F1。

### 6.6 末道门

- 全量 pytest **2264 passed / 10 skipped / 3 xfailed**（616s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **43**，本片不建表）。
- `perf_all.py`（**完整 25 步**）：见提交信息。
- 协议未改动，故无需重生成。