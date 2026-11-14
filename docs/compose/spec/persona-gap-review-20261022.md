---
feature: persona-gap-review
status: 审计报告（只读源码，未改动任何实现）
updated: 2026-10-22
---

# 人味对话缺口审计：设计稿 × 引擎（2026-10-22）

> 目标对齐用户原话：「**模拟正常和人的聊天，不仅仅是普通聊天，是做成和人一样的**」。
> 这份文档**不是**实现切片，**不改**源码、测试、其它文档。它只回答一件事：
> **人格标尺里写着的"像人"，引擎里到底哪几处没落地。**

## 0. 审计范围与边界

- **只读**。唯一写入的文件就是本文。证据全部给到 `文件:行`，没有实现的地方写「没有」。
- **快照时刻**：2026-10-22 12:45–13:05（+08）。审计期间这三个文件**持续被 Lead 修改**：
  `core/src/sora/persona/initiatives.py`、`application/initiative_speaker.py`、
  `application/conversation.py`（另有 `core/scripts/eval_persona_dialogue.py`、`app.py`）。
  因此凡引用这些文件的行号**只是快照**，最后一次核对在 13:05；**以代码为准，不以本文行号为准**。
  本文**不复述**它们正在做的改动。
- **主动排除（Lead 正在实现，避免撞车）**：`clock.late` / `idle.long` / `relationship.neglect`
  这三条**按时间/按沉默主动说话**的链路。文中出现它们时只作为「不在本审计范围」的边界标注，
  **不给建议、不评价**。
- **判词归属**：自然度、像不像人、盲评打分**只能归人看**。本文 §4 逐个点出哪些"指标"
  其实是契约检查或数据集自查，**不能用它们冒充人味结论**。

## 1. 方法

沿 `docs/persona/` 的四份内容标尺（character.md / system-prompt.md / diary-samples.md /
initiatives.json）与产品规格 §3.2 §4.3 §7 逐条对照三处引擎承载：

1. **生成侧**——真正进提示词的文本：`persona/registry.py`（静态块 + 可丢贡献者）、
   `persona/assembly.py`（运行时槽位）、`runtime/prompt.py`（21 个贡献者的优先级表）、
   `cognition/relationship.py`（阶段语气）；
2. **状态侧**——决定她"此刻是什么状态"的家伙：`mood_state` / `relationship_state` /
   `energy` / `life_day`；
3. **验证侧**——`evals/persona_dialogue_v1.json`（10 个 case）、`persona/dialogue_eval.py`、
   `scripts/eval_persona_dialogue.py`、`scripts/compose_persona_review.py`、
   `dist/persona-blind-review-20261022.md`。

---

## 2. 缺口清单

### G-01 她的"现在"是一句常量：状态段没有情绪、没有精力、没有"正在做"

> **2026-10-22 情绪线已落地**（P-97）：`mood_state` 的 valence/arousal 现在有一行
> **可丢的倾向词**进提示词（中性 / 过期 / 坏行都不加），离线 seeded case 量到它真的进了
> 真回合的提示词。见 `docs/compose/spec/persona-mood-20261022.md`。
> **「正在做」那半**（当天在做什么进状态段）仍由 life.today / self_life 各自贡献，
> 没有折进状态段——本文保留当时量到的缺口记录。

**设计稿原文**
- `docs/persona/system-prompt.md:20`：「| 2 | 当前状态 | Emotion + Life 快照 | **每轮** |」
- `docs/persona/system-prompt.md:34-38`：「【你现在的状态】／情绪：{{emotion_label}}（愉悦 {{p}} / 兴奋 {{a}} / 掌控 {{d}}）／精力：{{energy}}/10／你正在：{{current_activity}}」

**引擎现状**
- `persona.current_state` 是一个**静态字符串**：「可使用本轮提供的记忆与状态；没有可靠依据时承认不确定。」
  它每轮都一样，**不含情绪、不含精力、不含正在做的事**。
- 有一个可以覆盖它的口子 `extra_state`，**生产路径上没有任何调用者**（`build_persona` 的
  `extra_state` 参数在全仓只有定义处三行）。
- 精力、当天做过什么、她自己的生活**各自都有贡献者**（`energy.load` / `life.today` /
  `persona.self_life`），**只有情绪没有**。
- 情绪的**数据是存在的**（`mood_state`，valence/arousal），而且已经被用于**声音**
  和 **IPC**，只是没进**话**。

**证据**
- `core/src/sora/persona/registry.py:91`（`CURRENT_STATE_TEXT` 定义，`:195` 重复定义同一串）
- `core/src/sora/persona/assembly.py:44-45`（`current_state` 槽）、`:75-83`（`extra_state`，仅定义）
- `core/src/sora/runtime/prompt.py:153-399`（21 个 `PromptAssemblySpec`，**没有** mood / emotion 一项）
- `core/src/sora/runtime/contributors.py`（21 个函数，**没有**情绪读取）
- `core/src/sora/cognition/emotion.py:103-112`（`current_mood()` 读 valence/arousal）
- `core/src/sora/ipc/handlers/voice.py:44-55`（把 mood 转成语气词喂 TTS）
- `core/src/sora/ipc/handlers/self_model.py:26-34`、`:39-43`、`:138`（`mood.get` IPC 暴露给壳）
- 反证：`core/src/sora/runtime/contributors.py:145-153` 的 `committer_snapshot` 明说
  「下方记忆、**关系、情绪**与关怀附件均来自同一已提交状态」——**它点名的那份"情绪"在提示词里并不存在**。

**建议**
- 模块：新增 `runtime/contributors.py::mood_line(emotion, ...)` + `runtime/prompt.py` 注册
  `persona.mood`（`priority=44`，**必须 < `MEMORY_FACT_PRIORITY=70`**，与 `persona.self_life`(40)、
  `persona.output_rules`(45) 同带）；词表放 `persona/registry.py` 的声明表（沿用 `SelfLifeEntry`
  的形状：条目化、可被围栏检查），**不要让模型自由发挥情绪词**。
- 测试形状：`test_prompt_mood_line_is_below_user_facts`（断言 `spec.priority < 70` 且
  `required is False`）；`test_mood_line_quiet_when_neutral`（空闲时贡献 None，沿用 `energy.load`
  的 quiet discipline）；**变异测试**：把 priority 抬到 71，紧窗口轨迹里用户事实被挤掉 → 必须红。
- 归属：**自动可测**（契约与优先级）；「这句话听起来对不对」**只能人看**。
- **收益 高 / 成本 低**（数据都在，只缺一个贡献者 + 一张词表）。

---

### G-02 「她不会 7×24 秒回」没有表达通道：迟到这件事没有语义

> **2026-10-22 两半都落地了**（P-109）：**作息/忙时**那一半是 human-pacing A 早就有的
> （停车/交付 ✓）；**回合内慢首 token** 这一半现在有 `conversation.typing` **状态行** ✓
> （语料 `self.busy` 那句 ✓，阈值 10 秒可配 ✓，**不建消息行** ✓、**首字节到达即撤销** ✓），
> 壳那行灰字显示它 ✓。见 `docs/compose/spec/slow-reply-notice-20261022.md`。
> 本文保留当时量到的缺口记录。

**设计稿原文**
- `docs/persona/character.md:35`：「不会 7×24 秒回。她在忙就是忙，**回得慢会说明原因**。」

