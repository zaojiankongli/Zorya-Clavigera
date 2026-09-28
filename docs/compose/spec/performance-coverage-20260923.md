---
feature: performance-coverage-20260923
status: local-verified
updated: 2026-09-25
---

# AI 回合性能与模块 SQL 归因（2026-09-23）

## 做了什么

- `scripts/stmt_attribution.py` 现在按 App 中实际装配的 Offline `RunController` 端口运行，覆盖 C1 检索/C2 认知提交/C3 Episode 与意图/C4 世界学习与私密思考/C5 Care 与 Reflection，并按调用模块和组件汇总 SQL 条数；全程零 Provider。
- 将这项归因接入 `perf_all.py`，并加入 `tool_reliability.py` 的重复运行清单。组件映射显式声明，未归类模块单列 `OTHER`，避免静默漏算。
- 从 10 轮离线全装配回合发现 `validate_refs()` 对同一 source batch 分两次查询（source 存在性、tombstone）。现合并成单条 UNION 查询，同时返回两类检查结果；对提交者的引用校验仍 fail-closed，并保持“missing 优先于 tombstoned”的错误顺序。
- 为双 refs 校验增加 SQL 语句数回归，`explain_hotpaths.py` 增加 source/tombstone 两个主键查找计划门禁。

## 结果

同一脚本、同一 10 轮离线场景、以 SQL 条数而非墙钟衡量：

| 指标 | 优化前 | 优化后 |
|---|---:|---:|
| SQL 语句/回合 | 106.3 | 98.3 |
| `validate_refs` 调用归因语句/回合 | 16.0 | 8.0 |
| C1 组件 SQL/回合 | 34.0 | 26.0 |
| C2 组件 SQL/回合 | 36.2 | 36.2 |
| C3 / C4 / C5 / M1 SQL/回合 | 10.0 / 3.0 / 3.0 / 20.1 | 不变 |

主要语句数由来源存在性与 tombstone 验证重复查询造成；合并后每次批量 refs 校验只发一条 SQL。`EXPLAIN QUERY PLAN` 对 evidence 与 tombstone 两侧都选择主键覆盖索引，没有全表扫描。

## C1 检索阶段评测增量（2026-09-23）

按本报告上一版明确的下一步，新增 trace 驱动的 FTS / candidate pool / policy filter / ranker / final selection / abstain 分层诊断：

- `retrieval.py` 在每个候选 trace 中写入实际 SQL 路由名次及 baseline（相关性 + confidence）、RankingSignal 后 reranked、终选名次；不改变线上候选或排序行为。
- `scripts/eval_memory_quality.py` 按返回的 trace ID 拉取 trace，不读取“最新一条”；`sora.cognition.retrieval_eval` 负责纯函数式汇总和 stage error examples。数据集升至 v2，逐条标注评测层；评测清单 evaluator version 升至 3。
- C1 v2 结果：FTS 相关正例 2/2；candidate pool、policy eligible、final selection 均 11/11；8 个 answerable case 的 baseline / reranked MRR 均 1.0，1 个 case 的顺序发生变化；5 个 abstain 用例 5/5，0 false answer / 0 false abstain。两个 near-miss（拿铁查询命中咖啡、海口查询命中当前上海）都由 `object_not_exact` 拒绝。
- Importance 两个 probe：候选池召回 2/2；同一 eligible pool 上 baseline@3 为 1/2，启用显式 salience rerank 后为 2/2，gain 为 0.5。此项仍为诊断，不是门禁。SQL route 预取本身 salience-aware；该指标**不**是无 salience prefetch 的反事实。当前 fixture 只有 10 个事实，没覆盖 64 条/route 上限竞争。
- 一轮写入 SQL 归因保持：全装配 98.3 SQL/turn；匹配单事实回合普通偏好 81、importance 83、增量 2 SQL。加入阶段名次没有新增业务 SQL。当前 50-turn growth 场景有 3 条 retrieval traces/turn、1548 bytes/turn；这是 trace 总体大小快照，非相对增量，也不作耗时承诺。

## C1 per-signal evaluator v5（2026-09-23）

在上一节 evaluator v3 的 trace 分层基础上，新增可审计的每 signal 前缀名次：`stage_ranks.signals` 对每个已注册 `RankingSignal` 记录其前缀集合排序（例如第二个 signal 的 rank 已包含第一个 signal）。trace 仍然分别保留 baseline、完整业务 rerank 与 selected，不将新 signal 的效果合并回显式重要度。

C1 importance probe 的度量现在明确区分：baseline@3 **1/2**；`explicit_importance` 专属前缀阶段@3 **2/2**；完整业务 rerank@3 **2/2**；实际 selected@3 **2/2**；显式重要度阶段 gain **0.5**。C1 主数据集结果仍为 13/13；candidate pool、policy eligible、final selection 各 11/11，FTS 2/2，abstain 5/5，near-miss 2 个均被 hard policy 过滤。指标非门禁，且目前的 candidate pool 来自 salience-aware SQL prefetch。

验证：`pytest ../tests/test_evaluation.py -q` **14 passed**；`eval_all.py --only c1-memory-retrieval-quality --json-out dist/eval-report-stagewise-v5-20260923.json` **13/13 PASS**，dataset v2 / evaluator v5。上述报告只覆盖 C1 目标评测；当前工作区全量 pytest、完整 eval 与 perf 验证待本轮后续改动完成后统一复跑。

## C1 overflow prefetch 对照与历史删除过滤（evaluator v6，2026-09-23）

- `core/src/sora/cognition/prefetch.py` 提供静态、allow-listed 的 route-order seam。生产 `retrieve_assertions()` 仍固定使用 salience-aware policy；neutral/no-salience policy 只供离线对照，通过同一查询路由、hard filters、importance 投影和下游 RankingSignal。没有新增 IPC、运行时配置或动态加载入口。
- 评测动态生成 70 个 user:likes facts（超过 `user_predicate` 路由上限 64）和一个高 importance tombstoned decoy。neutral pool 有 64 条但不含目标，candidate recall / selected recall 均 0/1；salience-aware pool 也为 64 条，目标 route rank=1，candidate recall / selected recall 均 1/1。decoy 在两个策略下均被 SQL hard filter 排除。
- 同一预取池内排序仍单独报告：普通 C1 importance probe baseline@3 1/2、`explicit_importance` 前缀阶段@3 2/2、full business/selected@3 2/2、gain 0.5。它和 overflow candidate recall 不合并归因。
- 发现并修复 historical predicate route 仅检查状态、时间查询可复活 tombstone 内容的问题。active/historical SQL 共享 tombstone 与 source-evidence gate，historical 只放宽状态到 active/superseded。4 类 assertion/assertion_key/evidence/evidence_event 墓碑都有最早称呼回归。
- `explain_hotpaths.py` 现在从 retrieval 模块复用 hard-filter 常量和两个 PrefetchPolicy 的 ORDER BY。`EXPLAIN QUERY PLAN`：active / historical predicate 查询使用 `idx_assertions_active`、`idx_assertion_salience_active` 及 tombstone/evidence 键查找，无表扫描；各查询需 `USE TEMP B-TREE FOR ORDER BY`，这是当前排序方案的计划特征，未新增索引。neutral policy 仅在离线比较中执行，不增加生产回合 SQL。
- evaluator v6 / dataset v2：C1 13/13 PASS；主质量指标均 1.0，FTS 2/2，候选/eligible/final 11/11，5/5 abstain；2 个 near-miss 均 hard-filtered。完整 eval 汇总 7 项 offline PASS、2 项 Provider SKIP，共 167 passed / 0 failed。

## C1 三路 overflow 与 BM25 控制（evaluator v7，2026-09-23）

- `user_predicate`、`entity_exact`、`fts_literal` 三条 bounded route 各有 >64 fixture（user-predicate 为 69 个 neutral + target + decoy；entity/FTS 各为 68 个 neutral + target + decoy）。每路 neutral target candidate recall **0/1**、salience-aware **1/1**，target route rank=1；每组 list 长度均为 64。用户偏好 route 使用 CognitionStore 写入，entity/FTS fixtures 用固定 ID 与字段长度建出 68 个常规候选、一个重要 target、一个重要 tombstone decoy。
- FTS route 在 neutral/salience 查询前用运行时一致的 FTS literal 词项对 70 个 projection 执行无 limit BM25 probe：70 个分数相同，且返回集包含 tombstoned decoy。该 decoy 随后在两个检索策略下都被 `_ANSWERABLE` 在 route limit 前排除。
- `prefetch_sensitivity` 汇总 3 个不同 query fixture：candidate route recall neutral **0/3** → salience-aware **3/3**；full-query selected recall **0/3** → **3/3**。entity/FTS route 在各自查询里会重叠，selected 是 full-query 结果，不声称单一路由造成最终选择；route ranks/candidate membership 用于路由级归因。
- `explain_hotpaths.py` 复用运行时过滤与 policy ORDER BY：entity exact 计划用 `idx_assertions_lower_object` / `idx_assertions_lower_subject`，salience join 用 `idx_assertion_salience_active`；FTS 计划包含 `SCAN s VIRTUAL TABLE INDEX`（正常 FTS 虚表索引访问），其他关系无 table scan。所有 route 仍有 `USE TEMP B-TREE FOR ORDER BY`，没有新增索引。
- C1 evaluator v9 / dataset v2 仍为 13/13 主质量 case，其他 stage/importance 指标保持 v7 结果；`salience_contract` 11/11 gate；Provider 未连接。selected scope 明确为 full query。

