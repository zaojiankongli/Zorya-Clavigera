---
feature: memory-architecture
status: current-implementation
updated: 2026-11-22
---

# 早空记忆系统 v2（当前实现）

## 1. 适用范围

本文描述当前代码中的记忆系统。实现只有一套：independent。

权威层级：产品行为看 `desktop-companion-revival.md`，架构约定看 `companion-architecture-v2.md`，阶段与交付状态看 `sora-overall-plan.md`。本文是记忆专题的当前实现说明。

## 2. 模块结构

```text
core/src/sora/memory/
  contract.py            MemoryPort 契约与数据类
  scope.py               MemoryScope、AccessContext、AccessEngine、Projection
  policy.py              八条策略规则与 access-v1 版本
  invariants.py          八条不变量校验器
  graphs.py              归属、知情、关系、传播四张图
  transfer.py            独立库的导出与导入
  runtime.py             provider 工厂
  providers/independent/ 事件日志、统一对象、冲突、巩固、向量检索
```

`memory` 属于 L2；只能向同层或更低层 import。`tests/test_architecture_layers.py` 检查。

谓词、问句原型、语义种子与语言资源（情绪词、时间词）的唯一声明点是 `core/src/sora/cognition/vocabulary.py`。`cognition/retrieval.py` 的谓词标签与原型表、`cognition/predicates.py` 的单值表与动词短语表、`cognition/extractors.py` 的语义种子、`cognition/query_intent.py` 与 `memory/encode.py` 与 `memory/salience.py` 与 `presence/group_chatter.py` 的语言线索都是它的派生视图，数据不复制。新增一个关系或一份语言资源只改这一处；`tests/test_vocabulary_registry.py` 逐项核对派生视图与声明相等，`predicate_spec()` 与 `language_terms()` 在未声明时就地抛错。

## 3. 契约

`MemoryPort` v1.0 的方法：`observe`、`remember`、`recall`、`forget`、`consolidate`、`decay`、`stats`、`health`。

数据类：`MemoryEvent`、`MemoryCandidate`、`MemoryQuery`、`MemoryHit`、`MemoryResult`、`ForgetRequest`、`ForgetResult`、`ConsolidateReport`、`MemoryStats`。

`MemoryCandidate.scope_tags` 承载十维 `MemoryScope`；`MemoryQuery.access` 承载 `AccessContext`。两者为空时保持旧行为。

## 4. Provider

### 4.1 independent（唯一实现）

- 独立数据库 `%LOCALAPPDATA%\Sora\data\memory-independent.db`。
- 表：`memory_events`、`memory_items`、`memory_versions`、`memory_embeddings`、`memory_traces`、`memory_quality`。
- 写入走事件日志与统一对象；冲突分七类：ADD、REINFORCE、REFINE、SUPERSEDE、CONTRADICT、RETRACT、NOOP。
- 检索先按作用域与隐私过滤，再按字面包含或中文 bigram 回退匹配，最后按余弦相似度重排。
- 衰减按类型半衰期与保留期归档；批量更新。

### 4.2 选择

工厂在 `memory/runtime.py`，只接受 `independent`。

## 5. 十维作用域

`MemoryScope` 的十个维度：owner、subject、audience、context、relation、sensitivity、inference、retention、role、device。

`AccessContext` 描述场景、在场者、关系、授权、时间、表达面、角色与设备。

`AccessEngine.decide` 返回 allow、redact、hint、deny、ignorance 之一；`Projection` 渲染原文、概括、模糊、暗示、否认或空视图。

十维标签保存在 `memory_items.extra.scope_tags`

## 6. 写入管线

1. 回合证据写入 `memory_events`。写进去的是这一回合答的原话（`spoken`），逐条换行连接；提示词为停放消息拼的框架不进证据，也不进记忆。
2. 提取器给出候选事实；`RunController` 把事实镜像到当前 provider。
3. provider 执行冲突判定并写入对象与版本。
4. `consolidate` 把未巩固事件聚成情节；`decay` 到期归档。

## 7. 检索管线