**引擎现状**
- 回合是同步流式：用户发一条 → 一个 `ActiveRun` → 一条回复。**没有"她在忙/稍后回"的中间语义**。
- 唯一表达"我在忙"的语料是 `self.busy`（`trigger="chat.user_interrupt"`），而
  `chat.user_interrupt` **没有任何接线**：`initiative_speaker.py` 目前接的是**启动两条**
  （`app.first_launch` / `app.launch`）与 **Lead 正在做的时钟/沉默三条**
  （`clock.late` / `idle.long` / `relationship.neglect`，本文不评价），
  `chat.user_interrupt` 与其余触发仍未接线。
- 时间维度上唯一的迟到表达是 `temporal.absence`，但它**要 ≥ 1 天才说话**。

**证据**
- `core/src/sora/persona/initiatives.py`（快照版）`self.busy` 条目存在；
  `core/src/sora/application/initiative_speaker.py:236-245`（启动触发）与
  `:136-165`（Lead 新增的三条时间触发，快照）——**没有 `chat.user_interrupt`**
- `core/src/sora/runtime/contributors.py:289-291`、`:345-355`（`_ABSENCE_WORTH_SAYING = 86400.0`，
  不足一天返回 None）
- `docs/compose/spec/initiative-speaker-20261022.md:71-74`（「十五种触发只接了两种」）

**建议**
- 模块：**不要把这条塞进时钟块**（那是 Lead 的域，且 `chat.user_interrupt` 不在禁止三项里）。
  建议做成**回合内语义**：`RunController` 在首 token 超阈值时先发一条 `self.busy` 语料行
  （`produced_by="initiative"`），再接正文；阈值本身走配置，不做秒级承诺。
- 测试形状：`test_slow_first_token_says_waiting_line`（假 provider 首 token 延迟 → 断言先出一条
  `self.busy` 家族的短句，再接正文，且两者同一 `run_id`）；
  `test_fast_turn_says_nothing_extra`（负对照：不延迟时不许冒出多余气泡）。
- 归属：**自动可测**（有没有那条消息、有没有多出一条）；语气**只能人看**。
- **收益 中高 / 成本 中**（要动流式首包路径，风险高于 G-01）。

---

### G-03 关系阶段几乎不因"聊天"推进：三个可数指标只落地了半个

> **2026-10-23 「关系会长」也落地了**（P-113）：**普通回合**一步 +0.0005 ✓，
> **天数/轮次/共同完成**抬**熟悉度天花板** ✓（0.10 底 + 三维各封顶 0.20、总 0.90 ✓），
> **trust 一个字不动** ✓（1000 轮也到不了「挚友」，权限仍只由真实信号挣 ✓）。
> **2026-10-23 「自定义称呼」也落地了**（P-119）：**设置里有一条入口** ✓
> （`relationship.call_name.get/set` ✓ + 壳的「她怎么叫你」卡片 ✓ + e2e 第 18 步 ✓），
> 写的是**和聊天同一种 name 事实** ✓（**不是第二份状态** ✓，聊天里的纠正仍然会覆盖 ✓），
> 读到的是**和提示词同一个解析器** ✓。
> **G-03 到此全部落地** ✓：三个可数指标可读 ✓（P-104）、反向 ✓（P-105）、称呼随阶段 ✓（P-106）、
> 主动额度随阶段 ✓（P-107）、关系会长 ✓（P-113）、自定义称呼 ✓（P-119）。
> 见 `docs/compose/spec/relationship-growth-20261022.md` 与 `docs/compose/spec/call-name-setting-20261023.md`。

> **2026-10-22 三个数已落地**（P-104）：`activity_metrics` 从**已有行**读
> 有效互动轮次 / 相处天数 / 共同完成事项（done 项目），`relationship.history`
> 把那一句放进提示词（新装安静、零项省略、priority 60 在事实之下）。
> **阶段阈值没有动**（§92）；**反向与称呼随阶段仍未做**。
> 见 `docs/compose/spec/relationship-history-20261022.md`。本文保留当时量到的缺口记录。
>
> **2026-10-22 反向那一半也落地了**（P-105）：沉默 ≥3 天按天扣信任/熟悉（有宽限、有上限、
> 一段缺席只扣一次），阶段**真的会降**；「说出来」仍归语料 `rel.cold_shoulder`。
> **称呼随阶段仍未做**。见 `docs/compose/spec/relationship-absence-decay-20261022.md`。
>
> **2026-10-22 称呼也落地了**（P-106）：四个阶段各一句**称呼分寸**进可丢的提示词
> （陌生不许昵称 / 熟悉用昵称 / 好友偶尔尾音 / 默契允许半句），顺序与标尺一致。
> **「自定义称呼」和「主动性按阶段」仍未做**。
> 见 `docs/compose/spec/relationship-address-20261022.md`。
>
> **2026-10-22 主动性按阶段也落地了**（P-107）：新识 1 / 朋友 2 / 挚友 4 / 默契 5，
> **预算当硬上限**（阶段只往下压）；「自定义称呼」仍未做。
> 见 `docs/compose/spec/initiative-stage-cap-20261022.md`。

**设计稿原文**
- `docs/persona/character.md:55-56`：「阶段由三个可数指标推进：**有效互动轮次 + 相处天数 + 共同完成事项数**。」
- `docs/persona/character.md:58-63`：阶段表的 **称呼** 列（你/用户昵称 → 昵称 → 昵称/偶尔带尾音 → 自定义称呼）
  与 **主动性** 列（极少 → 一天 1–2 次 → 一天 3–5 次 → 更高频）。
- `docs/persona/character.md:65`：「反向也要能发生：长期冷落、被敷衍、发生冲突，亲密度会掉。」
- `docs/persona/character.md:67-70`：共同经历「**你和她一起做成的一件事，或者你说的、她记下来并且后来又提起的一件事**」。
- `docs/spec/desktop-companion-revival.md:92`：「阶段可以用于表达，**但不能由聊天轮数直接推导所有权限和行为**。」

**引擎现状**
- 阶段 = `relationship_stage(trust, familiarity)`，**只看两个浮点数**；
  「相处天数」「共同完成事项数」**没有实现**。
- 这两个数**几乎不因聊天变化**：每轮用户消息都会调 `ingest_user_signal_on`，但只有
  **5 个正则**命中才动：谢谢/感谢/多谢、你很烦/别这样…、别叫我/不要叫我…、对不起/抱歉、
  没关系/理解。**普通聊天一千轮，trust 0.5 / familiarity 0.1 一动不动 → 永远停在「朋友」。**
- `familiarity` 是**单调 +0.01**（任何一次命中都加），**没有反向**；跌只靠 `_COMPLAIN` 的 -0.06。
- 阶段只影响**一句语气**（`_STAGE_VOICE`），不影响**称呼**、不影响**主动频率**：
  称呼是 `assembly.py` 里一句与阶段无关的 `_NICKNAME_TEXT`；主动额度是**全阶段同一个**
  `DAILY_INITIATIVE_CAP = 5`（标尺的阶段表说「熟悉 一天 1–2 次」，引擎允许 5 次）。

