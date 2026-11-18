# 记忆系统开发文档（2026-11-18）

## 0. 文档定位

本文承接 `docs/spec/memory-architecture-v2.md` 的当前实现，写开发实施：模块边界、数据模型、写入与检索管线、作用域、作业、观测、测试与里程碑。架构概念以 v2 为准，本文不重复；两者冲突时以 v2 与代码为准。旧版 `memory-architecture-v1.md` 只保留追溯价值。

当前实现状态：默认 provider 是 independent（`memory-independent.db`）；native 保留为对照与回退；向量召回使用 `BAAI/bge-m3`；运行时接入回合镜像、提示词注入、生活循环维护与 IPC（`memory.provider_status`、`memory.search`、`memory.import`、`memory.forget`）。

文档优先级：产品规格 > `docs/spec/companion-architecture-v2.md` > `docs/spec/sora-overall-plan.md` > `docs/spec/memory-architecture-v2.md` > 本文 > 实现切片。

## 1. 目标

让记忆成为人格连续性的载体，覆盖六件事：

1. 统一模型：所有记忆投影成同一种记录，读写、检索、观测、界面共用一套接口。
2. 完整生命周期：编码、缓冲、巩固、存储、检索、再固化、衰减、遗忘、修正。
3. 场景作用域：私聊、群聊、世界知识、自我分别存储与检索，互不污染。
4. 检索与注入：多路召回、融合排序、预算控制、来源可解释、提示词缓存友好。
5. 社会与叙事：他人模型、共同记忆、自传叙事、身份版本。
6. 可观测与可评测：记忆看板、质量指标、长期场景基准。

## 2. 非目标

记忆市场、跨设备同步、记忆分身、记忆艺术、记忆移植，列在远期，不在本文范围。

## 3. 现状基线

### 3.1 已有表

语义：`assertions`、`assertion_fts`、`assertion_search`、`assertion_salience`、`assertion_retrieval_stats`、`entities`、`entity_aliases`、`entity_attention`、`world_claims`、`observations`、`viewpoints`。

情景：`episodes`、`episode_evidence`、`evidence_events`、`interaction_evidence`、`diary_entries`、`life_day_events`、`self_narrative_events`。

工作与注意：`working_memory`、`cognitive_state`、`attention_focus`、`joint_attention_sessions`、`joint_ack_evidence`、`copresence_sessions`。

关系与身份：`relationship_state`、`relationship_events`、`relationship_agreements`、`care_preferences`、`care_resources`、`self_identity`、`identity_versions`、`identity_drifts`。

情绪：`appraisals`、`emotion_episodes`、`mood_state`。

时间：`temporal_landmarks`、`rituals`、`ritual_occurrences`、`experienced_intervals`。

反思与前瞻：`reflections`、`prospective_intentions`、`goals`、`goal_steps`、`initiative_candidates`。

文化兴趣：`culture_items`、`interests`、`companion_interests`、`companion_curiosity`。

保留策略：`retention_policies`、`retention_actions`、`memory_tombstones`、`memory_retrieval_traces`。

向量与索引：`embedding_spaces`、`embedding_cache`、`index_outbox`、`index_progress`。

共享项目与活动：`shared_projects`、`project_artifacts`、`project_contributions`、`project_questions`、`project_decisions`、`project_next_steps`、`project_disagreements`、`activity_steps`、`activity_attempts`、`activity_budget_entries`。

### 3.2 已有模块

`core/src/sora/cognition/`：store、extractors、encoding、retrieval、triggers、commit、salience、episode、relationship、object_scope、query_intent、query_safety、candidate_scope、fence。

`core/src/sora/runtime/runs.py`：`_commit_user_turn`、`_ingest_user_memory`、`_post_commit_derived`、`_build_memory_context`、`critical_baseline_assertions` 的注入路径。

`core/src/sora/persona/`、`presence/`、`application/`：关系、情绪、需求、精力、生活、反思、前瞻各自的所有者。

### 3.3 已有能力