## Memory chronology determinism（2026-09-23）

- `CognitionStore._utc_now()` now applies a process-local monotonic microsecond step when the Windows wall clock repeats a value. Memory `created_at` ordering therefore cannot fall back to UUID ordering for consecutive evidence writes.
- This keeps earliest/current temporal queries deterministic without changing SQL route limits or adding a database index. Regression coverage is in `tests/test_prospective_intent.py` and the existing multiday rewrite/reference/time-conflict fixture.

## C1 explicit salience contract gate（evaluator v9，2026-09-23）

- 新增纯函数汇总模块 `core/src/sora/cognition/salience_eval.py`，把 salience contract 的 case 状态、紧凑期望/实际标签和失败摘要与检索 stage evaluator 分开。错误报告不复制 fixture 原文。
- `eval_memory_quality.py` 新增 11 个确定性 salience checks，按 extraction/revision/conflict/lifecycle 分类：显式重要、critical boundary、无 cue 不晋升、显式降级、double-negation abstain、重复 cue 幂等、deemphasis revision、contradiction isolation、无标注更新保持 salience、跨时序冲突隔离、forget invalidation。重要度由 evidence cue 解析后再写入 SQLite；contract 不直接把数据集标签写入产品状态。
- 结果：`SALIENCE_CONTRACT_OK 11/11`；`salience_contract.accuracy=1.0`（11/11；按 extraction/revision/conflict/lifecycle 分类，含 cross-temporal isolation）。该契约是 C1 evaluator gate，失败会使脚本返回非零；importance Recall@3 和 `retrieval_stages` 仍保持 diagnostic/non-gating。

## 当前工作区 Verification（2026-09-23）

- Ruff 全范围 PASS；全量 pytest：**634 passed**，2 个上游弃用警告。
- 完整 `eval_all`：7 项离线 PASS、2 项 Provider SKIP，共 **168 passed / 0 failed**；C1 dataset v2 / evaluator v9 13/13，salience contract 11/11。FTS 2/2、candidate pool / eligible / final 11/11、abstain 5/5，两个 near-miss 均被过滤。
- importance 诊断：baseline@3 1/2、explicit-importance prefix@3 2/2、full business / selected@3 2/2，gain 0.5（2 probes）。三路 >64 fixture：route candidate recall neutral 0/3 → salience-aware 3/3；full-query selected 0/3 → 3/3；FTS BM25 70/70 ties validated with tombstone decoy still projected but hard-filtered.
- `perf_all.py --quick`：`PERF_ALL_OK`，8 步通过、10 项按 quick 跳过；`tool_reliability.py --runs 2`：10 个快速脚本均 2/2；`doc_claims.py` PASS。`EXPLAIN QUERY PLAN`：entity exact 用 lower object/subject expression indexes；FTS 用 virtual-table MATCH index；三路 salience/tombstone/evidence 查找均有索引、无 relational table scan。排序产生临时 B-tree，无新索引。
- SQL attribution：98.3 SQL/turn；matched preference/importance 81/83（+2）。50-turn growth：3 retrieval traces/turn、1662 bytes/turn。报告：`core/dist/eval-report-stagewise-v9-20260923.json`。Provider 未调用。

## 范围与下一步

当前归因仍是一个有明确语句 cue 的全装配离线回合，不代表 Goal/Temporal IPC、真实向量 Provider、真实模型推理或音频通道性能。C4/C5 低 SQL 数也不代表 CPU 成本低；所有跨机器延迟仍不设绝对门槛。

下一步继续扩展真实来源优先级、开放域语义质量和真实 embedding profile；C1 词法回归不替代独立 Provider 评测，也不把 salience contract 的结构性通过外推成开放域重要度识别。

## C1 versioned salience dataset（evaluator v10，2026-09-23）

- `evals/memory_retrieval_cn_v1.json` 升至 dataset v3，新增 `salience_contract.version=1`。抽取 cases、证据/断言操作和 compact checks 由数据集托管，脚本只负责执行固定的 allow-listed evaluator operations；后续增加 case 不需要在脚本中复制一组硬编码 fixture。
- 新增跨来源 evidence 保留、多次 salience revision、旧 evidence 重放拒绝、forget 后迟到 evidence 拒绝等 checks；总计 16/16，按 extraction 5、revision 5、conflict 4、lifecycle 2 汇总。失败报告仍只输出 case id、compact expected/actual 和 detail，不回显 fixture 原文。
- `salience_contract_version=1` 写入质量 JSON，并列为 C1 quality 的 required metric；catalog evaluator version 升至 10，dataset version 与 evaluator version 分开记录。
- Verification：`pytest ../tests/test_evaluation.py -q` **17 passed**；`eval_all.py --only c1-memory-retrieval-quality --json-out dist/eval-report-stagewise-v10-20260923.json` **13/13 PASS**，输出 `SALIENCE_CONTRACT_OK 16/16`；完整 `perf_all.py` **18/18 PASS**，包含 shell build、真实 Core + 浏览器 e2e、frozen smoke 及全部性能测量。真实 embedding/provider 未连接。

此前的 600 passed / 140-case 离线报告是初始 SQL 归因切片快照。

## AI rewrite cold-cache batching 与 predicate registry（2026-09-24）

- 运行时首个语义改写回合会把静态 `PredicatePrototype` 文本用于分类。旧实现按 exemplar
  逐条 `embed()`；当前注册表有 18 个文本，首次缓存填充由 18 个 embedding 请求合成
  `embed_many()` 的 1 个请求（每批上限 `EMBED_BATCH_SIZE=32`）。请求数量由输入数/批上限
  决定，不写绝对耗时门槛；缓存命中后的回合不重复填充。批量失败/返回形状无效时回退逐条，
  缺失单项也只重试该项。`test_episode_shared_history.py` 对批大小、完整顺序及降级路径作断言。
- Prototype 现在是一个显式静态 query-to-predicate registry：canonical query 到谓词通过
  预建索引 O(1) 命中，重复 ID / 已登记谓词的 canonical query、无 embedding label 的新谓词、以及“无谓词却未标记
  unrecorded”的声明在装载时失败。works_as/has_pet/likes_season 走已有 `user_predicate`
  SQL 路由；age/color 等没有已注册记忆字段的类别仍 fail-closed。没有增加迁移、IPC 或动态
  执行数据集代码。
- 准确率审查把“她平常爱吃啥”对齐咖啡、把“不爱吃茶”对齐“不要吃什么”判为证据越界；
  v3 样本现拒答 food-category 问句，并用“喜欢喝什么”“不喜欢/讨厌什么”测试既有偏好。
  同一 fixture 中已存在的 job/pet/season facts 改为正向目标，避免把可检索真事实标成
  abstain。Provider dataset 从 v2 升为 v3，32 个 case 不变；真实 Provider 未运行。
- Verification：`uv run pytest -q` **667 passed**；offline `eval_all` 为 7 PASS / 2 Provider
  SKIP、173 passed / 0 failed；Ruff 全范围 PASS；`perf_all.py` **18/18 PASS**。单独 SQL
  attribution 为 **98.3 SQL/turn**（C1 26.0、retrieval caller 11.0；标准场景无增量），
  matched preference/importance 为 81/83 SQL。`EXPLAIN QUERY PLAN` 的 predicate route 使用
  `idx_assertions_active`，salience / tombstone / evidence PK 均命中索引；排序仍用 temp
  B-tree，无关系表全扫、无新索引。无 Provider 请求。

## Embedding batch response-index integrity（2026-09-24）

审查冷缓存路径的 API adapter 时发现，缺失/非法 `index` 会退化为按响应位置猜测输入，
重复 `index` 则可能覆盖已有向量；Provider 乱序或响应损坏时，向量可能静默绑定到错误文本。
现在只接受唯一、有效的整数 index；缺失、非法或重复槽位保留为 `None`，由现有调用方逐项 fallback。

