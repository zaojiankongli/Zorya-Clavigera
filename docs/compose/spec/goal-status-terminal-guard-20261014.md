---
feature: goal-status-terminal-guard
status: implemented
updated: 2026-10-14
implementation-baseline: 0a3ad6c
implementation-state: verified-full-suite
---

# set_goal_status 是没装守卫的第三条写路径：failed 一行改写成 completed，顺手抹掉原因

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §4](../../spec/goals-life-v1.md)。

## 1. 先核实现状

上一片（`advance-terminal-guard-20261013.md`）给 `advance_goal` 的两条
`UPDATE goals` 装了 `AND status='active'` 守卫，docstring 里自己写了
「if some other path could resurrect a failed goal, the write-side
discipline would buy nothing」。本片就是那个 other path 的清点。

写路径全清点（`UPDATE goals` 全仓 grep）：advance 两条（已有守卫）、
`set_goal_status` 一条、迁移 0045（只改 kind）。探针读数（真库、真 store、
`FakeClock`）：

```
created: active
after completed: completed reason: None
REVIVAL ok: active              <- completed -> active 复活成功
failed->completed: completed reason: None   <- 失败原因被同一条 UPDATE 抹掉
active->candidate: candidate
active->accepted: accepted
```

**两处都是真缺陷。** §4 的原话是「不能为了叙事假装完成」——一个能复活的
终态，和一个把 `failed` 一行改写成 `completed` 并抹掉 reason 的入口，
正是这句话的反面机器版本。与上一片的区别：advance 那两条是**静默**改写，
本片这条是**壳所用的正式入口**（IPC `goal.status`，
`handlers/autonomy.py` catch `ValueError` → `goal_error`）——用户在壳里
改状态就能走到。

## 2. 缺陷的确切位置

`life.py::set_goal_status`（改前）**完全不读当前状态**：任意→任意，
`reason` 无条件覆写。即：

- `completed → active`：复活一个已宣布完成的目标；
- `failed → completed`：一行同时抹掉失败原因并声称完成；
- `active → candidate/accepted`：写进两个**没有任何读取方**的死状态
  （`candidate`/`accepted` 只出现在 `GOAL_STATUSES` 常量与闭集测试里）。

`create_goal` 硬写 `status='active'`，所以 candidate/accepted 无写入者；
本片**不给它们接入口**（见 §4.4），只保证终态出不去。

## 3. 契约

### 3.1 终态是单向门

`TERMINAL_GOAL_STATUSES = frozenset({"completed", "failed", "abandoned",
GOAL_DONE_STATUS})`。`blocked`/`paused` **刻意不在内**：§17 第三条要求
暂停要能恢复——把 paused 列进终态会让 §17 的验收变成空话。

对已处于终态的目标，`set_goal_status` 一律
`raise ValueError(f"goal is already {status}; §4 has no edge out of a
terminal state")`，**连改写自己的 reason 也拒绝**：reason 是终态成立的
一部分（failed 必带 reason），允许事后重写等于允许改写历史。
IPC 层把 ValueError 转成 `goal_error`，壳收到的是明确的拒绝而不是静默失败。

### 3.2 守卫写两层，且第二层由常量派生

与上一片同构的两层：

- **entry 检查**：事务内先 `SELECT status`，当前 ∈ 终态 → 抛错，
  连 UPDATE 都不发（与 advance 的入口短路同理：终态目标**什么都不该被
  消费**）；
- **UPDATE 子句**：`AND status NOT IN ({terminal_sql})`，其中
  `terminal_sql` 在调用时从 `TERMINAL_GOAL_STATUSES` **运行时派生**
  （`",".join(f"'{s}'" for s in sorted(...))`），不手写清单——
  §4 将来加终态时守卫自动跟进，不会漂移。

### 3.3 行为面保持不变的部分

- 目标不存在 → 仍返回 `None`（与 `get_goal` 形状一致，不改契约）；
- 非终态之间任意转移（含 `active → candidate/accepted`）**仍允许**——
  完整转移边强制是另一片，本片只堵终态出口；
- `failed`/`abandoned` 必带 reason 的校验不变。

### 3.4 不做