- 断言带证据、置信度、重要度、revision、salience、FTS、向量、检索统计、墓碑、遗忘、撤回、替代。
- 情节与证据链；工作记忆快照；检索 trace。
- 关系状态与事件、约定、边界；情绪评价与情绪情节；时间节点与仪式。
- 反思表带证据；前瞻意图带线索与到期；共享项目与活动。
- 检索：`retrieve_assertions` 支持词面、向量、对象域、时间窗四路候选，带排序信号与 trace。
- 保留策略表与墓碑机制。

### 3.4 未实现项

以 v1 第 22 节为准，摘要：

- 派生记忆缺少 `opposing_evidence`、`derivation_model`、`derivation_prompt_version`、`review_after`。
- 冲突分类只落了 SUPERSEDE、RETRACT、重述；REINFORCE、REFINE、NOOP 没有独立类型；CONTRADICT 的判定是反义谓词加置信度。
- 主动抑制没有独立开关；只有边界记录与墓碑两条路。
- 检索缺实体关系图、情节邻接、联想扩散三条候选通道；`assertion_fts` 表建了但没有读写。
- `knowledge_space` 六种内容空间没有对应实现。
- 前瞻记忆缺情境触发与对话内触发。
- 程序性记忆（`learned_strategies`）没有建表，也没有条件加策略加来源加置信度的结构。
- 事实表缺少成对的 `valid_from` / `valid_to`。

### 3.5 本文新增的差距

- 没有统一 `MemoryRecord` 投影，各表读写与观测各自一套。
- 写入决策分散：证据、断言、情节、关系、反思之间的触发条件散落在提交路径。
- 检索分散：断言检索、触发式记忆、情节、关系、时间各自注入提示词，缺少统一预算与统一排序。
- 没有记忆作用域：私聊与群聊共用一套检索，群聊要么全写要么全不写。
- 提示词分层不满足缓存复用：稳定层全是私有贡献者，群聊过滤后没有可复用前缀；昵称在系统提示词里条件渲染。
- 没有记忆质量评估、记忆看板与用户可见的记忆管理。

## 4. 总体架构

```mermaid
flowchart TD
  A[对话/事件/活动/内心] --> B[编码 encode]
  B --> C[短期缓冲 buffer]
  C --> D[巩固 consolidate]
  D --> E[长期存储 store]
  E --> F[检索 retrieve]
  F --> G[注入 context]
  G --> H[表达/回合]
  H --> A
  E --> I[遗忘 forget]
  I --> E
  D --> J[作业 jobs]
  J --> K[叙事 narrative]
  J --> L[索引重建]
  J --> M[冲突扫描]
  E --> N[观测 audit]
```

分层：新增 `core/src/sora/memory/` 包，放在 L2（与 `cognition`、`presence` 同层）。依赖 L1 的 `store` 与 `ports`；被 L3 `application`、L4 `runtime` 调用。不得 import L3 及以上模块。`tests/test_architecture_layers.py` 会把这条约束固定下来。

模块清单（计划新增）：

| 文件 | 职责 |
| --- | --- |
| `memory/record.py` | MemoryRecord、类型枚举、作用域、隐私等级、投影 |
| `memory/encode.py` | 输入归一、抽取器编排、写入决策 |
| `memory/salience.py` | 显著性打分模型 |
| `memory/buffer.py` | 短期缓冲、容量、淘汰 |
| `memory/consolidate.py` | 情节、语义、关系、自传的巩固 |
| `memory/store.py` | 统一写入、版本、墓碑、查询 |
| `memory/retrieve.py` | 查询理解、多路召回、融合排序 |
| `memory/context.py` | 预算、打包、注入、表达提示 |
| `memory/forget.py` | 衰减、保留、删除、抑制 |
| `memory/narrative.py` | 日记、叙事、反思、身份 |
| `memory/social.py` | 他人模型、共同记忆、社交图谱 |
| `memory/meta.py` | 元记忆、置信度、来源监控 |
| `memory/jobs.py` | 后台任务注册与调度 |
| `memory/audit.py` | 质量指标、回放、调试 |

### 4.1 融合原则：独立设计落到现有系统

独立设计的四个决定不推倒现有系统，而是用新增的 memory 包做编排，现有表、所有者、检索资产与门禁全部保留。

**事件层复用而不是新建。** `evidence_events` 已经是 append-only 的事件源，`interaction_evidence` 是原始交互，`messages` 是对话记录。三者加 `scope` 列后承担事件日志职责；不新建一张与它们重叠的事件表。重建投影时以它们为准。