`tests/test_embedding_batching.py` 的 HTTP mock 回归覆盖乱序、缺失和重复 index，未访问外部
Provider。该修复不改 batch size、请求数或 runtime cache 策略，也不声称语义质量提升。
Verification：全量 pytest **676 passed**（2 个上游弃用警告）；全范围 Ruff PASS；
离线 `eval_all.py` **7 PASS / 2 Provider SKIP / 176 passed / 0 failed**。冷缓存实际吞吐未重新测量，
不报告墙钟时间。
定向 embedding/prototype 测试 **20 passed**；`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**。
同时将评测 runner 与 salience 规格中重复的 v17 记录各收敛为一份，历史 v15/v16 和 handoff
中的单一 v17 交付记录保留；不提升 evaluator 或 dataset 版本。

## Finite embedding vectors and fail-closed cosine（2026-09-24）

继续审查批量 embedding 边界时发现两类准确性/成本问题：`NaN` 余弦会绕过
`score < threshold` 检查并可能接受错误 prototype；一个非数值分量会令整个 batch 解析抛错，
进而把本可用的一批请求降级为逐条重试。

- 新增共享 `sora.vector_math`：统一拒绝 bool/字符串/非有限及不可存入 float32 的分量；
  FTS 候选内 cosine 对非有限、维度不符或数值溢出 fail-closed 为 0，避免 NaN 被排序/阈值逻辑
  当成有效高分。历史 cache 中即使已有坏值也不会拿来提升候选。
- Provider adapter 将坏向量只映射为对应槽位 `None`；index/runtime 入口再次验证并只重试该项。
  三事实 mock 场景验证一个坏响应由 1 次 batch + 3 次 fallback 收敛到 1 次 batch + 1 次 fallback；
  请求来自 HTTP mock，没有触发真实 Provider。显式传入 index 的无效向量会被拒绝，不写 cache。
- C1 retrieval contract 增加 NaN/±Inf 不得触发最近邻或 prototype 改写的回归；没有修改 C1
  quality dataset、evaluator catalog 版本或其 15 个答案标签。

Verification：全量 pytest **683 passed**（2 个上游弃用警告）；全范围 Ruff PASS；
统一离线评测 **7 PASS / 2 Provider SKIP / 180 passed / 0 failed**（C1 contract 90、quality 15）。
`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**；shell build、浏览器 e2e、frozen smoke
因 quick 配置未运行。报告：`core/dist/eval-report-finite-embeddings-v1-20260924.json`。
Provider-backed 检查未运行。

## Salience binding evaluation and extractor fallback（2026-09-25）

性能/质量审查发现，重要度 extractor 的默认“上一条事实兜底”不仅会误标记事实，还会让
后续 salience ranking 误以为证据支持了错误对象。本轮将绑定关系放进数据驱动 contract，
没有通过增加 prototype、扩大 SQL 或增加模型调用来掩盖问题。

- `extract_user_assertions()` 新增显式回指判断：只有短语明确指向上一事实，或是无对象的
  explicit deemphasis，才继承 salience；其他 cue 不跨 Assertion 泄漏。
- Dataset 从 v9 升 v10，salience contract 从 v2 升 v3，新增 4 个 evidence-binding probes；
  主质量 case 仍是 15 个，避免把评测样本扩大后误报为召回提升。
- `scripts/eval_memory_quality.py` 对每个 binding case 同时比较 signal summary 和事实绑定
  summary；失败详情只输出 compact label，不回显原始证据。

Verification：直接质量评测 **15/15 PASS**，salience contract **29/29**，scale **1/1**；
memory encoding **167 passed**；全量 pytest **690 passed**（2 个上游弃用警告）；统一离线 eval
**7 PASS / 2 Provider SKIP / 180 passed / 0 failed**；`perf_all.py --quick`
**8 步 PASS / 10 个长场景跳过**；`tool_reliability.py --runs 2` 的 10 个快速脚本均 2/2。
随后完整 `perf_all.py` **18/18 PASS**，包括 shell build、真实 Core + 浏览器 e2e、
frozen smoke、取消静默、启动/首字/回合成本、400-turn 稳定性等测量。这一步没有 Provider 请求，
也没有新增 SQL route 或索引。

## Provider evaluator vector-boundary consistency（2026-09-25）

Provider-backed evaluator 的响应校验现在复用运行时的
`sora.ports.embedding.parse_embedding_response` 与 `sora.vector_math`：
Provider 返回的 bool、字符串、非有限值或超出 float32 存储范围的分量都会 fail-closed，
而不是在真实请求与本地 cache 使用不同的可接受边界。cosine 也复用同一安全实现。

这保持 Provider 质量 gate、请求遥测和 runtime cache 的数值契约一致；没有新增请求、没有连接
真实 Provider。新增 mock 回归覆盖 float32 边界、乱序 index 与重复 index；
`test_evaluation.py` Provider mock cohort 仍全部通过。

## Assertion indexing batch enqueue（2026-09-25）

一轮用户消息可能产生多个 Assertion。`RunController._index_assertions()` 现在优先调用
`EmbeddingIndexStore.enqueue_from_assertions()`，旧的 `enqueue_from_assertion()` 保留为
兼容入口；注入的旧版 indexer 或批量异常时仍逐条回退。

批量入口在一个事务内完成一次 revision bump、一次 generation 读取、一次 Assertion 状态
`IN` 查询、一次 tombstone `IN` 查询和一次 executemany outbox insert。对同一 3 个有效
Assertion，逐条兼容入口实际执行 **15 条 SQL**，批量入口执行 **5 条 SQL**；missing
Assertion 返回 `None`，有效 outbox id 保持一一对应，重复输入仍按输入次数产生队列结果。
这次没有增加迁移、索引或 Provider 请求。

`explain_hotpaths.py` 新增 batch status/tombstone 查询计划门禁：Assertion 使用
`sqlite_autoindex_assertions_1`，tombstone 使用 `sqlite_autoindex_memory_tombstones_1`；
没有关系表全扫。回归位于 `tests/test_embedding_outbox.py`，只使用隔离 SQLite。

Verification：定向 outbox/episode 测试 **27 passed**；全量 pytest **691 passed**（2 个上游
弃用警告）；统一离线 eval **7 PASS / 2 Provider SKIP / 180 passed / 0 failed**；全范围
Ruff PASS；完整 `perf_all.py` **18/18 PASS**，其中 quick 复跑为 **8 步 PASS / 10 个
长场景跳过**；`tool_reliability.py --runs 2` 的 10 个快速脚本均 2/2。
`stmt_attribution.py` 输出 **98.3 SQL/turn**；`explain_hotpaths.py` 输出
`HOTPATH_PLAN_OK`；`doc_claims.py` 与 `git diff --check` PASS。Provider 默认未连接。

## Vector rerank lexical window contract（2026-09-25）

向量只负责重排主检索已经交给它的候选，不得从全量 `embedding_cache` 扩大答案集合。
新增 `VectorCandidateScope` 值对象和 `VECTOR_RERANK_LIMIT=5`：运行时把 primary retrieval
的有序 id 固定为 `lexical_top_k` scope；兼容的 `allowed_ids` 调用也会先转换并截断到
同一窗口。`vector_candidates()` 的 SQL 只读 scope 内 id，第二阶段仍由既有
`facts_for_query()` 再做时效/谓词/墓碑过滤。

`memory_retrieval_traces` 的 context 现在同时记录 `lexical_ids`、`vector_scope`（source、
limit、输入数量、bounded candidate ids）、`vector_hits`（rank/score）和 `vector_ids`。
六事实回归把第六个事实的向量设为最高相似度，但它在 lexical top-5 外，最终不会进入
vector ids 或上下文；没有新增 SQL route、索引或 Provider 请求。

`explain_hotpaths.py` 另增加 scoped vector query 计划门禁，确认
`idx_emb_cache_target` 与 Assertion 主键同时命中，无关系表全扫。

Verification：定向 scope/runtime 回归 **8 passed**；全量 pytest **697 passed**（2 个上游
弃用警告）；统一离线 eval **7 PASS / 2 Provider SKIP / 185 passed / 0 failed**（C1
contract 95、quality 15）；Ruff 全范围 PASS；完整 `perf_all.py` **18/18 PASS**；
`tool_reliability.py --runs 2` 的 10 个快速脚本均 2/2。Provider 默认未连接。

## Offline vector rerank diagnostic evaluator（2026-09-25）

新增版本化数据集 `sora-vector-rerank-scope-cn-v1` v1 与
`core/scripts/eval_vector_rerank.py`，不连接 Provider，使用真实 SQLite
`EmbeddingIndexStore.vector_candidate_hits()` 验证五个 case 的三类边界：likes、has_pet
各有 scope 外排除与 scope 内 rerank，sensitive_to 覆盖 scope 内 rerank，另以 likes
验证 salience precedence；64 个候选中 scope 外的最高相似度事实不能进入 top-5，scope
内目标可被向量重排到第 1 位，explicit importance 在 fused relevance 平局时仍优先。

