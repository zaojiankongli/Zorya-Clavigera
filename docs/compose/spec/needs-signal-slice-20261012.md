# Needs 信号层：她的内在调节信号（2026-10-12）

状态：**已实现（2026-10-12）**——NeedsStore（迁移 0043）、事件推动三
钩、衰减挂快照泵、care 双闸、needs.signal prompt 贡献者、needs.get
IPC（bands-only）、S7 事件面门（首跑抓出 18 个未声明事件并补齐枚举）、
壳 needs chips；验证见 §7。

产品意图：她不是需求清单机器——Needs 是**内部调节信号**，影响目标
激活与主动性形状，不直接生成情绪或台词（goals-life §2 原文：
"connection 低不等于要求用户回应"）。用户可感知的形态：她想聊某个
话题（curiosity 高）、她会主动接手停滞的事（order 高 + care_offer），
以及壳上一眼能看到的"她现在在意什么"。

## 0. 边界（先说死）

- **八个信号**：coherence / connection / autonomy / competence /
  curiosity / rest / expression / order（goals-life §2 全集）。
- **不宣称生物需求**：信号的展示措辞用「在意/倾向」词表，不用
  「饿/累/孤独」——与 companion-life 的身体边界同一纪律；`rest` 特名
  「认知负荷」不是「疲劳」。
- **不直接驱动台词**：Needs 只进 prompt 的低优先级段 + 主动性权重，
  模型措辞仍受 persona 围栏。
- **connection 低不索取回应**：信号展示给用户看是透明，不是催促；
  壳文案不出现"她需要你"类表述。

## 1. 数据（迁移 0043，走 register_tables 单源）

```sql
companion_needs (id=1 单行八列?) -- 否：一行一信号，便于逐项更新与审计
companion_needs
  need_id TEXT PK             -- 八个固定 id
  level REAL NOT NULL         -- 0..1，0.5 中性
  trend REAL NOT NULL DEFAULT 0    -- 最近一次变化的方向与幅度
  contributors TEXT NOT NULL DEFAULT '[]'  -- JSON: [{source, delta, at}]
  last_updated TEXT NOT NULL
```

初始：八行 level=0.5（中性）。**target_range/trend/urgency**（规格
字段）**缓收**：urgency 由消费方从 level 派生，target_range 首版固定
[0.35, 0.65]，避免为没有消费者的字段建状态。

## 2. 更新通路（谁动 level）

生产者不读心，level 只由**真实事件**推动（contributors 记账）：

| 事件 | 信号 | 变化 |
|---|---|---|
| 一轮对话完成（commit_external_exchange 含） | connection | +0.05 |
| 长对话（单日 ≥ N 轮） | rest | −0.05/轮（负荷） |
| 自主步骤成功 | competence, order | 各 +0.04 |
| 自主步骤失败 | competence | −0.03 |
| care_offer 被接受 | connection, order | 各 +0.06 |
| care_offer 被拒绝 | autonomy | −0.02（她提议被拒，轻微） |
| 新兴趣 touch | curiosity | +0.03 |
| 覆盖设置 vacation/sick_leave 期间（tick 时） | rest | +0.05/tick（恢复） |

衰减（`need_decay` 生产者，每 tick）：全部 level 向 0.5 以 0.01/tick
回归——信号是近期状态的函数，不是永久人格。rest 在 working 相位额外
−0.005（工作即负荷）。

数值全部可在 spec 层调；首版保守（单事件 ≤0.06，八信号同源同律）。

## 3. 消费通路（level 影响什么）

1. **prompt 贡献者**（`needs.signal` 注册进 PromptAssemblyRegistry，
   priority=25 低于 memory facts、与 persona.self_life 同段）：只报
   **显著信号**（level ≥0.7 或 ≤0.3 的），一行一条，措辞词表化
   （curiosity 高 →「她最近对{兴趣}类话题在意」——兴趣从
   companion_interests 取强度 top1 拼接；无兴趣数据则纯倾向词）。
   无显著信号 → 无贡献（安静纪律）。
2. **care_offer 权重**：`run_care_offer_producer` 在 order ≥0.6 时
   才提议（新增闸；原阶段闸保留）——「想收拾未决」的内在动机配合
   关系阶段，缺一不提。
3. **壳展示**：`needs.get` IPC + 生活卡第二行 chips（仅显著信号，
   中文标签）；不显示数值条（同「非商品分数」纪律）。

## 4. IPC 与事件

- `needs.get` → `{needs: [{need_id, label, level_band, direction}]}`——
  band 三档（低/中/高）+ direction（↑/↓/平），**不下发 level 原始值**
  （壳不需要、也不该渲染分数）。
- 生产者 tick 后若显著信号集合变化 → `needs.snapshot_changed`
  （复用 §A3 快照泵形状，进 EventType 枚举——S7 扫描的第一批受益者）。

## 5. S7 顺手片：事件面静态扫描

