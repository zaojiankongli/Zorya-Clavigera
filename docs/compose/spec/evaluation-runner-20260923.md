---
feature: evaluation-runner-20260923
status: local-verified
updated: 2026-09-26
---

# 统一评测入口与 C0–C5 契约及记忆质量覆盖（2026-09-23）

## 目标与边界

把散落在固定 CLI 和 pytest 文件中的确定性评测集中登记、执行并输出机器可读报告。性能测量仍由 `perf_all.py` 管理，不与质量/契约评测混为同一门禁。

`core/src/sora/evaluation.py` 提供**静态、显式评测清单**。每项声明 ID、组件、版本、入口类型（repo-relative 固定脚本或 pytest 文件集）、Provider 边界、配置要求、超时、固定用例数及可选数据集/指标元数据。既有 `script` 仍定位 `core/scripts/`；`script_path` 可安全登记仓库内其他目录脚本，不允许绝对路径或逃出仓库。pytest 文件集使用 JUnit XML 汇总到单个测试用例级结果；pytest 子进程显式指定 `core/pyproject.toml`，保证仓库的 pytest-asyncio 与共享 `tests/conftest.py` 配置生效。

新评测只需登记现有 CLI、仓库内固定脚本或固定测试文件，不扫描目录、不动态导入用户代码。Provider-backed 评测即使检测到配置也默认 `SKIP`；只有显式加 `--include-provider` 且配置完整时才运行。2026-09-24 曾对 Embedding Provider 做两次显式 smoke；默认离线评测和本次验证均未连接 Provider，MiMo 未运行。

**质量声明边界**：C0 是固定用户语句/记忆场景；C1–C5 条目是现有确定性 pytest 契约集，不等于真实模型输出质量、语义向量质量或长期陪伴质量评测。特别是 C1 离线检索通过不能关闭路线图 11.4 的真实语义检索验收。

## 当前目录

| 组件 | 评测 ID | 来源 | 用途 |
|---|---|---|---|
| C0 | `c0-chinese-offline` | `eval_c0_chinese.py` | 8 个固定中文认知/记忆场景 |
| C1 | `c1-memory-retrieval-contract` | `test_memory_retrieval.py` | FTS、来源、遗忘/墓碑和拒绝无证据等离线检索契约 |
| C1 | `c1-memory-retrieval-quality` | `scripts/eval_memory_quality.py` + `evals/memory_retrieval_cn_v1.json`（数据集 `sora-memory-retrieval-cn-v1`，版本 `11`） | 15 个中文标注用例、5 个非门禁重要度 probes（7 组 pairwise controls）；覆盖 likes / sensitive_to / dislikes / has_pet；17 个 fixture facts、29 项 salience contract（含 4 个 evidence-binding cases）、5,000-control scale corpus、三路 >64 prefetch 与 event-time stage-order 断言；离线、无 Provider |
| C2 | `c2-offline-contracts` | cognitive commit、emotion、relationship 测试 | 提交原子性、情绪证据、关系边界 |
| C3 | `c3-offline-contracts` | episode、goals、prospective、temporal 测试 | 共同历史、决策/意图、时间规则 |
| C4 | `c4-offline-contracts` | inner-life、culture、world-learning 测试 | 私密边界、共同文化和有来源的世界学习 |
| C5 | `c5-offline-contracts` | care/identity、reflection、retention 测试 | 证据、身份/关怀边界、保留与遗忘安全 |
| C1 / M3 | `embedding-chinese-provider`（evaluator v2 / dataset v1）、`mimo-tts-chinese-provider` | provider-backed CLI | 真正的向量检索/音频质量；默认跳过，显式授权后才连接 |

## 使用方式

从 `core/` 执行：

```powershell
uv run python scripts/eval_all.py --list
uv run python scripts/eval_all.py
uv run python scripts/eval_all.py --only c1-memory-retrieval-contract --json-out dist/c1-report.json
uv run python scripts/eval_all.py --only c1-memory-retrieval-quality --json-out dist/c1-quality-report.json
# 会调用外部服务，可能计费；本轮没有运行
uv run python scripts/eval_all.py --only embedding-chinese-provider --include-provider
```

默认报告路径为 `core/dist/eval-report.json`。JSON schema v1 包含应用/Git/评测版本、UTC 时间、总计与按组件汇总、每项 `PASS/FAIL/SKIP`、用例 ID/状态/失败信息、运行耗时和脱敏输出；数据集评测另含 `dataset_id`、JSON 原生 `dataset_version`、标注 `dataset_case_count`、固定 `expected_cases`（脚本输出的 gate/check 数）、指标对象和诊断指标清单。Provider retrieval v1 是 32 条标注样本、7 个聚合 gate，因此两种计数分别报告。报告中的 stdout/stderr 会对环境密钥做明文、URL 编码及 Base64 变体脱敏。

## C1 离线记忆质量指标边界

- `strict_accuracy`：15 个检索用例中，最终返回集合与标注期望集合完全一致的比例；只量答案质量。
  case 的最终 PASS/FAIL 还要求其声明的 stage-order expectations 通过。独立的 >64 synthetic
  prefetch overflow 检查是结构性回归门禁，不计入这 15 个质量用例。
- `hit_at_1`：可回答用例中，首条结果命中任一相关事实的比例。
- `recall_at_5`：回答上限 5 内召回相关标注事实数 / 全部相关标注事实数。
- `mrr`：可回答用例首个相关事实倒数排名的平均值。
- `abstain_accuracy`：期望拒答用例中实际空结果的比例。
- `importance_recall_at_k`：重要度探针标注事实在各自 top-K 结果中的总体召回率；报告同时写出 `importance_k`，当前 v11 fixture 设 K=3，所有 probe limit 必须与数据集 metric 一致。当前产品只记录用户明示的 importance signal，排序信号与 confidence 分离；五个 probes / 五个 target 仍不足以覆盖开放域 salience，指标保持**诊断项，非门禁**。
- `importance_pairwise_precedence`：同一 probe 中显式重要目标相对 `comparison_keys` 的顺序；分开报告候选池配对、policy-eligible 配对、baseline、importance signal 与完整业务排序。comparison keys 带理由，仅覆盖同一宽泛 query 下的 controls；缺候选/被 hard-filter 的配对不计入排序准确率。当前 7 个配对从 baseline precedence 0/7 提升到 signal/business 7/7，包含 likes / `sensitive_to` / dislikes / `has_pet` 对照，仍是诊断而非普遍化准确率或门禁。

当多个 `RankingSignal` 有各自 probes 时，`retrieval_stages.importance.by_signal` 与
pairwise JSON 的 `by_signal` 分开汇总；跨 signal 汇总只标成 `mixed`，不把不同 ranker 的
贡献标成某一个 signal。若任一 eligible trace 缺 signal rank，则该 probe 的 signal top-k
和 signal pairwise accuracy 标为不可用，记录实际缺排名的 candidate keys 与 pair coverage。
`coverage_status` 进一步区分 `unconfigured`、`no_candidate_pairs`、`no_eligible_pairs`、
`signal_incomplete` 与 `measured`，避免将零配对显示成 0% 精确率。

## C1 版本化数据契约（2026-09-24）

`evals/memory_retrieval_cn_v1.json` 由 `load_memory_retrieval_dataset()` 解析为 typed
`MemoryRetrievalDataset`；`sora-memory-retrieval-cn-v1` v11 仍是唯一生效版本。完整校验在
创建 fixture SQLite 数据库前完成：事实 key 唯一且置信度有限并位于 `[0,1]`；检索 case 与
重要度 probe 的 ID 唯一、目标/对照事实引用存在且两组不重叠；evaluation layer 属于静态 allow-list；
答案/排名限制为正整数且 probe K 与 `importance_limit` 对齐；嵌套 salience contract 的操作、检查类型和 evidence/assertion/result
引用都必须有效。可选 fact `occurred_at` 必须是带时区的 ISO 8601 时间；可选的
`stage_order_expectations` 只声明已知 fact key 和 trace stage 的先后关系，不承载执行代码，
且会在运行时从该次 retrieval trace 验证。未知 salience operation/check、悬空引用或 malformed
payload 在任何 fixture 写入前失败。

新 case/probe 只需扩展版本化 JSON；引入新的产品操作或评测层则需显式扩展 allow-list、
执行器与契约测试，不扫描/执行任意数据集代码。未知附加字段不会被当作指令执行；
typed parser 也不会自动把未知字段交给评测器，新增有行为的字段必须显式建模并测试。

