# 记忆系统部件详细设计（2026-11-18）

## 0. 定位

本文承接 docs/compose/spec/memory-system-development-20261118.md，逐部件展开实现细节。架构与里程碑以主文档与 `docs/spec/memory-architecture-v2.md` 为准；本文回答每个部件具体怎么做、边界在哪、怎么验证。字段定义见主文档 5.1，作用域维度见主文档 6.1，本文不重复。当前实现状态与已知边界以 `memory-architecture-v2.md` 第 12 节为准。

## 1. 部件总览

```mermaid
flowchart TD
  A[事件日志] --> B[编码与抽取]
  B --> C[显著性]
  C --> D[短期缓冲]
  D --> E[巩固]
  E --> F[统一记忆对象与投影]
  F --> G[存储与索引]
  G --> H[检索]
  H --> I[表达与注入]
  I --> J[再固化]
  F --> K[遗忘与保留]
  F --> L[社会记忆]
  F --> M[叙事与身份]
  K --> G
  L --> G
  M --> G
  N[作用域与策略] --> B
  N --> H
  N --> I
  N --> K
  O[作业调度] --> E
  O --> K
  O --> M
  P[观测与审计] --> A
  P --> H
```

每个部件都按同一模板写：职责、输入输出、接口、流程、错误处理、测试与验收。

## 2. 事件日志

**职责**：记录一切输入，不可变、可重放，是记忆投影的唯一事实源。

**输入输出**：输入是回合消息、工具结果、活动步骤、情绪评价、关系事件、内心思考；输出是事件 id 与可重放的事件流。

**接口**：
- append(event) -> event_id
- read(range, scope) -> list[Event]
- mark_consumed(event_ids, consumer)
- tombstone(event_id, reason)
- replay(range) -> Iterator[Event]

**流程**：
1. 生成 event_id：平台消息 id 优先，缺失时用 payload 内容哈希。
2. 事务写入事件表；重复 event_id 直接返回原 id。
3. 写入成功后交给编码器；写入失败让回合失败，不进入半状态。
4. 消费者完成后写 consumed_by；重建时按消费者进度断点续跑。

**错误处理**：重复事件幂等；payload 超限拒绝并记录；磁盘写失败抛错，不静默丢事件。

**测试与验收**：重复写入只一行；删除墓碑后重放跳过；从事件重建的记忆与在线写入一致；重放可断点续跑。

## 3. 统一记忆对象与投影

**职责**：把各表投影成 MemoryRecord，提供统一读写接口。

**输入输出**：输入是各表行或写入候选；输出是 MemoryRecord 或落回原表的 id。

**接口**：
- project(row, table) -> MemoryRecord
- load(id) -> MemoryRecord
- query(filter) -> list[MemoryRecord]
- save(record) -> id
- rebuild(source_events) -> RebuildReport

**流程**：
1. 读路径按来源表选择投影函数，字段缺失给默认值，原始行放 extra。
2. 写路径把 MemoryRecord 拆回各表字段，调用原 owner 的写入函数。
3. 状态变化写版本快照，记录原因与时间。
4. 重建时按事件日志重放，逐表 upsert，进度写重建表。

**错误处理**：未知表拒绝投影；字段类型不符抛 ValueError；重建失败保留已处理进度。

**测试与验收**：每类来源字段完整；读写往返一致；重建后条数与内容一致；状态机转换只允许合法路径。

## 4. 作用域与访问策略

**职责**：决定记忆在哪个世界、对谁、以什么形式可见。

**输入输出**：输入是事件或候选、AccessContext；输出是带多维标签的记忆与 allow/redact/hint/deny/ignorance 判定。

**接口**：
- ScopeResolver.label(event, candidate) -> MemoryScope
- AccessEngine.decide(record, context) -> AccessDecision
- Projection.render(record, decision) -> str
- KnowledgeGraph.knowers(record) -> set
- PolicyEngine.check(rule_set, context) -> Decision

**流程**：
1. 写入前 ScopeResolver 打十维标签，缺省值按场景取最保守。
2. 读取前构造 AccessContext：场景、在场者、关系、授权、时间、表达面。
3. AccessEngine 先查法律与用户禁止，再查授权，再查群规与关系，最后默认拒绝。
4. Projection 按判定选视图；表达层只拿视图。
5. 传播时更新知情图，写传播事件。

**错误处理**：规则缺失按拒绝；上下文不完整按拒绝；投影失败返回空视图并记录。

