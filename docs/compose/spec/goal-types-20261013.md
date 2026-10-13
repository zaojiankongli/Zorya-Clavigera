---
feature: goal-types
status: implemented
updated: 2026-10-13
implementation-baseline: 34da67d
implementation-state: verified
---

# Goal 类型：`kind` 是个死枚举，§3 的名字没有落进来

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §3](../../spec/goals-life-v1.md) 与
[§16](../../spec/goals-life-v1.md)「Goal 五层**中的** Project/Activity/Action」。

## 1. 先核实现状：§9 已齐，§3 还没落

本片先跑了探针想实现 §9 Personal Project，**发现它已经齐了**：
同意门必经（无同意拒建）、材料与产物真实落账、**重启后项目与版本与
下一步全在**、`recent_completions` 把它进日记、`list_projects(owner=)`
让用户找得到它。§16 的「一个 personal project 和一个 shared project」
**不需要新代码**——那是本会话此前多片叠出来的
（companion-life-slice、D2 壳面板、autonomy 闸）。

**§16 五条里真正没落的是 §3 的类型**。现状：

- `goals.kind` 的值域是 **`project/habit/curiosity`**（C3 片的
  `c3-goals-decision.md §Design`，迁移 0011）——**没有任何一个**
  对得上 §3 的五个名字；
- §3 的层级字段 `parent_id` **不存在**；
- `grep 'ValueGoal|DevelopmentGoal|ProjectGoal|ActivityGoal|ActionGoal'
  core/src/sora` **零命中**。

## 2. 关键判断：这是个死枚举，所以改名是安全的

`grep 'kind == .project.|get(.kind.)' core/src/sora` 的 9 处命中
**没有一处读 `goals.kind`**——读的全是 candidate kind、source kind、
迁移 manifest。**`goals.kind` 被写入、被存储、被展示，但从未被任何
代码分支消费。**

这决定了本片的正确形状：

- **不是**「加 parent_id、做五层树」——那是把一个没有读者的结构
  先建出来，正是 E7 watermark 判定降级时立的纪律
  （**无消费者的面不建**）；
- **是**把 `kind` 的值域对齐 §3 的三个名字，让它**第一次有读者**，
  且读者是真实的：`goal_wait` producer（本会话 §5 片接的）按 kind
  选择措辞；§17 的验收面据此可查。

## 3. 契约

### 3.1 值域对齐 §3，旧值迁移

```
project -> project      （不变）
habit   -> activity     （§3: ActivityGoal 当前任务）
curiosity -> project    （好奇心驱动的也是可完成成果；§3 无 curiosity）
```

**新增值域**（`GOAL_TYPES`）：

```python
GOAL_TYPES = frozenset({"project", "activity"})
```

§3 五层里**只落 Project/Activity/Action 三个名字里的前两个**——
`ActionGoal`（「下一步」）在数据上就是 `goal_steps` 里的一行，
不是 goal；`ValueGoal`/`DevelopmentGoal` 需要 `parent_id` 才有意义，
**没有树就不建类型**。§16 的原文（「五层**中的**」）正是这个意思。

### 3.2 迁移：存量值改写，可重入

新增迁移 `0045_goal_types`，`_ensure_column` 之外加一条
**UPDATE 值域改写**（`habit -> activity`, `curiosity -> project`），
两条都有幂等保护。

**为什么这次要迁移而前几片不用**：`reason` 是新列（存量库没有，
`_ensure_column` 补上即可）；`kind` 的**存量值**改写必须落到
**已存在的行**上，没有迁移就没有人跑它。

### 3.3 写路径 fail-closed，读路径透传

`create_goal` 校验 kind ∈ `GOAL_TYPES`，未知值 `ValueError`
（与 `set_goal_status` 同形）。`list_goals` 按类型过滤——
**这是 kind 的第一个真实读者**：壳的「她在推进什么」可以据此分开
「长期项目」与「当前任务」。

### 3.4 不做

- **不建 `parent_id`、不做五层树**：无读者（§2）。
- **不删 `habit`/`curiosity` 旧值的定义**：迁移负责改写；
  代码里不保留旧值域（**闭集只留新名**，否则旧值又能被写进来）。
- **不接 §12 的 goal 判定**（桥不存在，两片前已证）。
- 不改 `goal_steps`。

## 4. 验证计划（预注册数字）

1. `tests/test_goal_types.py`：
   - `GOAL_TYPES` 恰好 `{"project","activity"}`；
   - **旧值被拒**（`habit`/`curiosity` 不再可写）；
   - **存量改写**：迁移前后各读一次，`habit` 行变 `activity`、
     `curiosity` 行变 `project`（对真库）；
   - `create_goal(kind="activity")` 可写、`kind="habit"` 抛错；
   - `list_goals(kind=...)` 是 kind 的第一个读者；
   - 迁移计数 43 → **44**。