## C1 检索阶段指标与错误归因

`retrieval_stages` 汇总候选 trace 诊断，不证明真实向量语义质量。数据集 v11 为每个样本显式声明适用层，并允许列出 candidate pair 的 stage-order 约束；声明的顺序约束作为 case PASS/FAIL 契约，其他阶段指标仍是诊断。评测器按该次调用返回的 `trace_id` 读取候选 trace，并分别汇总：

- `fts_route`：仅在标注为 FTS cohort 的样本测实际 `fts_literal` 路由召回；对 abstain cohort 另计产生候选的负例数。
- `candidate_pool`：路由并集在来源/状态/范围约束后的相关目标召回。
- `policy_filter`：候选中标注目标通过精确性、时效等候选资格过滤的召回；负例中被过滤和漏过的候选数分开记录。
- `ranker`：同一候选池上的旧 baseline（相关性 + confidence）、逐个注册 `RankingSignal` 的前缀阶段顺序和完整业务重排，分别报告 Hit@1/MRR 与顺序变化；每个 signal 阶段都包含此前注册 signal 的前缀。
- `final_selection` / `abstain`：最终 `facts_for_query` 选择的相关召回、误答和误拒；因此时序/精确性等终选策略不会被误报成 ranker 错误。
- `importance`：报告候选池/eligible 覆盖、baseline top-k、`explicit_importance` 专属前缀阶段 top-k、完整业务重排 top-k、实际 selected top-k；`rerank_gain_at_limit` 只比较 baseline 与该 signal 阶段，不把后续 signal 的贡献混入。另按数据集指定的同查询 comparisons 报 pairwise precedence，且排序分母只包含双方均过 hard policy 的 candidates；多 signal 按 signal 分组并带 coverage status。
- `prefetch_sensitivity`：分别在 `user_predicate`、`entity_exact`、`fts_literal` route 构造超过 64 条的竞争 fixture；neutral/no-salience 与 salience-aware 对照共享 hard filter、importance 投影和同一个入池后 RankingSignal。candidate recall 与 route rank 按单一路由统计；selected recall 按整条查询统计（entity/FTS fixture 的两个路由有意重叠，selected 不代表单一路由的因果贡献）。FTS fixture 另验证 70 条投影文档 BM25 相同且 tombstoned decoy 仍在 FTS projection 中，避免将相关性差异误记为 salience 增益。
- `salience_contract`：salience contract v3 的 29 个确定性显式重要度契约，除高重要度、critical boundary、无 cue、explicit low、double-negation、重复 cue 幂等、跨来源证据保留、多次 revision、三步 temporal repair、late commit 的 `occurred_at` 保留、contradiction isolation、迟到旧证据、forget 后迟到 evidence 和 forgetting invalidation 外，增加 4 个 evidence-binding cases，逐项验证 cue 所属 Assertion。该组返回失败会使 C1 evaluator 失败，不把标签直接写入产品状态。
- `salience_scale`：数据驱动的 bounded scale corpus contract。当前生成 5,000 个 controls（2,500 无 cue、2,500 explicit level-0）和 1 个低 confidence/critical target，在 64 条 `user_predicate` route 上比较 neutral 与 salience-aware prefetch；报告候选池、selected、target route rank、assertion count 与各 cohort 的 active salience rows。scale fixture 使用共享 SQLite transaction 批量写入，避免把评测 fixture 的逐条事务成本误当产品热路径性能。

JSON 指标的 `importance_metric_mode` 标识 importance Recall / per-signal / pairwise precedence 的计算语义，当前为 `...v6_pairwise_stage_prefetch_aware`；Catalog evaluator version `20` 表示整项 C1 评测还覆盖三个 bounded route 的 overflow prefetch 对照、数据集托管的 salience contract v3、5,000-control scale corpus、event-time 冲突排序、pairwise controls、declarative stage-order checks、evidence binding、第二组 `sensitive_to` pairwise probe 与按 cohort 的诊断汇总。两种版本字段作用不同，故不要求数值相同。

Trace 逐条保留各候选进入 `entity_exact` / `fts_literal` / `user_predicate` 的路由名次、baseline、每个注册 signal 的前缀名次、完整 reranked 和 selected 名次。注意：SQL 路由本身会按显式 salience 对每路 64 条上限内的候选排序，故本数据集的 candidate pool 是**salience-aware prefetch 的实际池**；`importance.rerank_gain_at_limit` 只比较同池 baseline 与 `explicit_importance` 专属前缀阶段，不是无 salience prefetch 的反事实。主数据集 17 个标注 facts 仍少于每路候选上限；独立 synthetic fixture 分别对三个 route 做 64 条上限对照，每路 neutral target recall 为 0/1、salience-aware 为 1/1 且 target route rank=1；三条整查询的 selected recall 由 0/3 到 3/3，但由于 routes 有意重叠，不能归因为单一路由独立造成。FTS 的 70 条投影（包含 tombstoned decoy）BM25 均相同；decoy 在两种策略下都被 hard filter 排除。此结果只证明固定 overflow fixtures，不代表开放域因果效果。错误样例输出 ID、fixture key、路由/阶段名次和过滤原因，不复制原始记忆文本。

评测 fixture 使用 deterministic clock 注入严格递增的创建时间，避免同精度时间戳下由 UUID 决胜导致 RET-02（最早称呼）偶发选中新称呼。`test_evaluation.py` 通过真实 `eval_all --only c1-memory-retrieval-quality` 检查 RET-02 命中旧称呼并检查 JSON 指标报告。明确 salience scorer 接入后，strict_accuracy / Hit@1 / Recall@5 / MRR / abstain_accuracy 均为 1.0，importance_recall@3 从 confidence-only 基线 0.6 升到 1.0；五个 probe 仍不足以设门禁，也不证明真实语义检索。

此项是离线词法检索质量切片；真实 Embedding/向量语义检索、模型回答质量仍未验收，路线图 11.4 验收保持开放。

## Verification（2026-09-24 当前工作区，C1 evaluator v14 / Provider evaluator v2）

- `uv run ruff check src ../tests scripts ../scripts`：PASS；全量 `uv run pytest -q`：**665 passed**，2 个上游 Starlette/httpx 弃用警告。
- `uv run python scripts/eval_all.py --json-out dist/eval-report-temporal-salience-20260924.json`：`EVAL_ALL_OK`，7 项离线 PASS、2 项 Provider SKIP，**171 passed / 0 failed**（C0 8、C1 contract 85、C1 quality 13、C2 18、C3 25、C4 9、C5 13）。Provider 未连接；报告位于 `core/dist/eval-report-temporal-salience-20260924.json`。
- C1 quality：dataset v6 / evaluator v14，13/13；strict accuracy、Hit@1、Recall@5、MRR、abstain accuracy 均为 1.0。阶段诊断：FTS 2/2，candidate pool / policy eligible / final selection 各 11/11，5/5 abstain，2 个 near-miss 均 hard-filtered。`importance_k=3`；baseline recall@K 1/2、explicit-importance prefix@K 2/2、完整 business / selected@K 2/2，gain 0.5（两条诊断 probe）。Pairwise precedence baseline 0/4、signal 4/4、business 4/4；额外覆盖高重要边界相对高置信度普通边界的多值 `sensitive_to` 查询，非门禁。Runner 把输出数据集 id/version/primary case count 同静态 catalog 对照，避免报告标签与实际 evaluator 漂移。Salience contract v2 为 25/25，`salience_scale` 1/1、5,001 assertions；两组都以稳定 `case_ids` / `failed_case_ids` 输出并在 parser 侧校验计数与集合关系。
- 本轮完整 `uv run python scripts/perf_all.py`：**18/18 PASS**，包含 shell build、真实 Core + 浏览器 e2e、frozen smoke、性能测量与 `EXPLAIN QUERY PLAN`。
- `prefetch_sensitivity`：三个 route candidate recall neutral 0/3、salience-aware 3/3，目标均 route rank 1；三条 full-query selected recall 0/3 → 3/3。FTS 的 70 条 projection（含 tombstone decoy）BM25 完全相同；selected_scope 记录为 full query，entity/FTS route overlap 不解释为独立单路因果。
- Query plans：entity exact uses `idx_assertions_lower_object` / `idx_assertions_lower_subject`；predicate lookup uses `idx_assertions_active`；salience and answerability joins use their indexes; the event-time projection adds a primary-key `evidence_events` lookup. FTS virtual `SCAN s VIRTUAL TABLE INDEX` is expected; no relational table scan. Event-time `ORDER BY` uses a temp B-tree; no index added.
- `tool_reliability.py --runs 2`：10 个快速脚本均 2/2；慢速脚本按脚本约定跳过。`doc_claims.py` 与 `git diff --check` PASS。
- C1 dataset v6 / evaluator v14：13/13；salience contract v2 为 25/25；5,001-row salience scale fixture 1/1。新增 scenario 使用隔离 DB，防止不同 scenario 的同谓词时间线互相污染。
- SQL attribution 98.3 SQL/turn，retrieval 11 SQL/turn；matched preference/importance 单事实回合 81/83（+2）。50-turn DB growth fixture 3 retrieval traces/turn、1662 bytes/turn。真实 embedding、开放域重要度、真实模型与 TTS 质量仍未验收；路线图 11.4 保持开放。