**测试与验收**：场景矩阵全绿；私聊记忆不进群；群 A 不进群 B；秘密在第三人前不提；删除彻底；角色不越界。

## 5. 编码与抽取

**职责**：从事件生成候选记忆。

**输入输出**：输入是 MemoryEvent；输出是 MemoryCandidate 列表。

**接口**：
- encode(event) -> list[MemoryCandidate]
- 抽取器协议 extract(event) -> list[MemoryCandidate]

**流程**：
1. 归一化：清洗文本、解析时间、识别实体与附件。
2. 依次跑抽取器：事实、事件、关系、意图、偏好、更正、情绪归因、自我叙事。
3. 每个候选带 type、scope、privacy、claim、narrative、source、confidence。
4. 规则优先；模型候选仅在配置了模型时启用，零 Provider 只跑规则。

**错误处理**：单抽取器失败记录并继续；全部失败只留证据并告警；候选缺字段拒绝。

**测试与验收**：每类正反例；失败隔离；同一事件重复编码结果一致。

## 6. 显著性

**职责**：决定候选的去向。

**输入输出**：输入是候选与上下文；输出是 0 到 1 的显著性与分档。

**接口**：score(candidate, context) -> Salience；bucket(salience) -> remember|buffer|evidence|drop。

**流程**：
1. 计算八个因子：用户强调、情绪唤醒、重复、关系相关、承诺、新奇、目标相关、日常惩罚。
2. 加权求和并裁剪到 0 到 1。
3. 按分档：记住 ≥0.65；暂存 0.35 到 0.65；只留证据 0.15 到 0.35；丢弃低于 0.15。
4. 重复出现按次数与间隔加分，间隔越长加分越大。

**错误处理**：缺因子按 0；权重配置缺失用默认；分数越界抛错。

**测试与验收**：排序符合直觉；分档边界准确；重复强化可观察。

## 7. 短期缓冲

**职责**：暂存中等显著性的候选，等待重复或情绪强化。

**输入输出**：输入是候选；输出是被强化后转入巩固的候选或被淘汰的记录。

**接口**：push(candidate)；drain(scope) -> list；ttl_sweep(now)；stats()。

**流程**：
1. 每会话容量 20 条、全局 200 条。
2. 超容量时淘汰显著性最低且最久未访问的条目。
3. TTL 30 分钟，到期转入证据或丢弃。
4. 同类候选第二次出现时强化并转巩固。

**错误处理**：容量满时拒绝新低分候选；TTL 清理幂等。

**测试与验收**：容量与淘汰顺序；TTL 到期；强化转出；重复清理不重复写。

## 8. 巩固

**职责**：把短期候选与证据变成情节、语义、关系、自传。

**输入输出**：输入是缓冲条目、证据、时间窗；输出是情节、断言、关系事件、自传条目与巩固报告。

**接口**：consolidate(scope, window, now) -> ConsolidateReport。

**流程**：
1. 触发：回合后增量、日级、情节边界（话题切换、30 分钟间隔、会话结束）。
2. 情节：标题、摘要、时间范围、参与者、情绪、证据 id 列表。
3. 语义升级：重复 ≥2 次或置信度 ≥0.9 且来源可靠；否则留情节。
4. 关系事件：承诺、边界、冲突、修复单独入库。
5. 自传：高显著性情节或转折点进 self_narrative_events。
6. 反思：每周或情节积累到阈值，带证据。

**错误处理**：单窗口失败记录并重试；幂等键重复则跳过；证据缺失的候选不升级。

**测试与验收**：情节生成正确；重复巩固不重复创建；升级条件；反思带证据。

## 9. 冲突与版本

**职责**：处理新旧记忆的冲突，保留版本。

**输入输出**：输入是新旧主张与来源；输出是写入、拒绝、并存或标记冲突的决定。

**接口**：resolve(new, old) -> ConflictDecision。

**流程**：
1. 分类：ADD、REINFORCE、REFINE、SUPERSEDE、CONTRADICT、RETRACT、NOOP。
2. 判据：来源可靠性优先，其次时间，其次置信度。
3. 无法判定时并存，标记 conflict，表达时用不确定语气。
4. 版本表保留快照与原因，不删除历史。

**错误处理**：来源缺失按低置信度；旧行置信度更高时拒绝写入；版本写失败回滚事务。

**测试与验收**：七类判定；版本链完整；并存表达；撤回只影响目标。

## 10. 存储与索引

