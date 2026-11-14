---
feature: agenda-reminder
status: accepted-with-limitations
updated: 2026-10-13
implementation-baseline: 712db6d
implementation-state: committed
---

# Agenda 提醒：从「到期意图」到「可问的计划视图」

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
是 [goals-life-v1 §7](../../spec/goals-life-v1.md) 的第一个功能片
（§7 原文：「Agenda 不是 Goal 的第二份权威，只是计划视图」）。

上一片（companion-life-slice-20261012.md §4）明确写下「不做 Needs/Energy/Agenda
（goals-life spec §2/§7/§8）——那是独立大片；本片只要『状态真实可问、可演化、可展示』」。
Needs（§2）已由 needs-signal-slice-20261012.md 落地；本片做 §7。

## 1. 先核实现状：到期提醒的核心已经在跑

动代码之前逐条核过源码，**不是从零造**：

| §7 要求 | 现状 | 位置 |
|---|---|---|
| agenda_item 计划视图 | **未实现** | 全仓无 `agenda` 表/模块（`grep agenda` 零命中） |
| 所有事实存 UTC 和用户时区 | 已有 | `prospective_intentions.due_at` ISO8601；`sora.ports.clock.Clock` 可注入 |
| 休眠后重新评估，不逐分钟补跑 | 已有 | `LifeLoop` 心跳驱动，非定时器；`run_life_producers` 读 `due_intentions` |
| 错过提醒按策略过期/合并/提示 | **一半**：窗口内合并（`candidate_payloads` 去重）+ 超窗过期（`propose()` 只在用户开口时清） | `life_loop.py:191-222`、`prospective.py:156-192` |

到期提醒的既有形状：`ProspectiveStore.due_intentions()` → `run_life_producers`
把到期约定变成 `kind="intention_due"` 的候选，带 `source_evidence_id` 谱系
（A1 传播会随来源遗忘一起退休）、`candidate_payloads` 去重防每 tick 重复提、
过期走 `expires_in=due_grace`。

**因此本片的范围必须收窄**，否则就是把已有链路重写一遍：

1. **不重建提醒链路**。`due_intentions` + `INTENTION_DUE_KIND` 保留原样。
2. **补「错过」的策略半边**：见 §2 的真缺口。
3. **补计划视图 + `agenda_due` 注册项**：架构提案
   `architecture-evolution-v2.1-proposal-20261012.md` §2 表格第 2 行点名
   「Agenda 提醒（§7）：prospective 模式扩 + `agenda_due` 生产者 + `agreement` 类候选」，
   且 §1 S1 明言 `ProducerSpec` 的 `producer_id` 举例就是 `"agenda_due"`。
   这是「新能力只加注册项、不改心跳」这条缝的第二个真实消费者——
   **只有两个生产者，注册表的声明式依赖（F1 教训）就仍是纸面机制**。

## 2. 本片要闭的真缺口（先写数字，防把"设计完成"当验收）

### G1 超窗 open 意图永不关闭（存量缺陷，非新需求）

`due_intentions()` 只取 `due_at <= now AND due_at >= now-grace` 窗口内的行；
`propose()` 清过期只在**用户说了一句话**时才跑。于是：

- 一条 40 天前到期的约定，如果用户 40 天没说话，它仍是 `status='open'`；
- 直到某天用户开口，`propose()` 才把它标 `expired`。

后果不是「提醒晚了」而是两件更实的：

1. **提醒永久丢失**：`propose()` 把 `due_at < now` 的全部 open 行标 expired，
   那条约定在任何人看到它之前就消失了。§7 要求「错过提醒按策略过期、合并或提示」，
   现在是"过期但无提示"。
2. **行只增不减**：`open` 状态名不副实，`candidate_payloads` 的去重集合
   随对话增长（内存），`prospective_intentions` 表的 open 集永不收缩。

`DEFAULT_DUE_GRACE` 实测是 `timedelta(days=1)`（`life_loop.py:145`），
所以窗口是「到期后 24 小时」。心跳默认**关**（`AutonomyPolicy.enabled=False`，
架构提案 F3 的记录），实际安装里 `run_life_producers` 根本不跑——
那条约定于是要等到用户开口（或手工触发）才会被清，而用户开口的那一刻
`propose()` 直接把它标 expired：**默认安装下到期约定既不会被提醒，
也不会被标记，只在某次对话后被静默清掉**。