**统一记忆对象是投影，不是合并表。** `memory/record.py` 把现有表投影成 `MemoryRecord`，强类型字段留在各自表里，各模块的所有者不变。读写走 `memory/store.py` 的统一接口，内部落回原表。这样既得到统一模型，也不承担几十张表合并的迁移风险。

**检索统一入口，内部复用现有通道。** `memory/retrieve.py` 提供查询语言与预算，内部调用现有的 `cognition.retrieval.retrieve_assertions`、`triggers`、`embedding_cache`、FTS，再补实体图、情节邻接、联想扩散三条通道。现有检索实现不重写。

**巩固复用现有写入路径。** `memory/consolidate.py` 调用 `cognition.commit`、`episode`、`reflection`、`relationship`、`care` 的现有写入函数，不重新实现抽取器与冲突规则；只补 v1 第 22 节列出的缺口（REINFORCE、REFINE、NOOP、`opposing_evidence` 等）。

**叙事包装现有表。** `memory/narrative.py` 复用 `reflections`、`self_narrative_events`、`diary_entries`、`identity_versions`，把它们投影成叙事视图；不新建叙事存储。

**作用域三层机制统一。** 现有两个机制加一个新列：

| 机制 | 管什么 | 归属 |
| --- | --- | --- |
| `turn_origin` | 回合来源（水群、正常对话），决定写入与提示词边界 | `messages` 列 |
| `scope` | 记忆作用域（private、group:<room>、world、self） | 记忆相关表新列 |
| `audience_scope` | 提示词贡献者的可见范围（public、private） | `PromptAssemblySpec` |

三者组合：`turn_origin` 决定这一回合能写哪个 `scope`，`scope` 决定记忆能否被当前场景读到，`audience_scope` 决定贡献者能否进入当前提示词。

**缓存复用现有分层。** `PromptAssemblySpec` 的 `stability` 与 `audience_scope` 保留，只做两件事：把公共稳定项标为 `stable` 并排在私有稳定项之前；把昵称从系统提示词移到 `volatile` 贡献者 `conversation.address`。

**门禁全部保留。** 分层、建表单源、ADR 表与依赖、CoreContext、provider_env 生成物、文档断言检查照旧；新增表与列按既有规则登记。

### 4.2 独立决定的落点与代价

| 独立设计决定 | 落到现有系统 | 代价 |
| --- | --- | --- |
| 事件日志加投影 | 复用 `evidence_events`、`interaction_evidence`、`messages`，加 `scope` | 事件表已有字段不完全统一，投影层要做兼容 |
| 统一记忆对象 | `memory/record.py` 投影现有表 | 强类型字段仍分散，跨表查询要经过投影 |
| 检索查询语言 | `memory/retrieve.py` 统一入口，内部复用现有通道 | 现有调用点要逐步改走统一入口 |
| 叙事一等 | `memory/narrative.py` 包装 `reflections`、`self_narrative_events`、`diary_entries`、`identity_versions` | 叙事与事实的一致性检查要新写 |
| 作用域贯穿 | `scope` 列加注入过滤矩阵 | 每张记忆表都要加列与索引 |
| 缓存分层 | 重排 `stability`，新增 `conversation.address` | 稳定层顺序变化会影响现有提示词统计与测试 |

### 4.3 改造顺序

1. 投影与作用域：`record.py`、`store.py`、`scope` 列、迁移 0068。
2. 检索入口：`retrieve.py`、`context.py`，现有调用点改走入口。
3. 编码与缓冲：`encode.py`、`salience.py`、`buffer.py`。
4. 巩固：`consolidate.py`，补冲突分类缺口。
5. 遗忘与修正：`forget.py`、`meta.py`。
6. 叙事与社会：`narrative.py`、`social.py`。
7. 作业与观测：`jobs.py`、`audit.py`。
8. 评测：长期场景集与公开基准。

## 5. 统一记忆模型