该评测是结构/排序契约，不冒充 embedding 语义质量；没有修改 C1 主质量答案标签。
同一 metrics 现在也嵌入 C1 `QUALITY_METRICS.retrieval_stages.vector_rerank`，主检索报告能
同时看到 lexical/salience stage 与 secondary vector stage。
Verification：`c1-vector-rerank-contract` **5/5 PASS**（candidate scope **4/4**、
vector rerank **2/2**、salience precedence **1/1**）；统一离线 eval **8 PASS /
2 Provider SKIP / 190 passed / 0 failed**；C1 主质量的
`retrieval_stages.vector_rerank` 同步为 5/5。全量 pytest **697 passed**。Provider 默认未连接。

## Salience pairwise multi-value coverage（evaluator v19 / dataset v11，2026-09-25）

在不改变 15 个主 retrieval answer case 的前提下，C1 dataset 增加两条
`sensitive_to` fixture，并新增 `IMP-05`：第二组显式重要边界“拥挤场合”与高置信、
无 cue 的“寒冷”在同一宽查询中竞争。这样 likes、sensitive_to、dislikes、has_pet
四类多值/关系主题都有 pairwise 对照，且 sensitive_to 不再只有一个 pair。

- 17 个事实、15 个主 retrieval cases、5 个 importance probes；
- importance target candidate/eligible/selected 为 **5/5**；
- baseline Recall@3 为 **3/5**，explicit-importance signal/business 为 **5/5**；
- pairwise precedence baseline **0/7** → signal/business **7/7**；
- salience contract **29/29**、5,001-row scale **1/1**；importance 与 pairwise
  仍是 diagnostic/non-gating，不把固定样本写成开放域 salience 质量。

这一轮只扩充版本化 fixture 与结果口径，没有新增 SQL route、索引、Provider 请求或
主质量答案标签。

Verification：`c1-memory-retrieval-quality` **15/15 PASS**；统一离线 eval **8 PASS /
2 Provider SKIP / 190 passed / 0 failed**；全量 pytest **697 passed**（2 个上游弃用警告）；
`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**；`tool_reliability.py --runs 2`
的 10 个快速脚本均 2/2；Ruff、`doc_claims.py` 与 `git diff --check` PASS。Provider 默认
未连接，开放域 salience 与 11.4 仍未验收。

## Extensible importance cohort diagnostics（evaluator v20 / dataset v11，2026-09-25）

评测 trace 与指标聚合新增通用 `cohort` seam。运行时不改变检索行为；离线 runner
根据 probe 引用 facts 的 predicate 自动形成 cohort，并在
`retrieval_stages.importance.by_cohort` 与
`importance_pairwise_precedence.by_cohort` 中保持与总指标一致的 count/rate/coverage
口径。当前四组 pairwise 数为 likes **3**、sensitive_to **2**、dislikes **1**、
has_pet **1**。

这是诊断维度，不是新的质量门禁；旧报告没有该字段时 parser 仍兼容。没有新增 SQL、
索引、Provider 请求或绝对耗时断言。

Verification：C1 quality **15/15 PASS**；统一离线 eval **8 PASS / 2 Provider SKIP /
190 passed / 0 failed**；全量 pytest **697 passed**；`perf_all.py --quick` **8 步 PASS /
10 个长场景跳过**；`tool_reliability.py --runs 2` 的 10 个快速脚本均 2/2；Ruff、
`doc_claims.py` 与 `git diff --check` PASS。Provider 默认未连接。

## Embedding adapter batch seam（2026-09-25）

`OpenAICompatibleEmbedding.embed_many()` 现在由 adapter 自己执行
`EMBED_BATCH_SIZE=32` 的分批，而不是要求每个新调用方都记得切片；同一个
`httpx.AsyncClient` 覆盖这次调用的多个 batch，保留连接池。响应 index 仍按 batch
局部位置解析，再写回原始输入位置；空白输入不占 Provider payload。

这保持现有 runtime outbox/prototype 调用的请求数不变，同时保护未来直接调用方：
34 个输入固定为 32+1 两个请求，顺序/空槽/乱序响应均有回归。这里引用请求条数和
batch 上限，不写跨机器毫秒门槛；Provider 默认未连接。

Verification：`test_embedding_batching.py` **12 passed**；全量 pytest **700 passed**
（2 个上游弃用警告）；统一离线 eval **8 PASS / 2 Provider SKIP / 190 passed /
0 failed**；`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**；
`tool_reliability.py --runs 2` 的 10 个快速脚本均 2/2；Ruff、`doc_claims.py` 与
`git diff --check` PASS。真实 Provider 未连接。

## Embedding client lifetime pooling（2026-09-25）

`OpenAICompatibleEmbedding` 现在把 `httpx.AsyncClient` 的生命周期提升到 adapter
实例：首次非空请求时惰性创建，后续 `embed_many()` 调用和同一调用内的多个 batch
共享连接池；空输入仍不创建 client。`aclose()` 是显式关闭 seam，Core 在 gateway
退出后调用，disabled adapter 也提供同一 no-op 生命周期接口。

这避免了每次 outbox/prototype/query embedding 调用都重新创建 HTTP client，同时不
改变 batch 上限、response index 映射、坏向量 fallback 或 Provider 默认关闭策略。
新增 mock 回归确认两次调用只创建一个 client，显式关闭后继续使用会 fail-closed。
本轮没有真实 Provider 请求，性能结论仍以请求/批次数为主，不引用跨机器毫秒阈值。

Verification：`test_embedding_batching.py` **13 passed**；全量 pytest **705 passed**
（2 个上游弃用警告）；统一离线 eval **8 PASS / 2 Provider SKIP / 192 passed /
0 failed**；完整 `perf_all.py` **18/18 PASS**；Ruff 全范围 PASS。

## Provider evaluator request-plan alignment（2026-09-25）

`core/scripts/eval_embedding_chinese.py` 的 provider-backed `_embed()` 现在复用同一
`EMBED_BATCH_SIZE=32` 上限，按 batch 记录 embedding request/input telemetry，并在
所有 batch 上保持统一维度与严格 index 校验。这样质量评测的请求计划与 runtime
embedding adapter 一致；当前 67-input fixture 的计划是 **3 个 embedding 请求**
（32+32+3），而不是一个不受上限约束的超大 payload。

这只改变评测请求计划与性能遥测，不改变质量标签、默认 Provider skip 或真实网络边界；
无 Provider 凭据时不会运行。

## Provider quality cohort diagnostics（catalog evaluator v4 / dataset v3，2026-09-25）

Provider metrics 现在同时保留按 quality group 和按 fact predicate 的诊断视图；
cohort 使用 `<group>:<case-id>` 保证同一 case 跨 vector/policy/rerank 阶段不会碰撞。
这为后续真实 Provider 语义质量的跨主题比较提供稳定维度，不改变 gate，也不把
likes/name/abstain 等异质 cohort 合成单一分数。

同时输出 abstention diagnostics：expected/predicted abstain、true abstains、false
answers 和 false abstains，按 cohort 保留；该指标不与语义质量 gate 合并。

`eval_embedding_chinese.py --dry-run` 可在真实请求前检查输入规模和拒答样本：
当前 67 inputs、3 个 embedding batches、8 个 quality groups、14 个 expected-abstain
cases。该路径不连接 Provider。

## RankingSignalRegistry 静态扩展 seam（2026-09-25）

`core/src/sora/cognition/ranking.py` 新增不可变 `RankingSignalRegistry`，将 signal 名称、
唯一性和 `score()` 形状校验集中到一个显式装配点。registry 可以从已有 profile 生成扩展
profile，也可以按名称选择 allow-listed 子集；`CognitionStore` 新增 registry 注入入口，
旧 `ranking_signals` tuple 保持兼容，二者同时传入会 fail-closed。

这是 Hermes 风格“注册 + profile 组合”的本地静态 seam，但不扫描用户目录、不动态执行
Python 插件，不改变默认 explicit-importance、hard filter、向量 scope 或 SQL route。
后续增加 confidence/calibration/relationship rank signal 时，可以只新增独立实现、
对应 evaluator 和 profile，不把新规则散落到检索调用方。

Verification：ranking 定向回归 **5 passed**；全量 pytest **704 passed**；统一离线 eval
**8 PASS / 2 Provider SKIP / 192 passed / 0 failed**；`perf_all.py --quick`
**8 PASS / 10 个长场景跳过**；随后完整 `perf_all.py` **18/18 PASS**（含 shell build、
真实 Core + 浏览器 e2e、frozen smoke 和长场景）；Ruff、`doc_claims.py` 与
`git diff --check` PASS。Provider 默认未连接，真实语义质量仍未验收。

## Vector query lazy factory（2026-09-25）

配置向量的回合路径此前先查询一次 lexical scope，确认有可用缓存候选后才生成 query
embedding，再用第二次相同 cache 查询做 vector rerank。现在
`EmbeddingIndexStore.vector_candidate_hits()` / `vector_candidates()` 支持显式
`query_vector_factory`：先完成 hard filter 和 cache 行读取，确认存在候选后才调用
factory，并在同一次查询内完成 vector 排序。