## Provider telemetry update（2026-09-24）

`embedding-chinese-provider` 现在同时解析 `EMBED_METRICS`：profile、模型、请求数、
dataset_case_count、批量输入数、向量维度和按 endpoint 的非门禁延迟摘要。catalog runner
对照 `dataset_id` / `dataset_version` / dataset case count，防止 evaluator 输出和静态注册漂移。
质量 gates 与 Provider 性能
遥测分开，缺少遥测字段会使显式 Provider 评测失败；默认离线运行仍不会触网。

两次已配置本机 smoke 的每次记录均为 1 次 embedding 请求/67 个输入、4 次 rerank
请求/4 个文档、1024 维；`VECTOR_OPEN_REWRITE_GATE` 均保留 7 条中 1 条失败。
延迟样本存在明显差异，只用于 profile/network 观察，不构成 11.4 开放域语义检索验收。

### Versioned Provider dataset v2（catalog evaluator v2）

`sora-embedding-retrieval-cn-v1` 的 32 个样本现由
`evals/embedding_retrieval_cn_v1.json` 托管并带稳定 case ID。清单分 FTS 6、vector 6、
bounded rewrite 10、open rewrite 7、library abstention 3；dataset contract 在执行外部请求
前拒绝重复 ID/query、未知 fact labels 和 FTS/vector 查询集合漂移。

2026-09-24 标签审查修正 OPEN-02：fixture 只有“用户叫小策”，不能证明户口本登记名也是
小策；该问句当前证据不足，期望应为 `abstain`，而不是 `new-name`。dataset version 升至
v2，case 数仍为 32；加载器与静态 catalog 都固定校验 v2，拒绝旧 v1 标签集。此修正只校准
评测标签，没有更改产品解析规则、添加正则或 prototype exemplar。

`EMBED_METRICS.quality_cases` 分别报告 FTS/FUSED/vector raw/policy/rerank/rewrite/open
rewrite/library raw 的 case 数、准确率和失败 ID；请求数、批量输入、向量维度与延迟只属于
性能诊断，不和质量 gate 混成一个总分。Embedding 响应必须按唯一 `index` 完整回填、维度
一致且为有限数值。异常信息不回显 endpoint URL 或凭据。Profile 可由
`SORA_EMBEDDING_PROFILE` 指定；未设置时只报告 base URL hostname。
每个 cohort 同时输出去重后的 `case_ids`；parser 检查 `cases`、`passed`、`failed`、
`failed_case_ids` 的集合关系，拒绝重复/未知失败 ID、失败请求数超过总请求数、批量输入少于
请求数等不可能遥测。dataset id/version/count 的期望值由 `EvaluationSpec` 传入 parser，
parser 本身不再把某个 Provider 的版本硬编码为唯一合法值。

2026-09-24 的 v2 mock-provider 集成回归完整执行 evaluator 且不触网；mock 对 OPEN-02
返回 abstain，与证据约束后的标签一致。此前 v1 下记录的 OPEN-02 失败是标签不当导致的
历史结果，不是 v2 Provider 质量结论；标签修正后未重新调用真实 Provider。该 mock 结果
仅验证 evaluator/数据契约对齐，不代表真实模型能力或开放域语义检索通过。

### Provider dataset v3 与 predicate rewrite registry（2026-09-24）

- 进一步审查发现 REWRITE-02 把“她平常爱吃啥”标成咖啡，但 fixture 只证明喜欢咖啡，
  并不证明咖啡是食物偏好；REWRITE-07/08 的“不爱吃/讨厌吃”同样把“茶”过度解释为食物。
  v3 将 food-category 问句期望改为 `abstain`，正向饮品样本改为“那位平常喜欢喝什么”，
  dislike 样本改为不限定摄入方式的“不喜欢/讨厌什么”。数量保持 32。
- REWRITE-06/09/10 的目标事实 `job` / `pet` / `season` 本来已存在于该评测库，却被旧的
  `unrecorded` prototype 规则挡成拒答。Prototype 现按登记事实 schema 显式映射到
  `works_as` / `has_pet` / `likes_season`；事实仍不存在时自然返回空。age/color 等无对应事实
  谓词的类别继续 fail-closed。类别焦点要求完整覆盖，避免一个共享字把“爱吃”误判成“喜欢”。
- `PredicatePrototype` 是静态、typed registry：canonical query 预建 O(1) 索引；重复 ID /
  已注册 canonical query、无 embedding label 的 relation、未明确声明 unrecorded 的空谓词
  在模块载入时失败。新增 query-to-fact lane 必须显式登记 relation embedding label 与测试，
  评测 JSON 不执行动态代码。
- 冷缓存 prototype warm-up 从 18 个逐条 `embed()` 请求改为 `embed_many()`；当前输入 18、
  批上限 32，故 prototype 请求数为 18→1。批失败或返回缺项时保留逐条 fallback；缓存后不再
  重复填充。测试断言按 `ceil(input_count / batch_size)` 分批，不绑定“未来永远只有 18 项”。
- Provider dataset 升 v3、`EvaluationSpec` 固定期望 v3 / 32 cases，旧 v1/v2 标签集会在
  网络请求前拒绝。Mock 集成无外部请求；真实 Provider 未运行，不能把这次标注/adapter
  检查描述为真实质量提升或 11.4 验收。

### C1 importance controls and salience trace visibility（evaluator v15 / dataset v7，2026-09-24）

- Dataset v7 增加一个显式重要的 negative-preference fact、RET-14 多值 dislikes retrieval case
  与 IMP-03：低 confidence 的 `dislikes-spicy` 与高 confidence、显式 level-0 的
  `dislikes-cilantro` 竞争。IMP-01/IMP-02 保留无 cue controls；三个 probe 覆盖 likes、
  sensitive_to、dislikes 三个 query family。主用例总数由 13 增至 14。
- `CandidateStageTrace` / `retrieval_stages.importance_probe_diagnostics` 携带并输出
  candidate 的 `salience.present/level/basis/status`。因此报告能验证比较对象实际是无标注、
  explicit level-0 还是正向重要度，而非只凭数据集注释猜测。
- Current local result: C1 v7 14/14, strict accuracy 1.0; importance baseline@3 2/3 →
  explicit-importance/business 3/3; pairwise precedence baseline 0/5 → signal/business 5/5.
  仍只有 3 个 probe，所有 importance 指标保持 diagnostic/non-gating；v2 salience contract
  的 25 个 checks（含 event-time repair / late evidence）单独维持 gate。
- Provider 不参与该离线评测；真实 embedding profile、开放域 salience 泛化及路线图 11.4
  仍未验收。报告为 `core/dist/eval-report-salience-probes-v7-20260924.json`。

Verification（evaluator v15 / dataset v7，2026-09-24）：全量 pytest **667 passed**（2 个上游弃用警告），全范围 Ruff
PASS；`eval_all.py` **7 offline PASS / 2 Provider SKIP / 174 passed / 0 failed**。其中 C1
contract 86 passed、quality v15 14/14；salience contract v2 25/25，scale fixture 1/1。
Provider 默认跳过，未连接。importance 与 pairwise 结果仍为诊断，不是门禁。
另有 late event-time retrieval boundary 回归：高 salience 的中间事件在 importance stage
领先，但“最早”查询仍选 event-time 最早项，“现在”查询仍选最新项。`perf_all.py --quick`
8 步 PASS / 10 个长场景跳过。