### 5.1 MemoryRecord

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | str | 记忆标识 |
| `kind` | enum | fact / episode / relationship / self / plan / skill / emotion / social |
| `scope` | str | private / group:<room> / world / self |
| `privacy` | enum | public / private / sensitive / never_share |
| `subject` | str | 主体 |
| `predicate` | str | 谓词 |
| `object` | str | 客体 |
| `content` | str | 可读文本 |
| `occurred_at` | str | 发生时间 |
| `recorded_at` | str | 记录时间 |
| `valid_from` | str? | 有效起点 |
| `valid_to` | str? | 有效终点 |
| `source` | str | 证据或事件引用 |
| `confidence` | float | 0 到 1 |
| `salience` | float | 显著性 |
| `arousal` | float | 情绪唤醒 |
| `valence` | float | 情绪正负 |
| `relation_weight` | float | 关系距离 |
| `status` | enum | active / superseded / retracted / archived / forgotten |
| `revision` | int | 版本 |
| `embedding_ref` | str? | 向量索引引用 |
| `retrieval_stats` | json | 召回次数、最近召回、命中反馈 |
| `decay_profile` | str | 衰减参数名 |
| `extra` | json | 各类型的扩展字段 |

### 5.2 投影

现有表通过 `memory/record.py` 的投影函数映射到 MemoryRecord，不合并成一张表：

| 来源表 | kind | 备注 |
| --- | --- | --- |
| `assertions` | fact | 主体、谓词、客体、置信度、revision、salience |
| `episodes` | episode | 标题、摘要、时间范围、情绪标签 |
| `relationship_state` / `relationship_events` | relationship | 关系状态与事件 |
| `self_narrative_events` / `diary_entries` | self | 自传与日记 |
| `prospective_intentions` | plan | 线索、到期、状态 |
| `competence_profiles` / `skill_trials` | skill | 能力与试炼 |
| `appraisals` / `emotion_episodes` | emotion | 情绪事件 |
| `entities` / `entity_aliases` / `culture_items` | social / fact | 人物与文化 |

### 5.3 状态机

`active` → `superseded`（被新版本替代）、`retracted`（撤回）、`archived`（衰减归档）、`forgotten`（用户删除或墓碑）。每次状态变化写审计记录。

## 6. 作用域与隐私

作用域是记忆系统的宪法：定义一条记忆在什么世界、对谁、以什么形式可见。它由多维标签、访问上下文、策略引擎与投影共同构成，单一字段只是其中最浅的一层。

### 6.1 多维标签

MemoryScope 由十个维度组成：

| 维度 | 取值 | 说明 |
| --- | --- | --- |
| 所有者 | 用户 / 她 / 共有 / 第三方 | 谁拥有这条记忆 |
| 主体 | 用户 / 她 / 群友 / 第三人 / 世界 | 记忆关于谁 |
| 受众 | 仅自己 / 仅私聊 / 指定群 / 所有群 / 公开 | 谁能知道 |
| 场合 | 私聊 / 群聊 / 直播 / 独处 / 多人通话 | 记忆在哪个场景产生 |
| 关系距离 | 陌生 / 熟悉 / 亲近 / 家人 | 对谁可以说 |
| 敏感度 | 普通 / 敏感 / 禁忌 / 不可外传 | 说出后的风险 |
| 可推断性 | 可直接说 / 可暗示 / 可承认 / 不可推断 | 允许表达到哪一步 |
| 时效 | 会话内 / 短期 / 长期 / 永久 / 到期 | 记忆的有效期 |
| 角色 | 助手 / 朋友 / 恋人 / 公开形象 | 哪个表达面可用 |
| 设备 | 桌面 / 手机 / 公共屏幕 | 哪个设备可以显示 |

现有 `scope` 字段作为受众维度的快捷取值保留，其余维度先默认，逐项启用。

### 6.2 五个世界

私人世界（私聊）、关系世界（两人约定与亲密）、群体世界（某个群）、公共世界（公开事实）、内心世界（不外传的想法）。同一条记忆可以在多个世界有投影。

### 6.3 AccessContext 与判定

AccessContext 包含场景、在场者、关系、授权、时间、表达面。判定输出五种结果：allow（原文）、redact（概括）、hint（暗示）、deny（不提）、ignorance（装作不知道）。

### 6.4 投影