2. **负对照**：把值域校验去掉 → 「旧值被拒」转红。
3. 既有回归：`test_goals_decision`、`test_goal_outcome_states`、
   `test_goal_arbitration_live`、`test_initiative_arbitration`、
   `test_ipc`、`test_adr_tables`、`test_ddl_single_source`、
   `test_doc_claims`（计数 44）。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py` →
   `perf_all.py`（**完整 25 步**）。

## 5. 风险

- **壳/评测可能写旧值**：`grep 'habit|curiosity' shell/ evals/ scripts/`
  先查，有就同片改。
- **迁移改写是不可逆的**（旧行的 `habit` 变 `activity` 后原值丢失）：
  可接受——旧值从未被任何代码读取，语义上 `habit→activity` 是
  §3 的正名而非改义；写进迁移 docstring。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 类型闭集 | `life.py::GOAL_TYPES`（`project` / `activity`） |
| 写路径 | `create_goal` 校验 kind，未知值 `ValueError`（`set_goal_status` 同形） |
| **第一个读者** | `list_goals(kind=...)` 过滤，未知类型是**客户端错误**而非空结果 |
| 迁移 | `0045_goal_types`：`habit→activity`、`curiosity→project` 两条 UPDATE |
| 测试 | `tests/test_goal_types.py`（8） |

### 6.2 三处实现时的判断

1. **迁移不能只建列**：前几片加 `reason` 用 `_ensure_column` 就够
   （存量库没有这列，补上即可）；本片要改写**已存在行上的值**，
   没有迁移就没有人跑那条 UPDATE。**这是「新列」与「改值」的本质区别**，
   写进了迁移 docstring。
2. **`list_goals(kind=...)` 对未知类型抛错而非返回空**：空列表会读成
   「她没有这类目标」——那是一个**断言**。与 `set_goal_status` 的拒绝
   同一形状。
3. **闭集里不留旧名**：迁移负责改写存量，**闭集负责挡住增量**——
   两半缺一不可（各有用例）。

### 6.3 一处测试设计上的教训（`apply_migrations` 不能停在半路）

我第一版想「把库停在 0011 看 0045 跑」——`apply_migrations(engine,
target=...)` **不存在**：runner 永远跑到 HEAD。试了手动删
`schema_migrations` 行也不对（它跑在同一个事务里，且语义是「重放」
而非「停在半路」）。

改为**诚实可验证的形状**：直接调用迁移体 `_apply_0045_goal_types` 于
一张装着 0011 词汇行的表上，要求值被改写——**那正是存量库会执行的
那条语句**。加一条「闭集挡住增量」的用例补齐另一半。

### 6.4 Verification

- `tests/test_goal_types.py` **8 passed**：
  两值闭集与 §3/§16 对齐；**旧值（`habit`/`curiosity`）在写路径被拒**；
  两个新类型可写可读；**`list_goals(kind=...)` 是 kind 的第一个读者**
  （两类各得其所，加起来恰是全部）；未知类型是**客户端错误**
  而非空结果；**迁移改写真实验证**——对装着 0011 词汇的表调
  `_apply_0045_goal_types`，`habit→activity`、`curiosity→project`、
  `project` 不动，**且无任何旧值存活**；迁移已注册且在序列末尾；
  改写之后闭集仍然挡得住（两半都在）。
- 定向 **70 passed**：上表 + `test_goals_decision`、
  `test_goal_outcome_states`、`test_goal_arbitration_live`、
  `test_initiative_arbitration`、`test_ipc`、`test_adr_tables`、
  `test_ddl_single_source`、`test_architecture_layers`。
- **全量 pytest 首跑真的红了一次**：`test_tool_reliability.py::
  test_fast_measurement_scripts_exit_zero[doc_claims.py]`——
  `doc_claims.py` 报「document quotes migration counts […] but the plan
  has 44」。**这条门正好证明它在守什么**：迁移计数不会自动跟随代码。
  按交接文档自身纪律补 `§6.116 迁移计数 43→44` 后
  `DOC_CLAIMS_OK`、该用例回到绿。
- **全量 pytest 2291 passed / 10 skipped / 3 xfailed**（415s），零失败。
  （首跑时 `doc_claims` 门红过一次，见上。）
- **负对照**：把 kind 校验换成 `if False:` → **1 条转红**
  （旧值被拒）。恢复后 8 passed，`grep 'NEGATIVE CONTROL|if False'`
  零残留。

### 6.5 未做（明确不冒充）

- **不建 `parent_id`、不做五层树**：无读者（§2 的死枚举论证）。
  `ValueGoal`/`DevelopmentGoal` 需要树才有意义。
- **不接 §12 的 goal 判定**（桥不存在，两片前已证）。
- **`ActionGoal` 不设类型**：它在数据上是 `goal_steps` 的一行。
- **壳侧无类型选择器**：`goal.create` 的 IPC 已可传新值，UI 属 D2。
- **未验证壳/评测写旧值**：`grep` 过 `shell/`、`evals/`、`core/scripts/`
  均无 `create_goal` 调用（评测数据集里的 `kind` 是它自己的字段）。

### 6.6 末道门

- 全量 pytest **2291 passed / 10 skipped / 3 xfailed**（415s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移 **44**；本片首跑红过一次，
  按其自身纪律补 `§6.116` 后恢复——**这条门正好证明它在守什么**）。
- `perf_all.py`（**完整 25 步**）：见提交信息。
- 协议未改动，故无需重生成。