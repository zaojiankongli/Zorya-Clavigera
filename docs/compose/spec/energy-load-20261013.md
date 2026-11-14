---
feature: energy-load
status: implemented
updated: 2026-10-13
implementation-baseline: aef429f
implementation-state: verified-full-suite
---

# Energy 与负荷：一个读面，不是第二张表

归属[路线图 11.5](../../spec/sora-overall-plan.md#115-共同项目关系约定与跨日生活进行中首个-core-vertical-已验证)，
[goals-life-v1 §8](../../spec/goals-life-v1.md) 的第二个功能片
（§7 Agenda 已由 `agenda-reminder-20261013.md` 落地）。

上一片（companion-life-slice-20261012.md §4）明确写下「不做 Needs/Energy/Agenda
（goals-life spec §2/§7/§8）——那是独立大片」。Needs（§2）与 Agenda（§7）已落，
本片做 §8。

## 1. 先核实现状：§8 的四个字段有两个已有家

动代码前逐条核过，**避免造出第二套并行机制**（架构提案 §0：「四个注册表已经是
真实的扩展点，新能力优先挂它们，不建平行机制」）：

| §8 字段 | 现状 | 证据 |
|---|---|---|
| `cognitive_energy` | **已有等价物** | `companion_needs.rest`，`needs_vocab.py:32` 标签就是「认知负荷」，注释明写 `# load, NOT 疲劳: no-body discipline` |
| `interaction_load` | **无** | 现有 chat 预算账本量的是**用户**的花费，不是她的负荷 |
| `social_energy` | **无** | 没有按天的对话强度度量 |
| `background_budget` | **已有，缺读面** | `activity_budget_entries`（autonomy scope），`ActivityBudgetStore.snapshot()` 已能读 |

§8 自己列的五项来源，逐条确认可读：近期模型/工具任务 →
`activity_budget_entries`；长对话 → `conversations`/`messages`；未解决冲突 →
`project_open_questions`；休息活动 → `companion_life_state.phase`；
安静时段 → `workday_start/end`。

**结论：不建 `energy` 表。** 建表就要给 `cognition/sources.py` 的
`SOURCE_PROPAGATION_RULES` 配来源传播（A1 边界），而其中两个字段早有归属，
第三个只是缺一个读。本片做的是**投影 + 一个 prompt 贡献者**。

## 2. §8 真正没做的那半句

§8 原文收尾：「Energy 影响活动和表达长度，不被描述成真实身体生理指标。」

后半句已有纪律在守（needs 的 no-body 词汇表、`rest` 的「认知负荷」标签）。
**前半句至今没有任何消费者**：全仓没有任何代码读负荷来改变表达长度
（`grep max_tokens` 只有 context budget 的硬上界，与负荷无关）。

所以本片的承载是一处**读面 + 一个贡献者**：

1. `presence/energy.py::EnergyStore.load_view()` —— 把上面四项投影成
   一个 content-free 读数：`{"interaction_load": band, "social_energy": band,
   "background_budget": {dimension: remaining}, "cognitive_load": band}`。
   只读，不写，无新表。
2. `runtime/contributors.py::energy_load()` —— 一个 prompt 贡献者，
   只在负荷显著时出一行倾向词（安静纪律：无事不扰），
   经 `persona.registry` 的既有围栏过词汇。

**为什么不是"写一个 energy 信号再让 needs 衰减"**：那会把同一个概念
（认知负荷）存两处，然后花一整片去同步它们。`rest` 已经是那个信号，
本片只把它和另外三项一起投影出来。

## 3. 契约

### 3.1 `EnergyStore`（`core/src/sora/presence/energy.py`，新文件）

分层：`presence`(L2) → `store`(L1) 只读，合法（`agenda.py` 同形状）。

```python
class EnergyStore:
    def __init__(self, engine: AsyncEngine, *, clock: Clock | None = None) -> None
    async def load_view(self, *, now: datetime | None = None) -> dict[str, Any]
```

- `interaction_load`：当日 user/assistant 消息条数（本地日界，与
  `ActivityBudgetStore.period_id_for` 同一日历口径），映射到 band。
  阈值预注册：≤6 low / ≤20 mid / >20 high。
- `social_energy`：`interaction_load` 的按天倒数（同一天说太多话，
  第二天就少说），映射到 band。**只在有真实对话的天里非中性**——
  没有对话的库不编造"她很想聊"。
- `background_budget`：读 `ActivityBudgetStore.snapshot(scope="autonomy")`
  的 held 与 `autonomy_budget_limits()` 的差额，按维度给 remaining。
  **没有配置自治预算时该字段为 None，不造分母**（chat-budget-guard §4 同纪律）。
- `cognitive_load`：直接投影 `companion_needs.rest` 的 band，
  **不重算、不复制**——它是那个信号的读面，不是第二份状态。
- 所有 band 只下发三档（low/mid/high），不下发浮点（needs §3 同纪律）。

### 3.2 prompt 贡献者

`energy_load(energy, _user_text)`：返回一行倾向词或 None。

- 只在 `interaction_load=high` 或 `cognitive_load=low`（负荷高）时出
  「今天已经聊了不少，回话可以短一点」一类**词汇表里的**句子；
- 词汇表进 `persona/registry.py` 的既有围栏自检（`self_life_violation_list`
  的同一条规则：不得声称身体生理、不得对用户提要求）；
- **无显著信号返回 None**：安静纪律，不能每轮都加一句。

### 3.3 IPC 与装配

- `ENERGY_GET = "energy.get"` → `handlers/life.py` 表 + `energy.state` 事件；
- `app.py` 装配 `EnergyStore`，ctx 加 `energy` 属性；
- 协议 TS 重生成。

## 4. 不做

- **不建 `energy` 表、不加迁移**（§1 决定：两个字段已有归属，第三个只缺读面）。
- **不新增第二个"认知负荷"信号**：`companion_needs.rest` 是唯一一份，
  本片只投影它。
- **不改表达长度的实际行为**：本片只给 prompt 一行倾向词，
  **不动 `max_tokens`、不动 context budget**。真正让"回话变短"需要
  模型侧执行，那是另一片的验收（如实记录，不假装已影响长度）。
- **不碰 `activity_budget` 的记账语义**：只读 snapshot。
- **不做按天持久化的 energy 历史**：无消费者，先不做（E7 watermark 的
  同一条纪律：无消费者的面不建）。

## 5. 验证计划（预注册数字）

1. `tests/test_energy_load.py`：四项投影各一条（interaction_load 的
   低/中/高三档、social_energy 无对话天不编造、background_budget 无配置
   时为 None、cognitive_load 与 `rest` band 逐字一致）。
2. **不建表的证明**：`test_ddl_single_source.py` 全绿（零新 DDL）；
   `test_adr_tables.py` 全绿（表组"实际"列不变）。
3. prompt 贡献者：显著时出一行且该行过 `persona.registry` 围栏；
   无显著信号返回 None（安静纪律）；装配 pin（读 runs.py 的 handler map）。
4. 负对照：从 handler map 删掉该贡献者 → 装配 pin 红；
   词汇表加一句身体表述 → 围栏自检红。
5. 既有回归：`test_needs_signals.py`、`test_prompt_registry.py`、
   `test_persona_self_life.py`、`test_protocol_surface.py`、
   `test_ipc_dispatch.py`、`test_architecture_layers.py`、
   `test_core_context_contract.py`。
6. 门：定向 pytest → 全量 pytest → ruff 全范围 → `doc_claims.py` →
   `generate_protocol.py` 零漂移 → `perf_all.py --quick`。

## 6. 风险

- **LIFE-04 预算回归**：prompt 每加一句都在和用户记忆抢预算
  （11.4 的教训）。本片贡献者必须走 `PromptAssemblyRegistry` 的既有
  优先级槽，并先量 stress 档下 `context_recall` 不掉。
- **"影响表达长度"只做了一半**：prompt 有一行倾向词，但模型听不听
  没有度量。如实写进 Verification 的未做项，不写成"表达长度已受控"。
- **两个 band 的语义可能打架**：`social_energy` 高而 `cognitive_load`
  也高时，贡献者只报负荷（保守），不报"想聊"——宁可少说，不可多说。

## 7. 实现记录（2026-10-13）

### 7.1 落地清单

| 件 | 位置 |
|---|---|
| `EnergyStore`（投影 + 预算读面） | `core/src/sora/presence/energy.py`（新文件） |
| 倾向词汇表 | `core/src/sora/presence/energy_vocab.py`（新文件） |
| prompt 贡献者 | `runtime/contributors.py::energy_load` + `_load_line` |
| prompt spec | `runtime/prompt.py` 的 `energy.load`（priority 37，低于 `needs.signal` 的 38） |
| handler 绑定 | `runtime/runs.py` 的 `default_handlers` |
| 命令/事件 | `ENERGY_GET` / `energy.state` + 协议 TS 重生成 |
| 装配 | `app.py` 建 `EnergyStore`、ctx 加 `energy`、`RunController` 传 `energy` |

### 7.2 偏离预案的两处

1. **`BUDGET_DIMENSIONS` 改为参数传入**：第一版在 `background_budget_view`
   里函数内 import `sora.application.activity_budget`，被
   `test_architecture_layers.py` 当场拦下——**门禁把函数内延迟 import 也算
   依赖**（该测试 docstring 明写）。presence(L2) 不能引用 application(L3)，
   所以维度列表改由调用方（L5 handler）传入并写进 docstring。
2. **`ctx.autonomy_budget_limits` 不存在**：我原打算从 ctx 读自治预算上限，
   `test_core_context_contract.py` 指出该属性从未声明。改用既有正路
   `ctx.steps.budget_limits()`（activity_execution.py:472）——执行器量的
   就是它，两个数字因此不可能漂移。

### 7.3 一处被围栏当场纠正的措辞

`LOAD_FRAME` 第一版写「当前节奏（倾向词，**不是身体状态**；……）」。
`test_load_lines_stay_inside_the_persona_fences` 红：`身体` 正是
`_BODILY_CLAIM` 的词元之一（persona/registry.py:157）。
改成「非生理指标」。**围栏是对的**：prompt 里就不该出现那个词——
围栏靠不吐出这个词来守，而不是靠否认它。

### 7.4 Verification

- `tests/test_energy_load.py` **28 passed**：band 阈值参数化（0/6/7/20/21）、
  安静日低负荷、忙碌日高负荷、**昨天的消息不算今天**（本地日界与预算
  period 同一口径）、`cognitive_load` 与 `band_of(rest)` 逐字一致、
  needs 行缺失时为 None（不猜）、视图不含任何浮点字段、
  无对话天不做社交声称、忙碌日社交能量走低、
  `background_budget` 读真账本/无配置为 None/不为负/读失败为 None、
  **断言库里没有任何 energy 表**、贡献者安静日返回 None、忙碌日出一行、
  高认知负荷单独触发、store 抛错不炸 turn、无 store 时 inert、
  词汇表与框架全部过 `_BODILY_CLAIM` 围栏、三条装配 pin。
- 定向 **196 passed**：上表 + `test_needs_signals`、`test_prompt_registry`、
  `test_persona_self_life`、`test_protocol_surface`、`test_ipc_dispatch`、
  `test_architecture_layers`、`test_core_context_contract`、
  `test_ddl_single_source`、`test_adr_tables`、`test_gateway`、`test_soak`、
  `test_chat_budget`。
- ruff 0.16.8 全范围 `All checks passed!`（先与 `uv.lock` 对过版本，
  否则读数不算证据）。
- `doc_claims.py` **DOC_CLAIMS_OK**，迁移计数仍为 42——**不建表的实证**。
- `generate_protocol.py` 已重生成，`test_protocol_surface.py` 绿；再次重生成后
  `git diff packages/protocol` 仍只有本片那两行（`energy.get` / `energy.state`），
  **零漂移**。
- `perf_all.py --quick` **PERF_ALL_OK**（8 步 23.5s）。
- **全量 pytest 2133 passed / 10 skipped / 3 xfailed**（737s），零失败。
- **LIFE-04 门**：`test_evaluation.py::test_eval_all_memory_quality_reports_stable_
  temporal_case_and_metrics` **1 passed**（65s）——`default` 与 `stress` 两档
  `context_recall == 1.0` 且 stress 档 `abstain_safety`、`importance_target_recall`
  同为 1.0。**新贡献者没有挤掉任何必需上下文项**（§6 第一条风险已量）。
- **真实 WS 端到端**（一次性诊断，非提交物）：起真 Core（`offline-v1`、42 条迁移、
  全 Provider disabled），`auth` → `energy.get` 得
  `{"interaction_load":"low","interaction_count":0,"social_energy":"mid",
  "cognitive_load":"neutral","background_budget":null}`。四条纪律都在读数里：
  零 Provider 下照常回、**无任何浮点字段**（已断言）、无自治预算配置时
  `background_budget` 为 `null` 而非造分母、空库不编造「她很想聊」。

### 7.5 收口时的一次读数修正（不是缺陷，是词汇表本来如此）

真 WS 读数里 `cognitive_load` 是 `"neutral"` 而非 low/mid/high。核对
`presence/needs.py::band_of` 后确认：`neutral` 是 needs 自己的四档之一
（空库时 needs 回中性），spec §3.1「只下发三档」说的是 **energy 自己造的
band**（`interaction_load` / `social_energy`），而 `cognitive_load` 是
**对既有 band 的逐字投影**——投影本来就不该重命名别人的档。
「三档」因此在实现里是 `_band_for_count` 一处定义，而不是投影再夹一次。

`social_energy` 同理：`count == 0` 时取 `mid` 作为**中性档**，这正是
spec §3.1 要求的「无对话天不编造」——空库不声称累、也不声称想聊。

### 7.6 未做（明确不冒充）

- **"影响表达长度"只做了一半**：prompt 里多了一行倾向词，但**模型是否
  因此说短了没有任何度量**。本片不写成"表达长度已受控"。
- **壳侧没有负荷卡**：`energy.get` 命令可达、协议已生成，UI 属 D2。
- **无按天 energy 历史**：无消费者，按 E7 watermark 的同一条纪律不做。
