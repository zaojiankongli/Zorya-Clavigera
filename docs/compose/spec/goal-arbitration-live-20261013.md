---
feature: goal-arbitration-live
status: implemented
updated: 2026-10-13
implementation-baseline: c0dd12a
implementation-state: verified-full-suite
---

# §5 Goal Arbitration：整节规格目前没有任何调用方

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life §5](../../spec/goals-life-v1.md)。

## 1. 先核实现状：三个读数

§5 写的是十项加权因子 + **四条硬约束**：

```text
硬约束优先：
- 用户当前请求。
- 安全和权限。
- 已承诺且临近到期。
- 当前共同活动不被无理由抢占。
```

### 读数 A：选择 = 一个手填的浮点

`GoalLifeStore.list_goals` 的排序是
`ORDER BY priority DESC, updated_at DESC`。探针读数：

```
priority=0.9  她答应过要完成的事
priority=0.1  随手记的旧念头
```

十项因子**一项都没有**参与。

### 读数 B：`decide_initiative` 全仓零调用方

`grep decide_initiative core/src/sora` 只有**一处命中：它自己的
`def`**。C3 把它连同 `InitiativeArbiter` 一起写出来，从未接进心跳。

它内部的「选择」只有一行：

```python
active = await goals.list_goals(status="active")
goal = active[0]          # 即上面那个 priority 排序
```

### 读数 C：真正被执行的那条路，不经过 goal

`activity_autonomy.py` 里自治一步消费的是
`NEXT_STEP_STALLED_KIND` 候选（**项目下一步**，不是 goal），
且 `candidate.get("kind") != NEXT_STEP_STALLED_KIND` 一律
`denied.append(...:not_executable)`。

**结论：`goals` 这套东西目前是只写的。** 建目标、推步骤、标失败都可用，
但**没有任何一条生产路径会依据目标去做决定**——§5 整节没有实现，
不是「实现得粗」，是**没有接线**。

## 2. 好消息：四条硬约束里最危险的那条其实有闸

§5 的「当前共同活动不被无理由抢占」在**执行层**已经有保护：
`initiative_arbitrate`（ipc/handlers/autonomy.py:318）读
`copresence.active()`，focus 模式下把 `busy` 置真，
`InitiativeArbiter` 因此拒绝。**抢占不会真的发生。**

所以本片的范围必须诚实收窄：**不是去补一个缺失的抢占防护**，
而是把 §5 那条**根本没人走的路**接上，并让它遵守已有的闸。

## 3. 契约

### 3.1 让 goal 选择有调用方

把 `decide_initiative` 接进 `LifeLoop` 心跳：**当没有其他候选时**，
用 goal 产出一个 `wait` 候选（不是 `act`）。

**为什么只产 `wait`、不产 `act`**：自治执行器只吃
`NEXT_STEP_STALLED_KIND`，别的 kind 一律 `not_executable`；若让本片
产 `act`，候选会在仲裁层被拒，**看起来接上了、实际什么也没发生**——
那正是 C3 当年的形状。产 `wait` 则候选可见、可被壳呈现、可被反馈，
而**不会**绕过「停在正确 waiting 状态」这条本会话已两次修好的纪律。

### 3.2 选择规则：一条可判的硬约束 + 保留既有排序

本片**不实现十项因子**（需要模型评估，属 F1）。只做一件可判的事：

- **`wait` 候选只在「她有 active goal 且仍有 pending 步骤」时产出**，
  即「有事可做但现在不该抢」。这本身就是 §5 的
  「她自己的低优先级活动**可以暂停**，但保留恢复点」的读面。

### 3.3 安静纪律

- 心跳里**没有其他候选时**才跑；已有候选时不重复产；
- 不产出 `act`，因此**不构成新的自主触发器**；
- 与 `activity_autonomy` 的候选互不覆盖（kind 不同）。

## 4. 验证计划（预注册数字）

1. `tests/test_goal_arbitration_live.py`：
   - `decide_initiative` **从零调用方变为有调用方**（装配 pin：心跳
     源码里出现该函数名，否则红）；
   - 有 active goal + pending 步骤 + 无其他候选 → 产出 `wait` 候选；
   - **绝不产 `act`**（参数化：无论什么 goal 状态）；
   - 没有 active goal → **不产候选**（安静纪律）；
   - goal 有 active 但**没有 pending 步骤** → 仍产 `wait`（保留恢复点），
     但不假装有下一步；
   - 已有 stalled 候选时**不重复**产 goal 候选；
   - 产出的 `wait` 候选**不可执行**（`not_executable`），即本片不
     绕过执行层闸；
   - **零 Provider**：本路径不触达任何 model port。
2. **负对照**：把心跳里的调用去掉 → 装配 pin 转红。
3. 既有回归：`test_life_loop`、`test_goals_decision`、
   `test_activity_autonomy`、`test_initiative_arbitration`、
   `test_initiative_decide_feeds_care_needs`、`test_architecture_layers`。
4. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py`
   （迁移仍 43）→ `perf_all.py --quick`。

## 5. 风险

- **心跳里多一个查询**：每次心跳多一次 `list_goals`。只在「无其他
  候选」时发生，不是热路径；`list_goals` 有 `LIMIT 20`。
- **`wait` 候选可能被反复产出**：`candidate_payloads` 有去重，需确认
  按 goal 而非按 kind 去重，否则一个 goal 会刷屏。用例固定「不重复」。
- **本片仍不等于 §5 实现**：十项因子、四条硬约束中的三条
  （用户当前请求 / 安全和权限 / 临近到期）都**没有**做。
  诚实写进 §6，不冒充。

## 6. 实现记录

### 6.1 落地清单

| 件 | 位置 |
|---|---|
| producer | `life_loop.py::run_goal_wait_producer` + `GOAL_WAIT_KIND = "wait"` |
| 装配 | `app.py` 注册 `ProducerSpec("goal_wait", ...)`，requires `("goals","initiatives")` |
| 让位闸 | `_tick_state["others_proposed"]`（每 tick 归零，非 goal producer 产出时累加） |
| 去重 | producer 内 `candidate_payloads(GOAL_WAIT_KIND)` 比对 `(goal_id, next_step)` |
| 测试 | `tests/test_goal_arbitration_live.py`（11） |

### 6.2 三处实现时的判断

1. **只产 `wait`、不产 `act`**：执行器只吃 `NEXT_STEP_STALLED_KIND`，
   别的 kind 一律 `not_executable`。若产 `act`，候选会在仲裁层被拒——
   **看起来接上了，实际什么也没发生**，那正是 C3 当年的形状。`wait`
   可见、可呈现、可反馈，同时**不构成新的自主触发器**。
2. **注册在最后 + tick 共享状态**：`ProducerRegistry.resolve` 按注册顺序
   迭代，所以 goal_wait 排最后，它读到的 `_tick_state` 才是本 tick 其他
   producer 的真实产出数。这是「有事才说」的**让位**语义，不是优先级。
3. **终态目标不出声**：`paused` / `failed` 的目标不产候选。
   §5 说「可以暂停，但保留恢复点」——保留恢复点不等于顺手恢复。

### 6.3 一处由测试抓出的真缺陷（不是照预案写的）

预案 §5 写「用 `candidate_payloads` 有去重，需确认按 goal 而非按 kind
去重」。写完去核对 `propose` 的实现，发现它**每次都插新行**：

```python
async def propose(...):
    cid = str(uuid.uuid4())
    INSERT INTO initiative_candidates ...
```

**没有去重。** 用例第一次跑就红了（两个 tick 得到两个不同
`candidate_id`）。心跳每几分钟一轮，于是会**每 tick 堆一条一模一样的
候选、且永不清理**——换个新装的「看起来接上了、其实只是噪声」。

改法：与另外两个 producer 同一手法，按
`(goal_id, next_step)` 比对 `candidate_payloads(GOAL_WAIT_KIND)`。
注意必须**比 payload 而不是只比 kind**：同一目标的下一步变了就该再提，
只比 kind 会把它一起吞掉。

**这次是测试抓到的，不是读代码看出来的**——预案里那句「需确认」如果
不落成用例，就只是一句不会被验证的猜测。

### 6.4 负对照

从 `app.py` 摘掉 `goal_wait` 的 `ProducerSpec` 注册 →
**只有 `test_the_goal_producer_is_registered_in_the_heartbeat` 转红**，
其余 10 条行为用例照常全绿。

**这正是装配 pin 存在的理由**：一个没注册（或 `requires` 写错）的
producer 在行为上与那个死函数**完全一样**——每 tick 什么都不发生，
而且什么都不报错。摘掉它之后重新装回，11 passed。

### 6.5 Verification

- `tests/test_goal_arbitration_live.py` **11 passed**：
  **装配 pin**（注册存在 + 排在 `agenda_due` 之后，否则让位闸永远读 0）；
  记录 `decide_initiative` 的签名就是四项上下文（证明十项因子与四条
  硬约束**确实不在里面**，而不是「大概不在」）；
  有 active goal + pending 步骤 → 产 `wait`，payload 带下一步；
  **无 active goal / paused / failed → 一律不产**；
  **绝不产 `act`**（且 `wait != NEXT_STEP_STALLED_KIND`）；
  **`wait` 候选不可执行**（与执行器同一条判据）；
  无步骤的 active goal 仍 `wait` 但 **payload.next_step 为 None**
  （不编造下一步）；
  **连续三轮不堆叠**（§6.3 的修复），且存活的那条仍是第一条；
  **零 Provider**：用 **AST 检查调用**（`.generate` / `.stream` /
  `.complete` / `.invoke` / `.acreate` 都不在），而不是子串搜
  ——子串搜会命中本仓库自己那句「不触达 Provider」的说明。
- 定向 **64 passed**：上表 + `test_life_loop`、`test_goals_decision`、
  `test_activity_autonomy`、`test_initiative_arbitration`、
  `test_architecture_layers`、`test_core_context_contract`。
- 全量 pytest：见 §6.7。

### 6.6 未做（明确不冒充）

- **§5 的十项因子一项未做**：需要模型评估，属 F1。
- **四条硬约束里只兑现了「让位」**：另外三条（用户当前请求 / 安全和
  权限 / 已承诺且临近到期）**没有**做。其中「安全和权限」在
  `ActivityStepService` 的授权戳处另有实现，但那不是 goal 选择。
- **`decide_initiative` 仍在树上**：它仍是零调用方。本片接的是一条
  **新的、只做 wait 的**路径；删一个公开函数是另一个决定。
- 本片不改变任何已提交行为：goal_wait 产出的候选**不可执行**。

### 6.7 末道门

- 全量 pytest **2239 passed / 10 skipped / 3 xfailed**（1259s），零失败。
- ruff 0.16.8 全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（迁移仍 **43**，本片不建表）。
- `perf_all.py --quick` **PERF_ALL_OK**（8 步 49.5s）。
- 协议未改动，故无需重生成。