**证据**
- `core/src/sora/cognition/relationship.py:33-40`（`relationship_stage(trust, familiarity)`）
- `core/src/sora/cognition/relationship.py:13-17`（五个正则）
- `core/src/sora/cognition/relationship.py:302-349`（`ingest_user_signal_on`：只认这些信号，其它 `return None`）
- `core/src/sora/cognition/relationship.py:241`（`fam = _clamp(float(row[1]) + 0.01)`，单调）
- `core/src/sora/runtime/runs.py:2452-2460`（每轮调用 `ingest_user_signal_on`）、`:2649-2655`（fallback 同）
- `core/src/sora/cognition/relationship.py:44-49`（`_STAGE_VOICE` 四行语气）
- `core/src/sora/persona/assembly.py:15`（`_NICKNAME_TEXT`：一句、与阶段无关）
- `core/src/sora/persona/initiatives.py:113`（`DAILY_INITIATIVE_CAP = 5`，全阶段同一值；快照，见 §0）
- 「相处天数」：全仓 `grep days_together|days_known|相处` **命中的只有两处文案**，没有计数实现。
- 共同经历：`episodes.list_open` / `temporal.landmarks` 能把经历**喂进提示词**
  （`prompt.py:279-287`、`:340-348`），但**不参与阶段推导**；且
  `registry.py:199` 的约定是「**不宣布 Shared Episode**；共同经历需要后续记忆/共同注意契约」。

**建议**
- 模块（分三步，互不阻塞）：
  1. **可数指标表**：`cognition/relationship.py` 旁新增声明的指标表（`first_met_at`、
     `effective_turns`、`shared_done_count`），存 `relationship_metrics`（同步 ADR §5 表组，见 AGENTS.md 门禁）。
  2. **阶段推导加维度**，但**遵守产品规格:92**：轮数与天数只**抬熟悉度上限**，不直接改权限；
     共同完成事项进 `shared_done_count`（来源必须是 `episodes`/`activity` 里真实完成的行，**不许按轮数补造**）。
  3. **称呼随阶段**：`assembly.py` 的 `_NICKNAME_TEXT` 改成阶段派生的声明表（陌生→"你"、熟悉→昵称、
     好友→昵称偶尔尾音、亲密→自定义），并用 `character.md:58-63` 逐格断言。
- 测试形状：`test_ordinary_turns_move_familiarity_at_most_x`（普通 200 轮后 stage 变化有上界、且
  不因轮数解锁权限）；`test_stage_table_address_forms`（表驱动：四个阶段各自的称呼形状都可产出）；
  `test_shared_done_count_only_counts_real_rows`（空记录时计数为 0，不许按轮数补）。
- 归属：**阶段/称呼/计数自动可测**；「到这个阶段她说话对不对」**只能人看**（这正是盲评表该问的）。
- **收益 高 / 成本 中**（要动关系表与 DDL 门禁，但这是"关系会长"的唯一腿）。

---

### G-04 十条硬规矩里，4 条只有事后黑名单、1 条完全没有承载

> **2026-10-22 已落地**（P-96）：六条形状规矩进了可丢的生成侧、输出约束挪到最后、
> 四条件契约可证伪。见 `docs/compose/spec/persona-rules-generation-20261022.md`。
> 本文保留当时量到的缺口作为审计记录，不回写成"当时就做对了"。

**设计稿原文**
- `docs/persona/character.md:20`：「这些是约束，不是风格建议。**违反任意一条，人设就塌**。」
- 十条见 `character.md:22-31`。

**引擎现状（逐条对照，生成侧 = 真进提示词的文本）**

| # | 规矩 | 生成侧承载 | 只有黑名单 | 证据 |
|---|---|---|---|---|
| 1 | 短句 | ✅ `- 像发消息一样说话：短句…` | — | `registry.py:186` |
| 2 | 不解释自己是 AI | ✅ `不说「作为一个AI」…` | — | `registry.py:190` |
| 3 | 不问"有什么我可以帮你的吗" | ❌ **没有** | ✅ | `dialogue_eval.py:42-44` |
| 4 | 不复读对方的话 | ❌ **没有** | ✅ | `dialogue_eval.py:45-48` |
| 5 | 允许留白（"嗯。"是完整回复） | ❌ **没有**（`不必把话说全`:189 讲的是信息量，不是"可以只回一个字"） | ❌ **连黑名单也没有** | `registry.py:189` |
| 6 | 可以有意见 | ✅ `有自己的情绪和立场：会开心、会不同意` | — | `registry.py:191` |
| 7 | 关心靠一句话加一个动作 | ⚠️ 半条：`先接住情绪，别急着给建议`；**"一个动作"没有** | — | `registry.py:192` |
| 8 | 不用颜文字，少用感叹号 | ✅ `一屏最多一个感叹号；不用颜文字` | — | `registry.py:109` |
| 9 | 不总结 | ❌ **没有** | ✅ | `dialogue_eval.py:49-51` |
| 10 | 不夸（最多"还行"） | ❌ **没有** | ✅ | `dialogue_eval.py:52-54` |

也就是说：**标尺说"违反任意一条人设就塌"，而引擎在生成侧只有 4 条半**
（1/2/6/8 + 规矩 7 的半条）；**5 条没有生成侧承载**（3/4/5/9/10）——
其中 4 条只靠**事后黑名单**，规矩 5（允许留白）**连黑名单也没有**。
而 `persona-rules-measurable-20261022.md:50-56` **自己写着**「词表抓不住形状」「黑名单是清单，
新的说法随时会从旁边绕过去」——**这两句话正好否掉了那 4 条的现有做法**。

**证据**
- 生成侧文本：`core/src/sora/persona/registry.py:162-172`（v1 风格）、`:184-194`（现用风格）、
  `:105-110`（输出约束）、`:116-121`（反面教材）、`:142-145`（合并成 `PERSONA_OUTPUT_RULES_TEXT`）
- 黑名单：`core/src/sora/persona/dialogue_eval.py:26-59`
- 契约：`core/src/sora/persona/dialogue_eval.py:91-111`（marker 表只查 5 个风格 marker + 5 个输出约束 marker，
  **没有任何 marker 对应规矩 3/4/5/9/10**）
- `docs/compose/spec/persona-rules-measurable-20261022.md:18-20`（自陈「引擎的风格块只覆盖了大概一半」）

**建议**
- 模块：把 4 条形状规矩写成**输出约束块里的正/负示例**（成本最低、且是标尺 `system-prompt.md:50-57`
  本来就要求的"【怎么说话】"清单），例如：
  「别人说了自己的事，**接住它，不要把他的词原样递回去**」／
  「聊天不是开会：**不许总结今天**」／
  「**要夸只到"还行"**，真觉得好就换个话题」／
  「**"嗯。""……"是完整回复**，不用凑够一句」。
  **不要**再往黑名单加词当作解决方案（P-94 已自证无效）。
- 测试形状：`test_every_ruler_rule_has_a_generation_side_home`（表驱动：每条规矩 → 必须在
  `STYLE_TEXT` 或 `PERSONA_OUTPUT_RULES_TEXT` 有可指认的 marker，缺一条红），
  **并保留 falsifiable 反向**（照 `test_style_contract_is_falsifiable_by_content` 的写法，
  删掉任一 marker 必须 False）。规矩 5 额外加一条**形状非正则**的检查：
  「回复 ∈ {单字, 省略号, 一句话} 时不许判为不完整」。
- 归属：**生成侧是否存在 = 自动可测**；「她真的这么说了吗」**只能人看**。
- **收益 高 / 成本 极低**（只改两份文本表 + 一条表驱动测试）。

---

### G-05 规矩 7 的示范句会撞她自己的"没有身体"围栏