**职责**：持久化记忆对象、版本、向量、全文、图。

**输入输出**：输入是 MemoryRecord 与索引请求；输出是查询可用的存储与索引状态。

**接口**：save(record)；load(id)；search_index(query)；rebuild_index(target)；stats()。

**流程**：
1. 结构化主表是唯一事实源，写入事务化。
2. 向量、FTS、图作为投影异步更新，带版本号防漂移。
3. 冷热分离：热数据在主表，冷数据归档，索引保留。
4. 重建从事件日志重放，幂等并记录进度。

**错误处理**：投影更新失败进入重试队列；版本落后重建；归档失败保留原行。

**测试与验收**：重建一致；索引命中；归档后仍可查；并发写不丢版本。

## 11. 检索

**职责**：把查询变成带分数与来源的命中。

**输入输出**：输入是 MemoryQuery 与 AccessContext；输出是 MemoryResult。

**接口**：recall(query) -> MemoryResult。

**流程**：
1. 查询理解：意图、时间解析、实体识别、情绪线索。
2. 多路召回：FTS、向量、实体图、情节邻接、时间线、触发词、情绪、关系。
3. 融合：匹配度 × 0.4 + 显著性 × 0.25 + 时间衰减 × 0.15 + 关系 × 0.1 + 检索强度 × 0.1；MMR 去重。
4. 预算：事实 40%、情节 30%、关系 20%、自传 10%，超预算截断并标注。
5. 无结果时返回空并标记，不编造。

**错误处理**：单路召回失败降级其余通道；向量不可用回退词面；查询为空返回空。

**测试与验收**：召回率、排序、预算、无结果、单路失败降级。

## 12. 表达与注入

**职责**：把命中变成自然语言，并保持缓存前缀。

**输入输出**：输入是命中与 AccessContext；输出是注入文本与表达提示。

**接口**：render(hits, context) -> str；compose(prompt, hits) -> Prompt。

**流程**：
1. 投影视图决定表达：原文、概括、模糊、暗示、否认、延迟。
2. 确定与不确定语气按置信度选择。
3. 时间参照用相对时间；来源可追问。
4. 记忆只进变化层，稳定前缀逐字节不变。

**错误处理**：投影失败给空；预算溢出截断并标注；缓存前缀变化告警。

**测试与验收**：投影正确；缓存前缀哈希一致；不确定表达；来源可追溯。

## 13. 再固化

**职责**：召回后写回记忆强度与访问信息。

**输入输出**：输入是命中与使用结果；输出是强度、访问次数、最近访问时间的变化。

**接口**：reconsolidate(hits, outcome)。

**流程**：
1. 只对用户实际使用的记忆强化，内部检索不强化。
2. 写回访问次数、最近访问、显著性微调、情绪再激活。
3. 异步批量写，不阻塞回合。

**错误处理**：写回失败进入重试队列；重复写回幂等；不改变来源与版本。

**测试与验收**：写回幂等；回路控制；异步不阻塞；强化的记忆排序上升。

## 14. 遗忘与保留

**职责**：让记忆随时间和请求淡出、删除、抑制。

**输入输出**：输入是时间、保留策略、删除请求；输出是状态变化与删除报告。

**接口**：decay(now)；retain(policy)；forget(request)；suppress(entity)；archive(threshold)。

**流程**：
1. 衰减：strength × exp(-t/half_life)，类型曲线不同，高显著性保护期。
2. 归档：低于阈值转 archived，深层检索可见。
3. 抑制：不删除，检索与表达排除，可解除。
4. 删除：按 id、作用域、时间段、实体；连带证据、向量、缓存、叙事、知情记录。

**错误处理**：删除事务失败回滚；抑制解除幂等；归档不丢索引。

**测试与验收**：衰减曲线；删除彻底；抑制可解除；归档后仍可查。

## 15. 元记忆

**职责**：让她知道自己记得什么、不知道什么。

**输入输出**：输入是主题或查询；输出是记忆索引、置信度与无记忆表达。

**接口**：index() -> MemoryIndex；knows(topic) -> bool；confidence(record)；explain(id)。

**流程**：
1. 维护主题到记忆条数的索引。
2. 被问到没有记忆的事时返回不知道，不补造。
3. 置信度低时用不确定表达。
4. 提供来源解释。

**错误处理**：索引缺失返回空；解释缺失只说不知道。

**测试与验收**：不知道时不编造；置信度准确；解释链路完整。

