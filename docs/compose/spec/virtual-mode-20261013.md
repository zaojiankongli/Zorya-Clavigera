---
feature: virtual-mode
status: implemented
updated: 2026-10-13
implementation-baseline: 23966b8
implementation-state: verified
---

# §6 的 virtual：上一片把账做对了，这一片让模式读得出来

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §6](../../spec/goals-life-v1.md)，接
`activity-mode-axis` / `shared-mode` / `empty-draft-outcome` 三片。

## 1. 上一片留下的最后一句话

`activity_modes.py` 的注释写着：

> ``virtual`` — resting, spacing out: a narrative state that must not claim
> external results — is the one value left unreturned. ... Building it means a
> step that legitimately produces nothing, which is a different piece of work.

**那件工作上一片做完了**（`empty-draft-outcome`：`no_output_expected`
reason + `produces_nothing()` 声明钩子）。本片先探针确认它真的够用，
再补剩下的那一句。

## 2. 探针读数：账已就绪，模式还读不出来

跑一个声明「不产出」的休息步，读它的行：

```
phase:                  'cancelled'
reason_code:            'no_output_expected'
mode:                   'tool_backed'      ← 错，应当是 virtual
cost:                   'tool_backed'
completed_artifact_id:  None
diary (recent_completions): 0 rows         ← 正确，不声称外部成果
```

**两半都对了一半**：

- 账的这边完全就绪：无产物、非失败、日记正确隐身；
- 但 `mode` 报 `tool_backed`，因为 `mode_for` **只按 `activity_kind` 判**，
  而休息步复用 `memory_curation` 这个 kind。

所以 `virtual` 缺的**不是新 kind、不是新列**，是一个**可派生的区分事实**。

## 3. 契约

### 3.1 `virtual` 由 `produces_nothing()` 派生

`mode_for` 增一个参数：

```
mode_for(activity_kind, *, project_owner=None, produces_nothing=False)
```

判据顺序（**顺序即契约**，理由见 §3.3）：

1. `produces_nothing` → `virtual`（不声称外部成果，与谁参与、怎么做都无关）；
2. `project_owner == 'shared'` → `shared`；
3. 否则 → 按执行器判 `cognitive` / `tool_backed`。

**为什么 virtual 优先于 shared**：一个共同项目上的休息步，说它「有用户
贡献」是**误导**——它什么都没产出，谈不上贡献。§6 对 virtual 的定义
（「不声称外部成果」）比 shared 的定义更具体，更具体的先判。

### 3.2 读面从执行器注册表取这个事实

`StepSnapshot.to_dict()` 是同步的，而 `produces_nothing()` 在执行器对象上
（服务内存里），不在库里。`_get_on` 是服务方法，**可以直接查
`self._executors`**——与 `available_kinds()` 同一形状，不新增任何存储。

**执行器未注册时**（读一行别的 Core 写的记录）→ 回落 `False`，
即按老规则判。**不猜**：一个认不出的 kind 本来就会因 `mode_for_activity`
抛错而被读成 `None`，这里只是不让它更糟。

### 3.3 三个判据的顺序必须被钉住

这是本片最容易被将来改坏的地方：三个 if 的先后看起来可以随便排，
但**排错了不会报错，只会静默给出错误答案**（共同项目的休息步读成
`shared`，日志就会声称一次不存在的贡献）。

因此测试逐条钉住**两两组合**的优先级，而不是只测单个输入。

### 3.4 不做

- **不加列、不加迁移**（`produces_nothing` 是执行器的属性，不是行的属性）。
- **不新增 `rest` activity kind**：`memory_curation` 复用即可，判据在
  **执行器**而不在 kind——这与前两片「派生优于存储」是同一纪律。
- 不改 phase 值域、不改 reason 闭集。
- **不实现「休息活动」的产品形态**（谁触发、何时触发、要不要进自治轮换）：
  本片只让「一次不产出的步」能被正确命名。属另一片。

## 4. 验证计划（预注册数字）

1. `tests/test_virtual_mode.py`：
   - **核心回归**：`produces_nothing()` 的执行器，其步 `mode == 'virtual'`
     （当前报 `tool_backed`）；
   - **`cost` 仍是 `tool_backed`**——virtual 不吞掉「怎么做」这一轴；
   - **优先级**：`produces_nothing + shared owner` → `virtual`（不是
     `shared`）；`shared owner + 不声明` → `shared`；
     `companion owner + 不声明` → 按执行器；
   - **执行器未注册时**回落 `False`，不抛错；
   - **日记仍隐身**：`recent_completions` 不含该步（§6「不声称外部成果」）；
   - 端到端：真跑一次休息步，`to_dict()` 三个字段都对。