### Declarative event-time ranking constraint（evaluator v16 / dataset v8，2026-09-24）

- C1 typed fact 可携带 timezone-aware `occurred_at`，fixture 仍由 deterministic clock 产生
  `recorded_at`；v8 主要事实的 commit clock 从 Jan 4 起步，晚于 Jan 1–3 的 event times，
  并按 facts 数组顺序递增，能够表达“先提交当前值，之后迟到补录历史值”。
- `MemoryRetrievalCase.stage_order_expectations` 为已标注候选声明 trace-stage pair order，
  支持 route、baseline、registered signal、reranked 和 selected 名次。检查只读取候选 trace，
  并参与 case PASS/FAIL；引用缺失、stage 不可用或顺序不符会失败，不执行 JSON 代码。
  `strict_accuracy` 仍只比较最终答案与标注集合，排序约束失败通过 case gate 和
  `retrieval_stages.case_diagnostics` 单独呈现。
- `RET-02` 现包含 Jan 3 当前值、迟到写入的 Jan 1 最早值与 Jan 2 高重要度中间值；
  `explicit_importance` stage 将 Jan 2 排在 Jan 1 前，但 final temporal selection 必须仍返回 Jan 1。
  C1 quality 维持 14 cases，dataset 升 v8，catalog evaluator 升 v16。

Verification（evaluator v16 / dataset v8，2026-09-24）：全量 pytest **669 passed**（2 个上游
Starlette/httpx 弃用警告），全范围 Ruff PASS；统一 `eval_all.py` **7 offline PASS / 2 Provider
SKIP / 174 passed / 0 failed**。C1 contract 86 passed，quality 14/14，salience contract 25/25，
5,001-row scale fixture 1/1。C1 strict accuracy 与 final selection recall 保持 1.0；diagnostic
ranker Hit@1/MRR 为 0.8889/0.9444（baseline 均为 1.0），显式表示 temporal selection 优先于高
salience 的中间事件。重要度 Recall@3 仍 3/3，pairwise precedence baseline 0/5 → signal/business 5/5。
`perf_all.py --quick` 8 步 PASS / 10 个长场景跳过；`doc_claims.py` 与 `git diff --check` PASS。
Provider 未连接。报告：`core/dist/eval-report-event-time-stage-v8-20260924.json`。

### Multi-valued pet salience probe（evaluator v17 / dataset v9，2026-09-24）

- C1 新增 `has_pet` 多值 Assertion family。`MULTI_VALUED_PREDICATES` 在抽取/写入两侧共享，
  避免新增多值关系时 encoder 与 SQLite conflict policy 漂移；pet 查询复用静态
  `PredicatePrototype` 和现有 `user_predicate` route，不新增 SQL route、表或索引。
- Dataset 加入显式重要、低 confidence 的金鱼与高 confidence、无 cue 的猫。RET-15 期望两个
  有证据宠物都返回；重要 cue 仅附着到其 evidence 支持的宠物事实，不因宠物类别自动升权。
  IMP-04 只对同池中目标/对照都 eligible 的一对计 pairwise。C1 v9 有
  15 facts / 15 retrieval cases / 4 probes；pairwise precedence baseline 0/6 → signal/business 6/6。
- Importance Recall@3 为 4/4，baseline Recall@3 为 3/4，signal/business 为 4/4。Quality
  strict accuracy / final selection 为 15/15、1.0。Ranker diagnostic Hit@1/MRR 为 0.9/0.95，
  包含 v8 late-event temporal precedence 场景；这项 tradeoff 不由调整 salience threshold 消除。
- Verification：全量 pytest **674 passed**（2 个上游弃用警告）；Ruff 全范围 PASS；统一离线
  eval **7 PASS / 2 Provider SKIP / 176 passed / 0 failed**（C1 contract 87、quality 15）。
  `perf_all.py --quick` 8 步 PASS / 10 个长场景跳过，包含 query plan 与 SQL attribution 检查；
  `doc_claims.py` / `git diff --check` PASS。真实 Provider 未连接，11.4 仍开放。
  报告：`core/dist/eval-report-pet-salience-v9-20260924.json`。

## Embedding numeric integrity（non-catalog increment，2026-09-24）

- `test_memory_retrieval.py` 新增 NaN/±Inf 不得通过最近邻或 prototype 阈值的契约回归；
  `test_embedding_batching.py` / `test_episode_shared_history.py` 覆盖坏 batch row 只触发单项 fallback、
  float32 边界和错误数值不污染 cache。没有变更 retrieval-quality dataset v9、catalog evaluator v17
  或质量集 15 个答案标签。
- 当前统一离线评测：7 PASS / 2 Provider SKIP、**180 passed / 0 failed**；C1 contract 90、
  quality 15/15。全量 pytest **683 passed**；Ruff PASS。报告：
  `core/dist/eval-report-finite-embeddings-v1-20260924.json`。
- `perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**；Provider、shell build、浏览器 e2e
  与 frozen smoke 均未在本轮连接/运行。
- Provider-backed evaluator 未运行，11.4 的真实 embedding / 开放域质量仍未验收。

## Salience evidence-binding contract（evaluator v18 / dataset v10，2026-09-25）

上一轮只验证“这句话里出现了重要度 cue”，没有验证 cue 是否绑定到正确的 Assertion。
例如“我很重视工作，我喜欢咖啡”不能把工作的重要度泄漏给咖啡；“我喜欢咖啡，我很重视工作”
也不能把后半句的 cue 回填到前一个事实。本轮将 `salience_contract` 升至 v3，并为抽取 case
增加可选的 `expected_assertions`：声明 subject/predicate/object 以及该事实实际携带的 compact
importance label，评测器从真实 extractor 输出逐项比对。

- 新增 4 个 binding cases：不同对象的前后 cue、无明确指代的“这很重要”，以及 `记住：我叫阿策`
  的正向绑定；保留原有 7 个 extractor cases 和 22 个 scenario/scale checks。
- extractor 只在显式指代前一事实（如“这现在不重要”）或明确的无对象降级表达时继承 cue；
  不再使用“上一条 Assertion”作为默认兜底。该规则仍不做开放域指代消解。
- C1 catalog 升至 evaluator v18，memory dataset 升至 v10；主质量仍为 15 cases，
  因此答案标签和质量 case 数没有被扩样本改变。Importance / pairwise 仍为诊断，不升为门禁。

Verification：直接 `eval_memory_quality.py` **15/15 PASS**、salience contract **29/29**、
scale **1/1**；全量 pytest **690 passed**（2 个上游弃用警告）；统一离线评测
**7 PASS / 2 Provider SKIP / 180 passed / 0 failed**；`perf_all.py --quick`
**8 步 PASS / 10 个长场景跳过**；随后完整 `perf_all.py` **18/18 PASS**，包含
shell build、真实 Core + 浏览器 e2e、frozen smoke、长会话稳定性和取消/启动测量；
`tool_reliability.py --runs 2` 的 10 个快速脚本均 2/2。Provider 未连接，真实语义质量仍未验收。

## Provider/runtime vector contract alignment（2026-09-25）

`eval_embedding_chinese.py` 的 Provider response parser 现在复用
`sora.ports.embedding.parse_embedding_response`、`sora.vector_math.finite_embedding_vector`
与安全 cosine；Provider 评测、runtime embedding
cache 和 prototype rewrite 对 bool/字符串/NaN/Inf/float32 越界值采用同一 fail-closed 边界。
这只改变 mock/真实响应的校验一致性，不改变质量标签、请求策略或 Provider 默认跳过规则。

Verification：Provider mock cohort、共享 parser 的乱序/重复 index 回归与 float32 越界回归通过；
真实 Provider 未连接。

## Vector rerank lexical window contract（2026-09-25）

- 新增 `VectorCandidateScope`、`VectorCandidateHit` 与 `VECTOR_RERANK_LIMIT=5`，把“向量只能重排 primary
  lexical top-5，不能扩召回”变成可复用的值对象契约。`memory_retrieval_traces` 的 context
  记录 `lexical_ids`、scope 元数据、`vector_hits` 的 rank/score 和 `vector_ids`，配置向量
  的六事实回归验证 scope 外的高相似事实不会进入上下文。
- `c1-memory-retrieval-contract` catalog 纳入 `tests/test_candidate_scope.py`；运行时
  trace 回归仍由 `c3-offline-contracts` 的 `test_episode_shared_history.py` 执行。
  这样 scope 的纯契约与真实 Core 接线分别有门禁，没有修改质量 dataset 的答案标签。
- Verification：C1 contract **95 passed**、C1 quality **15/15**；统一离线 eval
  **7 PASS / 2 Provider SKIP / 185 passed / 0 failed**；全量 pytest **697 passed**；
  完整 `perf_all.py` **18/18 PASS**；Provider 默认未连接，11.4 仍未验收。

## Offline vector rerank diagnostic evaluator（2026-09-25）

- 注册 `c1-vector-rerank-contract`，入口为 `core/scripts/eval_vector_rerank.py`，数据集为
  `evals/vector_rerank_scope_v1.json`（v1，5 cases）。
- 五个 case 覆盖 likes、has_pet 的 64-candidate scope exclusion 与 primary top-5 内
  rerank@1、sensitive_to 的 primary top-5 内 rerank@1，以及 likes 的
  explicit-importance relevance tie-break。评测直接调用 SQLite `EmbeddingIndexStore`，
  不请求 Provider；它是结构/排序契约，不是语义质量门禁。
- 同一 metrics 同时由 `scripts/eval_memory_quality.py` 挂到
  `QUALITY_METRICS.retrieval_stages.vector_rerank`，让 C1 主报告保留 lexical、salience
  与 secondary vector 的分阶段口径。
- Verification：**5/5 PASS**（candidate scope **4/4**、vector rerank **2/2**、
  salience precedence **1/1**）；统一离线 eval **8 PASS / 2 Provider SKIP /
  190 passed / 0 failed**；C1 quality 的 `retrieval_stages.vector_rerank` 同步为
  5/5；全量 pytest **697 passed**。开放域质量和 11.4 仍未验收。

## Salience pairwise multi-value coverage（evaluator v19 / dataset v11，2026-09-25）

- `sora-memory-retrieval-cn-v1` 从 v10 升为 v11，增加 `boundary-cold` 与
  `boundary-crowd` 两条 `sensitive_to` fixture，并注册 `IMP-05`；主 retrieval
  仍是 15 cases。
- 四类主题现在都有可审计的 pairwise 对照：likes、sensitive_to、dislikes、
  has_pet；总计 5 probes、7 个 eligible pairs。`IMP-05` 专门验证第二条显式
  sensitive_to 重要边界，不把单个边界样本当成该 predicate 的泛化结论。
- 结果：importance candidate/eligible/selected **5/5**；baseline Recall@3
  **3/5**，explicit-importance signal/business **5/5**；pairwise baseline
  **0/7** → signal/business **7/7**。仍是 diagnostic/non-gating。

Catalog evaluator 升为 v20，数据加载器只接受明确的 v11；这次没有改变主答案标签、
SQL route、索引或 Provider 默认行为。

Verification：`c1-memory-retrieval-quality` **15/15 PASS**；统一离线 eval **8 PASS /
2 Provider SKIP / 190 passed / 0 failed**；全量 pytest **697 passed**（2 个上游弃用警告）；
`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**；`tool_reliability.py --runs 2`
的 10 个快速脚本均 2/2；Ruff、`doc_claims.py` 与 `git diff --check` PASS。Provider 默认
未连接，开放域 salience 与 11.4 仍未验收。

