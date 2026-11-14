---
feature: goal-outcome-states
status: implemented
updated: 2026-10-13
implementation-baseline: a0baf98
implementation-state: verified-full-suite
---

# §4 目标状态机：failed / abandoned / blocked 不可达，且失败没有原因

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §4](../../spec/goals-life-v1.md) 与 §3。

## 1. 先核实现状（对全新迁移库 + 真 store）

`goals` 表实际列：`goal_id, title, kind, status, priority, created_at, updated_at`

§3 声明的字段，逐条对照：

| §3 字段 | 实际 |
|---|---|
| `owner`（companion/user/shared） | **无** |
| `parent_id`（五层层级） | **无** |
| `type` | 无（有 `kind`，值域 `project/habit/curiosity`） |
| `success_criteria` | **无** |
| `progress` | **无** |
| `dependencies` / `conflicts` | **无** |
| `status` | 有 |

再探 §4 的状态机。`set_goal_status` 的真读数：

```
set_goal_status('blocked')    -> REFUSED ValueError: invalid status
set_goal_status('failed')     -> REFUSED ValueError: invalid status
set_goal_status('abandoned')  -> REFUSED ValueError: invalid status
set_goal_status('completed')  -> REFUSED ValueError: invalid status
set_goal_status('paused')     -> status=paused, reason recorded? False
```

§4 写的是：

```text
candidate -> accepted -> active
-> blocked / paused / completed / failed / abandoned
```

**声明了六个终局，实现只能写三个**（`active` / `paused` / `done`）。
`blocked`、`failed`、`abandoned` 全部被拒。

## 2. 真正严重的那句

§4 紧接状态机之后写：

> 失败和放弃有原因，不能为了叙事假装完成。

**这句话目前无法被实现**：没有 `reason` 列，`set_goal_status` 也不接受
原因参数。一个目标「失败」在今天的产品里只有两条路——不写（留着 active，
假装它还在推进），或者被删掉。

这与 §17 第五条是同一族问题：上一片修的是「重试要有界，否则是伪装的
坚持」；这里缺的是「失败要有名字，否则是伪装的进行中」。两片合起来，
§17 的验收面才真正闭合。

## 3. 契约

### 3.1 三个状态可达，且失败/放弃**必须**带原因

`GoalLifeStore.set_goal_status` 扩到 §4 的状态闭集：
`candidate / accepted / active / blocked / paused / completed / failed /
abandoned`。

- **`failed` 与 `abandoned` 必须带非空 reason**，否则 `ValueError`。
  这是本片的承重约束：**没有原因就不许进入失败态**，于是「为了叙事假装
  完成」在写路径上被挡住，而不是靠读的人去发现。
- `blocked` 允许无原因（阻塞可以先记下、原因后补），但**允许记录**。
- `completed` 保持现状：§4 另有 `success_criteria` 的验收门，本片不碰。

### 3.2 存哪

新增 `goals.reason` 一列，**走迁移 `0044_goal_reason`**，函数体只用
`_ensure_column`（与 `0039_step_checkpoint` 同一手法），因此可重入。

**一处预案自我更正**：本片初稿写「不新增迁移，靠 `_ensure_column`」，
这是**错的**。`_ensure_column` 只是**同一次迁移内**可重入；已存在的库
不会再跑 `0011_goals_decision`，因此把 `ALTER` 塞进旧迁移会让**存量库
永远拿不到这一列**，而新库有——那是最坏的一种漂移。
新增列必须有一条**注册进迁移表**的新迁移，迁移计数 42 → 43。

读面 `get_goal` / `list_goals` 下发 `reason`（可为 None）。

### 3.3 不做

- **不实现 §3 的 `owner` / `parent_id` / 五层层级**：`owner` 与
  `shared_projects.owner` 是两套所有权体系（§3 的 goal 归属 vs 项目的
  归属），合并是产品决策。
- **不实现 `success_criteria` 与进入 accepted 的验收门**（§4 四条）——
  需要真模型评估，属 F1。
- **不接线 `goal_progress` / `goal_completed` 到 §12**：
  上一片已证明**桥不存在**，本片只让失败态可达，不假装桥建好了。