`RunController` 用该 seam 传入 query embedding callback，因此有缓存候选时由两次
vector-cache SQL 收束为一次；没有缓存候选时 factory 不执行，不会为了空向量索引发
Provider 请求。直接传 `query_vector` 的旧入口保持兼容；`query_vector` 与 factory
同时传入会 fail-closed。

这不改变 lexical top-5 scope、时序/谓词 hard filter、salience fusion 或坏向量处理。
回归覆盖 cached/uncached 两条路径，确认 factory 只在 cached candidate 存在时调用。
Verification：outbox/episode 定向测试 **29 passed**；全量 pytest **706 passed**；
统一离线 eval **8 PASS / 2 Provider SKIP / 192 passed / 0 failed**；完整
`perf_all.py` **18/18 PASS**。真实 Provider 未连接。

## CandidatePrefetchRegistry 静态扩展 seam（2026-09-25）

候选池的 route-order 现在通过不可变 `CandidatePrefetchRegistry` 装配：
`salience_aware` 为生产默认，`neutral` 只用于离线反事实比较。registry 统一校验
policy 名称、typed `order_spec()` 形状和唯一性，`register()` 返回新 profile，不修改
已有 profile；未知 policy 或未注册 policy fail-closed。policy 不返回 SQL，固定的
route prefix 由 renderer 统一生成；因此 SQL 片段仍只来自代码内 allow-list，不读取
用户目录、不执行动态 SQL/插件。

该 seam 只决定 bounded route 的预取顺序；hard answerability filter、后续
`RankingSignal` 排序、向量 lexical scope 和最终时序选择保持独立。未来增加
candidate route-order profile 只需注册一个实现并补离线对照，不改检索主流程或
扩大召回范围。生产 `retrieve_assertions()` 仍固定使用 salience-aware policy，
neutral 不进入线上回合。

Verification：candidate scope/retrieval 定向测试 **101 passed**；全量 pytest
**712 passed**（2 个上游弃用警告）；统一离线 eval **8 PASS / 2 Provider SKIP /
196 passed / 0 failed**；`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**；
随后完整 `perf_all.py` **18/18 PASS**；Ruff、`doc_claims.py` 与
`git diff --check` PASS。Provider 默认未连接。

## PerformanceRegistry 统一性能目录（2026-09-25）

`core/src/sora/performance.py` 新增不可变 `PerformanceRegistry`，把
`perf_all.py` 原本散落的 18 个 tuple step 收束为带 ID、组件、门禁属性和长场景属性
的静态 catalog。当前组件分为 tooling、protocol、shell、distribution、cognition、
ai-runtime 和 storage；其中 AI 相关的首字、取消、回合成本、启动和长会话稳定性可
按组件单独运行。

`perf_all.py` 现在只负责执行，不再拥有第二份步骤定义；默认行为仍运行全部 18 项，
并新增 `--only <id>` 与 `--component <name>` 选择 allow-listed profile。未知项、
重复项、路径越界和空 profile 都 fail-closed。该目录不扫描用户路径、不执行动态命令，
新增测量只需注册 `PerformanceSpec` 并补脚本/门禁测试。

SQL 归因也收束为同一模块中的 `SqlAttributionRegistry`：`stmt_attribution.py` 不再
维护独立的 `COMPONENT_MODULES` 字典，模块前缀冲突按最长前缀解析，未归类模块仍落到
`OTHER`；`<unknown>` owner 与已知但未注册模块在 coverage 中分开统计。新增可选
`--json-out`，输出 schema version、每组件/每 caller SQL 条数、coverage、matched turn
delta 和 registry provenance，方便后续 dashboard/evaluator 消费；这是 caller attribution
而非数据库执行成本，墙钟耗时仍不进入门禁。

示例：

```powershell
uv run python scripts/perf_all.py --quick --component ai-runtime
uv run python scripts/perf_all.py --quick --only hotpath-plans --only prompt-assembly
uv run python scripts/perf_all.py --quick --json-out dist/perf-suite.json
uv run python scripts/stmt_attribution.py --turns 10 --json-out dist/stmt-attribution.json
```

Verification：性能目录与 SQL attribution 定向测试 **12 passed**；`test_reporting.py`
与 performance-suite 定向测试共 **17 passed**；两个 allow-listed
measurement 选择运行 **2/2 PASS**；JSON 报告 schema 回归通过。全量 pytest **737 passed**
（2 个上游弃用警告）；
统一离线 eval **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**；
完整 `perf_all.py` **18/18 PASS**；`tool_reliability.py --runs 2` 的 10 个快速脚本
均 2/2；Ruff、`doc_claims.py` 与 `git diff --check` PASS。Provider 默认不连接。

## Offline profile 组合报告（2026-09-25）

新增 `core/src/sora/reporting.py` 与
`core/scripts/compose_offline_report.py`，把现有 `eval_all.py` 质量报告和
`stmt_attribution.py --json-out` 性能报告组合成一个 `offline-v1` profile。

组合器保留两套不同的组件口径：

- `quality.by_component` 继续使用 `EvaluationSpec` 的 C0–C5/M3；
- `performance.catalog` 使用 `PerformanceRegistry` 的 tooling/cognition/ai-runtime
  等性能组件；
- `performance.measurements` 只挂已采集的报告，未采集的 catalog 项明确标记
  `collected=false`；
- 性能报告的 `performance_component` 必须与静态 catalog 一致，未知/重复/错配报告
  fail-closed。

这样不会把 C1 的质量准确率和 cognition 的 SQL caller attribution 相加成一个伪总分，
但后续可以在同一 profile 里加入更多检索、记忆、AI runtime 或 Provider telemetry
报告。

示例：

```powershell
uv run python scripts/compose_offline_report.py `
  --quality-report dist/eval-report.json `
  --performance-report dist/stmt-attribution.json `
  --out dist/offline-profile.json
```

Verification：`test_reporting.py` **5 passed**；当前本地 profile
`quality=10`、`performance=1`，JSON 可解析且 `sql-attribution` 组件核对通过。
组合器加入后全量 pytest 为 **737 passed**（2 个上游弃用警告），统一离线 eval
仍为 **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**。
Provider 默认未连接。

`perf_all.py --json-out` 同时输出 `performance-suite` artifact：保留 selected catalog、
PASS/FAIL/SKIP/MISSING、quick profile 和 gating failures，不把单次墙钟耗时写成性能结论。
该 artifact 可通过 `compose_offline_report.py --performance-suite` 与质量 JSON、SQL
attribution JSON 一起组合。本轮完整 suite JSON 验证为 selected=18、passed=18、
failed=0、skipped=0、missing=0。

## AI Runtime metric artifacts（2026-09-25）

`first_token.py`、`turn_cost.py`、`cancel_latency.py` 新增可选 `--json-out`，
统一通过 `build_performance_metric_report()` 输出 typed `performance-metric` artifact。
三项均属于 `ai-runtime`，Provider 字段固定为 `disabled`，并明确记录
`offline-stand-in wall clock` 的观测基准；这些指标用于同机趋势和 profile 组合，
不作为跨机器绝对耗时门禁。

当前报告内容：

- `first-token`：按 case 记录 local pre、首字等待、总首字时间和无 delta 情况；
- `turn-cost`：按 scenario 记录 commit/context、model、streaming local 和 total local；
- `cancel-latency`：按 case 记录 p50/p95、残留 delta、迟到事件和 run status。

三份 artifact 已与 SQL attribution、完整 performance suite、质量报告组合为本地
profile：当前 `quality=10`、`performance=4`，AI Runtime 三项与 cognition 的
SQL attribution 均能按 catalog 追溯。

Verification：三脚本 `--json-out` 实测均输出可解析 JSON，首字/回合/取消门禁分别
为 `TTFT_OK`、`TURN_COST_OK`、`CANCEL_OK`；组合 profile 校验通过。全量 pytest
**737 passed**，完整 `perf_all.py` **18/18 PASS**。Provider 默认未连接。

## Startup / baseline / growth metric artifacts（2026-09-25）

继续将三个已有测量脚本接入同一 typed artifact：

- `perf_baseline.py --json-out`（兼容旧 `--json`）输出 `turn-baseline`，保留每个
  benchmark 的 SQL statement count 与观察性 p50/p95；
- `startup_time.py --json-out` 输出 `startup`，区分 source/frozen 的 cold/warm
  launch-to-ready 样本；
- `db_growth.py --json-out` 输出 `db-growth`，记录表级 rows/bytes per turn、
  文件增长和 projection。

这三项分别归入 `ai-runtime`、`ai-runtime`、`storage`；JSON 中都声明 observation
basis，不把墙钟或小规模 projection 当成发布门禁。当前本地组合 profile 已扩展到
`performance=7`，覆盖 SQL attribution、AI Runtime 五项和 DB growth。