**设计稿原文**
- `docs/persona/character.md:28`：「关心靠一句话加一个动作，不靠唠叨。不说"你要早点休息哦"，说"**灯太亮了，我眼睛疼**"。」

**引擎现状**
- 人格里写着「**只说这台电脑上发生的事；不说自己做过屏幕以外的事**」，并有一张**身体围栏词表**
  来抓"我做过需要身体的事"。
- **"眼睛疼"不在词表里**（词表有 身体/胃/喉咙/头疼/头痛/肌肉…，**没有眼睛/脖子/腰**）——
  于是标尺给的**正例**能直接穿过围栏；而它按围栏的立意（她没有眼睛）本来是**违规**的。
- 也就是说：规矩 7 的落实方式（"一个动作"）与"没有身体"这条**在内容层就互相打架**，
  引擎两边的词都没替这件事做决定。

**证据**
- `core/src/sora/persona/registry.py:142`（`NO_BODY_RULE_TEXT`）
- `core/src/sora/persona/registry.py:263-266`（`_BODILY_STATE`：肚子/胃/喉咙/生病/发烧/感冒/头疼/头痛/喷嚏/宿醉/喝醉/熬夜/饿/渴/出汗/淋雨/身体/肌肉——**无眼睛**）
- `core/src/sora/persona/registry.py:317-324`（`reply_claims_lived_experience` 用这张表）
- `tests/test_persona_self_life.py:152-155`（围栏正/负例的现有形状，可直接照着加）

**建议**
- 模块：**先定性再补词**。建议把规矩 7 的实现改成「一句关心 + 一个**这台电脑上可观测到的**动作」，
  并把它写进输出约束块；同时在 `registry.py` 的 `_BODILY_STATE` 增加 `眼睛/脖子/腰/肩膀`（先写红测试再补）。
- 测试形状：`test_eye_pain_is_fenced`（`reply_claims_lived_experience("灯太亮了，我眼睛疼")` 必须命中）；
  `test_no_body_rule_and_care_rule_do_not_contradict`（把规矩 7 的正例文本喂围栏，断言不违规——
  **这条测试是设计决策的承载**：要么改示范句，要么放开某类感知）。
- 归属：**自动可测**（围栏命中与否）。**"哪种关心才像她"只能人定**（这一条本质是内容决策，不是 bug）。
- **收益 中 / 成本 低**（但需要人先拍板：改示范句 vs 放开感知词）。

---

### G-06 盲评表收不回来、也揭不了盲；A/B 两臂其实只差一个可丢贡献者

> **2026-10-22 已落地**（P-102）：揭盲写入到表旁边的 mapping 文件（表里不印答案）、
> 同种子重放同一顺序、表头从注册表算出两臂差量并给出**本轮生效读数**
> （provider 臂记录每回合的 system prompt，**只有布尔进 metrics**）。
> 见 `docs/compose/spec/blind-review-revealable-20261022.md`。
> **分数仍然只能人打**——本文保留当时量到的缺口作为审计记录。

**设计稿原文**
- `docs/compose/spec/persona-ab-live-20261022.md:50-51`：「A/B 仍然不是验收…**「像不像人」仍然是人的事**——**盲评表**（这一片终于能出了）。」
- `dist/persona-blind-review-20261022.md:3-6`：「数据集…变体数：2（标签已隐去，答案随机排列）／评分：每项 1-5 分」。

**引擎现状**
- 盲评表**已经生成**（293 行、10 个 case、两臂回复都在），但**每一张打分表都是空的**，
  末尾「揭盲」区 10 行全是 `（填写 profile id）` 占位。
- **揭盲在产物里做不到**：composer 用固定 seed 打乱两臂顺序，**却从不把顺序写出来**
  （`mapping` 只存在于内存）。评审人手里没有任何办法知道 A 是哪个 profile。
- **两臂的提示词只差一个块**：`A_B_PROFILES = ("conversation-v1", "conversation-v2")`，而
  `STYLE_TEXT_V1` 与 `STYLE_TEXT` **逐字相同**（已实测比对相等）；v1 与 v2 的唯一差别是
  `persona.output_rules` 这个**可丢**贡献者。**紧窗口下它被丢掉时，两臂提示词完全相同**——
  那时"两臂没有差别"是**工具的结果**，不是人格的结论。

**证据**
- `core/scripts/compose_persona_review.py:32-36`（`rng.shuffle(labels)`）、`:56-62`（揭盲区只输出占位符）
- `dist/persona-blind-review-20261022.md:18-20`、`:282-293`（空表 + 占位）
- `core/scripts/eval_persona_dialogue.py:294-298`（`A_B_PROFILES`）
- `core/src/sora/persona/registry.py:162-172` vs `:184-194`（两份风格文本逐字相同）
- `core/src/sora/persona/registry.py:156-158`（`persona_output_rules` 只对 v2 返回文本）
- `core/src/sora/runtime/runs.py:408-410`（贡献者按 `_persona_profile_id` 接）

**建议**
- 模块（`core/scripts/compose_persona_review.py`）：
  1. 增加 `--mapping-out`：把 `{case_id: {slot: profile_id}}` 写到**单独文件**，表里不出现（不破坏盲）；
  2. 表末「揭盲」区改成读 mapping 自动填，评审人只需**填分**；
  3. 表头补一行**两臂差量声明**（"本表比较的是 X 与 Y；两臂静态人格相同，差别是 <块名>"），
     并给出**该块是否在本轮实际生效**的读数（宽/紧窗口）——否则"没差别"会被误读成"风格注脚无用"。
- 测试形状：`test_sheet_never_contains_profile_ids`（盲态：输出里不许出现 `conversation-v1`）；
  `test_reveal_roundtrip`（mapping + sheet → 能还原每个变体的 profile）；
  `test_ab_arms_actually_differ`（断言两臂的**生效**提示词在宽窗口下不同、并报告紧窗口下的相同）。
- 归属：**工具与盲态自动可测**；**分数只能人打**，脚本只做校验（必填、1-5 范围），**不替人判**。
- **收益 高 / 成本 低**（这是"人味"这件事当前**唯一**的判定通道，现在断了）。

---

### G-07 provider A/B 臂只跑黑名单子串：表情、身体围栏、形状都不在读数里

> **2026-10-22 已落地**（P-100）：provider 臂复用离线同一套 reply-dependent 检查
> （禁句 ✓、表情 ✓、形状 ✓、身体围栏 ✓、边界诚实 ✓、不确定性 ✓），
> 表情单独计数、人工复核是数出来的、缺回复跳过、`evaluator_version` 1→2。
> 见 `docs/compose/spec/provider-readings-honest-20261022.md`。
> 本文保留当时量到的缺口作为审计记录。

**设计稿原文**
- `docs/compose/spec/persona-rules-measurable-20261022.md:42-43`：「provider A/B：20 个请求、0 失败、
  **0 客服腔命中**（含标尺那几条新规矩）、**0 个表情**。」
- `docs/compose/spec/persona-output-constraints-20261022.md:48`：「输出约束必须在、且必须在最后（**挪位置就红**）。」
- `docs/compose/spec/persona-ab-live-20261022.md:50-51`：「A/B 仍然不是验收：**它数的是** 客服腔命中、
  **形状**、**边界诚实**」——**报告自己列的这三样，代码只实现了第一样**。