**修法（不靠用户开口）**：新增 `expire_overdue()`，在 `due_intentions()` 之前
由同一路径调用；超窗行标 `expired` 并返回被关闭的 `intention_id` 列表，
让调用方（life_loop）能把「错过」本身记账——不是静默过期。

### G2 没有计划视图

§7 的 `agenda_item` 字段（`earliest_start` / `latest_finish` /
`estimated_duration` / `preconditions` / `interruptibility`）在库里没有对应字段。
**但不是新建第二张权威表**：§7 原文「Agenda 不是 Goal 的第二份权威，只是
计划视图」。设计决定：**视图 = 对 `prospective_intentions`（open）+
`project_next_steps`（active 项目下的未决步骤）的只读投影**，
不新建 agenda_item 表。

理由（三条，都是仓库既有教训的形状）：

- 新建表就违反「每张表只能有一条 `CREATE TABLE`」之外更重的一条：
  **`sources.py` 的 `SOURCE_PROPAGATION_RULES` 要为每个新表配来源传播**，
  否则「遗忘来源后 agenda 行还在」——A1 边界直接被新表打穿。
- 投影零迁移：真实库副本实测 `prospective_intentions` 已存在（迁移 0023），
  next_steps 已有 `source_evidence_id` 谱系。
- `ProspectiveStore.due_intentions()` 已有窗口语义，视图只是它的无窗口版本
  + next_steps 的排序。

**实测更正（写文档时的假设被源码推翻）**：`project_next_steps` 没有
`due_at` 列，`stalled_next_steps()` 用的是 `updated_at` 的 **idle 语义**
（「等太久」），不是 §7 的「到期」语义。所以 next_steps 进视图的判据是
`status IN ('proposed','ready','waiting')` + `source_evidence_id IS NOT NULL`，
排序键 `updated_at`，并在条目上标 `timing: "idle"`（而不是 `due`）——
**不把 idle 说成 due**。§7 的 `earliest_start`/`latest_finish` 目前只由
`prospective_intentions.due_at` 承载，next_steps 侧如实缺省。

### G3 `agenda_due` 生产者缺失（架构缝的第二个消费者）

注册 `ProducerSpec(producer_id="agenda_due", requires=("intentions",),
schedule="tick")`，handler 复用 `due_intentions()`。它**不重复** `INTENTION_DUE_KIND`
的候选（那会造成同一约定两条候选）：`agenda_due` 的职责是**只对
`due_intentions` 窗口内、`INTENTION_DUE_KIND` 尚未提过的行**产出，且用
`kind="agenda_due"` 单独记账。

不对——这两条会重复。重新决定：**`agenda_due` 不产候选**，它只做 G1 的
过期清扫（`expire_overdue`）并把「错过 N 条」写进 `ProducerReport` 的
content-free 计数。理由：

- §7 说「错过提醒按策略过期、合并或提示」——过期清扫是**必须**，
  再产一条"你错过了"的候选是把同一次错过说两遍（life_loop 的
  `skipped_existing` 已经为 `INTENTION_DUE_KIND` 做过去重）。
- `ProducerSpec` 的 `schedule` 已有 `tick | manual` 两个值，一个**只清扫、
  不 surface** 的 `tick` 生产者正是注册表该有的形状：心跳无业务知识
  （R2 验收原话），清扫逻辑不该写在心跳里。

这样 `ProducerRegistry` 的第二个消费者带来的是**真实的非 surface 职责**，
比再造一条重复候选更实。

## 3. 契约

### 3.1 `AgendaStore`（新文件 `core/src/sora/presence/agenda.py`）

分层检查：`presence/` 属 L2，只 import `ports/`（L1）与 `store`（L1）。
`tests/test_architecture_layers.py` 静态把关，延迟 import 也算。

```python
class AgendaStore:
    def __init__(self, engine: AsyncEngine, *, clock: Clock | None = None) -> None
    async def view(self, *, now: datetime | None = None) -> dict[str, Any]
    async def expire_overdue(self, *, now: datetime | None = None) -> list[str]
```