同一条记忆按上下文生成原文、概括、模糊、暗示、否认、延迟六种视图；存储只有一份，投影是渲染函数。

### 6.5 四张图

归属图、知情图、关系图、传播图，全部从事件日志派生、可重建、可审计。知情图区分「允许知道」与「实际知道」；传播图记录说出口之后的知情扩张。

### 6.6 策略引擎与不变量

八条不变量：默认拒绝、最小可见、知情者一致、传播不可逆、删除彻底、可审计、不确定保守、角色不越界。规则声明式、带版本、带优先级；冲突取更严格的一方。

### 6.7 注入过滤

注入前按当前场景与 AccessContext 选择投影：群聊只取群世界的投影与公开部分，私聊取私人世界与关系世界；越界内容不注入、不外传、不进日志。

### 6.8 删除与审计

用户删除一条记忆时，连带证据、向量、缓存、叙事引用、知情记录一起删除；审计记录谁在什么场景读过什么，但不保留可还原的正文。

## 7. 存储与迁移

### 7.1 现有表扩展

计划新增列：

- `assertions`：`scope`、`privacy`、`valid_from`、`valid_to`、`opposing_evidence`、`review_after`。
- `episodes`：`scope`、`privacy`、`arousal`、`valence`。
- `interaction_evidence`：`scope`。
- `reflections`：`scope`、`opposing_evidence`、`derivation_model`、`derivation_prompt_version`、`review_after`。
- `prospective_intentions`：`scope`。

### 7.2 新增表

| 表 | 用途 |
| --- | --- |
| `memory_short_term` | 短期缓冲 |
| `memory_consolidation_queue` | 巩固任务队列 |
| `memory_conflicts` | 冲突记录 |
| `memory_people` | 他人模型 |
| `memory_shared_events` | 共同记忆 |
| `memory_narratives` | 叙事节点 |
| `memory_quality_metrics` | 质量指标 |
| `memory_forget_queue` | 遗忘队列 |

### 7.3 迁移

编号从 `0068` 起，按里程碑拆：

- `0068_memory_scope`：作用域与隐私列。
- `0069_memory_short_term`：短期缓冲与巩固队列。
- `0070_memory_conflicts`：冲突表。
- `0071_memory_people`：他人模型与共同记忆。
- `0072_memory_narratives`：叙事节点。
- `0073_memory_quality`：质量指标与遗忘队列。

### 7.4 门禁

- 每张表只有一条 `CREATE TABLE`，迁移与 `ensure_*_tables(conn)` 共用；`tests/test_ddl_single_source.py`。
- 新增表登记到 `companion-architecture-v2.md` 第 5 节的「实际」列；`tests/test_adr_tables.py`。
- 新增 Python 依赖登记到第 3.1 节；`tests/test_adr_packages.py`。
- 迁移编号登记进 `MIGRATION_IDS` 与 `_STATIC_MIGRATIONS`。

## 8. 写入管线

### 8.1 输入

对话回合、事件、活动步骤、情绪评价、关系事件、内心思考、用户更正、群聊消息。

每条候选进入抽取器前先经 `ScopeResolver` 打多维标签（所有者、主体、受众、场合、关系、敏感度、可推断性、时效、角色、设备）；未标注的候选使用默认值，默认值不允许进入公开场景。

### 8.2 抽取器

按类型分抽取器，输出候选记录：事实、事件、关系、意图、偏好、更正、情绪归因、自我叙事。抽取器保持纯函数风格，便于单测。

### 8.3 显著性

```
salience = w1 * user_emphasis
         + w2 * arousal
         + w3 * repetition
         + w4 * relationship_relevance
         + w5 * commitment_or_plan
         + w6 * novelty
         + w7 * goal_relevance
         - w8 * routine_penalty
```

权重放配置，默认值按现有 `assertion_salience` 的校准结果取。

### 8.4 写入决策

- 显著性过阈值：进巩固。
- 中等：进短期缓冲。
- 低但需追溯：只留证据。
- 无信息量：丢弃。

写入前经策略引擎判定写入许可：所有者与受众决定这条记忆能否写入目标世界；隐私等级与可推断性同时决定后续表达上限。

### 8.5 巩固