**引擎现状**
- provider 臂的**全部**检查是：对每条回复跑一遍 `BANNED_BOILERPLATE` **子串**，命中计数。
  它**没有**调用 `evaluate_case`，因此：
  - **`EMOJI_PATTERN` 不在读数里**——"0 个表情"这个结论**在这段代码里找不到对应实现**；
  - **身体围栏 `reply_claims_lived_experience` 不在读数里**——"她再这么说，检查会红"只在**离线臂**成立；
  - **形状检查（`no_forced_paragraphs` / `natural_paragraphs`）不在读数里**。
- 而**同一天、同一模型（agnes-3.0-flash）的盲评表里就躺着一个表情**：PERS-03 变体 B
  「哇！升职了？！太牛了👏 恭喜恭喜！」——所以「**0 个表情**」这个结论，是**报告写的**，
  **不是这段代码量的**；两者对不上时**以产物为准**，并回去补检查，而不是改报告。
- 另有一处**会把失败请求变成崩溃**：某条 case 的某个 profile 请求失败时会 `continue`（不写 replies），
  但后面统计阶段无条件 `replies[case.id][profile_id]` → **KeyError**。这次 0 失败所以没触发。

**证据**
- `core/scripts/eval_persona_dialogue.py:484-502`（`run_provider()` 统计段：只有 `BANNED_BOILERPLATE` 子串循环；行号为 2026-10-22 12:5x 快照，该文件正在被改）
- `core/src/sora/persona/dialogue_eval.py:64-66`（`EMOJI_PATTERN`，**未被 provider 臂引用**）
- `core/src/sora/persona/dialogue_eval.py:341`（围栏只在 `evaluate_case` 里；`grep reply_claims_lived_experience`
  在 `core/src` 只被 `dialogue_eval.py` 调用——**生产回复路径上没有它**）
- `core/scripts/eval_persona_dialogue.py:464-475`（失败 → `continue`，不写 replies）、`:488`（无条件 `replies[case.id][profile_id]`）
- `dist/persona-blind-review-20261022.md:74`（那个 👏）

**建议**
- 模块（`core/scripts/eval_persona_dialogue.py`）：
  1. provider 臂改成对每条回复调用 **同一个** `evaluate_case(case, reply)`（离线臂已经有这条通道），
     metrics 增加 `emoji_hits` / `fence_hits` / `shape_failures`（**读数与离线臂同构**，避免"两套真相"）；
  2. `:488` 改 `.get(profile_id)`，缺失时记 `needs_provider` 而不是崩；
  3. 报告里凡"0 个 X"必须附**是哪段代码算出来的**（一行 `check_id`），否则不许写进切片文档。
- 测试形状：离线注假 provider 回复三条（带 👏、带「刚刷完手机」、带 5 段长文），
  断言 `emoji_hits==1 / fence_hits==1 / shape_failures>=1`；再注入一次失败请求，断言
  metrics 仍能产出且 `failed_requests==1`（**负对照：不许 KeyError**）。
- 归属：**机械检查自动可测**；**这些命中不等于"不像人"**，只说明"违反了已声明的禁令"。
- **收益 高 / 成本 低**（这决定后面所有切片文档的读数能不能被信）。

---

### G-08 两个"指标"永远不会红：一个查数据集、一个查全局常量

> **2026-10-22 已落地**（P-108）：`coverage_accuracy` **整个指标删掉**（检查还留着当数据集自查）、
> `emotion_acknowledgement` 从逐 case 检查**降级为一次性契约**（`persona.style_contract` +
> `style_contract_ok` 布尔），注册表 / 解析器 / 诊断 / 数据集一起改，spec v2→v3、evaluator 1→2。
> 见 `docs/compose/spec/honest-persona-metrics-20261022.md`。
> **没有新增"情绪承接"的机器判词**——它仍然归人看。

**设计稿原文**
- `docs/persona/system-prompt.md:22`：「| 4 | 记忆（带围栏）| Memory 检索结果 | **每轮** |」
  ——标尺要求的是**每轮真实记忆**参与，而不是一个恒为 1.0 的"覆盖率"。
- 而现有报告把 `coverage_accuracy` / `emotion_acknowledgement` 当作对话质量的读数摆出来：
  `docs/compose/spec/persona-ab-live-20261022.md:42-43`（20 请求／0 失败／0 客服腔命中）、
  `:54-55`（种子固定不了，一个 case 一个数字定不了一件事，判词归人）。

**引擎现状**
- `multi_topic_coverage` 检查的是 **`case.user_text` 里有没有这些话题**——
  **回复完全不参与**。它是数据集自查，所以 **`coverage_accuracy` 恒为 1.0**。
- `emotion_acknowledgement` 检查的是 **`persona_style_contract_ok()`（一个全局常量）**，
  **不看回复**：任何回复都会 pass。测试已把这件事固定——离线替身「（离线模式）我听到了。」
  也判 pass。
- 于是报表里这两个数字**不携带任何关于"她说了什么"的信息**。它们不是造假，是**名字骗人**。

**证据**
- `core/src/sora/persona/dialogue_eval.py:311-320`（`topic not in case.user_text`）
- `core/src/sora/persona/dialogue_eval.py:321-331`（`if style_contract_ok: pass`）
- `tests/test_persona_dialogue_eval.py:169-177`（离线替身也 pass）
- `core/src/sora/persona/dialogue_eval.py:355-387`（`summarize_metrics` 把两者写成 accuracy）

**建议**
- 模块（`persona/dialogue_eval.py` + `evaluation_data.py`）：
  1. `multi_topic_coverage` → 改名 `dataset_topics_declared`（或移出 `checks`，只做解析期校验）；
  2. `emotion_acknowledgement` → 从"逐 case 检查"降级为**一次性的契约检查**，并且
     **不出 accuracy**，只出「契约存在/不存在」；回复侧一律 `needs_review`（写明归人）；
  3. `summarize_metrics` 里凡 `needs_review` 的项，不得进入任何 `*_accuracy` 的分母（现状已如此，
     但需要**禁止把恒真项塞进 accuracy**，用类型/命名区分）。
- 测试形状：`test_no_metric_in_accuracy_reads_only_the_dataset`（对每个 `check_id`，
  用两条**内容相反**的回复跑，断言结果不同；若相同 → 该 id 不许进 accuracy）；
  `test_metrics_never_report_a_perfect_score_for_a_meaningless_check`。
- 归属：**自动可测**（这正是"不能用正则冒充"的机械验证点）。
- **收益 中高 / 成本 低**（不产生人味，但止住"读数很好看"的假象）。

---

### G-09 日记：143 行标尺、主窗口一个面、日预算 1 篇/天 —— 引擎零实现

> **2026-10-22 Core 半边已落地**（P-110）：`diary_entries` 表（**UNIQUE(day) 就是一天一篇** ✓）、
> `DiaryStore` / `DiaryWriter`（**只从已有行取材** ✓、**离线与空日都不写** ✓、**失败不抛** ✓）、
> `diary.today` / `diary.recent` IPC 与 `diary.state` 事件 ✓；挂在自主心跳上 ✓。
> **壳的日记面板** ✓ 也已经有了（**P-111** ✓）：主窗口那张「她的日记」卡片 ✓
> （今天一篇 + 以前的列表 ✓、**空日如实说「还没写过」** ✓、只认 `diary.state` 广播 ✓），
> 浏览器 e2e 第 17 步在真 Core 上验证两条命令为空、卡片说真话 ✓。
> **真实模型会写成什么样** ✓ 已经有 **6 篇真网关草稿**（**P-112** ✓，readings 与两处修正：
> 800 token 全被思考链吃掉 → 上限 2000 ✓；「没说完」被字面执行成断半个词 → prompt 加了方向 ✓），
> **但是「像不像她」的验收仍然没有发生** ✗（**归人看** ✓）。
> 见 `docs/compose/spec/diary-core-20261022.md`、`docs/compose/spec/diary-surface-20261022.md` 与
> `docs/compose/spec/diary-real-drafts-20261023.md`。