Verification：`turn-baseline`、`startup`、`db-growth` 三个 JSON 实测可解析，并已
与质量报告、其余 AI metrics、完整 performance suite 组合通过。Provider 默认未连接。

质量侧的 `retrieval_stages`、salience contract、importance pairwise 和 vector
rerank metrics 也会随带 metrics 的 evaluation 自动进入 `quality.metrics`，因此
检索/记忆的准确率与重视度诊断终于和 AI 性能指标处于同一个可追溯 profile；两套
component taxonomy 和门禁口径仍保持分离。

`QualityDiagnosticRegistry` 将这些路径显式注册为 18 个诊断项，并由
`compose_offline_trend.py` 生成 JSON/HTML 趋势视图。诊断缺失显示为 `missing`，
不会悄悄转换成 0；后续新增 salience cohort 或 retrieval stage 只需注册新的
diagnostic spec 和对应 evaluator metric。多 profile 输入时，trend 会对 higher/lower
指标做相邻版本回归检测，并按 cohort 展开 delta。

本轮用 `eval-report-salience-binding-v10-full-20260925.json` 与当前报告完成了真实
历史 profile 对照：输出 **2 series / 18 diagnostics / 0 regressions / 0 gate failures**；当前历史
报告缺少部分新 selection 字段时仍可兼容组合。

统一组合入口现在支持 `--baseline-profile` 与 `--fail-on-gate`，因此 salience/retrieval
回归可以在写出 profile/trend 后作为交付门禁执行；advisory regression 仍只记录，不
阻断。

## Offline quality evidence attached to the performance profile（2026-09-25）

离线 profile 现在同时保留质量诊断的紧凑失败证据：只记录
allow-listed evaluation/source/case/stage/route/reason 字段，不写入原始记忆、
fixture 文本、用户消息或 Provider 输出。`compose_offline_trend.py` 在相邻
profile comparison 中输出 `failure_sample_delta`，包含新增、消失和数量变化；
它与数值 regression 分开，仍由静态 `RegressionPolicyRegistry` 决定 gate/advisory，
不会把样本出现直接解释成性能回归或质量 gate。

当前交付 profile 由 `compose_offline_report.py --fail-on-gate` 生成，
quality artifact 为 **10** 项、performance measurements 为 **8** 项，
performance-suite 为 selected **18**、passed **18**、failed **0**、
skipped **0**、missing **0**。历史 salience profile 对比为
**2 series / 18 diagnostics / 0 regressions / 0 gate failures**；
failure sample delta 为 **0 → 0**。

Verification（2026-09-25 当前工作区）：全量 pytest **746 passed**（2 个上游
弃用警告）；统一离线评测 **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**；
完整 `perf_all.py` **18/18 PASS**；`test_quality_diagnostics.py`
**4 passed**。Provider 默认未连接，真实 Provider 和开放域语义检索仍未验收。

## Prompt assembly metric artifact（2026-09-25）

`prompt_assembly.py` 现在支持 `--json-out`，使用同一
`performance-metric` schema 输出 `prompt-assembly`。artifact 保留 serial、
`asyncio.gather`、同进程比值、winner 和每个 prompt read 的稳定 ID；只把
墙钟作为本机 observation，不设跨机器绝对耗时门禁。

同时新增 `core/src/sora/runtime/prompt.py` 的不可变
`PromptAssemblyRegistry`。默认 registry 固定 context contributor 的顺序，
`RunController` 只消费 allow-listed step ID 到 handler 的绑定；可以注入一个
新的 registry/handler 做扩展或测试，不扫描用户目录、不动态执行插件代码。
单个可选 contributor 失败时只跳过该片段，不让整轮回复失败。

这一步没有改变运行时 prompt 顺序。现有实测仍由脚本明确验证 serial winner：
同一 aiosqlite worker thread 上并行 gather 只增加 task 调度开销，因此生产路径
继续串行；后续新增 prompt read 可以沿稳定 step ID 接入报告，而不复制另一套
JSON 组装逻辑。

## Structured ContextItem budget and trace（2026-09-25）

`core/src/sora/runtime/context.py` 新增 `ContextItem`、
`PromptContextBuilder` 和 `PromptContextBuildResult`。每个进入模型的片段现在可
带有稳定 ID、kind、source_ref、confidence、valid_time、perspective、
section、instruction_class、priority、required 和确定性的 token estimate；trace
只保留这些 provenance/预算元数据，不复制片段正文。

同一模块新增不可变 `ContextBudgetRegistry` / `ContextBudgetSpec`。默认按
`system`、`relationship`、`care`、`reflection`、`tools`、`episodes`、
`intentions`、`entities`、`memory` 等 section 设上限；全局 4096-token budget
仍作为第二层上限。后续增加新的 context source 只需声明 section 和 priority，
不改 builder 算法。

`RunController` 已将默认上下文、实体别名、共同经历、记忆事实、abstain/clarify
策略和工具策略统一转成 `ContextItem`，再经过同一个 builder 选择。required 项
优先保留，optional 项按 priority 选择，先受 section budget、再受 global budget
约束，最后恢复注册顺序，避免“重要度排序”改变模型看到的语义段落顺序。必需项若
超过 section/global budget 不静默丢弃，trace 标为 `required_overflow`；普通超预算
项同时记录 `dropped_ids` 与 `global_budget` / `section_budget` 原因。

这让后续增加新的记忆通道或 AI context source 只需注册一个 typed item/handler，
而不用在 `_run_stream` 继续堆叠字符串拼接。`memory_retrieval_traces` 同一轮的
context payload 现在也保留 prompt selection trace，可区分“没召回”“召回但预算
丢弃”和“已进入模型上下文”。

当前 synthetic prompt probe 使用 24 个 item、3 个 section 和 256-token budget，
选择 **13/24**，丢弃 **11**；当前丢弃均由 global budget 触发，section usage 为
entities 76 / memory 95 / reflection 76 tokens；同进程 builder median 约
**0.02 ms**，只作结构/同机观察，不设跨机器绝对耗时门禁。

示例：

```powershell
uv run python scripts/prompt_assembly.py --json-out dist/prompt-assembly.json
```

将该 artifact 与 SQL attribution、其余 AI Runtime metrics、quality report 和
performance-suite 组合后，offline profile 的 performance measurements 从
**7** 扩展为 **8**，component 仍为 `ai-runtime`。Provider 默认未连接。

Verification：真实脚本 artifact schema 回归 **1 passed**；全量 pytest
**746 passed**（2 个上游弃用警告）；完整 `perf_all.py` **18/18 PASS**；
`test_prompt_registry.py` **3 passed**、`test_prompt_context.py` **3 passed**；
组合 profile `quality=10 /
performance=8`，gate failures 为空。

## Context budget retention quality metric（2026-09-25）

C1 quality evaluator v21 将实际 retrieval selected keys 接入
`PromptContextBuilder`，在 4096-token default 与 128-token stress profile 下
检查 context recall、abstain safety、importance retention 和 required policy
retention。stress profile 额外放入 18 个低优先级 noise items，当前丢弃 250 个
noise items，但 15 个 retrieval case 的 context recall 仍为 1.0，5 个 importance
probe 的目标保留率仍为 1.0，5 个 abstain case 安全率为 1.0。

这项指标只证明 deterministic context selection 没有在预算压力下丢掉已选关键事实
或安全规则，不替代真实模型回答质量。当前质量 diagnostics registry 为 23 项，
required policy retention 为 gate，其余 context budget 指标为 advisory。

Verification：全量 pytest **748 passed**；统一离线评测
**8 PASS / 2 Provider SKIP / 196 passed / 0 failed**；完整 `perf_all.py`
**18/18 PASS**；offline profile `quality=10 / performance=8`，trend 为
**23 diagnostics / 0 regressions / 0 gate failures**。

## Runtime stage timing breakdown（2026-09-25）

本轮把 AI runtime 的阶段观测从脚本外围下沉到真实 `RunController`：

- 新增 `core/src/sora/runtime/timing.py` 的不可变
  `RuntimeStageRegistry` / `RuntimeStageSpec`，默认覆盖 prompt nickname/source
  assembly、rewrite/lexical/vector retrieval、auxiliary context、context preselection/
  selection、history load、model first delta、stream persistence 和 finalization。
- `RunController` 支持 `RuntimeTimingSink`。每轮只发布相对单调时钟 stage trace、
  outcome、profile、stage count/status 和有限计数器；不写 SQLite、不带 prompt、
  history、用户消息、模型输出或 token，sink 失败被隔离。
- `first_token.py`、`turn_cost.py` 的 typed `performance-metric` artifact 增加
  `stage_breakdown`，统一按 registry 聚合真实回合 trace。`not_run` stage 与实际
  stage sample 分开，后续可直接用来决定是否缓存昵称、合并读取或调整 retrieval
  pipeline，而不是先猜测瓶颈。