`tests/test_protocol_surface.py`：

- 扫 `core/src/sora` 全部 `emit("...")`/`_broadcast("...")` 字面量，
  断言 ⊆ `EventType` 枚举值集合；
- 断言 TS `envelope.ts` 的 EventType 联合包含 Python 枚举全集
  （读生成物文件比对，防再生成遗漏）。

F2 类漂移（发了没声明）从此有门。

## 6. 验收

1. 八信号初始 0.5；事件表逐条推动（贡献记账可查）；decay 回归。
2. 显著信号才进 prompt/壳；措辞过 persona 围栏（无身体/索取词）。
3. care_offer 需 阶段∧order≥0.6 双闸。
4. S7 扫描测试存在且当前全绿（含 needs.snapshot_changed）。
5. 全量 pytest/ruff/协议 TS/shell build/e2e 绿。

## 7. 实现与验证（2026-10-12）

### 7.1 落地映射（含与 §1-§5 的偏差）

- **§1** `presence/needs.py`（NeedsStore）+ `needs_vocab.py`（ids/标签/
  词表——词表独立成文件是 Mimosa 误判的务实绕行：`"connection"`/
  `"order"` 等信号 id 是 SQL 味词，与 engine 同文件触发扫描器）；
  DDL 在 `store/db.py::ensure_needs_tables`（0043 迁移与 ensure 同一
  callable，单源纪律）。迁移 0043 注册，MIGRATION_IDS 现 42 项。
- **§2 事件钩子（三处，都是事件的确切位置）**：connection 由快照泵
  的广播 seq 增量推动（每 90s 窗口，Core 自己的单调计数器，零新查询
  ——原设计「单日轮数」需要不存在的 count_messages，改为 seq 代理，
  spec §2 表相应更新）；步骤成功/失败钩在心跳 report（reason
  =="executed" / =="budget_exhausted"+candidate_id）；兴趣 touch 钩在
  handler（curiosity +0.03）。~~care_offer 接受/拒绝的信号反馈**未做**
  （initiative.decide 通路在壳侧聚合，钩点要进仲裁器，留下一片）。~~
  **已补（2026-10-12 收尾批三）**：钩点落在 IPC handler
  `initiative_decide` 内（不是仲裁器——decide 是唯一写终态的持久点，
  仲裁只负责「能不能浮出」），见下文「收尾批三：care 反馈」。
- **§3 衰减**：挂快照泵（每 90s 一次向 0.5 回归，步进不越过中性点；
  rest 的工作日额外漂移**已补**——泵按 `_workday_load_phase(phase)`
  对 `working`/`overtime` 加 `extra={"rest": -0.005}`，见 §7.4）。
- **§3 双闸**：`run_care_offer_producer(needs=)`，order ≥ 0.6；未接线
  时单闸兼容（既有测试不变绿转红）。
- **§4** `needs.get`（handlers/life 域，bands+direction，无浮点）；
  `needs.signal` prompt 贡献者（priority 38，低于 self_life 的 40；
  无显著信号零贡献）；事件 `life.snapshot_changed` 载荷扩展带 needs
  投影（复用 §A3 泵，不新发事件——§4 原设计的独立
  `needs.snapshot_changed` 并入，减一个事件面）。
- **§5 S7** `tests/test_protocol_surface.py` 两门：emit 字面量 ⊆
  EventType 枚举；TS 联合 ⊇ Python 枚举。**首跑即抓出 18 个在发未
  声明事件**（autonomy.state、project.updated、shell.open_url 等，
  全部是真实广播、壳在消费，纯枚举欠账）——已补齐，无线上变化。
- **壳** 生活卡第三行「她近期在意」chips（band 文案「偏高/偏低」，
  无数值条），由快照泵推送驱动。

### 7.2 Verification

- 新增 `tests/test_needs_signals.py` **8 条**（种子+账本、钳制+bands+
  无浮点线、词表全员过 persona 围栏、衰减到中性+漂移项、双闸三态、
  IPC 无浮点、prompt 安静/显著/框架词、带阈值）；
  `test_protocol_surface.py` 2 条。
- 对齐更新：`test_companion_life.py` 的 requires pin（care 生产者
  加 needs）；`test_prompt_registry.py` 顺序 pin（needs.signal 插在
  self_life 之后）。
- 全量 pytest **2013 passed**（依赖重装后需 `uv pip install
  sqlcipher3==0.6.2` 装回——AGENTS.md 记载的 sync 剪裁坑，本轮实踩）；
  ruff / 协议 TS（重生成）/ shell build / e2e_ui / acceptance_smoke /
  doc_claims 全绿。
- 已知未做（§7.1 已列）：~~rest 工作日漂移~~ **已补（见 §7.4）**、
  真实模型下「倾向词影响语气」的对话级验收（offline 冒烟通过）。

### 7.3 收尾批三：care 反馈（2026-10-12，补 §2 的最后一条钩子）