- `view()`：open 意图（`status='open'`）+ active 项目下未决 next_steps 的
  只读投影，**不含已过期/已完成**；每条
  `{kind, id, title, due_at, updated_at, source_evidence_id,
  interruptibility, timing}`。不写库。
  `kind` ∈ `{"intention", "next_step"}`；`timing` ∈ `{"due", "idle"}`
  （next_steps 是 idle 语义，§2 实测更正）；`interruptibility` 恒为
  `"interruptible"`（库无此字段，不虚构数值）。
- `expire_overdue()`：把 `status='open' AND due_at IS NOT NULL AND
  due_at < now-grace` 标 `expired`，返回被关闭的 `intention_id` 列表。
  **grace 与 `life_loop.DEFAULT_DUE_GRACE` 同源**（实测
  `timedelta(days=1)`），不引入第二个常量——两个口径会让「多久算错过」
  取决于问谁。

### 3.2 为什么放在 `presence/` 而不是 `cognition/`

`companion_life.py`、`needs.py` 都在 `presence/`（她的生活轴）。Agenda 是
她对自己计划时间的视图，与 needs/life 同族。`prospective.py` 在 `cognition/`
（记忆/意图的存取），`agenda.py` 在 `presence/`（生活状态的读面）——
读认知存取、不反向依赖，方向合法。

### 3.3 IPC

两条新命令，进 `ipc/handlers/life.py` 的 `HANDLERS` 表（ADR：新命令加表，
不写 if 分支，`tests/test_ipc_dispatch.py` 拦）：

- `AGENDA_VIEW` → `agenda.view`：壳的「计划」卡。
- `AGENDA_APPLY` → `agenda.expire_overdue`：返回 `{expired: [ids]}`。
  这不是给用户「删除」用的（用户删除走 `life` 的既有语义），
  是给壳在打开计划卡时**显式触发一次清扫**的钩子——G1 的清扫因此有
  一个不依赖心跳的用户可见出口。

协议 TS 需 `generate_protocol.py` 重生成；`tests/test_protocol_surface.py`
会核对 emit 事件面与 CommandType 枚举。

## 4. 不做

- **不新建 `agenda_item` 表**（§2 决定：投影，不造第二权威）。
- **不动 `prospective_intentions` 的 schema / 迁移**：不加
  `interruptibility` 列。字段在库里没有来源，写死值就是虚构
  （context-compaction §1.5 同纪律）。
- **不做 `agenda_due` 候选**（§2 决定：只清扫不 surface，避免同一错过说两遍）。
- **不动 `INTENTION_DUE_KIND` 的既有候选形状**：`reason` 文案、
  `expires_in`、payload 键全部不变，`tests/test_needs_signals.py` 等既有读数不动。
- **不做仪式触发**（ritual 无 source 列的设计决定维持，companion-life-slice §4）。
- **不做 Goal/Energy**：那是另外两片（§7/§8 其余部分）。

## 5. 验证计划（预注册数字）

1. `tests/test_agenda_view.py`：视图形状（意图 + next_step 两类、
   每条带 source、过期不在内）、`interruptibility` 恒为 `interruptible`
   且不声称有值、`expire_overdue` 只关超窗行（窗口内与无 due_at 的不动）、
   幂等（第二次返回空）。
2. `tests/test_agenda_view.py::test_agenda_due_producer_expires_overdue`：
   装配 pin——真实 `ProducerRegistry.resolve(ctx)` 拿到 `agenda_due`，
   调 handler 后超窗行关闭。**机制测试 + 装配 pin 各至少一条**
   （architecture-evolution §7.1 的方法论：registry 单测绿 ≠ 装配真用它，
   F1 的教训）。
3. 负对照：`ProducerSpec(producer_id="agenda_due")` 从注册表删掉 →
   装配 pin 失败（证明它真的被用）。
4. G1 回归：一条 40 天前到期的 open 意图，`expire_overdue` 后为 `expired`；
   `view()` 不再含它。
5. 既有回归：`test_prospective_intent.py`、`test_needs_signals.py`、
   `test_life_producers*.py`、`test_ipc_dispatch.py`、
   `test_protocol_surface.py` 全绿；`test_adr_tables.py`（无新表 → 无 ADR 变动）。
6. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py` →
   `generate_protocol.py` 零漂移 → `perf_all.py --quick`。

## 6. 风险

- **G1 改变存量行为**：`propose()` 仍会清过期（保留），`expire_overdue()`
  新增一条不依赖用户开口的路径。既有测试若断言「40 天后仍 open」会红——
  那是测试把缺陷固定了，按 AGENTS.md「变异纪律」处理：先确认断言意图，
  再改测试并在切片文档记录。
- **next_steps 投影不改既有查询**：`stalled_next_steps()` 的 idle 语义与
  `LIMIT 50` 都不动；视图自己写 SQL 取 active 项目下的未决步骤
  （同样带 `source_evidence_id IS NOT NULL` 与谱系要求），两条查询各司其职。
- **心跳默认关**：`agenda_due` 生产者在心跳关时同样不跑。所以 G1 的清扫
  必须有**不依赖心跳的出口**——`AGENDA_SWEEP` 命令就是它（壳打开计划卡时
  触发）。否则默认安装下这条修法仍然只活在测试里。

## 7. 实现记录（2026-10-13）

### 7.1 落地清单

| 件 | 位置 |
|---|---|
| `AgendaStore`（view + expire_overdue） | `core/src/sora/presence/agenda.py`（新文件） |
| grace 单一定义 | `core/src/sora/ports/clock.py::DUE_GRACE`（下沉到 L1） |
| 清扫生产者 | `application/life_loop.py::run_agenda_sweep` |
| 注册项 | `app.py` 的 `ProducerSpec(producer_id="agenda_due", requires=("agenda",))` |
| store 装配 | `app.py` 构造 `AgendaStore(engine, clock=clock)` 并传入 ctx 两处 |
| ctx 属性 | `ipc/server.py` 的 `CoreContext.agenda` |
| 两条命令 | `protocol/messages.py` 的 `AGENDA_VIEW` / `AGENDA_SWEEP` → `ipc/handlers/life.py` 表 |
| 事件 | `EventType.AGENDA_STATE = "agenda.state"` + 协议 TS 重生成 |

### 7.2 偏离预案的三处（都记在这里，不留在代码里）

1. **grace 的位置**：预案写「与 `life_loop.DEFAULT_DUE_GRACE` 同源」。直接
   import 会构成 `presence`(L2) → `application`(L3) 的向上依赖，
   `tests/test_architecture_layers.py` 当场拦下（第一版就是这么写的，红了）。
   改为把常量下沉到 `ports/clock.py`，`life_loop` 保留
   `DEFAULT_DUE_GRACE = DUE_GRACE` 别名并注明理由。**单一定义保住了，
   方向也合法**；别名而不是删除，因为 `life_loop` 的签名默认值和既有测试
   都引用它。
2. **`view()` 不过滤过期行**：第一版照「过期不在内」写了
   `due_at >= :now`，被自己的测试抓出——40 天前到期、还没 sweep 的约定会
   **从计划卡上消失**，于是 sweep 报告「什么都没关」，用户永远不知道它被
   错过了。这比原缺陷更糟：原缺陷至少还留着 open 行。现在视图投影全部
   open 行（含已过期未扫），由 sweep 决定谁消失；排序改为 `ORDER BY due_at`
   升序，最长被错的排最前。
3. **命令名**：预案写 `AGENDA_APPLY`，落地为 `AGENDA_SWEEP`——它做的是
   「清扫过期」而不是「应用某个计划」，名字与行为一致，避免壳侧误以为
   这是个写操作入口。

### 7.3 删掉的死代码

`_parse_iso`、`overdue_count()`、`agenda_grace()` 三个声明**没有任何调用者**
（AGENTS.md：声明了没人读的要删），实现后即删除，不留「将来可能有用」的代码。
`test_overdue_count_reports_the_backlog` 随之改为断言 sweep 的返回值长度。

### 7.4 Verification

- `tests/test_agenda_view.py` **19 passed**：视图形状（意图/next_step 两类、
  每条带 `source_evidence_id`、无来源条目被排除、completed 不在内）、
  `interruptibility` 恒为常量且断言库里没有这一列、
  `timing` 区分 `due`/`idle`（next_steps 无 due 列，不把等待说成期限）、
  过期项在 sweep 前必须可见（新补的回归，防 7.2-2 复辟）、
  sweep 只关超窗行（窗口内/无 due_at/边界值不动）、幂等、
  grace 单一定义（`DEFAULT_DUE_GRACE is DUE_GRACE`）、
  生产者机制（surface 为空、`agenda_expired` 记账、sweep 抛错不炸 tick）、
  装配 pin（读 app.py 源码断言注册与 `requires` + 真实 registry resolve）、
  **装配 pin 二：`agenda` 只进 CoreContext、不进 `RunController`**（见 7.6）、
  负对照（ctx 缺 store 时 resolve 返回空；变异后该 pin 红）。
- 定向 112 passed：上表全部 + `test_gateway.py`、`test_soak.py`
  （真实 Core 启动与重启演练，正是 7.6 那个 bug 的捕获者）。
- ruff 0.16.8（与 `uv.lock` 一致）全范围 `All checks passed!`。
- `doc_claims.py` **DOC_CLAIMS_OK**（无新迁移 → 计数不变）。
- `generate_protocol.py` 已重生成（`envelope.schema.json`、`envelope.ts`、
  fixtures），`test_protocol_surface.py` 两条不变量绿。
- **真实装配探针**（仓库外，`%TEMP%\sora-agenda-probe\probe.py`，启动真实
  Core + 真实 WS）：`agenda.view` 返回 `agenda.state` 且含种入的过期约定；
  `agenda.sweep` 返回 `{"expired": ["probe-1"]}`，并回读库确认
  `prospective_intentions.status` 真的是 `expired`（不是只报不改）。
  → `AGENDA_PROBE_OK`。这回答的是单测回答不了的那一问：新能力在真实
  运行时里可达。
- **全量 pytest 2103 passed / 10 skipped / 3 xfailed**（基线 2084 + 本片 19）。
- `perf_all.py --quick` **PERF_ALL_OK**（8 步 18.4s）；
  `acceptance_smoke.py` **ACCEPT_SMOKE_OK**（零 Provider，全 disabled）。

### 7.5 未做（明确不冒充）

- **反过拟合自查不适用**：本片不新增任何问法、数据集或解释器，
  纯投影 + 清扫，`test_query_interpretation.py` 的近重复门无从适用
  （没有 held-out 探针可扫）。
- **全量 pytest 与 `perf_all.py --quick` 见下**（以本节回填的实测数字为准）。
- **壳侧没有「计划」卡**：两条命令已可达、协议 TS 已生成，但 UI 未接——
  按 AGENTS.md「新能力必须进 IPC/运行时」，IPC 与生产者已进运行时，
  壳面属 D2 另一片。
- **`project_next_steps` 的 `earliest_start`/`latest_finish` 仍无对应字段**：
  库里没有这两列，如实缺省，不加迁移、不写死常量。

### 7.6 本片自己抓到的缺陷：一条没有任何单测能看见的接线错误

接线 `agenda` 时，我把 `agenda=agenda` 同时写进了 `RunController(...)` 的
kwargs。后果：**19 条单测全绿**（它们各自构造 controller，不看 app.py），
而真实 Core 在 `app.py:532` 抛 `TypeError`，连 `SORA_CORE_READY` 都没打印
就退出——由全量 pytest 的 `test_gateway.py` 与 `test_soak.py` 抓出
（`assert ready.startswith("SORA_CORE_READY")` 红）。

对照实验确认了因果：`git stash` 掉本片改动后那两条**绿**，恢复后**红**；
再用真实子进程取到 traceback，位置精确到 `RunController` 构造。

修法三件，缺一不可：

1. 从 `RunController` 调用里删掉该 kwarg（`CoreContext` 才是它的归属）；
2. 新增 pin `test_assembly_pin_agenda_is_not_passed_to_run_controller`——
   读 app.py 源码，断言 kwarg 在 `CoreContext(` 段内而不在
   `RunController(` 段内，**变异后该断言红**（负对照已做实）；
3. 定向集补进 `test_gateway.py` / `test_soak.py`，不再等全量跑七分钟才发现。

方法论（与 architecture-evolution §7.1 同源，这次是它的反例）：
**"机制测试 + 装配 pin 各至少一条"里的装配 pin，对 L6 组合根同样适用**。
此前这道纪律只用在 ProducerRegistry 这类注册表上；app.py 的两个构造调用
（ctx / runs）没有任何门禁，于是「把一个 kwarg 放错构造器」这种错误
只有真实启动能发现。成本对比：pin 是一条 12 行的源码断言，
而被它挡住的是「全量 7 分钟 + 两个真实进程启动测试」。