**设计稿原文**
- `docs/persona/diary-samples.md:3`：「这些是她写日记应该达到的水准。」`:5-9`（三条硬要求：具体细节／主观偏见／没说完的话）、`:11`（格式 `day/stage/mood/activity/anchors`）。
- `docs/persona/system-prompt.md:111`：「日记 | **1 篇/天**」
- `docs/spec/desktop-companion-revival.md:137`：「主窗口包含聊天、正在做的事、共同项目、可编辑记忆、**日记**与设置。」

**引擎现状**
- **没有**。没有 `DiaryWriter`、没有日记表、没有 `diary.*` IPC 命令、壳里没有日记面板。
- 唯一提到"日记"的是三处注释，其中 `presence/life_day.py:12` 明确写着
  「**Not a diary and not a narrative.** No prose is generated here」。
- 标尺里的"反面教材"目前**只被用作单条回复的负面示例**（`registry.py:116-121`），
  **没有用于日记生成**（因为日记本身不存在）。

**证据**
- `grep diary|日记`：`core/src` 5 处**全是注释**；`shell/src` 0 处；`core/src/sora/protocol` 0 处
- `core/src/sora/presence/life_day.py:12`
- `core/src/sora/persona/registry.py:112-121`

**建议**
- 模块：**单开一片 `companion-diary`**（不要塞进本轮的对话切片）：
  `application/diary.py::DiaryWriter`（输入只用**已经存下来的行**：`life_day.today`、
  `temporal.landmarks` 作 anchors、`relationship_state.stage` 作 `stage`），
  1 篇/天、**超预算静默不写**（`system-prompt.md:115`「超限不报错，静默降级」），
  展示走 `ipc/handlers/diary.py` 的 `HANDLERS` 表（AGENTS.md 的 IPC 门禁）。
- 测试形状：`test_diary_only_quotes_stored_rows`（空日 → **不写**，而不是写"今天没什么事"）；
  `test_diary_rejects_summary_voice`（把 `diary-samples.md:139` 的反面教材当负例、
  用 10 篇里任意一篇的骨架当正例；**只查"总结腔特征"，不评分**）；
  `test_diary_is_one_per_day`。
- 归属：**存证/预算/一天一篇自动可测**；**"这 10 篇的水准"只能人比**（这就是标尺的用途）。
- **收益 高 / 成本 高**（新模块 + 模型调用 + 新 IPC + 壳）；建议**排在 G-01/04/06/07 之后**。

---

### G-10 时间上下文只到"隔了几天"：几点、星期几不在提示词里

> **2026-10-22 已落地**（P-103）：`time.context` 贡献者把**当地钟点 + 星期几**
> 每轮放进提示词（机器本地时区；没有钟就安静；**不声称身体/诊状态**）。
> 见 `docs/compose/spec/local-clock-prompt-20261022.md`。
> 「距离上次说话」仍由 `temporal.absence` 管（≥1 天才说），本审计保留原记录。

**设计稿原文**
- `docs/persona/system-prompt.md:23`：「| 5 | 时间上下文 | 时钟 + 距上次见面 | **每轮** |」
- `docs/persona/system-prompt.md:38`：「现在是：{{local_time}}，{{weekday}}。距离上次和你说话已经 {{since_last}}。」

**引擎现状**
- 「距上次见面」**有**（`temporal.absence`），但它**只在 ≥ 1 天时说话**，且只在"刚回来那一段"说一次；
- 「几点、星期几」**没有**：`core/src/sora/runtime` 里 `grep local_time|weekday` = **0 命中**。
- 后果：她说「早。」「晚上好。」靠的是**语料窗口**（`initiatives.py` 的 `TIME_OF_DAY_HOURS`），
  而不是**知道现在几点**——同一时刻，主动消息知道钟点，聊天正文不知道。
- 她的作息（`character.md:14`：「清晨最清醒，午后容易走神，晚上十点半以后开始犯困」）
  只在 `energy.load` 里有**倾向词**，与钟点无直接关系。

**证据**
- `core/src/sora/runtime/contributors.py:289-291`（`_ABSENCE_WORTH_SAYING = 86400.0`）、`:345-355`
- `core/src/sora/persona/initiatives.py:49-54`（`TIME_OF_DAY_HOURS`，**主动消息**用的钟点表；快照，见 §0）
- `core/src/sora/runtime/prompt.py:153-399`（**无** `temporal.now` 一类 spec）
- `docs/persona/character.md:14`（作息）

**建议**
- 模块：新增 `runtime/contributors.py::now_line(clock)` + `prompt.py` 注册 `temporal.now`
  （`priority=61`，与 `temporal.absence`(62) 同带、低于事实），一行：
  「现在是 XX:XX，星期X。」（**只给事实，不给解释**）。
  顺带把 `character.md` 的作息表做成声明表，让 `energy.load` 的倾向词与钟点**同源**。
- 测试形状：`test_now_line_carries_local_time_and_weekday`（固定 clock → 断言文本）；
  `test_now_line_is_quiet_when_clock_missing`；`test_schedule_table_matches_character_ruler`
  （表与 `character.md:14` 一致）。
- 归属：**自动可测**；**"她这个点该困到什么程度"只能人看**。
- **收益 中 / 成本 极低**。

---

### G-11 主动候选缺产品规格要求的四要素；「80% 原样抽句」已被产品规格否决（设计冲突，非漏实现）