这项观测不改变 Provider 默认关闭、记忆所有权或 prompt 语义；wall-clock 只作同进程
趋势，不设置跨机器绝对毫秒阈值。新增阶段必须注册静态 spec，不能由用户目录或运行时
字符串加载动态代码。

Verification：`test_runtime_timing.py` 覆盖 registry、content-free trace、聚合和
真实 RunController 接线；runtime/context/prompt 定向回归 **10 passed**，现有
conversation/stream/memory 回归 **20 passed**；两个性能脚本均输出包含
`stage_breakdown` 的可解析 artifact。最终补跑全量 pytest **762 passed**（2 个上游
弃用警告）、完整 `perf_all.py` **18/18 PASS**、统一离线 eval **8 PASS / 2 Provider
SKIP / 196 passed / 0 failed**，Ruff、`doc_claims.py`、`git diff --check` 和
`tool_reliability.py --runs 2` 均 PASS。Provider、开放域语义质量与 11.4 仍未验收。

## Prompt singleton read consolidation（2026-09-26）

根据真实 stage breakdown，先处理 AI 回合中 prompt 前置读取，而不是修改检索排序：

- `SelfRelationshipStore.prompt_snippet()` 新增 typed `RelationshipPromptView` seam，
  将 identity、relationship state、boundary revision 和 memory revision 合并为一条
  一致性读取；边界仍只在当前 memory revision 下进入 prompt。
- `CognitiveCommitter.snapshot()` 将 cognitive revision 与 memory revision/reset
  从两条 SELECT 合并为一条 cross-join singleton read。它只改变读取形状，不改变
  snapshot 字段、CAS 或 owner 语义。
- `explain_hotpaths.py` 增加两条实际查询计划检查；两侧均使用 singleton primary-key
  lookup。`test_perf_hotpaths.py` 同时保留旧形状对照，证明 relationship prompt
  **4 → 1** 条、committer snapshot **2 → 1** 条。

同一完整离线装配回合的 SQL attribution 从 **99.6 → 95.6 SQL/turn**，C2 从
**36.4 → 32.4 SQL/turn**；matched ordinary/importance one-fact 场景为
**78/80**，显式重要度增量仍为 **2**，说明没有把 salience 写入或检索语义删掉。
这些是语句条数属性，不是跨机器毫秒承诺。运行时 stage registry 仍保留每个 prompt
source 的单独观测，后续可继续定位 `recent_tool_evidence` 或其它 contributor。

Verification：runtime/relationship/commit/hotpath/memory 相关定向回归 **43 passed**；
`EXPLAIN QUERY PLAN` 的 `commit.snapshot` 与 `relationship.prompt_view` 均为
三个 singleton primary-key lookup；`stmt_attribution.py --turns 5` 输出
`STMT_ATTRIBUTION_OK`；`turn_cost.py` / `first_token.py` 均输出带 source
breakdown 的 JSON。Provider、开放域语义质量和 11.4 仍未验收。

## Relationship singleton initialization reuse（2026-09-26）

继续看 SQL caller attribution 后发现，C2 的 `relationship._ensure_rows_on` 每轮都会
执行两条无副作用的 `INSERT OR IGNORE`，即使 singleton rows 已经存在。当前改为：

- `SelfRelationshipStore.ensure_row()` 负责一次性初始化并在实例内记住 rows-ready；
- `RunController` 在统一 cognitive commit 前确保关系 rows ready；
- `ingest_user_signal_on(..., ensure_rows=False)` 只在该已初始化的 owner 事务中使用；
- 直接调用该底层函数的 legacy/test adapter 默认仍 `ensure_rows=True`，不改变兼容语义。

这没有把关系状态移出 CognitiveCommitter：初始化是惰性 schema row setup，trust、
boundary、relationship event 仍在同一 owner transaction 中提交。SQL attribution 从
前一切片的 **95.6 → 93.6 SQL/turn**，C2 从 **32.4 → 30.4 SQL/turn**；
matched ordinary/importance 变为 **76/78**，显式重要度增量仍为 **2**。这继续是
语句数属性，不作跨机器耗时结论。

Verification：relationship/commit/memory/hotpath 定向回归通过；`stmt_attribution.py
--turns 5` 输出 `STMT_ATTRIBUTION_OK`；Ruff、query-plan、`git diff --check`
保持通过。最终补跑全量 pytest **762 passed**（2 个上游弃用警告），完整
`perf_all.py` **18/18 PASS**，统一离线 eval **8 PASS / 2 Provider SKIP /
196 passed / 0 failed**，`tool_reliability.py --runs 2` 全部纳入脚本 **2/2**。

## Ephemeral trace mode for internal prompt retrieval（2026-09-26）

`prompt_nickname()` 的归因显示，它每轮复用完整生产检索路径，却额外写一条
`memory_retrieval_traces`。这条读取只服务 system prompt，不是用户发起的 memory
search；现在新增 allow-listed `RetrievalTraceMode`：

- `persist`（默认）：用户可见/评测检索继续写完整候选、过滤、salience、selected trace；
- `ephemeral`：仍执行同一 route、hard filter、RankingSignal 和 temporal policy，
  但不写 durable retrieval trace，返回的 trace ID 为 `None`。

`prompt_nickname()` 只切换为 `ephemeral`，没有复制一套名字检索 SQL，也没有降低
证据、forget、name correction 或 salience 过滤要求。专用回归证明内部 nickname
读取不新增 trace，而后续 `search_active("我叫什么名字")` 仍正常持久化 trace。

SQL attribution 从 **93.6 → 92.6 SQL/turn**，C1 从 **26.0 → 25.0**；
matched ordinary/importance 为 **75/77**，显式重要度增量仍为 **2**。
`db_growth.py --turns 5` 显示 retrieval trace 从此前 **3 → 2 rows/turn**，
当前约 **2323 bytes/turn**。这些是本地结构性指标，不是跨机器耗时承诺。

最终验证：全量 pytest **763 passed**（2 个上游弃用警告），完整 `perf_all.py`
**18/18 PASS**，统一离线 eval **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**；
`tool_reliability.py --runs 2`、Ruff、`doc_claims.py`、`git diff --check` 均 PASS。

## Same-turn retrieval reuse（2026-09-26）

runtime stage breakdown 显示 post-commit working-memory retrieval 与 prompt lexical
retrieval 使用同一用户文本、同一 offline lexical policy；在 embedding disabled 的
默认路径上，第二次查询没有新增语义。现在通过 typed `TurnMemoryRead` 在同一 turn
复用 selected assertions 与 durable trace，新增 `retrieval.reuse` stage；只在
`rewrite is None` 且 embedding disabled 时启用，Provider/semantic rewrite 继续走
原路径。

结构性结果：

- fully wired offline SQL：**92.6 → 88.6 SQL/turn**；
- C1：**25.0 → 21.0 SQL/turn**；
- retrieval traces：**2 → 1 row/turn**；
- matched plain / importance：**75/77 → 71/73**，显式重要度 delta 仍为 **2**；
- first-token / turn-cost stage trace：`retrieval.reuse` complete，`retrieval.lexical`
  not_run。

这一步没有改变检索候选、hard filter、salience、forget 或 trace context merge；
只是把同一已提交状态的重复读取变成显式可观测的 runtime seam。

Verification（2026-09-26）：`stmt_attribution.py --turns 5` 为
**88.6 SQL/turn、C1 21.0、matched 71/73**；`first_token.py` / `turn_cost.py`
均输出 `retrieval.reuse` stage；全量 pytest **769 passed**，完整 `perf_all.py`
**18/18 PASS**，Ruff、`doc_claims.py`、`git diff --check` 和
`tool_reliability.py --runs 2` 均 PASS。

## Specialized current nickname lookup（2026-09-26）

`prompt_nickname()` 现在通过 `resolve_current_nickname()` 走固定的当前
`user:name` route。它跳过通用 query parsing、候选 trace materialization 和内部
durable trace 写入，但保留同一 `_ANSWERABLE` evidence/tombstone hard filter、
salience-aware prefetch、registered ranking signals、writer fence 与 fallback 的
forget/name-avoid 检查。用户可见 `search_active()` 不走这条 shortcut。

该实现通过 `render_prefetch_order()` 复用注册的候选策略，并由
`explain_hotpaths.py` 的 `retrieval.nickname.current` gate 验证 active assertion
与 salience join 的索引计划；因此新增 ranking/prefetch profile 时不需要复制一套
名字业务规则。

同进程 SQLite A/B 的 direct median 为 **1.56 ms**，legacy generic path 为
**1.68 ms**，ratio **0.93x**。墙钟只作观察，不作跨机器门槛；结构性结果保持
**88.6 SQL/turn、C1 21.0 SQL/turn、matched 71/73、1 retrieval trace/turn**。

