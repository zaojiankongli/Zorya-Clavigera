# 她自己的生活：生活状态 + 关系阶段 + 亲密分忧（2026-10-12）

状态：**已实现（2026-10-12）**——CompanionLifeStore（迁移 0042）、
life.* IPC 六命令、prompt 一行生活状态、relationship_stage 四档派生与
snippet/get 消费、care_offer 生产者（挚友解锁）挂心跳、壳
CompanionLifeCard + care_offer 标签；验证见 §6。

用户需求原文：「AI 有自己的兴趣爱好、自己的生活、自己的工作、假期、
加班、请假、生病，像独立的人；关系从朋友起步逐渐亲密；亲密后主动帮我
分忧；也能像朋友一样讨论项目、分享生活。」

## 0. 盘点结论（为什么是这三个子片）

- 主动性骨架真实可用（心跳→候选→仲裁→单步自治），但只推进
  companion-owned 项目。
- 关系层只有 trust/familiarity 数值（`relationship_state` 单行 + 事件
  台账），无阶段语义、无下游消费、壳不展示。
- 「她自己的生活」只有 6 条写死 prompt（`SELF_LIFE`）；
  工作/假期/加班/生病数据模型为零；`life.status` 是死枚举
  （messages.py 定义、无 handler、壳不调）。
- 壳 `initiativeKindLabel` 里 `care: "关心提醒"` 是无后端占位。

## 1. 生活状态（CompanionLifeStore，迁移 0042）

### 1.1 数据

```sql
companion_life_state (id=1 单行)
  workday_start/end TEXT '09:00'/'18:00'   -- 她的作息（本地时钟）
  override_kind TEXT NULL                  -- NULL|vacation|sick_leave|personal_leave|busy
  override_note TEXT NULL                  -- 一句话说明（可展示）
  override_until TEXT NULL                 -- ISO；NULL=手动清除为止
  updated_at TEXT
companion_interests
  id TEXT PK, label TEXT, kind TEXT        -- hobby|work|taste|routine
  note TEXT NULL, strength INTEGER 0-100   -- 随交互演化（分享生活时命中+1）
  last_touched_at TEXT, created_at TEXT
```

### 1.2 派生状态（单一函数，本地日历）

`derive_life_state(now) -> {phase, override, summary}`：

- 无覆盖：按 workday 边界给 `working / overtime（18-23 点工作时段外延）/ resting`；
  周末默认休（本地 weekday ≥5 → `off_duty`）。
- 有覆盖且未过期：`vacation / sick_leave / personal_leave / busy` 顶替
  phase；过期后作废（读时派生，不写回——过期是时间函数不是事件）。
- `summary` 是一条用户可读中文（「今天在休假」「这个点在赶工」）。

**不假装有身体（硬约束）**：状态与可用性可以是真的（「我今天休息」
指她的工作安排），身体感受不可以（「我发烧了」永远不生成）。override
的 note 由设置者给（用户经 IPC 设置，或未来她自己），Core 生成的 summary
措辞走「在/不在、忙/不忙」词表，不走感觉词表。persona 的
`_BODILY_*` 围栏原样有效。

### 1.3 IPC（复活死枚举 life.status）

- `life.status` → `{phase, override, summary, workday, interests: [...]}`
  （读时派生，永不抛错）。
- `life.override.set {kind, note?, days?}` / `life.override.clear`。
- `life.workday.set {start, end}`（HH:MM 校验）。
- `life.interest.add {label, kind, note?}` / `life.interest.touch {label}`
  （命中已有则 strength+1——「分享生活」时她记下并逐渐「更懂这个话题」）。

### 1.4 prompt 消费

`render_self_life` 注入前追加一行生活状态（在既有 SELF_LIFE 预算内，
一行封顶，防止上下文挤占——这是 11.4 量过的教训）。她被问「你最近
在干嘛」时模型有真数据可答。

## 2. 关系阶段（派生，不新表）

`relationship_stage(trust, familiarity) -> 新识|朋友|挚友|默契`
（阈值：trust≥0.75 且 fam≥0.5 → 默契；trust≥0.6 且 fam≥0.3 → 挚友；
trust≥0.45 → 朋友；否则新识）。初始值 0.5/0.1 → 朋友，符合
「刚开始是朋友」。

消费点（都是既有钩子的参数化，不是新机制）：

1. `relationship.get` 与 `relationship.prompt_snippet` 加 `stage` 字段
   （snippet 措辞随阶段：新识克制、朋友自然、挚友主动、默契省话）。
2. TTS style line（`_tts_style_line`）的 temperature 随阶段升。
3. 壳「她的卡」展示阶段名（朋友/挚友…），不展示数值（延续
   「非商品分数」约定）。

## 3. 亲密分忧（care_offer 候选，挚友解锁）

新生产者（挂进 `run_life_producers`，复用 source_evidence 纪律）：

- 条件：`relationship_stage ∈ {挚友, 默契}` **且** 存在停滞
  （≥3 天）的 `owner != companion` 项目下一步。
- 动作：提议 `care_offer` 候选（reason：「XX 停了几天了，要不要我帮你
  推进？」），仲裁浮出后用户 `initiative.decide`——**同意**才把该步
  归她（复用 companion consent 通道），拒绝则记事件并静默。