## Extensible importance cohort diagnostics（evaluator v20 / dataset v11，2026-09-25）

- `ImportanceProbeTrace` 新增显式 `cohort` 维度；质量评测从 fixture facts 的 predicate
  自动归类，当前输出 `likes`、`sensitive_to`、`dislikes`、`has_pet` 四个 cohort。
  跨 predicate probe 可归为 `mixed`，不需要新增执行器。
- `retrieval_stages.importance.by_cohort` 与
  `importance_pairwise_precedence.by_cohort` 复用同一聚合器和 pairwise 口径；
  每组保留 targets、Recall@K、rerank gain、pairwise coverage/status，避免随着新关系
  类型加入只看一个总数。
- parser 对 `by_cohort` 做可选向后兼容：旧报告仍可读取；出现该字段时必须通过计数、
  coverage 和 rate 校验，且各 cohort 计数之和必须等于总 pairwise 指标。

Catalog evaluator 升为 v20，dataset 仍为 v11；本轮没有新增 SQL route、索引或 Provider 请求。

Verification：C1 quality **15/15 PASS**；by-cohort pairwise 为 likes **3**、
sensitive_to **2**、dislikes **1**、has_pet **1**；统一离线 eval **8 PASS / 2 Provider
SKIP / 190 passed / 0 failed**；全量 pytest **697 passed**；`perf_all.py --quick`
**8 步 PASS / 10 个长场景跳过**；`tool_reliability.py --runs 2` 的 10 个快速脚本均
2/2；Provider 默认未连接。

## Embedding adapter batch seam（2026-09-25）

`OpenAICompatibleEmbedding.embed_many()` 现在是 provider-safe seam：内部按
`EMBED_BATCH_SIZE=32` 分批，复用一次 `AsyncClient`，按每个 batch 的 response index
恢复到全局输入位置，并保留空白输入的 `None` 槽位。当前 runtime 调用方已经主动按
32 切片，因此这次不会增加既有请求；直接调用大于 32 项时也不会发送超大 payload。

Regression：34 个输入产生 2 个 batch（32+1），乱序 index、空槽和 malformed row 的
行为保持原有 fail-closed 语义。

Verification：`test_embedding_batching.py` **12 passed**；全量 pytest **700 passed**；
统一离线 eval **8 PASS / 2 Provider SKIP / 190 passed / 0 failed**；
`perf_all.py --quick` **8 步 PASS / 10 个长场景跳过**；`tool_reliability.py --runs 2`
的 10 个快速脚本均 2/2。真实 Provider 未连接。

## Provider evaluator request-plan alignment（2026-09-25）

Provider evaluator 的 `_embed()` 复用 runtime 的 `EMBED_BATCH_SIZE=32`，每个 batch
单独记录 request/input telemetry，响应 index 和向量维度逐 batch fail-closed 校验。
当前 67-input fixture 的 dry request plan 为 **3 个 embedding requests（32+32+3）**；
这不代表真实 Provider 质量结果，真实 Provider 仍需显式 opt-in。

## Provider quality cohort diagnostics（catalog evaluator v4 / dataset v3，2026-09-25）

Provider evaluator 的 `EMBED_METRICS` 新增可选 `quality_cohorts`：由 expected fact
predicate 自动归类，另设 `abstain` / `mixed`，用于观察语义质量在不同主题上的差异。
原有 `quality_cases` gate 保持不变，旧报告没有该字段时仍可解析。

cohort case id 使用 `<quality-group>:<case-id>`，避免同一个事实同时出现在
vector_raw、vector_policy、rerank 等质量组时发生覆盖；parser 校验每个 cohort 的
cases/passed/failed/accuracy/failed_case_ids。本轮没有连接真实 Provider。

Provider script 现在支持 `--dry-run`：不发网络请求，只运行本地 FTS fixture，输出
dataset/case 数、embedding batch plan、expected abstain 数、quality group 数和是否配置
rerank。当前环境的 plan 为 67 inputs、32+32+3 三个 embedding requests、6 个 open
rewrite abstain cases；这是执行前的安全检查，不是 Provider 质量结果。

`EMBED_METRICS.abstention_quality` 另外汇总 expected-abstain 与 predicted-abstain：
`true_abstains`、`false_answers`、`false_abstains`、accuracy 以及同样按 cohort 的
分组结果。它是诊断指标，不和向量质量 gate 相加；旧报告没有该字段时仍可解析。

## Provider telemetry parser hardening（2026-09-25）

Provider evaluator 的 `abstention_quality` 现在由统一 runner 做结构校验，而不是只要
JSON 存在就接受。parser 会校验 expected/predicted、true/false abstain 的守恒关系，
`passed/failed/accuracy` 与 case inventory 的一致性，以及 `by_cohort` 的分组计数、
case-id 不重叠和全集覆盖。这样“总体准确率正确但分组统计错位”的报告会在进入 catalog
结果前失败；`abstention_quality` 仍是可选字段，因此历史 v1–v3 Provider 报告保持可读。