## 16. 社会记忆

**职责**：记住人、关系、共同经历、谁知道什么。

**输入输出**：输入是人物与事件；输出是他人模型、共同记忆、知情者集合。

**接口**：person(id)；shared_event(id)；knowers(record)；relation(a, b)；update_membership(group, members)。

**流程**：
1. 他人模型：称呼、偏好、禁区、关系、共同经历、承诺。
2. 共同记忆：双方视角的事件，带情绪与意义。
3. 社交图谱：人、群、关系、事件，支持多跳。
4. 知情者集合与传播记录随事件更新。

**错误处理**：人物缺失先建占位；成员变化重算知情；关系冲突取最新来源。

**测试与验收**：第三人隐私；共同在场；成员变化；关系推理。

## 17. 叙事与身份

**职责**：把情节编成故事，维持人格连续。

**输入输出**：输入是情节与反思；输出是叙事节点、身份版本、一致性报告。

**接口**：narrate(window)；identity_versions()；consistency_check()。

**流程**：
1. 生命故事：按主题组织情节与转折点。
2. 身份版本：漂移记录与原因。
3. 一致性检查：叙事与事实冲突时修正或标记不确定。
4. 叙事投影按角色与作用域过滤。

**错误处理**：叙事生成失败保留上一版；冲突无法判定时标记不确定；版本写失败回滚。

**测试与验收**：叙事连贯；冲突修正；身份版本；角色不越界。

## 18. 作业调度

**职责**：后台整理，不阻塞对话。

**输入输出**：输入是任务注册与到期时间；输出是执行状态、报告、错误。

**接口**：register(job)；run_due(now)；status()；cancel(job_id)。

**流程**：
1. 任务表：name、schedule、last_run、status、idempotency_key、error。
2. 到点执行；同一窗口重复执行不重复写入。
3. 超时终止；失败重试并进死信。
4. 与对话回合隔离，资源受限。

**错误处理**：失败重试有限次；死信告警；超时杀进程树。

**测试与验收**：幂等；失败重试；超时；死信。

## 19. 观测与工具

**职责**：让记忆系统可看、可查、可回放。

**输入输出**：输入是运行事件；输出是统计、追踪、回放结果。

**接口**：stats()；trace(id)；replay(window)；inject(record)。

**流程**：
1. autonomy.status 增加 memory 字段。
2. 看板展示条数、类型、作用域、召回、遗忘、冲突。
3. 浏览器按类型、作用域、时间、实体筛选。
4. 回放重放一段时间的写入与召回。

**错误处理**：统计失败返回空并标记；追踪缺失说明原因。

**测试与验收**：字段存在；追踪链路完整；回放一致。

## 20. 评测

**职责**：衡量记忆质量与像人程度。

**输入输出**：输入是场景集；输出是指标报告与回归对比。

**接口**：run_suite(suite)；report()；compare(base, candidate)。

**流程**：
1. 数据集：长期对话、遗忘请求、冲突更正、群聊与私聊交叉、隐私越界。
2. 指标：召回准确率、遗忘命中率、叙事连贯、关系一致、泄露率、用户评分。
3. 每次改动跑回归，输出对比。

**错误处理**：数据集缺失报错；指标计算失败记录；对比基线锁定。

**测试与验收**：基准运行；回归对比；隐私零违规。

## 21. 运行时接入与 provider 切换

**职责**：让记忆系统成为可替换的运行时部件。

**输入输出**：输入是配置与装配；输出是可用 provider 与健康状态。

**接口**：MemoryPort；SORA_MEMORY_PROVIDER=native 或 independent；open()；close()；health()。

**流程**：
1. 装配层按配置构造 provider。
2. 启动时健康检查，失败则启动失败，不静默回退。
3. 契约测试两套共用。
4. 数据隔离到各自数据库文件或命名空间。

**错误处理**：未知 provider 启动失败；健康检查失败启动失败；关闭幂等。

**测试与验收**：切换；契约；健康失败；关闭幂等。

## 22. 迁移与门禁

**职责**：保证改动可升级、可验收。

**输入输出**：输入是 schema 变更；输出是迁移与门禁结果。

**接口**：迁移 0068 起；MIGRATION_IDS；_STATIC_MIGRATIONS；ensure_memory_tables。

**流程**：
1. 新列用 _ensure_column；新表一条 CREATE TABLE。
2. 迁移编号连续并注册。
3. ADR §5 登记新表，§3.1 登记新依赖。
4. 生成 provider_env 产物；跑 doc_claims。