1. 构造 `MemoryQuery`，可带 `access` 与时间窗。
2. provider 过滤状态、作用域与隐私。
3. 文本匹配：字面包含优先，中文用 `sora.memory.text.bigram_overlap` 对原文回退。字面证据是成为候选的唯一条件。
   写入时按谓词分档：只有既在检索词表 `_PREDICATE_EMBED` 里、又不在 `MULTI_VALUED_PREDICATES` 里的谓词（`lives_in`、`name`、`works_as` 等）按单值槽位处理，按 `subject + predicate` 找前一条，换值即让旧条目退场；其余一律按 `subject + predicate + object` 判断。
4. 排序：`score = 相关性 × (0.6 + 0.4 × 强度) × (0.5 + 0.5 × 置信度) × (0.5 + 0.5 × 新鲜度)`。相关性为 0 的条目不是候选；强度与新鲜度只在相关条目之间排序。
5. 向量：已配置 embedding 时计算查询向量，只在字面候选之间做次序微调（`score += 0.02 × 余弦`）。当前 provider 的余弦对任意中文都在 0.43 到 0.47，不能当门槛；语义召回要等相似度分布量出来之后再谈。
5. `AccessEngine` 判定；deny 与 ignorance 跳过，redact、hint、fuzzy 用投影。
6. 按 budget 截断并写检索痕迹。

### 7.1 认知断言检索（CognitionStore）

- `core/src/sora/cognition/object_scope.py` 的每个对象域由声明方给出成员标记表是否完整（`MarkerObjectScope.complete`，默认 `False`）。声明不完整时该对象域只参与排序与提示，不删除事实；声明完整时同时作为事实资格与向量召回的对象过滤条件。查询未知对象域时 `ObjectScopeRegistry.is_complete` 就地抛出 `ValueError`。
- 检索准入分两类：主体、谓词、对象等式、状态与时间窗属于强制判定；类别范围（未声明完整时）、粒度与限定词属于排序或附注。任何无法完整核对的对象分类结果不得删除事实。
- `RetrievalDiagnosis.predicate_row_count` 统计候选池中与读法同主体、同谓词的行数；`answerable_row_count` 统计该读法自身接受的行数。`predicate is None`，或 `predicate_row_count > 0` 且 `answerable_row_count == 0` 时，回应策略要求先向用户澄清；`predicate_row_count == 0` 时才说明这类记忆没有记录。
- 语义通道只在规则读法不能形成可答槽位时打开（`reading_can_answer`）；一次检索最多重试一次；完整对象域不重试，安全拒答不重试。`allow_when_lexical_empty` 只跳过读法可答性判定，安全判定仍然先执行。
- 查询编码保留谓词标签、时效词与问句原文（`QUERY_EMBED_TEXT_VERSION = "query-words-v1"`）；事实编码不变，已有事实向量无需重建；余弦只参与排序，回答资格由谓词、对象与对象域规则判定。

## 8. 运行时接入

- `CoreContext.memory` 保存当前 provider；`app.py` 构造唯一实现 `independent` 并 `open()`。
- `RunController` 的 `memory_inject` 把召回结果追加到提示词，`memory_write` 把回合事实镜像到 provider。
- 生活循环的 `memory_maintenance` 生产者注册三个幂等作业：`memory.decay`（六小时，归档到期记忆并清理过期短期条目）、`memory.consolidate`（一小时，全部作用域）、`memory.maintain`（一小时，重试短期缓冲里未写入的候选、处理遗忘队列、巩固有排队事件的作用域）。
- IPC：`memory.provider_status`、`memory.search`、`memory.import`、`memory.forget` 都按当前 provider 分流。

## 9. 迁移与切换

- 导出：`evals/memory_export.py`；导入：`evals/memory_import.py`；往返演练：`evals/memory_transfer_roundtrip.py`。
- 切换流程：`memory-provider-rollback-20261118.md`。
- 独立库不在 `state.db` 的迁移清单；备份与恢复需要同时覆盖 `memory-independent.db`。

## 10. 治理