- **不改 `kind` 值域**，不加 `priority` 的新语义。

## 4. 验证计划（预注册数字）

1. `tests/test_goal_outcome_states.py`：
   - §4 的**八个**状态**全部可达**（逐个参数化）；
   - **`failed` 无 reason 被拒**（核心回归）；
   - **`abandoned` 无 reason 被拒**；
   - `failed` 带 reason 后 `get_goal` 原样读回（不吞、不改写）；
   - reason 经 IPC `goal.status` 也能落（真 WS 路径）；
   - **`blocked` 无 reason 允许**（不误伤）；
   - **失败后不能被读成 active**（防「假装完成」的读面版本）；
   - 非法状态仍被拒（闭集没有变松）。
2. **负对照**：去掉 reason 必填 → 前两条转红。
3. 既有回归：`test_goals_decision`、`test_initiative_arbitration`、
   `test_ipc`、`test_adr_tables`、`test_ddl_single_source`、
   `test_architecture_layers`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （**迁移计数应变为 43**）→ `perf_all.py --quick`。

## 5. 风险

- **放开状态闭集会碰未知调用方**：`set_goal_status` 现在拒绝三个状态，
  说明有人（至少 IPC 层）依赖这个拒绝。放开是本片的目的，但要跑全量
  确认没有用例在断言「failed 不该被接受」。
- **`reason` 无长度上限**：本片不加上限（那是留存策略的活），但记在
  §6 未做。
- **`completed` 仍无 success_criteria**：§4 的验收门未实现，因此
  「完成」依旧可以无条件写入。这是**已知缺口**，本片不假装解决。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 迁移 | `0044_goal_reason`（`db.py::_apply_0044_goal_reason`，只用 `_ensure_column`） |
| 状态闭集 | `life.py::GOAL_STATUSES`（§4 八态）、`GOAL_DONE_STATUS`、`REASON_REQUIRED_STATUSES` |
| 写路径 | `GoalLifeStore.set_goal_status(status, *, reason=None)` |
| 读路径 | `get_goal` / `list_goals` 下发 `reason` |
| IPC | `handlers/autonomy.py::goal_status` 透传 `reason` |
| 交接文档 | `handoff-20260922-perf-polish.md §6.115`（迁移计数 42→43） |
| 测试 | `tests/test_goal_outcome_states.py`（21） |

### 6.2 三处实现时的判断

1. **`done` 与 `completed` 并存而不是改名**：`advance_goal` 在最后一步
   完成时写 `done`，且老客户端读的就是它。改成 `completed` 是「顺手统一」，
   会打断一个已存在的读面。因此 §4 的八态闭集**另立**，`done` 作为
   遗留值保留并有专门用例固定。
2. **纪律放在写路径，而不是读面提示**：接受空 reason、指望读的人后来发现，
   正是这句话当初变得无法实现的原因。`set_goal_status` 直接 `ValueError`，
   且**被拒的写入不留半截状态**（有用例断言 status 仍是 `active`）。
3. **`blocked` 不要求 reason**：目标可以在还不知道原因时先标阻塞，
   这时逼人填一个猜测就是另一种编造——**同一个错误换个帽子**。
   空白 reason 存成 `NULL` 而非 `''`，因为空串读起来像「没什么好解释的」。

### 6.3 预案自我更正（动代码前发现）

初稿 §3.2 写「不新增迁移，靠既有 `_ensure_column`」。**这是错的**：
`_ensure_column` 只在**同一次迁移内**可重入，存量库不会再跑
`0011_goals_decision`，把 ALTER 埋进去会让**新库有列、所有已安装的库没有**。
核对迁移注册表时发现，已在 §3.2 写成更正，迁移计数因此 42 → 43。

### 6.4 Verification