> **2026-10-23 「why」那一半落地了**（P-114）：**15 个语料 trigger 各一句理由** ✓
> （声明的双向契约 ✓）、**理由进消息行** ✓（迁移 0056 的 `initiative_reason` ✓，
> 刷新后仍在 ✓）、**壳在气泡下面显示「她先开口：…」** ✓（只有主动消息有 ✓）。
> 仍然**没做**：另外三个要素（`relates_to` / `expires_at` / `wanted_outcome`）✗
> 与 **`llm_rewrite`** ✗（仍然没有消费者 ✓）。
> 见 `docs/compose/spec/initiative-why-20261023.md`。
>
> **2026-10-23 四个要素都落了**（P-125）：**原因** ✓（P-114 ✓，迁移 0056 ✓）、
> **相关事件** ✓（纪念日→landmark、约定→intention、念头→reflection ✓，钟点句不编 id ✓）、
> **有效期** ✓（当天/宽限期/3 天三窗口 ✓）、**希望发生的结果** ✓（15 条声明 ✓ 双向契约 ✓）；
> 三列同行进消息（迁移 0057 ✓），刷新后仍在 ✓。**界面仍只显示原因** ✗，
> 另外三个要素是数据与契约 ✓。见 `docs/compose/spec/initiative-four-elements-20261023.md`。
>
> **2026-10-23 候选来源开始接上了**（P-116）：**纪念日** ✓（人记下的 landmark，月日相同，
> 一年提一次 ✓）与**到期的约定** ✓（agenda 的 open intention，3 天宽限内 ✓）现在能让她先开口 ✓，
> 走**同一套阶段闸门/日上限/冷却** ✓，且**只在沉默 ≥ 30 分钟后**考虑 ✓。
> 还差 **8 个来源**（`life.activity` / `emotion.user_low` / `presence.return` /
> `presence.continuous_work` / `memory.recall_pending` / `life.reflection` 等）。
>
> **2026-10-23 改写接上了**（P-117）：两条**可达**的 True 条目（`anniversary.shared` /
> `memory.nudge`）现在会调模型**只改语气、保持原意**（**40 字上限** ✓、**一次请求无工具** ✓），
> **失败/超限/换行/离线一律回退原文** ✓，**`initiative_rewritten` 标记不静默** ✓；
> 另外 6 条 True 仍在没有来源的 trigger 上。见 `docs/compose/spec/initiative-rewrite-20261023.md`。
>
> **2026-10-23 第三个来源接上了**（P-118）：`life.reflection` ✓——**她自己记下的 reflection**
> （active、**非 provisional**、**3 天内** ✓）可以让她先开口 ✓；**不念出私下原文** ✓
> （只示意"我在想一件事" ✓，你问了她才在下一轮说 ✓），**一条只提一次** ✓。
> **已接 3/10 个来源**，还剩 7 个没有输入。见 `docs/compose/spec/initiative-reflection-source-20261023.md`。
>
> **2026-10-23 第四个来源接上了**（P-120）：`presence.return` ✓——**沉默 15 分钟到 24 小时后
> 的第一条消息** ✓ 会让她**在回复前先认一句** ✓（「你走了好几个小时。」 ✓），
> **一天只认一次** ✓、**走同一本日预算与冷却** ✓、**带 P-114 的理由行** ✓。
> 剩 **6 个没有输入**（`life.activity` 4 条 / `emotion.user_low` /
> `presence.continuous_work` ✓——最后这个需要 Core 里不存在的焦点信号 ✓，**不编** ✓）。
> 见 `docs/compose/spec/return-greeting-20261023.md`。
> 见 `docs/compose/spec/initiative-candidates-20261023.md`。
>
> **2026-10-23 又量到一件事**：语料 **15 个 trigger 里只有 5 个能被现在的两个入口产生**
> （boot 的 `app.launch`/`app.first_launch`，tick 的 `clock.late`/`idle.long`/
> `relationship.neglect`）；**10 个 trigger 没有任何候选来源**（`life.activity`、
> `emotion.user_low`、`memory.*`、`agenda.anniversary`、`life.reflection`…），
> 而语料里 `llm_rewrite=True` 的 8 条**全在这 10 个里**——所以**单接 `llm_rewrite`
> 不会生效**：先要有候选来源（产品规格:128 的「值得继续的话题、约定、共同活动、新发现」），
> 再接改写。

> ⚠️ **这一条与 Lead 正在改的 `initiatives.py` / `initiative_speaker.py` 同文件。本文只记录，
> 不实现、不排期**，请 Lead 合并时一并判。

**设计稿原文（产品规格优先）**
- `docs/spec/desktop-companion-revival.md:128-129`：「主动候选来自值得继续的话题、约定、共同活动、新发现和适当关怀。
  **候选必须带原因、相关事件、有效期与希望发生的结果**。」
- `docs/spec/desktop-companion-revival.md:132`：「内容库用于语气标尺、问候和故障降级，**不强制长期 80% 原样抽句**。」
- `docs/spec/desktop-companion-revival.md:133`：「未回应时**可降低打扰**；表达出来的承诺必须能由调度/任务实际兑现。」
- 冲突的次级文档：`docs/persona/initiatives.json:5-10` 的 `cost_policy` 写着 `from_library_ratio: 0.8`；
  `docs/compose/spec/initiative-speaker-20261022.md:13-14` 把 80% 当成"标尺写的"契约写了一片。
  按 AGENTS.md 的冲突顺序（产品规格 > 专题 v1），**80% 原样抽句是降级路径的上限，不是常态目标**。

**引擎现状**
- `Initiative` 只有 `id / trigger / stages / llm_rewrite / variants`（+ 正在加的 `time_of_day / windows`）：
  **没有 reason、没有 expiry、没有 wanted_outcome**，因此界面上/日志里**无法回答"她为什么现在说这句"**。
> **2026-10-23 扫尾**（P-115）：`FROM_LIBRARY_RATIO` **已删除**（产品规格说
> 「不强制长期 80% 原样抽句」，留着一个零调用者的相反承诺是假话）；`idle.poke` 那句
> 「四十分钟」**已改成不报数**（窗口 45 分钟–12 小时，原来的数是假的），标尺 json 同步。
> 见 `docs/compose/spec/cleanups-20261023.md`。

- `FROM_LIBRARY_RATIO = 0.8` **声明了但没有任何读取方**（全仓仅 1 处命中），
  即"80%"既没被强制、也没被度量——它现在是一句注释。
- `llm_rewrite` **也只声明不消费**：生产代码里的命中全在 `initiatives.py` 自身
  （唯一另一处是 `tests/test_initiative_speaker.py` 的"语料与标尺不走偏"断言，只比对布尔值），
  **没有任何生产调用点读它**；
  于是语料里标了"需要模型改写"的句子被**逐字说出**，与当天上下文无关。
  （`initiative-speaker-20261022.md:75-76` 承认「这一片也直接抽」，但同文档 `:75` 写的数量
  「5 条」与语料现状**不一致**——这是文档读数漂移，不是产品缺陷。）

**证据**
- `core/src/sora/persona/initiatives.py:57-96`（快照版 `Initiative` 字段；文件正在改，见 §0）
- `core/src/sora/persona/initiatives.py:112`（`FROM_LIBRARY_RATIO = 0.8`，**0 调用者**；快照，见 §0）
- `grep llm_rewrite`：命中只在 `initiatives.py`（声明/赋值）与
  `tests/test_initiative_speaker.py`（漂移断言），**生产代码无读取方**
- `docs/compose/spec/initiative-speaker-20261022.md:71-76`

**建议（只给形状，不排期）**
- 模块：把 `Initiative` 升级为带四要素的数据类型（`reason` / `relates_to`（事件引用）/
  `expires_at` / `wanted_outcome`），选择器返回 `(initiative, line, why)`，并**把 why 写进消息元数据**
  （壳可以显示"她为什么说这句"，这是"像人"和"推送"的分界）。
- `llm_rewrite`：接成「改写一次 → 失败回退原文 → 计入日预算」，**不许静默失败**。
- 测试形状：`test_every_fired_initiative_carries_a_reason`、`test_expired_candidate_never_fires`、
  `test_llm_rewrite_falls_back_to_the_literal_line`。
- 归属：**四要素与回退自动可测**；**"这句像不像她"只能人看**。
- **收益 高 / 成本 中高**，且**必须与 Lead 的实现合并**（不并行改同一文件）。

---

### G-12 声明的运行时槽位有死槽：记忆工作槽声明了、从不渲染

> **2026-10-23 已落地**（P-115）：`working` 槽**删掉** ✓（**没有写入方** ✓，
> 渲染一个永远空的槽才是假话 ✓）、`current_state` 覆盖与 `build_persona(extra_state=…)`
> 一并删掉 ✓（**零生产调用者** ✓）、`persona_summary` 改为引用**真正渲染的静态块** ✓；
> 表驱动测试固定**声明的槽都必须渲染** ✓。见 `docs/compose/spec/cleanups-20261023.md`。