同时新增本地回归，直接执行 `eval_embedding_chinese.py --dry-run` 并把 `_post` 替换成
失败探针，确认 67 个输入仍规划为 `32+32+3`，且 dry-run 在未配置 Provider 时也不会
触网。该测试只验证执行计划和安全边界，不把 mock 或 dry-run 结果当成真实 Provider
质量。

## Verification（2026-09-25）

- Provider parser / dry-run 定向测试：**4 passed**。
- 全量 `uv run pytest -q`：**702 passed**，2 个上游弃用警告。
- `uv run python scripts/eval_all.py`：**8 PASS / 2 Provider SKIP / 190 passed / 0 failed**。
- `uv run python scripts/perf_all.py --quick`：**8 PASS / 10 个长场景跳过**。
- `ruff check src/sora/evaluation.py ../tests/test_evaluation.py`：PASS。
- `doc_claims.py`、`git diff --check`：PASS。
- 未发送 Provider 请求；真实 embedding、开放域语义质量和路线图 11.4 仍未验收。

## Provider request budget guard（2026-09-25）

Provider evaluator 现在支持 `--max-requests`；统一入口也支持
`eval_all.py --max-provider-requests N`。预算检查在任何 embedding/rerank 网络请求前
执行，按 embedding batch 数加“每个 vector case 最多一次 rerank”计算保守上界。
当前环境启用 rerank 时 dry plan 为 3 个 embedding requests、6 个潜在 rerank requests，
因此上界为 **9**；未启用 rerank 时上界为 **3**。

预算超限会输出 `PROVIDER_BUDGET_FAIL` 并退出，不会触网；统一 `eval_all` runner 会把
这个明确的预算拒绝报告成 `SKIP`，而不是误报成 quality `FAIL`。该上界故意保守，实际
rerank 请求数可能因 abstain/空 policy 候选更少；它是费用和请求爆炸保护，不是质量指标。
预算通过环境变量 `SORA_EVAL_MAX_PROVIDER_REQUESTS` 传递，旧调用和默认 Provider skip
行为保持不变。

Verification：dry-run 网络隔离/预算/runner-skip 回归 **3 passed**；全量 pytest **708 passed**；
统一离线 eval **8 PASS / 2 Provider SKIP / 192 passed / 0 failed**；
`perf_all.py --quick` **8 PASS / 10 个长场景跳过**；`tool_reliability.py --runs 2`
的 10 个快速脚本均 2/2。当前启用 rerank 的环境下
`--dry-run --max-requests 3` 按预期拒绝，上界为 9。

## Offline profile composition（2026-09-25）

`core/src/sora/reporting.py` 与 `core/scripts/compose_offline_report.py` 提供
`offline-v1` 组合报告：质量侧保留 `eval_all.py` 的 `EvaluationSpec`/C0–C5
component view，性能侧挂接 `PerformanceRegistry` catalog 与已采集的 JSON measurements。
两套 component taxonomy 不合并，未采集性能项显式保留 `collected=false`。

组合器只读取本地 JSON，不会触发 Provider；性能报告 ID、性能 component 与静态 catalog
不一致时 fail-closed。这样后续新增检索/记忆/AI runtime evaluator 或性能探针，只需
注册对应 catalog entry 和 JSON schema，不改既有质量汇总口径。

质量报告中的 `selection.selected_ids/components` 会原样保留在组合 profile，避免
组件 profile 执行后丢失“实际跑了哪些评测”的 provenance。

## Retrieval/salience diagnostic trend（2026-09-25）

新增 `core/src/sora/quality_diagnostics.py` 的静态
`QualityDiagnosticRegistry`，当前注册 18 个 C1 指标，覆盖 strict accuracy、Hit@1、
Recall@5、MRR、abstention、importance pairwise、salience contract、candidate/
policy/final stages、reranked MRR 和 vector rerank。

`core/scripts/compose_offline_trend.py` 可读取一个或多个 `offline-v1` profile，
输出 `offline-trend` JSON，并可生成无外部依赖的本地 HTML 表格。每个指标保留
`ok/missing` 状态、group、path 和 value；缺少指标不会被默认为 0。

当传入多个 profile 时，trend 还会按 diagnostic direction 计算相邻版本 delta，
对 higher/lower 指标生成 `regressions`，并对 cohort 指标逐 cohort 比较；neutral/
count 指标只展示变化，不触发回归告警。

回归策略也由静态 `RegressionPolicyRegistry` 管理：strict accuracy、abstention、
salience contract、candidate/policy/final recall 和 vector rerank 默认是 `gate`；
importance/MRR 等诊断默认是 `advisory`。CLI 的 `--fail-on-gate` 才会把 gate regression
转成非零退出，默认趋势查看不会阻断开发。

Verification：当前 profile 生成 trend 为 **1 series / 18 diagnostics**、0 regressions，
JSON 与 HTML 均生成；`test_quality_diagnostics.py` **3 passed**。

已用仓库内历史报告 `eval-report-salience-binding-v10-full-20260925.json` 生成
previous profile，与当前 profile 做两版本比较：**2 series / 18 diagnostics /
0 regressions / 0 gate failures**。这验证了历史质量 artifact 可以被重新纳入同一
趋势管线。

`compose_offline_report.py --baseline-profile ... --fail-on-gate` 已接入交付路径：
它先写出 current offline profile 和 trend JSON，再根据 allow-listed gate failures
决定退出码；无 regression 时返回 0，有 gate regression 时返回 1，但不会丢失诊断产物。

Verification：`test_reporting.py` **5 passed**；当前本地质量报告与
`stmt-attribution` 报告组合为 `quality=10 / performance=1`，输出 JSON 可解析；
全量 pytest **737 passed**（2 个上游弃用警告），Provider 默认未连接。

`perf_all.py --json-out` 另外提供 `performance-suite` artifact，记录 selected profile、
每项 PASS/FAIL/SKIP/MISSING 和 gating failures；不记录跨机器不稳定的绝对耗时。组合器
会核对 suite 的脚本、组件和状态计数与静态 catalog。

完整 suite 组合验证为 selected=18、passed=18、failed=0、skipped=0、missing=0、
gating_failures=0。

AI Runtime 的 `first-token`、`turn-cost`、`cancel-latency` 现在也能输出
`performance-metric` JSON；组合器按 `PerformanceRegistry` 核对 ID/component 后挂入
`performance.measurements`，不把 wall-clock observation 当成质量 gate。当前与
`sql-attribution` 合并后的 profile 为 `performance=4`。

`turn-baseline`、`startup`、`db-growth` 随后也提供同一 schema，组合 profile 当前
为 `performance=7`；quality/performance component taxonomy 仍然分开。

组合器现在还从所有带 `metrics` 的质量 evaluation 自动生成
`quality.metrics` projection，不硬编码 C1/C2 名称。当前 C1 质量 artifact 中的
`retrieval_stages`、importance pairwise、salience contract、vector rerank 和
cohort diagnostics 可直接在 offline profile 中读取；没有 metrics 的契约型
pytest evaluation 不会被伪造出空指标。

## EvaluationRegistry 组件 profile（2026-09-25）

`core/src/sora/evaluation.py` 新增不可变 `EvaluationRegistry`，把质量评测 catalog
的 ID、组件筛选和顺序选择收束到同一个静态装配点。`eval_all.py` 新增
`--component`，当前可直接选择 C0、C1、C2、C3、C4、C5、M3；`--only` 与
`--component` 可以组合，空 profile、重复 ID 和未知 ID fail-closed。

质量 JSON 新增 `selection.selected_ids` 与 `selection.components`，因此后续把
C1 检索/记忆、C2–C5 认知模块分开跑时，报告仍能追溯实际执行 profile，不把
“未运行”误当成通过。Provider 默认 skip 规则不变。

Verification：`test_evaluation_catalog.py` **3 passed**；
`eval_all.py --component C1` 为 **3 PASS / 1 Provider SKIP / 121 passed / 0 failed**。

## Compact failure evidence in offline trend（2026-09-25）

`QualityDiagnosticRegistry` 的 projection 现在同时输出
`failure_samples`。采集范围固定为 salience contract/scale、vector rerank、
retrieval stage error examples、case diagnostics 和 evaluation case failures；
每条样本只保留 evaluation、source、case、stage/route、reason 与紧凑计数等
allow-listed 字段，不复制原始记忆、fixture 文本、用户消息或 Provider 输出。
样本按稳定复合键去重，正常 profile 的数量为 0。