- 四张图：`memory/graphs.py` 的 `build_independent_graphs`。
- 八条不变量：`memory/invariants.py`。
- 策略版本：`memory/policy.py` 的 `access-v1`。
- 场景矩阵：`evals/memory_scope_matrix.py` 与 `evals/memory_scope_matrix_runtime.py`。
- 压力：`evals/memory_scale_pressure.py`、`evals/memory_vector_pressure.py`。

## 11. 验证

```
cd core
uv run python -m pytest -c pyproject.toml -q ../tests/test_memory_*.py ../tests/test_ipc_dispatch.py
uv run python scripts/doc_claims.py
uv run python scripts/eval_all.py
```

2026-11-18 的全量结果：`../tests` 一次跑完 **5314 passed, 9 skipped**；`eval_all.py` **18 个条目，13 passed / 0 failed / 5 skipped，850 cases**，`EVAL_ALL_OK`；`doc_claims.py` 输出 `DOC_CLAIMS_OK`。

真实对话的主观质量：`scripts/eval_memory_subjective.py` 用本机配置的 `agnes-3.0-flash` 跑三个场景（新会话里靠记忆回答事实、称呼纠正后使用最新称呼、抑制后不再提），**3/3 通过**；`eval_all.py --only c1-memory-subjective-provider --include-provider` 输出 `3 passed, 0 failed`。

## 12. 已知边界

- 设计文档 §7.2 的八张表都在独立库中并使用：短期缓冲随写入落库并在成功后清除，巩固事件入队并在巩固后标记完成；冲突、人物、共同事件、叙事、质量指标通过 `memory.insights` 读回，遗忘队列由维护作业消费。`context.py`、`narrative.py`、`social.py`、`meta.py`、`retrieve.py`、`salience.py`、`audit.py`、`buffer.py`、`encode.py`、`jobs.py`、`consolidate.py`、`world_sync.py` 都已进入运行时；`record.py` 只在导出路径使用，字段是 `memory_items` 的实际列，不是开发规格 §5.1 的完整投影。群聊回合按 `group:<room>` 写入事实、情绪、关系与情节，并注入群作用域记忆；群聊也能读 `world` 作用域的公开知识，`memory.world` 作业每小时把 `world_claims` 的有效主张镜像进记忆 provider；巩固任务覆盖全部作用域；`memory.provider_status` 返回策略快照与不变量检查结果。
- 显著性按 `salience.factors_from_candidate` 从候选读出因子，`remember` 按 `drop`、`evidence`、`buffer`、`remember` 分档：`drop` 不写对象，`buffer` 先落短期缓冲再写对象。默认权重在 `salience.DEFAULT_SALIENCE_WEIGHTS`，可用 `SORA_SALIENCE_WEIGHTS`（JSON）覆盖已有键；未知键或非数字直接报错。
- 备份与恢复同时覆盖 `memory-independent.db`；Vault 解锁时，provider 关闭后把独立库以 AES-GCM 加密为 `memory-independent.db.enc`，再次打开时解密；打开前比较明文与密文的时间戳，密文更旧时不覆盖工作副本。Provider 打开期间磁盘上是明文工作副本。
- `autonomy.status` 的 memory 字段包含 provider、健康、条数、事件数、作用域分布、类型分布、已遗忘数与检索痕迹数；召回后命中条目提升 strength 与 confidence（strength 上限 2.0）；用户说「不要再提」时写入抑制记录，检索、注入与断言通道都会跳过被抑制主题，`memory.suppressions` 可列举与解除。
- 真实长句的语义召回依赖 embedding Provider；模型对注入记忆的引用质量已在 `agnes-3.0-flash` 上验证三个场景（3/3），更大样本与更多场景仍需补。

## 13. 文档索引

- 开发与实现记录：`docs/compose/spec/memory-system-development-20261118.md`
- 组件说明：`docs/compose/spec/memory-system-components-20261118.md`
- 对比报告：`docs/compose/spec/memory-provider-comparison-20261118.md`
- 默认选择：`docs/compose/spec/memory-provider-decision-20261118.md`
- 切换回滚：`docs/compose/spec/memory-provider-rollback-20261118.md`
- 合并清单：`docs/compose/spec/memory-integration-checklist-20261118.md`