- 自动执行闸不动：`only_companion_projects=True` 保持——分忧的形状是
  「她主动开口问 + 你点头」，不是「她替你花项目」。这正是设计文档
  （activity_autonomy 注释）要求的通道。
- 候选 kind=`care_offer` 正好接上壳里已有的 `care: "关心提醒"` 占位
  标签（换文案为「主动分忧」）。

## 4. 不做什么

- 不做 Needs/Energy/Agenda（goals-life spec §2/§7/§8）——那是独立
  大片；本片只要「状态真实可问、可演化、可展示」。
- 不做仪式触发（ritual 无 source 列的设计决定维持）。
- 不做自动生病/自动假期生成器（覆盖只能由用户设置或未来她经同意
  提议）——「她有时生病」以「用户可设置 + 她的叙述承认该状态」起步，
  防止 Core 编造自己的身体史。
- 不动 chat 预算、不动模型面路由。

## 5. 验收口径

1. `life.status` 三态正确：工作时段/加班/休息 + 周末；覆盖设置后顶替、
   过期自动失效（时间函数）。
2. 关系阶段随事件台账迁移（谢谢+0.03 的既有信号推动 朋友→挚友 需要
   可测的时间压缩或直接置数）。
3. 挚友 + 停滞用户项目 → `care_offer` 候选产出且带 source；朋友阶段
   同条件不产出。
4. 壳「她的卡」显示 phase/summary/兴趣/关系阶段；`initiative` 面板
   care 文案不再是占位。
5. 既有全量 pytest / ruff / shell build / e2e 绿。

## 6. 实现与验证（2026-10-12）

### 6.1 落地映射

- **§1** `presence/companion_life.py`（CompanionLifeStore）+ 迁移
  `0042_companion_life`（MIGRATION_IDS 现 41 项，handoff §6.113 已同步）；
  `life.status / override.set / override.clear / workday.set /
  interest.add / interest.touch` 六命令（LIFE_* 枚举，`life.status` 死枚举
  复活）；`runs._prompt_self_life` 在 SELF_LIFE_TEXT 后追加恰好一行
  `当前生活状态：…`（预算纪律：测试断言新增行数 == 1）。
- **§2** `relationship_stage()` 四档 + `RelationshipPromptView` 加
  `familiarity` 字段（一次查询同取，prompt_snippet 语句数 4→1，
  test_perf_hotpaths 顺带更新并更快）；`relationship.get` 载 `stage`；
  snippet 阶段措辞替换原「信任带」行。
- **§3** `run_care_offer_producer`（life_loop）挂心跳（`挚友/默契` 解锁；
  跳过 companion 项目与无 source 步）；B3 `project_next_step_stalled`
  收紧到 `owner="companion"`（`stalled_next_steps` 加 owner 参数，
  None 兼容旧调用）——此前 shared/user 停滞步也生成自动执行候选，
  只能在 only_companion 闸前空转，属噪声修复。
- **壳** `CompanionLifeCard.vue`（phase 徽章 + summary + 关系阶段行 +
  兴趣 chips，展示层不显示数值分）挂 App.vue 聊天页；
  `initiativeKindLabel` 增 `care_offer: "主动分忧"`。

### 6.2 实现期抓到的真问题

- **override note 不进 summary**：初版把用户填的 note（如「重感冒」）
  拼进 summary，persona 围栏当场拦下（`reply_claims_lived_experience`
  匹配「感冒」）——note 是设置者写给自己看的 UI 字段，她转述就会变成
  身体状态声明。修正：summary 只用词表（availability vocabulary），
  note 独立字段返回。测试双向固定：summary 过围栏、note 不在 summary 里。
- **高信任 ≠ 挚友**：初版测试断言 `stage(0.9, 0.2) == 挚友`，与实现
  （朋友）冲突后想清楚：挚友需要信任**和**共同经历积累，只信不熟是
  朋友。测试按此语义修正——这正是「慢慢发展」的产品意图。

### 6.3 Verification

- 新增 `tests/test_companion_life.py` **14 条**：阶段梯/初始朋友、
  payload+snippet 载阶段、四相态钟派生（周一工作/加班/深夜/周六）、
  覆盖顶替+时间过期+清除、workday 窗口与校验、兴趣增长与种类校验、
  care_offer 三档解锁/自有项目与无源跳过/source 血缘、B3 收紧、
  life.* IPC 往返（含 bad kind 拒绝）、prompt 一行纪律。
- 对齐更新 4 处既有测试（均为行为变更的预期断言迁移）：
  initiative_producers（companion+consent）、relationship（阶段措辞）、
  perf_hotpaths（snippet 文案 + 语句数 4→1）、life_loop（import 块形状）。
- `uv run pytest -q`：**1998 passed, 10 skipped, 3 xfailed**（全量）；`ruff` 绿；
  `doc_claims` 绿（handoff 迁移计数 41 同步）；`shell_build`、
  `e2e_ui`、`acceptance_smoke` 绿。
- 未做：真模型下「她用生活状态口吻回答」的对话级验收（offline 冒烟
  通过；语感验收归 persona 质量片）；兴趣 touch 的自动来源（目前是
  显式 IPC，从聊天中识别话题归记忆片）。