多 profile 的 `offline-trend` comparison 现在带
`failure_sample_delta`：分别给出 `before_count`、`after_count`、新增
`new`、消失 `resolved` 和 `count_delta`。这组证据与数值 diagnostic
regression 分开；只有 `RegressionPolicyRegistry` 标记为 `gate` 的质量指标
回退才会被 `--fail-on-gate` 阻断，failure sample 的出现不会被默认为质量
通过或自动升级成 gate。

Verification（2026-09-25 当前工作区）：

- `test_quality_diagnostics.py`：**4 passed**，包含 synthetic failure sample
  的新增样本 delta 回归。
- 全量 `uv run pytest -q`：**738 passed**，2 个上游 Starlette/httpx 弃用警告。
- `uv run python scripts/eval_all.py --json-out dist/eval-report.json`：
  **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**。
- `compose_offline_report.py --baseline-profile ... --fail-on-gate`：
  `quality=10 / performance=7`，performance suite 已挂接；
  历史 salience profile 对比为 **2 series / 18 diagnostics /
  0 regressions / 0 gate failures**，`failure_sample_delta` 为
  **0 → 0**，gate failures 为空。
- Provider 未连接；真实 embedding、开放域语义质量和路线图 11.4 仍未验收。

## Structured prompt context budget（2026-09-25）

`PromptAssemblyRegistry` 之上新增 `ContextItem` /
`PromptContextBuilder`。Core 将默认 prompt source、实体、episode、记忆事实、
abstain/clarify policy 和 tool policy 统一经过 required/priority/token budget
选择；`instruction_class` 区分规则、当前请求、历史引用、记忆事实、主观解释和
外部内容。trace 只保留 item ID、来源、置信度、有效时间、预算与
included/dropped IDs，不复制 prompt 正文。

默认预算为 4096；required 项不会静默丢弃，超预算明确标记
`required_overflow`，普通项保留 `dropped_ids`。同一 retrieval trace 的 context
payload 现在可区分候选未召回、候选被 prompt budget 丢弃和最终进入模型三种情况。
离线 synthetic probe 使用 24 个 item / 3 个 section / 256-token budget，选择 13、
丢弃 11；section usage 为 entities 76 / memory 95 / reflection 76 tokens，
builder median 约 0.02 ms，仅作为结构与同机观察，不构成绝对耗时门禁。

Verification（2026-09-25 当前工作区）：`test_prompt_context.py`、
`test_prompt_registry.py` 与真实脚本 artifact 回归共 **7 passed**；全量 pytest
**746 passed**；完整 `perf_all.py` **18/18 PASS**。Provider 默认未连接，真实
Provider、开放域语义质量和路线图 11.4 仍未验收。

## Context budget retention evaluator（evaluator v21，2026-09-25）

`scripts/eval_memory_quality.py` 现在把实际 C1 retrieval case/probe 的 selected
fact keys 送入 `PromptContextBuilder`，新增
`retrieval_stages.context_budget`。这不是模型回答质量分数，而是结构性诊断：
在 default profile（4096 tokens）和 stress profile（128 tokens + 18 个低优先级
noise items）下，分别检查 answerable context recall、abstain safety、
importance target retention、required response policy retention，以及 dropped
item 数量。

当前结果为 default/stress context recall **1.0/1.0**、abstain safety **1.0/1.0**、
importance target retention **1.0/1.0**、required policy retention **1.0/1.0**；
stress profile 丢弃 **250** 个低优先级 noise items。该项验证 salience priority
在上下文预算压力下没有被普通历史内容挤掉，但不宣称开放域模型回答质量。

`EvaluationSpec` 的 C1 quality evaluator 升为 **v21**；质量诊断 registry 当前
为 **23** 项，新增 default/stress context recall、stress abstention/importance
retention 与 required policy retention。required policy retention 是 allow-listed
gate，其余 context budget 指标为 advisory。

Verification（2026-09-25 当前工作区）：直接 C1 quality **15/15 PASS**；
统一离线评测 **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**；全量 pytest
**748 passed**；组合 trend 为 **2 series / 23 diagnostics / 0 regressions /
0 gate failures**。Provider 默认未连接，真实 Provider、开放域语义质量和 11.4
仍未验收。

## Runtime context trace seam（2026-09-25）

`RunController` 现在支持可选的 `ContextTraceSink`。它只接收最终
`PromptContextBuildResult.as_trace()`，因此评测可以观察真实运行时经过
`PromptContextBuilder` 后的 included/dropped ID、section usage、预算状态和
drop reason，而不会复制系统提示或记忆正文。sink 是可注入的观测 seam，不改变
默认运行路径；sink 自身异常会被隔离，不会让生成失败。

`sora.runtime.context_eval` 新增 `summarize_context_trace()` 与
`evaluate_runtime_context_budget()`，把真实 trace 投影成与结构性 probe 相同的
context recall、abstain safety、importance target retention 和 required policy
retention 指标。`eval_memory_quality.py` 现在用离线 fake model、真实 SQLite
retrieval 和真实 `RunController` 路径各跑 default/stress 两个 profile：
default 4096 tokens；stress 256 tokens 加 18 个静态 registry noise item。
trace 本身仍只保留 allow-listed metadata。

当前 runtime 结果为：default context recall **1.0**；stress context recall
**0.9833**、answerable-case accuracy **0.9333**（四事实的 RET-04 丢 1 项）、
abstain safety **1.0**、importance target retention **1.0**、required policy
retention **1.0**，共丢弃 **73** 个 noise/optional items。stress recall 与
importance 为 advisory，required policy retention 仍是 gate；这暴露的是预算取舍，
不是 Provider 或开放域模型回答质量结论。

`EvaluationSpec` 升为 evaluator **v22**，`QualityDiagnosticRegistry` 升为
**28** 项，新增 runtime context 的 default/stress recall、abstain、importance
和 required-policy 诊断；`retrieval_stages.runtime_context_budget` 同时保留
case/probe failure IDs，趋势报告可追踪具体丢失位置。

Verification（2026-09-25 当前工作区）：`eval_memory_quality.py` 输出
`RUNTIME_CONTEXT_TRACE_OK 2 profiles`；统一离线评测 **8 PASS / 2 Provider SKIP /
196 passed / 0 failed**；C1 **15/15 PASS**；组合 profile 为
`quality=10 / performance=8`，趋势为 **2 series / 28 diagnostics /
0 regressions / 0 gate failures**。紧凑 memory fact renderer 后 runtime stress
context recall/answerable accuracy/importance/policy retention 均为 **1.0**，
只丢弃 **2** 个低优先级 noise/optional items，failure sample delta 保持
**0 → 0**。全量 pytest、完整 `perf_all.py` 与最终门禁结果在本片
Verification 汇总；Provider、开放域回答质量和路线图 11.4 仍未验收。

## Compact runtime memory facts（2026-09-25）

runtime trace 首次接入后，stress profile 暴露出 `RET-04` 四条事实中有一条因
JSON 重复字段名、assertion ID 和 evidence ID 被预算挤出。没有扩大 budget 或
降低 required policy 优先级，而是新增纯函数 `render_memory_fact()`：模型载荷只
保留 `s`/`p`/`o`/`c`/`src`/`t`，完整 provenance 仍在 trace/source_ref 和
SQLite。`memory.policy` 声明这些短字段的含义，避免把压缩变成无语义协议。

Verification：C1 **15/15 PASS**；runtime default/stress context recall、
answerable accuracy、importance target retention、required policy retention 均为
**1.0**；stress 丢弃 **2** 个低优先级 noise/optional items；新增
`test_prompt_context.py` compact renderer 回归通过。该优化不连接 Provider，也
不改变事实库 schema 或 retrieval candidate 语义。

最终 Verification：全量 `uv run pytest -q` **755 passed**（2 个上游弃用警告）；
完整 `perf_all.py` **18/18 PASS**；统一离线评测 **8 PASS / 2 Provider SKIP /
196 passed / 0 failed**；组合 profile `quality=10 / performance=8`，趋势
**2 series / 28 diagnostics / 0 regressions / 0 gate failures**；Ruff、
`doc_claims.py`、`git diff --check` 与 `tool_reliability.py --runs 2` 均 PASS。

## ContextBudgetProfileRegistry（2026-09-25）