- `tests/test_goal_outcome_states.py` **21 passed**：
  §4 的**八个状态逐个参数化全部可达**；`done` 仍可用且不在闭集内；
  非法状态仍被拒（闭集没有变松）；**`failed`/`abandoned` 无 reason 被拒**
  且**被拒后行未被半改**；reason **原样读回**（含 `get_goal` 与
  `list_goals` 两条读路径）；`blocked` 无 reason 允许且存成 `NULL`；
  `blocked` 也可带 reason；进行中的目标 `reason is None`；
  **失败目标不会被默认列成 active**（默认列表现为空）；
  **真 WS 路径**：`goal.status` 无 reason → `goal_error` 且消息里点明
  `reason`，带 reason → `goal.state` 且原样带出。
- 定向 **51 passed**：上表 + `test_goals_decision`、
  `test_initiative_arbitration`、`test_ipc`、`test_adr_tables`、
  `test_ddl_single_source`、`test_architecture_layers`。
- **负对照**：把 reason 必填换成 `if False:` → **3 条转红**
  （`failed`/`abandoned` 两个参数化实例 + 真 WS 那条）。恢复后 21 passed。
- 全量 pytest：见 §6.6。
- ruff 0.16.8 全范围 `All checks passed!`
  （中途真红过一次：测试里一个未使用的局部变量，F841）。
- `doc_claims.py` **一度真的红了**：交接文档声明「当前迁移计划包含
  **42 个迁移项**」，与新的 43 不符。按该文档自己的计数纪律补了
  `## 6.115 迁移计数 42→43`，恢复 `DOC_CLAIMS_OK`。
  **这条门正好证明它在守什么**——迁移计数不会自动跟随代码。
- `perf_all.py --quick`：见 §6.6。

### 6.5 未做（明确不冒充）

- **`completed` 仍无 `success_criteria` 验收门**：§4 的进入 accepted 四条
  条件未实现，因此「完成」依旧可以无条件写入。**已知缺口，不假装解决。**
- **§3 的 `owner` / `parent_id` / 五层层级未实现**：与
  `shared_projects.owner` 是两套所有权体系，合并是产品决策。
- **`reason` 无长度上限**：留存策略的活。
- **§12 的 `goal_progress` / `goal_completed` 仍不可判定**：桥依然不存在
  （上一片已证）。本片让失败态可达，**不假装桥建好了**。

### 6.6 一次与本片无关、但必须处理的门禁 flaky

全量 pytest 首跑 **1 failed**：`test_evaluation.py::test_eval_all_memory_
quality_reports_stable_temporal_case_and_metrics`（LIFE-04 门）。
该用例**单跑一直绿**，所以第一反应是怀疑本片。

**先证伪再下结论**：`git stash -u` 收起我全部改动，在**干净基线**上
单跑该用例——**109 秒**，而它的 `timeout=120`。这条门在任何改动之前就
只有 11 秒余量；全量套件在它之前跑了两千多个用例，机器有负载，于是
**一个和代码无关的红**出现了。

按 AGENTS「不要给测试写绝对毫秒断言」，改法不是把 120 调大，而是：

- 改用仓库既有的 `sora.subproc.run_bounded`（AGENTS 要求统一走它：杀整棵
  进程树、输出落临时文件而不是管道，因为管道的读端会被后代继承，
  `communicate()` 能被拖到孙进程的寿命那么久）；
- 期限 600s，且**超时单独断言成「门自己超时」而不是「质量回归」**，
  附输出尾部，便于一眼分辨；
- 顺带消掉一个隐患：原 `subprocess.run(text=True, encoding="utf-8")`
  在 cp936 机器上会把子进程中文输出解成乱码，而 `run_bounded` 强制
  `PYTHONIOENCODING=utf-8`。

这不是本片引入的问题，但它**挡在本片前面**，不修就不能说全量绿。
诚实记录在此，不写成本片的功劳。

### 6.7 末道门

- 全量 pytest **2216 passed / 10 skipped / 3 xfailed**（1464s），零失败。
  其中 **LIFE-04 门在全量负载下守住**（§6.6 修好之后）。
- `ruff` 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移 43）。
- 迁移相关门独立复跑 **17 passed**：`test_adr_tables`、
  `test_ddl_single_source`、`test_migration_blocking`、`test_backup`。
- `perf_all.py --quick` **PERF_ALL_OK**（8 步 45.5s）。
- 协议未改动，故无需重生成。