- 短期缓冲按会话、主题、时间聚成情节。
- 重复事实升级为断言，置信度与显著性上调。
- 关系事件更新关系状态。
- 情节进入自传与反思。
- 冲突按 v1 第 9 节的七类处理，未实现的 REINFORCE、REFINE、NOOP 补上类型。

### 8.6 再固化

每次召回后写回：召回次数、最近召回、置信度调整、情绪重新激活。召回路径的写回不得阻塞回合。

## 9. 检索管线

### 9.1 查询理解

意图、时间范围、实体、情绪、场景、作用域。

进入召回前先构造 `AccessContext`（场景、在场者、关系、授权、时间、表达面），与记忆的多维标签匹配后才进入候选集。

### 9.2 多路召回

补 v1 第 22 节缺失的三条通道：实体关系图、情节邻接、联想扩散。现有词面、向量、对象域、时间窗保留。

### 9.3 融合排序

```
score = match * w_match
      + salience * w_salience * decay(age)
      + arousal * w_arousal
      + relation_weight * w_relation
      + recency * w_recency
      + retrieval_strength * w_strength
      - redundancy
```

### 9.4 预算与打包

按上下文窗口分配：事实、情节、关系、自传各一份；去重；冲突提示；来源标注。

候选命中后经 `AccessEngine` 判定 allow / redact / hint / deny / ignorance，再由 `Projection` 选择原文、概括、模糊、暗示、否认、延迟视图。

### 9.5 注入

注入格式：事实句、回忆片段、不确定表达、时间参照。注入的是投影视图，不是原始记忆；每条带来源，支持「你怎么记得」的追问。

### 9.6 缓存分层

- 稳定前缀：系统提示词（不含昵称）、公共稳定贡献者。
- 变化层：昵称、私有记忆、群记忆、时间、情绪、状态。
- 群聊与私聊共享稳定前缀；`audience_scope` 只过滤变化层。

## 10. 遗忘与修正

### 10.1 衰减

按类型与重要性取曲线；高显著性有保护期；高唤醒衰减慢；近期召回衰减慢。

### 10.2 保留策略

按类型、作用域、隐私等级设定保留期；`never_share` 到期删除，不归档。

### 10.3 主动抑制

补 v1 第 12 节的中间状态：抑制记录不删除事实，但从检索与提示词里排除，用户可解除。

### 10.4 用户删除

删除一条、一类、一段时间的记忆，连带证据、向量、缓存、叙事引用、知情记录与传播记录。

### 10.5 元记忆

记忆索引、无记忆表达、置信度、来源监控、记忆请求（「你还记得吗」）。

## 11. 社会记忆与叙事

- 他人模型：称呼、偏好、禁区、关系、共同经历、承诺、情绪模式。
- 共同记忆：双方视角的事件，带情绪与意义。
- 社交图谱：人、群、关系、事件。
- 自传：生命故事、转折点、价值观、目标、遗憾与骄傲。
- 身份版本：漂移记录与原因。
- 叙事一致性检查：叙事与事实冲突时修正或标记不确定。
- 叙事投影：自传与叙事按角色与作用域过滤，公开形象面不引用亲密记忆。

## 12. 群聊与私聊

- 群聊写 `group:<room>`，读 `group:<room>` 加公开部分。
- 群聊不写 `private`，不读 `private`。
- 群记忆有保留期，短于私聊。
- 群聊回合仍走现有 `turn_origin` 守卫，记忆写入改为群作用域，不再整体跳过。
- 群聊提示词只注入群记忆与公开贡献者。

## 13. 作业调度

| 作业 | 频率 | 幂等 | 失败处理 |
| --- | --- | --- | --- |
| 回合后增量巩固 | 每回合 | 是 | 记录并下轮重试 |
| 日级巩固 | 每日 | 是 | 记录并告警 |
| 衰减 | 每日 | 是 | 记录 |
| 冲突扫描 | 每日 | 是 | 记录 |
| 叙事生成 | 每周或重要事件后 | 是 | 记录 |
| 索引重建 | 按需 | 是 | 记录 |
| 遗忘执行 | 按策略与用户请求 | 是 | 记录 |
| 质量评估 | 每周 | 是 | 记录 |
| 作用域审计与知情图重建 | 每日 | 是 | 记录 |