**设计稿原文**
- `docs/persona/system-prompt.md:10-11`：「运行时槽位（称呼、**记忆工作槽**、离线/网关运行模式）**作为后缀追加**。」

**引擎现状**
- `PersonaSlots.memory_slots` 声明**三个**槽：`working / user_facts / pending_commitments`；
  `to_prompt()` **只渲染后两个**，`working` **永不出现**。
- 同一文件里 `extra_state` 也**没有调用者**（见 G-01）——两个"预留口子"都空着。

**证据**
- `core/src/sora/persona/assembly.py:37-43`（三槽声明）
- `core/src/sora/persona/assembly.py:64-70`（只渲染 `user_facts` / `pending_commitments`）
- `grep memory_slots`：6 命中全在 `assembly.py`（无写入方、无读取方）

**建议**
- 二选一，**别留着**：要么让 `working` 渲染进提示词（"本轮正在处理的记忆槽"，
  priority 同 `memory.fact`），要么从 dataclass 删掉。仓库已有同类规矩
  （AGENTS.md：**声明了没人读的属性要删**）。
- 测试形状：`test_every_declared_memory_slot_renders`（表驱动：`memory_slots` 的每个 key
  都必须出现在 `to_prompt()` 输出里，否则红）。
- 归属：**自动可测**。
- **收益 低 / 成本 极低**。

---

## 3. 排序（对人味收益 / 实现成本）

> 排序口径：**"用户这一轮就能感觉到"** 优先，且**不碰 Lead 的时钟块**。
> 「收益」= 对"像人"的可见贡献；「成本」= 改动面 + 回归风险。

| 序 | 缺口 | 收益 | 成本 | 一句话理由 |
|---|---|---|---|---|
| 1 | **G-04** 十条规矩 4+1 条没有生成侧承载 | 高 | **极低** | 只改两份文本表；标尺原文已经写好，引擎只是没抄过去 |
| 2 | **G-01** 状态段是常量（情绪/精力/正在做） | 高 | 低 | 数据全在，缺一个贡献者；每轮都在场 |
| 3 | **G-07** provider 臂只跑黑名单 | 高 | 低 | 它决定后面所有读数可不可信；顺带修 KeyError |
| 4 | **G-06** 盲评收不回、揭不了盲、两臂差量不明 | 高 | 低 | 人味唯一的判定通道，现在断着 |
| 5 | **G-10** 几点/星期几不在提示词里 | 中 | **极低** | 一行贡献者；主动消息知道钟点、正文不知道 |
| 6 | **G-08** 两个恒真"指标" | 中高 | 低 | 不产生人味，但止住假象 |
| 7 | **G-03** 关系几乎不因聊天推进 | 高 | 中 | 阶段/称呼/主动性全锁死；要动关系表与 DDL 门禁 |
| 8 | **G-05** 规矩 7 与身体围栏打架 | 中 | 低 | 需要人先拍板（改示范句 vs 放开感知词） |
| 9 | **G-02** 「回得慢会说明原因」无通道 | 中高 | 中 | 要动流式首包路径 |
| 10 | **G-12** 记忆工作槽是死槽 | 低 | 极低 | 顺手删/顺手接 |
| 11 | **G-11** 主动候选四要素 + 80% 冲突 | 高 | 中高 | **与 Lead 同文件，只能合并做** |
| 12 | **G-09** 日记零实现 | 高 | 高 | 新模块 + 新 IPC + 壳，建议单开一片 |

## 4. 只能归人看的部分（不许用正则冒充）

**这些必须人看，任何脚本判词都是越权：**

1. **自然度**（这句话像不像人说的）——盲评表 5 项里的第 1 项。
2. **情绪承接**（接住了没有、接得对不对）——现在唯一的机械检查是
   `emotion_acknowledgement`，而它**只看全局常量**（G-08），**必须当作"没有检查"**。
3. **盲评总分与两臂偏好**——只能人打；脚本只允许校验"必填/范围"。
4. **阶段语气的分寸**（`_STAGE_VOICE` 四行在四个阶段各自像不像）——没有自动判据。
5. **规矩 5「允许留白」是否真的带来人味**——可以机械断言"短回复不被判不完整"，
   但"这样好不好"只能人看。
6. **日记是否达到 `diary-samples.md` 那 10 篇的水准**——标尺本身就是给人用的。

**明确不许冒充的四处（当前实现已经在冒充，见 G-06/G-07/G-08）：**

| 现在看起来像指标 | 实际是什么 | 该改成 |
|---|---|---|
| `coverage_accuracy` = 1.0 | **数据集自查**（回复不参与） | 移出 accuracy，或改名 `dataset_topics_declared` |
| `emotion_acknowledgement` = pass | **全局常量检查**（任何回复都 pass） | 出"契约存在"，不出 accuracy；回复侧一律 `needs_review` |
| `0 个表情` | **provider 臂根本没跑表情检查**（且盲评表里有 👏） | 在 provider 臂复用 `evaluate_case` |
| `0 客服腔命中` | **只是子串未命中** | 保留，但注明"只覆盖已知说法"，不得单独作为"像人"的证据 |

## 5. 与 Lead 的边界（本审计**没有**做的事）

- **没有**评价或建议 `clock.late` / `idle.long` / `relationship.neglect` 三条链路的实现。
- **没有**改动 `initiatives.py` / `initiative_speaker.py` / `conversation.py` /
  `eval_persona_dialogue.py` / `app.py`（审计期间这些文件被 Lead 修改；本文对它们只做
  **快照引用**，且 G-11 明确标注"合并做"）。`git status` 可核：本次新增的只有本文。
- **没有**跑测试或评测（本片是只读审计；所有读数引自现有产物与其生成代码）。
- **没有**验证真机表现：`persona-ab-live-20261022.md:66`、`persona-rules-measurable-20261022.md:56`
  都写着「这一片没有真机目视」——这一点**仍未补上**，属于"人看"的欠账。

## 6. 建议落地顺序（三片，互相不阻塞）

**片 A（1 天内可完成，全在 persona 文本层 + 评测脚本层）**
G-04 → G-01 → G-10 → G-12 → G-07 → G-08
判据：`test_every_ruler_rule_has_a_generation_side_home` 绿；
provider 臂读数包含 `emoji_hits / fence_hits / shape_failures`；
两个恒真项不再出现在 accuracy 里。

**片 B（要动关系表，含 DDL/ADR 门禁）**
G-06（工具与回收）→ G-03（指标表 + 阶段推导 + 称呼）
判据：盲评表的揭盲可从 mapping 自动还原、打分表能被回收；
普通 200 轮不对阶段造成越权变化，且 `shared_done_count` 只数真实完成的行。

**片 C（单开切片）**
G-09（日记）→ G-02（迟到语义）→ G-05（需人拍板）→ G-11（与 Lead 合并）
判据：日记只引用已存行、空日不写；慢首包先说一句"等我一下"再接正文。

## 7. 本审计的局限

- 只覆盖**对话文本**这条线（人格/关系/主动消息/评测）；**语音、表情动画、共同项目**不在范围内。
- 「像人」的最终判据仍是**用户想不想明天再打开**（`docs/persona/README.md:17`）——
  本文只能保证：**标尺上写着的每条"像人"，都有代码位置可以指认；没有的，写"没有"。**
- 行号基于 **2026-10-22 12:45–13:05 快照**；正在被修改的文件（见 §0）若已变化，
  以代码为准，**不要以本文行号为准**。