**错误处理**：迁移失败回滚；重复迁移幂等；门禁失败阻断提交。

**测试与验收**：分层、DDL 单源、ADR 表与依赖、CoreContext、provider_env、doc_claims。

## 23. 部件交互矩阵

| 部件 | 上游 | 下游 |
| --- | --- | --- |
| 事件日志 | 感知、回合 | 编码、重建 |
| 编码 | 事件日志 | 显著性 |
| 显著性 | 编码 | 缓冲、巩固 |
| 缓冲 | 显著性 | 巩固 |
| 巩固 | 缓冲、证据 | 记忆对象 |
| 记忆对象 | 巩固 | 存储、检索、遗忘、社会、叙事 |
| 作用域 | 全部写入 | 编码、检索、表达、遗忘 |
| 检索 | 记忆对象、作用域 | 表达 |
| 表达 | 检索、作用域 | 回合 |
| 再固化 | 表达 | 记忆对象 |
| 遗忘 | 记忆对象、保留策略 | 存储 |
| 社会 | 记忆对象 | 表达 |
| 叙事 | 巩固、记忆对象 | 表达、身份 |
| 作业 | 全部 | 巩固、遗忘、叙事、索引 |
| 观测 | 全部 | 看板、评测 |

## 24. 实施顺序

1. 事件日志与统一对象：可重放、可投影。
2. 作用域与策略：ScopeResolver、AccessEngine、Projection。
3. 编码、显著性、缓冲。
4. 巩固与冲突版本。
5. 检索与表达。
6. 再固化与遗忘。
7. 社会、叙事、身份。
8. 作业、观测、评测。
9. 运行时接入与 provider 切换。

## 25. Verification

- 部件文档与主文档字段、作用域维度、里程碑一致。
- 每个部件都有接口、流程、错误处理、测试与验收。
- 实施后按主文档 19 节与本文逐部件验收，测试与 lint 绿。
- 未做的干净机、真模型、真实场景评测在切片文档写明。

## 26. 部件实现映射

以下文件为计划新增，测试文件名在实现时创建；已有基础表与模块沿用主文档第 3 节。

| 部件 | 文件 | 入口 | 测试 |
| --- | --- | --- | --- |
| 事件日志 | memory/events.py | EventLog.append/read/tombstone | tests/test_memory_events.py |
| 统一对象 | memory/record.py | project/load/query/save | tests/test_memory_record.py |
| 作用域 | memory/scope.py、access.py、policy.py、projection.py | ScopeResolver/AccessEngine/PolicyEngine/Projection | tests/test_memory_scope.py |
| 编码 | memory/encode.py | encode/extract | tests/test_memory_encode.py |
| 显著性 | memory/salience.py | score/bucket | tests/test_memory_salience.py |
| 短期缓冲 | memory/buffer.py | push/drain/ttl_sweep | tests/test_memory_buffer.py |
| 巩固 | memory/consolidate.py | consolidate | tests/test_memory_consolidate.py |
| 冲突 | memory/conflict.py | resolve | tests/test_memory_conflict.py |
| 存储 | memory/store.py | save/load/rebuild_index | tests/test_memory_store.py |
| 检索 | memory/retrieve.py | recall | tests/test_memory_retrieve.py |
| 表达 | memory/context.py | render/compose | tests/test_memory_context.py |
| 再固化 | memory/reconsolidate.py | reconsolidate | tests/test_memory_reconsolidate.py |
| 遗忘 | memory/forget.py | decay/retain/forget/suppress | tests/test_memory_forget.py |
| 元记忆 | memory/meta.py | index/knows/confidence/explain | tests/test_memory_meta.py |
| 社会 | memory/social.py | person/shared_event/knowers/relation | tests/test_memory_social.py |
| 叙事 | memory/narrative.py | narrate/identity_versions/consistency_check | tests/test_memory_narrative.py |
| 作业 | memory/jobs.py | register/run_due/status | tests/test_memory_jobs.py |
| 观测 | memory/audit.py | stats/trace/replay | tests/test_memory_audit.py |
| 评测 | evals/memory_long_horizon.py | run_suite/report | tests/test_memory_eval.py |
| provider | memory/runtime.py | open/close/health | tests/test_memory_provider.py |
| 迁移 | store/db.py、memory/schema.py | 0068 起迁移与 ensure_memory_tables | tests/test_ddl_single_source.py |