- **不给 candidate/accepted 接入口**（它们仍是死状态，记录在案）；
- **不强制完整转移边**（active→candidate 仍可写）；
- **不实现 success_criteria 验收门**（§4 四条，属 F1）;
- **不改 schema、不新增迁移**（迁移数仍 44）；
- **不碰 advance 的两条守卫**（上一片已固定）。

## 4. 验证计划（预注册）

1. `tests/test_goal_status_terminal_guard.py`：
   - 终态集常量 == §4 四终态，paused/blocked 不在内；
   - 4 终态 × 4 目标状态参数化：一律 ValueError 且**状态与 reason
     逐字不变**；
   - 探针走法 `failed → completed`：拒绝且 reason 保留；
   - 错误消息含状态名（IPC 原样转发，壳要能读）；
   - pause/resume 在非终态之间照常（§17-3 恢复不受冻）；
   - missing goal → None；
   - WS `goal.status` 复活被拒（Starlette TestClient，refused →
     error/goal_error）；
   - **结构 pin**：`set_goal_status` 源码含合并片段
     `status NOT IN ({terminal_sql})`。
2. **负对照两层各自承重**：删 entry 检查 → 行为用例转红；
   删 UPDATE 子句 → 结构 pin 转红。
3. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`。

## 5. 风险

- **终态连自己的 reason 也锁死**：若产品将来需要「修正失败原因的措辞」，
  那应该是带审计的新入口，不是这条状态改写路径——本片先按最严解释走。
- **壳未使用 `goal.status`**（shell/src 零命中），所以收紧**无产品流
  断裂**；将来壳要接这个入口时会撞上拒绝语义，那是预期行为。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| 终态集常量 | `life.py::TERMINAL_GOAL_STATUSES` |
| entry 检查 | `set_goal_status` begin() 内 SELECT status → 抛错 |
| UPDATE 守卫 | `AND status NOT IN ({terminal_sql})`，常量派生 |
| 测试 | `tests/test_goal_status_terminal_guard.py`（23） |

### 6.2 结构 pin 的一次教训（负对照 B 教的）

初版 pin 断言 `"NOT IN"` 与 `"terminal_sql"` **两个松散子串**。
负对照 B（删掉 UPDATE 子句、原地留一行提到 NOT IN 的注释、未动
`terminal_sql = ...` 定义行）下 **23 条全绿——pin 被骗过了**。
两个松散子串各有各的满足者：注释满足前者，定义行满足后者。
改为断言**合并片段** `status NOT IN ({terminal_sql})` 后，同一负对照
转红（AssertionError 指明 UPDATE 丢了守卫）。教训与上一片
「按 `UPDATE goals` 计数避免把 goal_steps 的 done 写算进来」同族：
**pin 要断言不可分的整体，不是可以被旁路各自满足的部件**。

### 6.3 负对照读数

- **A（删 entry 检查）**：19 个行为用例转红（DID NOT RAISE + WS 收到
  goal.state 而非 error）——entry 层承重；
- **B（删 UPDATE 子句）**：旧 pin 被骗过（§6.2），加强后 1 条转红——
  结构 pin 独立承重；
- 两次对照后已恢复，`git grep NEG-CONTROL` 零残留。

### 6.4 Verification（定向）

- `tests/test_goal_status_terminal_guard.py` **23 passed**（含 WS 面
  与结构 pin）；
- 相邻回归 `test_goal_outcome_states` / `test_advance_terminal_guard` /
  `test_goal_arbitration_live` 全绿；
- ruff 全范围 `All checks passed!`；
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **44**）；
- 全量 pytest：见 §6.6（后台跑完回填）。

### 6.5 未做（明确不冒充）

- **candidate/accepted 仍是死状态**：本片只堵终态出口，没接入口；
- **转移边未完整强制**：`active → candidate/accepted` 仍可写；
- **终态连 reason 重写也拒绝**（按最严解释，见 §5）；
- success_criteria 验收门仍属 F1。

### 6.6 末道门

- 全量 pytest **2322 passed / 10 skipped / 3 xfailed**（957s），零失败。
- 测试调用方式备忘：显式传 `../tests/...` 路径时 pytest 找不到
  `core/pytest.ini` 的 `asyncio_mode=auto`，裸 async 会假失败——
  子集跑法 `uv run pytest -q -c pytest.ini ../tests/<file>.py`，
  全量用 core 下 argless `uv run pytest -q`。