2. **负对照**：把 virtual 判据挪到 shared 之后 → 优先级用例转红。
3. 既有回归：`test_activity_modes`、`test_shared_mode`、
   `test_empty_draft_outcome`、`test_activity_step_runtime`、
   `test_reading_progress`、`test_architecture_layers`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 43）→ `perf_all.py`（**完整 25 步**）。

## 5. 风险

- **`virtual` 会盖住 `shared`**：这是有意的（更具体的判据先判），但必须
  有 `cost` 在，否则「怎么做」这一轴就丢了。用例钉住两轴并存。
- **`SUPPORTED_MODES` 变成四值全覆盖**：这是本片的目的，但也意味着
  「§6 首版四模式」这条交付项**第一次真的齐了**。spec 里要写清楚它齐的是
  **模式命名**，不是「休息活动」这个产品形态（§3.4）。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 第三判据 | `activity_modes.py::mode_for(..., produces_nothing=)`，virtual 优先判 |
| 覆盖完整 | `SUPPORTED_MODES` 变为**四值全齐** |
| 读面接线 | `_get_on` 从 `self._executors` 读声明，传给 `_modes_for_step` |
| 测试 | `tests/test_virtual_mode.py`（9）+ 两处旧断言跟进 |

### 6.2 两处实现时的判断

1. **virtual 优先于 shared，理由是「更具体先判」**：共同项目上的休息步
   没有产出任何东西，若先判 shared 就会**把一次不存在的贡献记到用户
   头上**。§6 对 virtual 的定义（不声称外部成果）比 shared 的定义更
   具体。这条优先级**错了不报错、只静默给出貌似合理的错误答案**，
   所以测试按**决策树全部六个叶子**逐格钉住，而不是只测单输入。
2. **声明从执行器注册表读，不从行里读**：`produces_nothing` 是「会跑的
   代码」的性质，不是行的性质，所以 `_get_on` 直接查
   `self._executors`（与 `available_kinds()` 同形状），**不加列**。
   执行器未注册时回落 `False`——即 virtual 之前的行为，不猜。

### 6.3 一次恢复

模型切换打断了我一次编辑，恢复后核对发现 `SUPPORTED_MODES` 仍是三值
（注释改了、集合没改）——由 `test_all_four_modes_are_decidable_now`
与 `test_the_vocabulary_is_complete` **两条旧断言**当场抓住。
这正是「断言钉住的是集合本身」的价值：**漏改一处集合就会红**，
不依赖我记得改完。

### 6.4 Verification

- `tests/test_virtual_mode.py` **9 passed**：
  **核心回归**——休息步 `mode == 'virtual'`（改前报 `tool_backed`），
  且 **`cost` 仍是 `tool_backed`**（virtual 不吞掉「怎么做」这一轴）、
  `phase`/`reason_code`/无产物三件套原样；
  **日记隐身**——`recent_completions` 为空（§6「不声称外部成果」）；
  普通步不受影响（默认声明保持旧答案）；
  **优先级 pairwise**——virtual 胜 shared、shared 胜 how、
  virtual 胜 how，**外加整棵决策树六叶逐格断言**；
  词表完整（四值全齐即本片交付）；
  **来自未注册执行器的行**读出 `None` 而非崩。
- 定向 **88 passed**：上表 + `test_activity_modes`、`test_shared_mode`、
  `test_empty_draft_outcome`、`test_activity_step_runtime`、
  `test_activity_step_ipc`、`test_reading_progress`、
  `test_activity_autonomy`、`test_architecture_layers`。
- **负对照**：把 shared 判据挪到 virtual 之前 → **恰好 2 条转红**
  （优先级用例），报错即 `assert 'shared' == 'virtual'`——
  直接指向被交换的那条规则。恢复后 9 passed。
- 全量 pytest **2283 passed / 10 skipped / 3 xfailed**（365s），零失败。

### 6.5 未做（明确不冒充）

- **「休息活动」的产品形态未实现**：谁触发、何时触发、要不要进自治
  轮换——本片只让「一次不产出的步」能被正确**命名**（§6 首版四模式
  齐），不假装休息活动已可用。
- **`rest` kind 未新增**：判据在**执行器**而不在 kind（复用
  `memory_curation` + 声明），与前两片「派生优于存储」同一纪律。
- 不加列、不加迁移、不改 phase 值域与 reason 闭集。

### 6.6 末道门

- 全量 pytest **2283 passed / 10 skipped / 3 xfailed**（365s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **43**，本片不建表）。
- `perf_all.py`（**完整 25 步**）**PERF_ALL_OK**。
- 协议未改动，故无需重生成。