作业落在 `memory/jobs.py`，由现有生命周期循环或独立调度器触发；不阻塞对话回合。

## 14. 观测与工具

- `autonomy.status` 增加 `memory` 字段：条数、类型分布、作用域分布、队列长度、最近巩固、冲突数。
- 记忆看板：写入、召回、遗忘、冲突、质量。
- 记忆浏览器：按类型、作用域、时间、实体筛选。
- 记忆回放：重放一段时间的写入与召回。
- 记忆注入器：测试用写入。
- 记忆追踪：一条记忆从证据到注入的链路。
- 作用域观测：各作用域的条数、访问审计、泄露计数、拒绝与模糊化计数。

## 15. 测试策略

- 单元：显著性、抽取器、衰减曲线、融合排序、作用域过滤、冲突分类。
- 集成：回合写入、检索注入、群聊作用域、删除连带、再固化写回。
- 门禁：分层、建表单源、ADR 表与依赖、CoreContext、provider_env 生成物、ruff。
- 基准：长期对话集、遗忘请求、冲突更正、群聊与私聊交叉、隐私越界检查。
- 作用域矩阵：私聊、群聊、直播、角色、时间、敏感度六组场景，覆盖泄露、误拒、投影一致性。
- 评测指标：召回准确率、遗忘命中率、叙事连贯评分、关系一致性评分、隐私违规数、用户评分。

## 16. 里程碑

按依赖顺序，不按折中顺序：

| 里程碑 | 交付物 | 验收 |
| --- | --- | --- |
| M1 模型与作用域 | `record.py`、`scope.py`、`access.py`、策略引擎、迁移 0068、统一读写 | 现有表可投影；作用域矩阵首组通过 |
| M2 编码与缓冲 | `encode.py`、`salience.py`、`buffer.py`、迁移 0069 | 回合写入候选、缓冲淘汰、显著性单测 |
| M3 巩固 | `consolidate.py`、冲突分类补全、迁移 0070 | 情节、语义、关系、自传的巩固集成测试 |
| M4 检索 | `retrieve.py`、`context.py`、`AccessEngine`、`Projection`、三条候选通道 | 多路召回、融合排序、预算注入、来源可追溯；作用域投影正确 |
| M5 遗忘与修正 | `forget.py`、`meta.py`、抑制、删除连带 | 衰减、保留、删除、抑制、元记忆测试 |
| M6 社会与叙事 | `social.py`、`narrative.py`、迁移 0071、0072 | 他人模型、共同记忆、自传、叙事一致性 |
| M7 作业与观测 | `jobs.py`、`audit.py`、`autonomy.status` | 作业幂等、看板字段、回放与追踪 |
| M8 评测与基准 | 基准数据集、指标、报告 | 长期场景评测通过、隐私零违规 |

## 17. 风险与对策

| 风险 | 对策 |
| --- | --- |
| 错误记忆 | 来源链、置信度、用户更正、冲突检测 |
| 过度记忆 | 显著性门槛、保留策略、定期压缩 |
| 隐私泄露 | 作用域、隐私等级、注入过滤、审计 |
| 人格漂移 | 叙事一致性检查、身份版本、价值观锚点 |
| 成本与延迟 | 批处理、缓存、增量、按需 |
| 依赖锁定 | 存储与检索抽象、可替换、降级路径 |
| 数据漂移 | 抽取器版本化、回归评测 |
| 记忆污染 | 来源可信度、敏感内容过滤、写入审计 |

## 18. 开放问题

1. 群记忆的保留期取多长。
2. 隐私等级与用户可见范围如何界定。
3. 记忆注入的上下文预算比例。
4. 用户可见的记忆管理范围。
5. 巩固与叙事生成的模型调用预算。
6. 程序性记忆的表结构是否复用 `capability` 体系。

## 19. 验收标准

- 里程碑各项验收通过，测试与 lint 绿。
- 分层、建表、ADR、CoreContext 门禁绿。
- 长期场景评测通过，隐私违规为零。
- 群聊与私聊作用域隔离测试通过。
- 提示词稳定前缀在私聊与群聊之间一致。
- 切片文档写明 Verification，未做的干净机、真模型、真实场景写明。
- 新能力进入运行时与 IPC，不只存在于测试。