`ContextBudgetProfile` / `ContextBudgetProfileRegistry` 将全局 token budget、
section budget registry 和 profile ID 收束为不可变、可选择的装配目录。`RunController`
支持 `context_profile_registry + context_profile_id`，与直接注入 builder 互斥；
trace 回显实际 `profile_id`，profile 不匹配会在 runtime context evaluator 中失败。
默认 profile 为 4096 tokens；runtime stress profile 为 256 tokens，结构性 evaluator
仍可保留自己的 128-token counterfactual profile。

这一步没有增加动态插件或用户可写配置入口。后续要比较不同上下文策略，只需注册
新的静态 profile、运行同一 C1 case/probe 集合并比较 diagnostics，不修改
`RunController` 主流程。

Verification：profile registry 与 runtime profile 绑定定向回归 **13 passed**；
`eval_memory_quality.py` 输出 `RUNTIME_CONTEXT_TRACE_OK 2 profiles`。Provider、
开放域回答质量和 11.4 仍未验收。

## Runtime stage timing seam（2026-09-25）

为继续定位 AI runtime 的本地热路径，Core 新增
`core/src/sora/runtime/timing.py`。`RuntimeStageRegistry` 是不可变、allow-listed
的静态目录；`RunController` 通过 `RuntimeTimingSink` 发布每轮 content-free
`runtime-timing` trace。当前阶段覆盖昵称解析、prompt 来源装配、改写/词法/向量
检索、实体/episode 辅助候选、上下文预选/最终选择、history load、模型首个 delta、
流式写盘和 finalization。

trace 只使用单调时钟的相对 stage 区间，并保留 outcome、model/context profile、
stage status/count、delta/tool/持久化写入等有限计数器；不写 SQLite，不带 prompt、
history、用户消息、模型输出或 token。sink 异常隔离，不能把观测失败变成回合失败。
stage registry 要求内置 ID 完整存在，新增阶段通过静态 `RuntimeStageSpec` 注册，不
扫描用户目录或执行动态插件。

`first_token.py` 与 `turn_cost.py` 现在将真实 `RunController` trace 投影为
`stage_breakdown`，可在同一 `performance-metric` artifact 中比较 local stage
结构与原有首字/回合指标。该投影的 wall-clock 仅作同进程观察和趋势输入，不设跨机器
绝对毫秒门禁；下一步再依据 stage breakdown 与 SQL attribution 决定是否需要缓存、
读取合并或并行化。

Verification：新增 `test_runtime_timing.py` 覆盖 registry 不可变性、trace 不泄露
正文、聚合结构、真实 RunController 接线和 sink 隔离；定向 runtime/persistence/
conversation 回归通过，两个 stage artifact 脚本均输出可解析 JSON 并保留
`stage_breakdown`。最终全量 pytest **762 passed**（2 个上游弃用警告），完整
`perf_all.py` **18/18 PASS**，统一离线 eval **8 PASS / 2 Provider SKIP /
196 passed / 0 failed**；Provider 默认未连接，开放域语义质量与 11.4 仍未验收。

## Prompt source read consolidation（2026-09-26）

runtime stage breakdown 将 `prompt.source_assembly` 进一步分到每个静态
`PromptAssemblyRegistry` step 后，确认最值得先优化的是 relationship prompt 与
committer snapshot 的重复 singleton reads。实现没有引入通用缓存：关系边界带有
memory revision 过滤，直接缓存容易破坏 forget/reset 语义。

当前 `RelationshipPromptView` 一条 SQL 同时读取 identity、relationship 和
memory revision；`CognitiveSnapshot` 一条 SQL 同时读取 cognitive/memory revision。
新增的 hotpath plan 与 regression test 保留旧查询形状作为负对照，并验证输出文本、
边界 revision 和 snapshot 字段不变。

Verification：真实离线完整回合 SQL 从 **99.6 → 95.6/turn**；C2 从
**36.4 → 32.4/turn**；relationship prompt **4 → 1**、snapshot **2 → 1**；
runtime/hotpath/relationship/commit/memory 定向 **43 passed**，query-plan gate、Ruff、`doc_claims.py` 和 `git diff --check`
通过。该优化不连接 Provider，不改变 retrieval candidate/ranking 或 memory
ownership。

## Relationship singleton initialization reuse（2026-09-26）

SQL caller attribution 又定位到一个比 prompt cache 更直接的浪费：
`relationship._ensure_rows_on` 每个 committed turn 都重复执行两个
`INSERT OR IGNORE`。`SelfRelationshipStore.ensure_row()` 现在成为初始化 seam；
`RunController` 在 commit 前调用，已初始化的同一 store 不再发重复 SQL。
底层 `ingest_user_signal_on` 保留 `ensure_rows=True` 默认，旧 adapter 仍 fail-safe；
只有确认 rows-ready 的运行时 owner 路径关闭这两个 no-op statements。

累计 SQL attribution：**99.6 → 95.6 → 93.6 SQL/turn**；C2：
**36.4 → 32.4 → 30.4 SQL/turn**。trust/boundary/event 的 owner transaction、
memory revision 过滤和关系状态所有权没有改变，salience/retrieval SQL 也没有改变。
最终全量 pytest **762 passed**（2 个上游弃用警告），完整 `perf_all.py`
**18/18 PASS**，统一离线 eval **8 PASS / 2 Provider SKIP / 196 passed / 0 failed**，
`tool_reliability.py --runs 2` 与 Ruff、`doc_claims.py`、`git diff --check` 均通过。

## Ephemeral trace mode for internal prompt retrieval（2026-09-26）

内部 nickname 解析现在显式使用 `trace_mode="ephemeral"`。它与默认
`persist` 共用真实生产 retrieval pipeline，只改变观测持久化策略；因此不能把
“不写 trace”误解为“不做 hard filter”或“不检查 evidence/tombstone”。
用户可见 `search_active` 和离线 evaluator 仍使用 `persist`，保证质量评测拥有
可审计候选证据。

Verification：nickname correction/forget 与 retrieval runtime 回归通过；SQL
attribution **92.6/turn**、C1 **25.0/turn**，DB growth 为 **2 retrieval
traces/turn**；matched **75/77**，salience delta **2**。Provider 默认未连接，
开放域语义质量和 11.4 仍未验收。最终全量 pytest **763 passed**（2 个上游弃用
警告），完整 `perf_all.py` **18/18 PASS**，统一离线 eval **8 PASS / 2 Provider
SKIP / 196 passed / 0 failed**。

## Real runtime memory lifecycle evaluation（2026-09-26）

新增 `c1-runtime-memory-lifecycle`，入口为
`core/scripts/eval_runtime_memory_lifecycle.py`，数据集为
`evals/runtime_memory_lifecycle_v1.json`（`sora-runtime-memory-lifecycle-v1` v1）。
这项不是把已有 `CognitionStore` 单测换一个名字，而是每个 case 都创建真实 SQLite
fixture，经过 `RunController.send()`、真实 retrieval、context budget selection 和
offline fake model；Provider 默认仍关闭。

当前 v1 固定四个 content-free lifecycle checks：

- 用户纠正称呼后，下一轮 prompt 和检索都使用最新值；
- forget 后，下一轮检索、prompt 和 model history 同时失效；
- 迟到旧 evidence 保持 superseded，不覆盖当前事实；
- 128-token stress context 中丢弃噪声，但保留 critical boundary 与
  `memory.policy`。

`RuntimeMemoryLifecycleCase`、scenario/check allow-list 和
`summarize_runtime_memory_lifecycle()` 让新增场景只需扩展 typed 数据、静态执行器
和契约，不改变 `EvaluationRegistry` 的报告格式。结果写入
`runtime_memory_lifecycle_v1` metric，`QualityDiagnosticRegistry` 投影 overall、
四个 scenario accuracy，并接入 offline trend；整体、forget、late-evidence、
critical-boundary 默认 gate，失败只保留 case/check ID，不回显原文。

Verification：单项 **4/4 PASS**；统一离线评测 **9 offline PASS / 2 Provider SKIP /
200 cases passed / 0 failed**。完整 pytest、perf、Ruff 与文档门禁在本轮最终
Verification 汇总：全量 pytest **768 passed**（2 个上游弃用警告），完整
`perf_all.py` **18/18 PASS**，Ruff、`doc_claims.py`、`git diff --check` 均 PASS；
用当前报告与上一 profile 组合趋势为 **2 series / 33 diagnostics /
0 regressions / 0 gate failures**；
真实模型回答质量、开放域语义检索和 11.4 仍未验收。