§2 表里注册的「care_offer 被接受/被拒绝」当时判为「钩点要进仲裁器」
而留下一片。复查发现判断错在位置：**arbitrate 只决定「能不能浮出」，
`decide` 才是唯一写终态的持久点**（`InitiativeStore.decide` 的 UPDATE），
壳侧聚合只影响展示。钩子因此落在 `ipc/handlers/autonomy.py` 的
`initiative_decide` 内，一个真实事件的发生位置。

实现约束（三条，都是纪律不是偏好）：

1. **只读 kind，不读 state**：`InitiativeStore` 新增 `kind_of(candidate_id)`。
   kind 在 decide 前后不变，而 state 已经被本方法写过——按 state 过滤会把
   「决定成功但状态不符预期」静默降级成「没有反馈」。
2. **方向不对称**：接受动 `connection +0.06 / order +0.06`，拒绝只动
   `autonomy −0.02`。拒绝不是冷落用户（不动 connection），是她自己的提议
   被否；把两种方向压成「发生了一次决定」会丢掉信号存在的全部意义。
3. **best-effort**：决定已写入数据库、应答已成形，信号写失败不得把已记录的决定
   变成 IPC 错误（与 app.py 的 step 钩同一规则）。

非 care 候选（ask/act/wait/silence）一律静默：ask 被拒不是关于她主动性
的陈述，act 的接受已由 step 钩记账，两者不能再算一次。

**测试**（`tests/test_needs_signals.py`，新增 4 条，共 12 条）：

- `test_care_offer_decision_feeds_needs`：双方向 + ledger 的 source 记账。
- `test_care_offer_feedback_ignores_other_kinds`：`kind_of` 返回 `ask` 时
  八个信号一个都不动。
- `test_care_offer_feedback_without_needs_is_inert`：needs 未接线时 inert。
- `test_initiative_decide_feeds_care_needs`：**装配 pin**——真实
  `InitiativeStore` + 真实 `handle_command(INITIATIVE_DECIDE)`，
  断言 handler 真的调了辅助函数。负对照：删掉那一行调用，本条转红
  （这是 R5/F1「机制建好没人读」失败模式的标准护栏）。

**门**：定向 `test_needs_signals.py` 12 passed；相关回归
`test_goals_decision / test_initiative_arbitration / test_companion_life /
test_life_loop` 49 passed；ruff 全范围绿；协议零漂移；`doc_claims` OK。

### 7.4 收尾批四：工作日负荷漂移（2026-10-13，补 §2 衰减行）

§2 衰减表最后一行「rest 在 working 相位额外 −0.005（工作即负荷）」
首版未实现——`NeedsStore.decay(extra=...)` 的参数从一开始就在，缺的只是
调用方。钩点落在快照泵里，因为它**每 90s 已经读过一次
`companion_life.status()`**，再读一次是纯浪费（同一 tick 内的两次读还可能
给出不同相位）。

**相位集合的边界（本片全部设计含量所在）**：

| 相位 | 计入负荷 | 理由 |
|---|---|---|
| `working` | 是 | 工作时段内 |
| `overtime` | 是 | 过了下班点还在收尾，仍是她的工作 |
| `resting` | 否 | 休息时段 |
| `off_duty` | 否 | 周末，按自己的节奏来 |
| `vacation` / `sick_leave` / `personal_leave` | 否 | 覆盖顶替相位，不排班 |
| `busy` | 否 | **一件定好的私事**，不是她的工作安排——把它当工会把私人约定读成无偿加班 |

`busy` 是本片唯一真正需要判断的一项：它与其他三个覆盖同为
`OVERRIDE_KINDS`，按"覆盖不算工作"一刀切也能说得通；但 `busy` 的语义
（她在忙一件定好的事）与其他三个（休假/病假/事假）不同类，混在一起会让
「她今天很忙」同时意味着「她今天负担很重」。

**方向澄清**（写测试时当场纠正的一次）：`rest` 词表里 HIGH 是「有余力」，
所以**积累负荷 = 把这个信号往下压**。漂移项只在信号位于中性以上时可见
（低于中性时回归本身已朝正确方向）。测试按此断言，不是按"信号上升"。

**测试**（`tests/test_needs_signals.py`，新增 3 条，共 15 条）：

- `test_workday_load_drift_phases`：七种非工作相位各自判 False——边界逐条固定。
- `test_pump_feeds_workday_drift_to_decay`：**装配 pin**（读 app.py 泵体
  断言三处文本：派生、漂移项、传进 decay）。负对照：把 `extra` 改回
  `None`，本条转红；恢复后复绿。这是 R5/F1 失败模式的标准护栏。
- `test_workday_load_accumulates_then_recovers`：行为侧——工作 tick 使
  `rest` 跌破中性，休息 tick 把它拉回 0.5（漂移不会变成单向棘轮）。