## 20. Verification（2026-11-18）

- 主线记忆与门禁测试：`test_memory_native`、`test_memory_contract_shared`、`test_memory_contract_independent`、`test_memory_provider_factory`、`test_memory_transfer`、`test_memory_injection`、`test_memory_scope_access`、`test_memory_scope_access_independent`、`test_memory_graphs`、`test_memory_invariants`、`test_memory_policy_matrix`、`test_architecture_layers`、`test_ddl_single_source`、`test_adr_tables`、`test_core_context_contract`、`test_assemble_runtime_ctx_completeness`、`test_provider_env_schema`、`test_ipc_dispatch` 通过；ruff 全部通过。
- 十维作用域：迁移 `0069_memory_scope_dims`，两套 provider 写入十维标签并用 `AccessEngine` 判定、`Projection` 渲染。
- 四张图与不变量：`memory/graphs.py` 构建归属、知情、关系、传播图；`memory/invariants.py` 覆盖八条不变量；`memory/policy.py` 输出 `access-v1` 规则快照。
- 场景矩阵：静态矩阵 48 格与运行时矩阵（4 场景、两套 provider）泄露率均为 0。
- 全量回归：记忆、作用域、图、不变量、矩阵与门禁共 41 passed；50000 行压力下 native 召回 2 条 SQL、衰减 1 条 SQL，independent 召回 2 条 SQL、衰减 2 条 SQL。
- 向量压力：50000 行记忆、200 条 1024 维向量，检索 2 条 SQL，精确命中 1 条。
- 多语言：中文、英文、日文三条查询各自命中对应语言的记忆，脚本 `evals/memory_vector_multilingual.py`。
- 默认 independent 实机验证：`memory.provider_status` 返回 `IndependentMemoryProvider`、`healthy: true`；`memory.import` 把主库 6 条记录导入独立库，状态显示 4 条活动记忆（同值合并后的数量）。
- 回合写入：`RunController` 在 independent 模式下把用户回合提取的事实镜像到 provider（`tests/test_memory_write.py`）。
- 真实回合：本地会话发送「我叫阿策，我喜欢喝咖啡」后 provider 条目从 4 增到 5；`memory.search` IPC 返回 5 条独立库记忆。
- 注入开关：启动器已设置 `SORA_MEMORY_INJECT=1`；注入路径由 `tests/test_memory_injection.py` 验证提示词包含 provider 记忆。真实回合日志出现 `memory provider injection: 4 hits`，确认独立库记忆进入提示词装配。
- 镜像叙事：回合事实以自然句写入 provider（如「用户喜欢咖啡」），真实回合回复同时提到咖啡与茶；新写入的茶因置信度低于已有咖啡被冲突规则判为 NOOP，条目保持 5。
- 真实核心：默认 `SORA_MEMORY_PROVIDER=independent`，native 仍可切换；两套都能启动；`SORA_MEMORY_INJECT` 默认关闭，打开后注入测试通过；生活循环的记忆维护生产者每六小时调用一次 `decay`。
- 质量与开销：短查询 recall 1.0、precision 1.0；每次召回 2 条 SQL；多轮跨轮召回 1.0。详见 `memory-provider-comparison-20261118.md`。
- 切换与回滚：导出导入命令行可用，往返演练记录合并数量；流程见 `memory-provider-rollback-20261118.md`。
- 未做：真实对话的主观质量评估；更大规模（50000 行以上）的向量写入与检索压力测试。
- 向量召回：硅基流动 `BAAI/bge-m3` 已配置（`SORA_EMBEDDING_*`、`SORA_VECTOR_RETRIEVAL=1`），independent 写入向量并在检索时按余弦相似度重排；`evals/memory_vector_recall.py` 验证语义查询命中。

## 21. 文档索引

- 开发文档（本文件）
- 组件说明 `memory-system-components-20261118.md`
- 独立设计 `memory-independent-design-v1.md`
- 对比报告 `memory-provider-comparison-20261118.md`
- 默认选择 `memory-provider-decision-20261118.md`
- 切换回滚 `memory-provider-rollback-20261118.md`
- 合并清单 `memory-integration-checklist-20261118.md`