Verification：`prompt_assembly.py --json-out` 产出 direct/legacy artifact；
`explain_hotpaths.py` 为 `HOTPATH_PLAN_OK`；全量 pytest **769 passed**，统一离线
eval **9 PASS / 2 Provider SKIP / 200 passed / 0 failed**，完整
`perf_all.py` **18/18 PASS**；Ruff、`doc_claims.py`、`git diff --check` 和
`tool_reliability.py --runs 2` 均 PASS。最新组合 offline profile 为
**quality=11 / performance=8**，performance-suite **18/18 PASS**，相对
retrieval-reuse baseline 的 trend 为 **2 series / 33 diagnostics /
0 regressions / 0 gate failures**。Provider 与开放域语义检索仍未验收。

## Current-memory tool evidence query plan（2026-09-26）

`prompt.source.recent_tool_evidence` 只有 1 SQL/turn，但原查询会按当前
`memory_revision` 过滤后再从 `interaction_evidence` 取最新 4 条；没有 revision
索引时 `EXPLAIN QUERY PLAN` 是 `SCAN interaction_evidence`。本轮将
`idx_interaction_evidence_revision (memory_revision)` 加入已有
`_HOTPATH_INDEXES` 注册表：

- 不新增 migration id；索引是每次启动 reconcile 的 derived state，既能覆盖已存在
  的老库，也能修复被删除的索引；
- 保留 `ORDER BY rowid DESC`，所以不改变“最新工具记录优先”的语义，也不引入
  `created_at` 跨重启排序假设；
- 计划变为 `SEARCH interaction_evidence USING INDEX
  idx_interaction_evidence_revision (memory_revision=?)`，不再扫描旧 memory
  revisions；SQL 条数仍为 1/turn。

Verification：`explain_hotpaths.py` 报告 `HOTPATH_PLAN_OK`；
旧库/部分迁移库兼容回归 **6 passed**；全量 pytest **770 passed**（2 个上游弃用
警告）；统一离线 eval **9 PASS / 2 Provider SKIP / 200 passed / 0 failed**；
完整 `perf_all.py` **18/18 PASS**；`tool_reliability.py --runs 2`、Ruff、
`doc_claims.py`、`git diff --check` 均 PASS。最新组合 offline profile 为
**quality=11 / performance=8**，performance-suite **18/18 PASS**，相对
nickname-fast baseline 的 trend 为 **2 series / 33 diagnostics /
0 regressions / 0 gate failures**。Provider 与开放域语义检索仍未验收。

## Empty nickname fallback probe（2026-09-26）

在固定 `user:name` fast path 中，当前名字 route 已经执行完整 writer fence、
`_ANSWERABLE`、evidence/tombstone、salience 与 ranking；当调用方没有 onboarding
fallback 时，后续的 name/name_avoid invalidation probe 没有输入值，也不可能命中。
现在只对 `fallback is None` 做 short-circuit；真实 fallback 值的旧语义不变。

结构性结果：

- fully wired offline：**88.6 → 87.6 SQL/turn**；
- C1：**21.0 → 20.0 SQL/turn**；
- `resolve_current_nickname`：**3.0 → 2.0 SQL/turn**；
- matched plain / importance：**71/73 → 70/72**，explicit importance delta 仍为
  **2**；
- retrieval traces：仍为 **1/turn**。

该变化只移除无输入 fallback 的内部 probe，不移除证据、salience、owner commit、
forget 或用户可见 trace。

Verification：新增回归断言空 fallback 只执行 writer fence + current-name route；
全量 pytest **771 passed**，统一离线 eval **9 PASS / 2 Provider SKIP / 200 passed /
0 failed**，完整 `perf_all.py` **18/18 PASS**；`explain_hotpaths.py`、
Ruff、`doc_claims.py`、`git diff --check` 和 `tool_reliability.py --runs 2` 均 PASS。
最新 profile 为 **quality=11 / performance=8**，performance-suite **18/18 PASS**，
相对 tool-evidence-index baseline 的 trend 为 **2 series / 33 diagnostics /
0 regressions / 0 gate failures**。Provider 与开放域语义检索仍未验收。

## Relationship agreement lifecycle and prompt index（2026-09-26）

runtime memory lifecycle dataset 升至 v2，新增 `LIFE-05`：先替代旧相处约定，再经过真实
`RunController` prompt assembly，检查当前约定出现、旧约定消失、active view 只保留
replacement。新增 scenario `relationship_agreement_revision` 和四个 allow-listed
checks；quality diagnostic `c1.runtime_lifecycle.relationship_agreement` 为 gate。

`ActivityStore.active_agreements(for_model=True)` 同时从带 OR 参数的 SQL 改为固定
current-revision 查询，并登记 `idx_relationship_agreements_prompt
(status, memory_revision, created_at)`。`EXPLAIN QUERY PLAN` 已从
`SCAN relationship_agreements` 变为按 `status + memory_revision` 的 indexed
`SEARCH`；prompt SQL 条数仍保持 1/turn，语义不变。

Final Verification：生命周期脚本 **5/5 PASS**，单组件 `eval_all` **5 cases PASS**，
约定 query-plan gate 通过，定向 lifecycle/diagnostic 测试 **9 passed**；全量 pytest
**772 passed**，统一离线 eval **9 PASS / 2 Provider SKIP / 201 passed / 0 failed**，
完整 `perf_all.py` **18/18 PASS**。`tool_reliability.py --runs 2`、Ruff、
`doc_claims.py`、`git diff --check` 均 PASS。最新 profile 为
**quality=11 / performance=8**，performance-suite **18/18 PASS**，相对
nickname-fallback baseline 的 trend 为 **2 series / 34 diagnostics /
0 regressions / 0 gate failures**。Provider 与开放域语义检索仍未验收。

## Successful terminal persistence consolidation（2026-09-26）

`run.finalization` 的 stage breakdown 显示，成功回合会把同一份 assembled
assistant content 先 partial flush，再分别更新 message、run 并插入
`assistant_turn` evidence。`ConversationStore.complete_run()` 现在把三项终态
写入收束到一个 SQLite transaction；成功路径不再重复写 pending message，cancel/
error 仍保留显式 partial flush。

这不是把 evidence 移出 SQLite，也不是把终态事件提前发出：done delta 和 complete
message event 仍在 transaction 成功后发布。短成功回复的
`stream.persistence` stage 因没有中途 append 会标记 `not_run`，terminal write
由 `run.finalization` 记录；长回复仍走原有有界中途落盘。

结构性验证：

- `complete_run()` terminal batch：**3 条 SQL**；
- fully wired offline attribution：**87.6 → 86.3 SQL/turn**；
- matched plain/importance：**70/72 → 69/71**，explicit importance delta 仍为
  **2**；
- complete/cancel/restart stream 回归与 runtime stage trace 通过；
- Provider 默认关闭，未增加 Provider 请求、表或索引。

Verification：`test_complete_run_uses_one_terminal_sql_batch`、stream/runtime
定向回归通过；随后全量 pytest **773 passed**（2 个上游弃用警告），统一离线 eval
**9 offline PASS / 2 Provider SKIP / 201 passed / 0 failed**，完整
`perf_all.py` **18/18 PASS**，`explain_hotpaths.py`、Ruff、`doc_claims.py`、
`git diff --check` 和 `tool_reliability.py --runs 2` 均 PASS。Provider、开放域
语义检索和路线图 11.4 仍未验收。

## Cancellation terminal-state attribution（2026-09-26）

取消路径原来在 active task 自己完成 terminal persistence 后，仍可能使用旧的
`RunRow` 快照进入外层 recovery：重复更新 run、扫描 history，并重复发布
cancelled event。现在 `RunController.cancel()` 在等待 task 后刷新 terminal row；
只有 task 没有完成终态时才保留 recovery fallback。

同时 `cancel_latency.py` 把取消调用期间的 SQL 计数写入 metric artifact：
`cancel_sql_statements_median` 与 `cancel_sql_statements_max`。这让取消热路径和
首字/turn cost 一样有结构性 attribution，且不把墙钟 p50/p95 当作跨机器 SLA。

本轮四个离线 case 的 cancel SQL median 为 **7、6、7、7**，late event 均为 **0**；
简单 partial cancellation 回归为 **7 条 SQL、1 个 cancelled event**。取消仍由
stream task 持有 partial flush 与 terminal event 所有权，未改变状态语义。

Verification：cancellation/stream/gateway/active-run 定向回归、`CANCEL_OK`、Ruff、
`doc_claims.py` 与 `git diff --check` 通过；最终全量 pytest **774 passed**（2 个上游
弃用警告），统一离线 eval **9 offline PASS / 2 Provider SKIP / 201 cases passed /
0 failed**，完整 `perf_all.py` **18/18 PASS**，offline profile **11 quality /
8 performance**，trend **2 series / 34 diagnostics / 0 regressions / 0 gate failures**。
Provider 与开放域语义检索仍未验收。
