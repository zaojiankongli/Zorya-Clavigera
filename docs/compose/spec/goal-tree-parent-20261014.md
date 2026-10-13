---
feature: goal-tree-parent
status: implemented
updated: 2026-10-14
implementation-baseline: 598587f
implementation-state: verified-full-suite
---

# §3 的树只活在注释里：Value/Development 无处安放，parent_id 不存在

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §3](../../spec/goals-life-v1.md)。

## 1. 先核实现状

0045 正名 kind 时，在 `GOAL_TYPES` 上方留了一段注释自述缺口：
「the two tree-only types (Value/Development) need parent_id, which does
not exist because nothing reads a tree yet」。本片就是补这一条。

探针读数（真库、真 store）：

```
kind=value: REFUSED (invalid goal type: 'value' (expected one of ['activity', 'project']))
kind=development: REFUSED (同上)
parent_id: NO PARAM (create_goal() got an unexpected keyword argument 'parent_id')
goals columns: [goal_id, title, kind, status, priority, created_at, updated_at, reason]
```

§3 把五型列成**严格阶梯**（Value 长期方向 → Development 中期成长 →
Project 可完成成果 → Activity 当前任务 → Action 下一步）并点名
`parent_id` 是那根链。0011 只给了一个死枚举 kind；0045 改写了它的值，
仍然没有链接。§16 首版只要求五层**中的** Project/Activity，所以
Action 保持 goal_steps 行不设类型；Value/Development 两个树型此前
连挂处都没有。

## 2. 契约：一条比较替代三个检查

**阶梯即树规则**：子的 ladder 位次必须**严格低于**父的
（`GOAL_TYPE_LADDER.index(child) > GOAL_TYPE_LADDER.index(parent)`）。
一条比较同时买到三件事：

- **value 必为根**：没有类型排在它上面；
- **链长 ≤ 4**：四级阶梯，没有第五个位次可给；
- **环不可表示**：成环需要一条向上的边，而向上的边在插入时就被拒绝。

所以没有深度计数器、没有环检测器——不存在需要它们拦的违例。

其余契约：

- **父必须存在**：`parent_id` 指向不存在的行 → `ValueError`。
  否则「这个目标挂在 X 下面」是一个没人能核对的断言，且行会被
  静默升格为根。
- **跳级允许**（project 直接挂 value），禁的是攀爬不是跳级；
  §3 画的是阶梯，没说每级都必须实例化。
- **存量行 parent_id=NULL**：迁移前的目标是根，不是丢了父链接——
  当时不存在链接可丢。
- **Action 不进 GOAL_TYPES**：它是 goal_steps 的一行（§16 口径）；
  列本身存在，未来要升格不必再 ALTER。

## 3. 落地清单

| 件 | 位置 |
|---|---|
| 迁移 0046_goal_parent | `db.py::_apply_0046_goal_parent`（`_ensure_column`，同 0044 形状） |
| ladder 常量 | `life.py::GOAL_TYPE_LADDER`（有序元组，GOAL_TYPES 由它派生） |
| 写路径校验 | `create_goal(parent_id=...)`：父存在 + 阶梯只降 |
| 读面 | `get_goal`/`list_goals` 行带 `parent_id` |
| IPC 透传 | `handlers/autonomy.py::goal_create`：payload.parent_id → store；ValueError → `goal_error`（同 goal.status 契约） |
| 测试 | `tests/test_goal_tree.py`（13） |

## 4. 不做

- **不加 explain_active_goal / goal.lineage**（§14 另一片；树的读面本片
  停在「行携带 parent_id」，消费者分组用）。
- **不动 goal_steps、不改既有行**（迁移只加列）。
- **壳侧无树 UI**（D2）；shell 不消费 goal.* 命令（既有事实）。
- **协议无需变更**：payload 不逐字段枚举，goal.create 透传新字段即达。

## 5. 验证计划（预注册）

1. `tests/test_goal_tree.py`：ladder 常量 == §3 四型（action 不在）；
   四级全链逐级挂载 + 向上回溯到根；跳级允许；四个非法形状
   （攀爬×2、同级×2）参数化拒绝且不留行；幽灵父拒绝；链长封顶；
   两条读面带 parent_id；fresh 迁移有列；WS goal.create 建树成功 +
   非法边收 goal_error 且消息含 ladder；结构 pin：create_goal 源码中
   `GOAL_TYPE_LADDER.index` 恰好 2 次（防手抄 rank 表漂移）。
2. 负对照：删阶梯比较 → 行为用例转红；把幽灵父改成默认 project →
   幽灵父用例转红。
3. 门：定向（含相邻 goal 测试与 architecture/adr/ddl/ipc 门）→
   全量 argless pytest → ruff → doc_claims（迁移 45）。

## 6. 实现记录

### 6.1 三处判断

1. **校验放 create_goal 而不是 SQL CHECK**：阶梯比较需要读父行的 kind，
   外键/CHECK 表达不了跨行规则；与 §4 的理由同构——纪律放写路径。
2. **get_goal 作为父查找**：INSERT 前先查，行不存在的拒绝语义与
   get_goal 的 None 契约对齐；单进程无竞态。
3. **IPC 捕 ValueError → goal_error**：不捕的话非法树边会以服务端故障
   的形状浮出，而它是一个**讲得清理由的拒绝**（同 goal.status）。

### 6.2 负对照读数

- A（`if False and child_rank <= parent_rank`）→ **6 个行为用例转红**
  （四个非法形状 + 链封顶 + WS 非法边）；结构 pin 不拦（index 调用还在）
  ——行为层承重。
- B（幽灵父默认当 project）→ **1 个转红**（match "parent goal not
  found" 失败）；存在检查承重。
- 两次对照后已恢复，`git grep NEG-CONTROL` 零残留。

### 6.3 Verification（定向）

- `tests/test_goal_tree.py` **13 passed**；
- 相邻回归 + 结构门 89 passed：goal_status_terminal_guard / outcome_states /
  advance_terminal_guard / arbitration_live + architecture_layers /
  adr_tables / ddl_single_source / ipc_dispatch；
- ruff 全范围 `All checks passed!`；
- 全量 pytest：见 §6.5。

### 6.4 教训（提前记）

shell 下的 python **建不了 %TEMP% 的目录**（PermissionError；
`tempfile.gettempdir()` 落回 cwd）。探针一律用仓库内
`core/goalprobe-*` 临时目录、读完即删（`tests/conftest.py` 对测试进程
另有栅栏）。此前一次探针直接挂死在 mkddir 上，症状像死锁，实为权限。

### 6.5 末道门

- 全量 pytest（core 下 argless）：**2335 passed / 10 skipped /
  3 xfailed**（上一切片 2322 + 本片新增 13，对账吻合）。
- doc_claims：迁移 **45**（handoff §6.117 声明处）+ DOC_CLAIMS_OK。
- **连锁教训（迁移三处登记）**：本片初稿只补了常量与 apply_migrations
  注册表，doc_claims 仍读到 44——`MIGRATION_IDS` 是**独立元组**（第三处
  登记点）。随后 `test_goal_types.py` 的位置 pin
  （`MIGRATION_IDS[-1] == GOAL_TYPES_MIGRATION_ID`，0045 必须最后）与
  两型词表 pin（`GOAL_TYPES == {project, activity}`）相继转红——
  **位置 pin 随迁移尾巴移动是设计使然**，新迁移落地时更新它正是它的
  职责；词表 pin 扩为 §3 四型。
