---
feature: memory-salience-ranking-20260923
status: verified
updated: 2026-09-25
---

# Assertion 显式重要度与可扩展重排

## 背景

`memory_retrieval_cn_v1` 的 IMP-01 标注了一个用户明确说明“对我的日常很重要”的偏好。
confidence-only 基线把它排在 top-3 之外（importance Recall@3 = 0.5），虽然事实置信度和重要度本来就是不同问题。
记忆架构已有 Appraisal 多维评价；本切片针对用户对单条 Assertion 的显式记忆优先级，不把它塞进 confidence，也不把负面/正面情绪当重要度。

## 决策

- **证据与存储**：新增 SQLite `assertion_salience` 修订表。每条修订指向 Assertion 与声明它的 `evidence_events`；level 为 0（未指定/明确降级）、1（明确重要）、2（明确边界/critical），basis 记录 explicit importance / boundary / deemphasis。新的声明 supersede 旧活动行；遗忘将活动信号置为 invalidated。没有显式 cue 的旧数据无需回填，缺失信号不等于低置信度。
- **保守抽取**：只从明确重要/记住/边界语言赋级；“很喜欢”本身不会提高重要度。增加 `sensitive_to` 的明确自述抽取，使“我对噪音比较敏感，这是重要边界”形成可追溯事实和 level-2 信号。quoted、假设、问题仍沿既有抽取安全门拒绝。
- **重排顺序**：来源有效性、时序、精确对象及 query policy 的 hard filter 先运行；词法/实体相关性分数先排序；注册的 `RankingSignal` 只在相关性平分时排序，confidence 仍是另一个独立的后续 tie-break。trace 把 `scores` 与 `rank_signals` 分开。超过候选上限时，普通属性问句可以优先取显式高 importance；最早/最新查询仍先保证时间候选。
- **扩展边界**：`RankingSignal` 是 typed Protocol，由 `CognitionStore` 注入显式 allow-listed tuple；新增排序维度只实现信号并注册，不改事实置信度或业务过滤。向量与词法排名先做 RRF，再由 salience 作为 tie-break；未知二进制/动态目录不会被扫描加载，provider 默认/disabled 状态不变。

## 替代方案

1. 把重要度写进 `confidence` 或加权相加：拒绝，会让“事实有多可信”和“用户多在意”互相污染，也会破坏不同 ranker 原始分数不可比的约束。
2. 每条事实内联当前重要度字段：拒绝，无法保留标注变化的证据、basis 和失效历史。
3. 由情绪强度或模型自由推断 salience：暂不做；当前只接受用户明确声明，减少过度记忆和非预期个性化。
4. 动态加载任意 ranker 插件：拒绝；当前扩展靠静态注册/依赖注入，保持单机记忆所有权与可审计性。

## 评测与边界

当前生效数据集为 `sora-memory-retrieval-cn-v1` v11：15 个标注检索用例、17 个 fixture facts、
salience contract v3 的 29 个 checks（含 4 个 evidence-binding cases）；C1 evaluator v20 以数据集参数
K=3 报告 5 个非门禁 importance probes，覆盖 likes、sensitive_to、dislikes、has_pet。当前
importance Recall@3 baseline 为 3/5，显式 signal/business 为 5/5；7 个同池 eligible pairs 的
precedence 为 0/7 → 7/7。它们仍是小样本诊断，不能代表开放域
salience precision。单项 case 可额外声明 trace-stage 顺序约束作为确定性 case gate；这不会把所有
`retrieval_stages` 汇总指标变成门禁，也不会把 `strict_accuracy` 的答案集合语义改成排序分数。

## RankingSignalRegistry 扩展 seam（2026-09-25）

`core/src/sora/cognition/ranking.py` 新增不可变 `RankingSignalRegistry`。它把 signal 的
唯一性、名称和 `score()` 形状校验收束到一个 seam，支持基于现有 profile 构造新 profile，
以及按名称选择 allow-listed 子集；原有 `ranking_signals` tuple 注入仍兼容。
`CognitionStore` 可直接接收 registry，但 registry 不扫描用户目录、不执行动态插件，符合
架构契约的静态装配边界。

这一步没有改变默认排序、候选过滤、SQL route 或 salience 口径；只是让后续增加
confidence/calibration/relationship 等独立 rank signal 时，不必改动检索调用方的组装逻辑。
Registry 回归覆盖不可变扩展、按名选择、未知 signal、重复 signal，以及旧 tuple 与新
registry 互斥。

Verification：ranking 定向回归 **5 passed**；全量 pytest **704 passed**（2 个上游弃用
警告）；统一离线 eval **8 PASS / 2 Provider SKIP / 192 passed / 0 failed**；
`perf_all.py` **18/18 PASS**（含 shell build、真实 Core + 浏览器 e2e、frozen smoke
和长场景）；`perf_all.py --quick` **8 PASS / 10 个长场景跳过**；Ruff、
`doc_claims.py` 与 `git diff --check` PASS。默认 Provider 未连接，开放域 salience
与 11.4 仍未验收。

另有 user-predicate、entity-exact、FTS 三路各自 >64 facts overflow fixture：route-level neutral
target recall 为 0/3，salience-aware 为 3/3、每个目标 rank=1；三条 full-query selected recall 为
0/3 → 3/3。entity/FTS 两 route 对同一 query 的候选有意重叠，selected 是 query-level 结果，不声称
单一路由的独立因果贡献。FTS 的 70 行投影（含高 importance tombstoned decoy）BM25 全部相同；
decoy 仍留在 FTS projection，但被两种策略的 hard filter 排除。overflow fixtures 是确定性结构回归
门禁，不代表开放域重要度因果效果。Trace 将候选 prefetch、policy eligibility、baseline、每个已注册
RankingSignal 的前缀阶段、完整业务重排、final selection 与 abstain 分开。真实 embedding、模型回答质量
和路线图 11.4 语义检索验收仍单独开放。

## Verification（2026-09-23，evaluator v10）

- `ruff check src ../tests scripts ../scripts`：PASS；全量 `pytest -q`：**636 passed**，2 个上游 Starlette/httpx 弃用警告。
- 完整 `eval_all`：7 项离线 PASS、2 项 Provider SKIP，共 **168 passed / 0 failed**；C1 dataset v3 / evaluator v10：13/13；salience contract 16/16。
- 阶段诊断：FTS 2/2，candidate pool / policy eligible / final selection 各 11/11，abstain 5/5；2 个 near-miss 均 `object_not_exact`。Importance baseline@3 1/2、`explicit_importance` 前缀阶段@3 2/2、完整业务与 selected@3 2/2，gain 0.5（2 targets，仍非门禁）。
- 三路 overflow：各 route limit 64，neutral candidate recall 0/3、salience-aware 3/3，三条 full-query selected 0/3 → 3/3；每路 target rank 1。FTS 的 70 个 projection BM25 相同且包括 tombstoned decoy；decoy 未进入任何 route pool。entity/FTS 两路会重叠，selected 为 query-level outcome。
- `perf_all.py --quick`：`PERF_ALL_OK`，8 步通过、10 项按 quick 跳过；`tool_reliability.py --runs 2`：10 个快速脚本均 2/2；`doc_claims.py` PASS。`EXPLAIN QUERY PLAN` entity/FTS/predicate 查询均用 route/salience/answerability indexes，无 relational table scans；FTS virtual-index scan 是正常的 MATCH 访问；ORDER BY 使用临时 B-tree，未新增索引。
- SQL 归因 98.3 SQL/turn；matched preference / importance 为 81/83（+2）。50-turn growth 为 3 条 retrieval traces/turn、1662 bytes/turn。Provider 未调用，路线图 11.4 仍开放；报告 `core/dist/eval-report-stagewise-v10-20260923.json`。

## Verification update（evaluator v10）

- `salience_contract` 不再由脚本内置 case 列表独占维护。`evals/memory_retrieval_cn_v1.json` v3 通过 `salience_contract.version=1` 托管 extraction cases、跨来源/跨时序 scenario steps 和 compact checks；脚本只执行 allow-listed operation/check types，失败摘要仍不复制 fixture 原文。
- 新增跨来源 evidence 保留、多次 salience revision、旧 evidence 重放拒绝、forget 后迟到 evidence 拒绝等 5 个 checks；总计 16/16，按 extraction 5、revision 5、conflict 4、lifecycle 2 汇总。
- 定向 `test_evaluation.py`：17 passed；`eval_all.py --only c1-memory-retrieval-quality`：13/13，C1 evaluator v10 / dataset v3，`SALIENCE_CONTRACT_OK 16/16`。完整 `perf_all.py` 18/18 通过，包含 shell build、真实 Core + 浏览器 e2e 和 frozen smoke。真实 embedding/provider 仍未连接。

## Pairwise importance diagnostic update（evaluator v11，dataset v4，2026-09-24）

- `IMP-01` 明确标注 3 个同一宽泛 likes 查询候选池内的 comparison facts（茶、书、徒步）；数据集说明它们是“无 salience cue 的 controls”，不是负面事实或不相关标签。
- `ImportanceProbeTrace` 现在报告 requested/candidate/eligible/signal-ranked pair counts；只在双方均进入同一 eligible pool 时计算顺序，分别比较 confidence baseline、`explicit_importance` 前缀 signal、完整 business rerank，并报告 signal 覆盖率。
- 本机确定性 fixture：3/3 pairs 在 baseline target-precedence 为 0/3，signal 为 3/3，business 为 3/3；未进入 pool 或未通过 hard policy 的 comparator 不会悄悄计为 ranker 错误。Provider 质量、开放域 salience 仍未验收，该指标保持 diagnostic/non-gating。
- importance Recall 的 K 由数据集 `metrics.importance_limit` 驱动，并以 `importance_k` + `importance_recall_at_k` 报告；loader 保证所有 probes 使用同一个 K，runner 校验 hits/targets/rate 一致。
- 版本字段分别为 C1 evaluator v11、dataset v4、`importance_metric_mode=...v6_pairwise_stage_prefetch_aware`；`eval_all` 要求 top-level pairwise metric 并校验 count/rate 一致性。Recall 与 pairwise 都是诊断，不是门禁。

## Multi-valued boundary retrieval update（evaluator v12，dataset v5，2026-09-24）

- `sensitive_to` 从单值 assertion key 改为多值边界谓词；编码、SQLite upsert 和检索 query policy 一致支持多个边界事实，不再因后一个边界写入而 supersede 前一个边界。
- 新增 `IMP-02` 宽查询“我对什么敏感”：显式关键边界“噪音”与高置信但无 salience cue 的“强光”共同入池；baseline 把强光排在前面，显式 boundary signal 将噪音提升到第一。
- Verification：多值 boundary 编码/存储/检索回归通过；C1 13/13，pairwise 0/4 → 4/4 → 4/4；真实 Provider 未触发，11.4 仍开放。

## Previous validation update（evaluator v12，2026-09-24）

- 定向 `test_evaluation.py`：40 passed；全量 `pytest -q`：**659 passed**，2 个上游弃用警告。
- 完整 `eval_all`：7 项离线 PASS、2 项 Provider SKIP，共 168 passed / 0 failed；
  报告 `core/dist/eval-report-final-importance-20260924.json`。
- `ruff check src ../tests scripts ../scripts`、`doc_claims.py`、`git diff --check` 通过；
  `perf_all.py --quick` 8 步通过/10 步跳过；`tool_reliability.py --runs 2` 的 10 个快速脚本均 2/2。
- 结果保持：importance K=3，Recall@K 2/2；pairwise baseline 0/3、signal/business 3/3；
  Provider 未触发，开放域 salience 与路线图 11.4 仍未验收。

## Temporal and scale evaluation update（evaluator v14，dataset v6 / salience contract v2，2026-09-24）

- 数据集新增两类 extraction labels：显式 `explicit_deemphasis` 与“特别喜欢”但没有
  importance cue；普通偏好强度不会被误升为 salience。
- salience contract 升至 v2、从 16 扩展到 25 个 checks：加入三步 temporal repair、
  late commit 保留 evidence `occurred_at`、以及 no-cue / explicit level-0 的存储区别。
- 增加“旧时间的低重要度重申不得覆盖新时间的重要度修订”检查，同时保留这条迟到证据作
  同一 assertion 的额外 source；按事件时间判断 salience revision，不删除可审计的来源。
- 明确区分领域时间与知识提交顺序：`occurred_at` 决定声明描述的先后，`recorded_at`
  与本机 evidence sequence 保留系统获知/提交顺序并继续用于 replay 与 forget fence。
  若当前称呼先以 Jan 2 的 event time 入账、Jan 1 的旧称呼之后才迟到，旧称呼作为
  superseded history 保存，不反向覆盖当前事实；“最早/以前”按 event time 选择。
- retrieval trace 新增只读 `salience` projection：`present`、`level`、`basis`、
  `status`。因此“没有 salience row”和“显式 level=0”在 trace / 评测中不再混成同一个
  `importance_level=0`。
- 新增数据驱动 `scale_cases` contract：当前 5,000 个 controls（2,500 no-cue、2,500
  explicit low）+ 1 个 critical target，固定 64-route cap 下 neutral target candidate
  为 0、salience-aware candidate/selected 为 1、target route rank 为 1，并按 profile
  校验 active salience row 数。scale fixture 采用共享事务写入，避免评测自身逐条提交放大
  噪声；该规模结果是结构/质量回归，不是绝对毫秒门槛。一次查询报告的是 5,001 个
  assertion 的 corpus，而实际 bounded route 仍只装载 64 个候选。
- `salience_contract` 与 `salience_scale` 均输出稳定 `case_ids` / `failed_case_ids`，
  runner parser 校验 `cases/passed/failed/accuracy` 算式。C1 catalog 升为 evaluator v14、
  dataset v6；真实 Provider、开放域重要度仍未验收，11.4 继续开放。

## Verification（evaluator v14，2026-09-24）

- 全范围 Ruff PASS；全量 `uv run pytest -q`：**665 passed**，2 个上游弃用警告。
- 离线 `eval_all`：7 PASS / 2 Provider SKIP，**171 passed / 0 failed**；
  C1 dataset v6 / evaluator v14 为 13/13，salience contract v2 为 25/25；
  5,001 assertions scale fixture 为 1/1。Provider 默认未连接。
- 完整 `perf_all.py`：**18/18 PASS**，含 shell build、真实 Core + 浏览器 e2e 和 frozen smoke；
  `tool_reliability.py --runs 2`：10 个快速脚本均 2/2；`doc_claims.py` / diff check PASS。
- Query plan 使用 `idx_assertions_active`、`idx_assertion_salience_active`、answerability indexes
  与 Evidence 主键查找，无关系表全扫；事件时间排序用临时 B-tree，未加索引。
- SQL attribution 98.3 SQL/turn、retrieval 11 SQL/turn；matched preference/importance 为
  81/83。真实 Provider、开放域 salience、开放域语义检索仍未验收，11.4 保持开放。

## Explicit level-0 comparator and relation-family probe update（evaluator v15 / dataset v7，2026-09-24）

- 显式重要度仍然与 confidence 分开。`IMP-01` 保留 likes 下的无 cue controls；
  `IMP-02` 保留 sensitive_to 边界 query 下的无 cue control；新增 `IMP-03`，让高 confidence、
  显式 level-0 的 `dislikes-cilantro` 与低 confidence、显式重要的 `dislikes-spicy` 在同一
  dislikes predicate candidate pool 中竞争。另加 `RET-14`，验证多值 dislikes query 返回两个
  有证据事实而非只返回 importance target。
- `CandidateStageTrace` 现在以 typed fields 携带 `salience.present/level/basis/status`；
  importance probe diagnostics 按 candidate key 原样呈现该投影。报告能区分“无 salience row”
  和“存在且 level=0”，也能看到该 pair 的低优先 comparator 确实来自 explicit_deemphasis，
  不复制 evidence 原文。缺字段、伪造 absent-but-nonzero level、或 malformed row 会失败关闭。
- C1 fixture 当前 12 个事实、14 个 retrieval cases、3 个 importance probes；dataset 升 v7、
  C1 evaluator/catalog 升 v15。三个 query families 为 likes、sensitive_to、dislikes；no-cue 与
  explicit-level-0 controls 分开可见。小样本诊断：importance baseline@3 2/3 →
  explicit-importance stage/business 3/3；5 个 eligible pairwise comparisons 从 baseline 0/5
  到 signal/business 5/5。保持 non-gating，不据此声称全域 precision 或把 ranker threshold
  调到固定样本上。
- 事件时间/迟到修复仍由 salience contract v2 的 25 个 deterministic checks 负责；这一轮不
  把时间对照混入 importance pairwise denominator。真实 Provider 未连接，开放域 salience
  与 11.4 仍未验收。

## Verification（evaluator v15 / dataset v7，2026-09-24）

- 全量 pytest：**667 passed**，2 个上游 Starlette/httpx 弃用警告；全范围 Ruff PASS。
- 统一离线评测：7 项 offline PASS、2 项 Provider SKIP，**174 passed / 0 failed**。
  C1 dataset v7 为 14/14；salience contract v2 为 25/25；5,001-row scale fixture 为 1/1。
- Retrieval contract 另覆盖 late event-time repair：较晚记录、但事件时间更早的候选即使
  explicit-importance 阶段排在前面，也不能改变“最早”答案；当前查询仍只选最新事件时间。
- 重要度仍是小样本诊断：importance Recall@3 为 3/3；同池 pairwise precedence
  baseline 0/5 → signal/business 5/5。Provider 未连接，未据此关闭路线图 11.4。
- `perf_all.py --quick`：8 步 PASS、10 个长场景跳过；包括 query plan、A/B 与 SQL attribution。
- 报告：`core/dist/eval-report-salience-probes-v7-20260924.json`。

## Declarative event-time ranking boundary（evaluator v16 / dataset v8，2026-09-24）

- Typed facts 可选提供 timezone-aware `occurred_at`；fixture 仍用 deterministic clock 产生
  `recorded_at`（本场景 commit clock 起于 Jan 4，晚于 Jan 1–3 event times），从而分别表达事件
  发生时间和系统获知/提交时间。
- Retrieval case 可声明 `stage_order_expectations`，通过 trace 中 candidate keys 比较
  `route:<name>`、`baseline`、`signal:<name>`、`reranked`、`selected` 阶段名次。parser 校验 fact
  引用和 stage 形状；执行时缺 candidate、缺 signal 或顺序不符均 fail-closed。数据文件不执行代码。
- RET-02 fixture 将 Jan 3 当前值先提交，再迟到补入 Jan 1 最早值与 Jan 2 高 salience 中间值。
  `explicit_importance` stage 将 Jan 2 排在 Jan 1 前；最终“最早”选择仍须是 Jan 1，“现在”仍为 Jan 3。
- Quality evaluator v16 / dataset v8 保持 14 cases、13 facts；strict accuracy 14/14。该冲突使
  `ranker.reranked_hit_at_1` / MRR 诊断从 1.0 降至 0.8889 / 0.9444，但 `final_selection` 仍为
  1.0；这是显式保留的 ranker-vs-temporal-policy tradeoff，不是回答错误。Importance Recall 和
  pairwise precedence 仍非门禁。Case PASS/FAIL 同时检查答案和 stage order，但 `strict_accuracy`
  保持为答案准确率；Provider 未连接，路线图 11.4 未关闭。

Verification（2026-09-24）：全量 pytest **669 passed**，2 个上游弃用警告；全范围 Ruff PASS；
统一离线评测 7 PASS / 2 Provider SKIP，**174 passed / 0 failed**；C1 quality 14/14，
salience contract 25/25、scale fixture 1/1。`perf_all.py --quick` 8/8 PASS；10 个长场景跳过。
报告：`core/dist/eval-report-event-time-stage-v8-20260924.json`。

## 多值宠物记忆与 importance probe（evaluator v17 / dataset v9，2026-09-24）

- `has_pet` 现在是 bounded extractor 可支持的多值 Assertion。新增共享静态
  `MULTI_VALUED_PREDICATES`，抽取和存储使用同一个 cardinality 来源；一条证据的显式重要 cue
  只附着到该宠物事实，其他宠物事实继续独立保留。
- RET-15 检验“养了什么”同时召回金鱼和猫；IMP-04 用低 confidence、显式重要的金鱼与高
  confidence、无 cue 的猫作同谓词对照。四个 query families 下 Importance Recall@3 为 4/4，
  confidence baseline 为 3/4；六个 eligible pairwise pairs 从 baseline 0/6 到 signal/business 6/6。
- C1 strict accuracy / final selection 为 15/15、1.0；ranker diagnostic Hit@1/MRR 为 0.9/0.95，
  其中仍包含 Jan event-time 约束造成的 ranker-vs-final-selection 差异。Importance 与 pairwise
  维持 non-gating；开放域精确率和路线图 11.4 未验收。

Verification（2026-09-24）：全量 pytest **674 passed**（2 个上游弃用警告），全范围 Ruff PASS；
离线 eval 7 PASS / 2 Provider SKIP、**176 passed / 0 failed**；salience contract v2 25/25、
scale fixture 1/1。`perf_all.py --quick` 8 步 PASS / 10 个长场景跳过；
`doc_claims.py` / `git diff --check` PASS。报告：`core/dist/eval-report-pet-salience-v9-20260924.json`。

## Salience evidence-binding boundary（evaluator v18 / dataset v10，2026-09-25）

本轮补上了显式重要度最容易被忽略的一层：**cue 是否绑定到正确事实**。此前 extraction
contract 只比较 clause 的 importance label；现在 dataset v10 / salience contract v3 可选声明
`expected_assertions`，评测器从实际 `extract_user_assertions()` 结果验证
subject/predicate/object/importance 的逐项对应。

- “我很重视工作，我喜欢咖啡”“我喜欢咖啡，我很重视工作”“这很重要，我喜欢咖啡”均要求
  咖啡 Assertion 保持无 salience；`记住：我叫阿策` 要求 cue 绑定到 name Assertion。
- extractor 仅对明确回指前一事实的短语（如“这现在不重要”）或无对象的明确降级表达继承 cue；
  对不同对象、无指代的普通 cue fail-closed，不做开放域共指推断。
- C1 catalog evaluator v18、memory dataset v10；主检索仍为 15 cases，Importance Recall/pairwise
  仍是小样本诊断，未升为门禁。

Verification：salience contract **29/29**、scale fixture **1/1**、C1 quality **15/15**；
原有 memory encoding 回归 **167 passed**；全量 pytest **690 passed**（2 个上游弃用警告）；
统一离线 eval **7 PASS / 2 Provider SKIP / 180 passed / 0 failed**；`perf_all.py --quick`
**8 步 PASS / 10 个长场景跳过**。真实 Provider 未连接，11.4 仍未验收。

## Multi-value pairwise coverage（evaluator v19 / dataset v11，2026-09-25）

- 在不改动 15 个主 retrieval case 的前提下，增加第二组 `sensitive_to` fixture：
  高置信、无 cue 的“寒冷”与低置信、显式重要的“拥挤场合”组成 `IMP-05`。
- 当前 C1 fixture 为 17 个事实、5 个 probes、7 个 eligible pairwise comparisons；
  likes、sensitive_to、dislikes、has_pet 四类主题均有对照，其中 sensitive_to 有两组
  不同目标/控制关系。
- 结果：importance baseline Recall@3 **3/5**，explicit-importance signal/business
  **5/5**；pairwise baseline **0/7** → signal/business **7/7**。Importance 与
  pairwise 仍为 diagnostic/non-gating，不宣称开放域 salience 泛化。

Catalog evaluator v19、dataset v11；本轮无新增 SQL route、索引或 Provider 请求。

Verification：C1 quality **15/15 PASS**；统一离线 eval **8 PASS / 2 Provider SKIP /
190 passed / 0 failed**；全量 pytest **697 passed**；`perf_all.py --quick` **8 步 PASS /
10 个长场景跳过**；`tool_reliability.py --runs 2` 的 10 个快速脚本均 2/2；Ruff、
`doc_claims.py` 与 `git diff --check` PASS。Provider 默认未连接。

## Extensible cohort diagnostics（evaluator v20 / dataset v11，2026-09-25）

Importance probe trace 现在携带通用 `cohort` 维度；评测器从 fixture fact predicate
自动归类，不把 `likes`、`sensitive_to`、`dislikes`、`has_pet` 写死在聚合器里。
`retrieval_stages.importance.by_cohort` 和顶层 pairwise 的 `by_cohort` 复用同一
summary，未来新增关系类型只需增加 fixture/probe，不需改指标执行路径。

Catalog evaluator v20、dataset v11；旧报告不含 `by_cohort` 时仍可解析。
Verification：C1 quality **15/15 PASS**；cohort pairwise 为 likes **3**、
sensitive_to **2**、dislikes **1**、has_pet **1**；统一离线 eval **8 PASS / 2 Provider
SKIP / 190 passed / 0 failed**；全量 pytest **697 passed**；`perf_all.py --quick`
**8 步 PASS / 10 个长场景跳过**；`tool_reliability.py --runs 2` 的 10 个快速脚本均
2/2；Provider 默认未连接。

## 开放域显式重要度 cue 表（dataset v11 / salience contract v3 未变，2026-09-28）

前 20 轮都在评测**排序**：给定一个已经抽出的 importance label，信号能不能把对的
Assertion 顶到前面。抽取端本身一直是封闭的三条正则——`重要`、`明确的底线`、
`不重要` 各一条。这和检索词表在开放域切片之前的结构缺陷是同一个：**能评测的
只有已经写进正则的说法**，于是 15/15、29/29 全绿也说明不了「用户换个说法我们还
认不认得」。

### 先量缺口，再改实现

按检索开放域切片的方法，先在仓库外写 25 条**自撰、未进任何 fixture** 的中文说法，
每条带一句「人为什么这么读」，再跑现状：

| 组 | 条数 | 改前命中 |
|---|---|---|
| 显式重要（挺/蛮/看重/一定要记下来/千万别忘了/牢记/关键/优先级最高/大事/要紧） | 10 | 0 |
| 显式边界（我的底线/红线/绝对不可以/原则问题） | 4 | 0 |
| 显式降级（不用太在意/可以忽略/别太当回事/没那么要紧/随便啦） | 5 | 0 |
| 必须弃答（双重否定/无立场/转述） | 6 | 4 |
| **合计** | **25** | **4 = 0.160** |

同一次运行里 3 条**已声明** cue 全部读对（3/3），所以这不是 import 坏了或探针
写错，是词表封闭。改后 **24/25 = 0.960**，声明对照仍 3/3。

### 改法：把 cue 做成表，不是做成正则

`extract_importance_signal` 现在遍历 `IMPORTANCE_CUES`——一个 frozen
`ImportanceCue(name, pattern, signal)` 的模块级元组，形状照抄本项目已有的
`PREDICATE_PROTOTYPES` / `RankingSignalRegistry`。**认一个新说法是加一行，不是在
matcher 里加一个分支**；matcher 只按 `signal.basis` 决定抑制关系，因此没有任何一行
需要特例。

同时把三处共用一份 `_INTENSITY` 副词表（13 个），避免「加了 `挺重要` 却漏了
`挺要紧`」这类只改一处的漂移。

### 过火探针抓到的三个真问题

放宽词表的方向性风险是**过火**：把没表态的话读成有表态。项目自己的判据是
「极性猜错就是错答，比拒答贵」。另写 16 条**必须不触发**的说法，抓到：

1. `底线思维要有` 被读成 CRITICAL。我为了认「这是我的底线」加了裸 `底线`，而
   `底线思维` 是一种思维方式的成语，不是个人边界。改成必须有框架把底线归给说话人：
   `(?:是|我的|有条|守住|越过|突破|触碰|踩|划)(?:一条|个|我的)?底线` 或
   `底线(?:是|在于|不能|不可|不容)`。
2. `这点很关键吗` 被读成 IMPORTANT——新增的 `关键` cue 撞上了疑问句。为确认这是
   不是我引入的，用 `git show :core/src/sora/cognition/salience.py` 取**索引基线**
   （该文件不在 HEAD 里，`git show HEAD:` 会返回 0 字节并 fatal）做逐条对比，证明
   `这很重要吗` 在改前就已经误触发：疑问句盲区是**既有缺陷**，`关键` 只是让它换了
   个形容词重新暴露。修法是做成**全表规则** `_INTERROGATIVE_TAIL`，而不是逐个形容词
   打补丁，这样以后加的行自动继承。
3. `我并不看重` 被读成 IMPORTANT。我把 `看重` 加进了重要 cue，却没同步加进降级 cue
   的形容词集合 `(?:重要|重视|要紧|关键)`，于是**否读成了肯定**——正是最贵的方向。
   补成 `(?:重要|重视|看重|要紧|关键)`。

第 3 条不是探针抓到的，是**写守卫测试时**为 `POLARITY_PAIRS` 逐条核对语义才暴露的。
它已经在工作树里存在了一段时间，期间跑过的 7 个 salience 相关测试文件都是绿的——因为
没有一条测试同时固定「肯定式读 IMPORTANT」和「否定式读 DEEMPHASIS」。

`^` 与 `pos` 的坑：`_INTERROGATIVE_TAIL` 第一次写成 `r"^\s*(?:吗|么|呢|\?|？)"`，
配 `pattern.match(text, match.end())` 使用。`re` 的 `^` 只锚定**整个字符串**的开头，
不锚定 `pos`，所以只要 `match.end() > 0` 这个守卫永远返回 `None`——规则是惰性的。
它当时看起来「已加上」，只有重跑探针才发现过火数从 3/14 变成 4/16（新形容词让疑问句
多了一条）。源码里留了一行注释说明为什么不能有 `^`。

### 转述句：记为已知缺口，不掩盖

`他说这件事不重要` 仍读成 DEEMPHASIS，即把别人的表态当成用户的。索引基线对比证明
这也是既有行为。它是**说话人归属**问题，正确修法需要一个按小句作用域的转述框架
（`他/她/别人/对方 + 说/讲/提到/认为/觉得`，且与小句内的 cue 之间没有标点分隔），
风险是误伤 `他说要记住这件事` 这类合法用法。本轮不做，改成
`tests/test_salience_cues.py` 里一条 **strict xfail**：缺口是可执行的，谁修好了就会
XPASS 并把测试套弄红，从而被迫同步删掉 marker，不会静悄悄漂过去。

### 守卫：71 passed + 1 xfailed，并用变异反打

`tests/test_salience_cues.py` 固定：

- 35 条 held-out 说法（10 重要 / 4 边界 / 5 降级 / 13 无立场 / 2 双重否定 / 1 转述）
  与 3 条**已在 dataset 里**的说法分开存放——后者是回归守卫，不能拿来当泛化证据。
- 反过拟合自查：35 条 held-out 必须**都不是** `evals/memory_retrieval_cn_v1.json`
  全文的子串；同时断言 3 条 dataset 形式**确实是**子串，并断言
  `dataset_id` / `salience_contract.version == 3` / 11 extraction / 12 scenarios /
  1 scale，防止 dataset 被截断后交集为空「蒙对」。
- 13 个副词 × 3 个形容词的极性矩阵，**参数直接取自 `salience._INTENSITY`**：加一个
  副词自动扩大测试面，只加到三处之一会红。
- 5 组 `POLARITY_PAIRS`，并用源码文本断言 `(?:重要|重视|看重|要紧|关键)` 与测试里的
  形容词集合**双向一致**，堵死第 3 条那类只改一侧的漂移。
- seam 活性：monkeypatch 追加第 4 行（合成 cue `顶格`）证明 matcher 认新行；再证明
  新行**继承疑问句抑制**（`这条顶格吗` 弃答）；再追加第二个 DEEMPHASIS 行证明抑制
  是按 `basis` 而非按某一条特权正则。
- 一条源码扫描栅栏：`inspect.getsource(_importance_matches)` 里不得出现
  `_BOUNDARY_CUE` / `_IMPORTANCE_CUE` / `_DEEMPHASIS_CUE`，即 matcher 只能读表。

七次变异全部被抓到，且每次都由**预期那条**测试变红：

| 变异 | 变红 | 首个失败测试 |
|---|---|---|
| M1 把 `^` 加回疑问句守卫 | 4 failed | `…_inherits_interrogative_suppression`、`…_no_priority_abstain` |
| M2 抑制只扫第一条降级行 | 1 failed | `test_a_second_deemphasis_row_also_suppresses` |
| M3 从否定集合里删掉 `看重` | 3 failed | `test_every_adjective_keeps_its_polarity` |
| M4 在 matcher 里硬编码一条 cue 正则 | 1 failed | `test_the_matcher_reads_only_the_cue_table` |
| M5 让抽取器一律弃答 | **64 failed** | 含 `test_declared_cues_read_correctly` |
| M6 从 `_INTENSITY` 删掉 `挺` | 1 failed | `test_held_out_importance_forms` |
| M7 给否定集合加一个没有配对测试的形容词 | 1 failed | `test_negatable_adjectives_are_the_declared_set` |

M5 是「全绿盖住整条功能失效」的对照：抽取器一旦变惰性，64 条测试变红，所以那一堆
`assert … is None` 不是空转。M6 与 M3 的分工也是有意的——`_INTENSITY` 参数化会跟着
源码自动收窄，删掉 `挺` 它根本不会红；红的是 held-out 那条 `这件事挺重要的`。

顺带修掉一处 seam 谎言：`_importance_matches` 原来用 `next(...)` 只取**第一条**
DEEMPHASIS 行做抑制，于是「加一行就行」对最可能被扩展的那一类行恰好不成立。改成
收集所有降级行的 span。M2 固定这一点。

### 本轮的边界

- 未改 dataset（仍 v11 / salience contract v3 / 15 cases / 5 probes / 17 facts），
  未改 evaluator，未新增 SQL route、索引或 Provider 请求。抽取端变宽**不可能**扰动
  scale 语料与 12 个 scenario：它们的重要度是在 fixture 里显式写的（`规模普通偏好N` /
  `规模降级偏好N` / 英文 `matrix …`），不经抽取。
- 仍只认**显式**语言。`我很喜欢茶`、`我特别喜欢徒步！` 依旧弃答——从偏好强度或情绪
  强度推断 salience 仍在模块 docstring 划定的范围外，这一点由
  `DATASET_NO_SALIENCE` 三条守卫固定。
- 疑问句守卫会漏掉小句末尾当语气词用的 `呢`（`这件事很重要呢`）。这是**故意**的：
  漏答比替用户断言一个他没说的优先级便宜。`吧` 不在守卫里，因为 `请记一下吧`
  是祈使句。
- 转述句（`他说…`）如上，strict xfail 记为缺口。
- 0.960 是 25 条自撰样本上的诊断值，**不是**开放域 salience 准确率，不构成 11.4
  的验收依据。

### Verification（2026-09-28）

```powershell
cd core
uv run ruff check src ../tests scripts ../scripts
uv run pytest -c pyproject.toml ../tests/test_salience_cues.py -q
uv run pytest -c pyproject.toml -q
uv run python scripts/eval_all.py --json-out dist/eval-report.json
uv run python scripts/stmt_attribution.py --json-out dist/stmt-attribution.json
uv run python scripts/explain_hotpaths.py
uv run python scripts/doc_claims.py
uv run python scripts/perf_all.py --quick --json-out dist/perf-suite.json
```

**门禁跑在评测目录改动之前**，目录改动单独复测，两段数字不要混读。

- Ruff（含 `scripts/`）：`All checks passed!`。
- `tests/test_salience_cues.py`：**71 passed, 1 xfailed**（0.27s）。
- 全量 pytest：**1043 passed, 1 xfailed**（454.13s，exit 0，2 个上游弃用警告）。
  与上一片记的 **972** 相差 **72 = 71 + 1**，正好是新文件的通过数加那条 strict
  xfail。**收/跑一致，无未归因余数。**
- `eval_all.py`：`EVAL_ALL_OK`，16 total / **12 PASS / 0 failed / 4 Provider-SKIP** /
  0 DIAGNOSTIC，**264 cases passed / 0 failed**。
- `stmt_attribution.py --turns 10`：`STMT_ATTRIBUTION_OK`，**66.3 条/轮不变**
  （C1 16.0、C2 14.2、C3 10.0、C4 3.0、C5 3.0、M1 20.1，与上一片逐位相同）。
  放宽 cue 正则是纯内存操作，**零新增 SQL**——这是量出来的，不是推出来的。
  `explicit-importance caller delta` 仍是 `+2 store:_record_assertion_importance`。
- `explain_hotpaths.py`：`HOTPATH_PLAN_OK`（`idx_assertion_salience_active` 仍被选中）。
- `doc_claims.py`：`DOC_CLAIMS_OK`（32 索引 / 29 迁移 / 33 脚本 / 32 测试文件）。
- `perf_all.py --quick`：`PERF_ALL_OK`，ran **8** 步、`--quick` 跳过 **10** 步、
  **gating_failures 0**。跳过的 10 步（shell-build / shell-e2e / frozen-smoke /
  turn-baseline / first-token / cancel-latency / turn-cost / db-growth / startup /
  session-stability）**没有跑，不是通过**。
- 变异：**7/7 CAUGHT，0 SURVIVED**，每次还原后断言源文件字节相等；跑完全部三轮探针
  与全部门禁之后再 `cmp` 一次，`salience.py` 仍与变异前的备份逐字节相同
  （sha256 `f5d10eb4…`）。探针输出一律写 UTF-8 文件再回读（控制台 cp936 会把中文打花）。
- 探针（全部在仓库外 `%TEMP%\sora-probe\`）：`salience_open.py`/`salience-open.txt`、
  `salience_overfire.py`/`salience-overfire.txt`、`head_check.py`/`head-check.txt`
  （基线取 `git show :core/src/sora/cognition/salience.py`，**该文件不在 HEAD 里**，
  `git show HEAD:` 会返回 0 字节并 fatal）、`salience_matrix.py`/`salience-matrix.txt`、
  `mutation_salience.py`/`mutation-salience.txt`/`salience.py.pristine`。
- 留出探针复跑：**24/25 = 0.960**，声明对照 **3/3**；过火探针 **1/16**
  （唯一一条是转述句，索引基线对比证明改前也触发）。
- 本轮**未**触网、未配置任何 Provider（`provider='disabled'`）。干净 Windows 机、
  代码签名、真实 Provider 复跑、全量 `perf_all.py` 仍然**未做**。

### 顺带修掉：守卫文件对统一评测门禁隐形

第二轮独立评审的 SHOULD-FIX 2 与本片撞在同一处：`test_salience_cues.py` 写完之后
同样**不在任何 `EvaluationSpec` 里**，也就是说 `eval_all.py --component C1` 看不见
重要度 cue 表的任何一条守卫。已连同 `test_memory_encoding.py`、
`test_query_interpretation.py` 一起注册进 `c1-memory-retrieval-contract`
（version `1 → 2`），改前改后逐 evaluation 对比只有这一档变化：
**106 → 376 passed / 0 → 1 skipped**，其余 15 档逐位未动，总 `cases_passed`
**264 → 534**。+270 与那 1 个 skipped 都对得上账（三新文件单跑 **270 passed +
1 xfailed**，xfailed 被 harness 计成 skipped）。细节与非回退下限的失效说明见
`open-retrieval-quality-20260926.md` 的「评测目录」一节。
复测：`test_evaluation.py` + `test_evaluation_catalog.py` **59 passed**，
`eval_all.py` `EVAL_ALL_OK`。

## 声明族：把「两侧手工对齐」这件事删掉（2026-09-28，round-3 评审收口）

上一节末尾那条 xfail，以及第三轮独立评审的 4 项 SHOULD-FIX，**根因是同一个**：
肯定侧的 cue 正则与否定侧的 cue 正则是两份手写文本，靠一句注释维系同步——源码里
真的写着「看重 must stay in step with the importance cue」。这类注释不是机制，是
愿望：把 `看重` 加到肯定侧而忘了否定侧，`我并不看重` 就被读成 IMPORTANT，即把用户
的意思反过来，正是本项目认定最贵的那个错误方向。

所以这一轮不是逐条补洞，而是把「两侧各自硬写」这个类别本身删掉：每个族只声明一次，
肯定与否定两侧都从同一个 tuple 生成。

```python
_IMPORTANCE_ADJECTIVES = ("重要", "要紧", "关键")   # 需要强化词
_REGARD_VERBS = ("重视", "看重")                    # 需要第一人称主语
_BOUNDARY_NOUNS = ("底线", "红线", "禁区", "雷区", "原则问题", "原则性问题")
_RETENTION_BARE = ("记住", "牢记", "谨记", "别忘", "不要忘", "请勿忘记")
_RETENTION_FRAMED = ("记下来", "记好", "记一记", "记一下")
_RETENTION_ADVERBS = ("特别", "太", "那么")
_NEGATION_PREFIX = r"(?:不是|并非|并不|又不是|算不上|谈不上|不见得|未必|不(?:太|怎么|再)?|没那么)"
_ANAPHORIC_HEADS = ("这件事", "这事", "这个", "这件", "这点", "这些", "这", "它")
```

### `_alts()` 的 `(?:)` 不是可选装饰

`|` 在正则里结合最松。helper 若返回裸 `a|b`，拼在 `不` 之后得到的是
`不a` **OR** `b`——于是语言里每一个裸「要紧」「关键」都变成一条**降级线索**，而
降级 span 又会抑制肯定侧，症状反过来是「重要度大量丢失」。改完当场 **32 条测试变红**，
就是这么来的。`_alts()` 现在固定返回带分组、且按长度降序的交替式，「长交替式排在
被它包含的短式之前」因此是 builder 的性质，而不是改表的人的义务。

配套栅栏 `test_no_bare_family_word_reads_as_a_deemphasis`：直接拿族里每个词去
`_DEEMPHASIS_CUE.search(word)`，而不是检查 builder 的名字——名字检查放过回归，
行为检查不放过。

### 抑制规则改成按 basis，不再豁免边界行

原写法是「只抑制 EXPLICIT_IMPORTANCE」。边界行同样是肯定式声明，被豁免之后
`这不是底线` 永远读不出来：没有任何降级 span 能抑制它。改成
`basis is not EXPLICIT_DEEMPHASIS`，两侧共用同一条包含关系判断。

### 小句作用域算子：关掉挂了很久的 strict xfail

剩下的 5 条残留是同一个形状——`不同意` / `就算` / `大家都觉得` / `他说` 这类
**算子从其自身 span 之外管辖整个小句**。它和转述句是同一个根，因此用同一张声明表
解决，而不是在 matcher 里加分支：

```python
_CLAUSE_OPERATOR = re.compile(
    r"不同意|不认为|不觉得|不承认|"
    r"就算|即使|哪怕|纵然|即便|"
    r"(?:他|她|它|他们|她们|大家|别人|有人|人们)(?:都|也)?(?:说|讲|觉得|认为|承认)"
)
```

两个设计点值得记：

- **必须要求第三人称主语**。`(?:说|讲|觉得|认为|承认)` 单独作为算子会把
  `我认为这很重要` `我觉得这是我的底线` 一起吞掉——那是用户本人的表态，必须继续
  触发。变异 M12 专门固定这一条。
- **算子只在自己那一句里有效**。`_governed_by_clause_operator` 要求算子结束位置
  不晚于 cue 起点，且两者之间**没有** `_CLAUSE_DELIMITER`。`就算明天下雨，这事很重要`
  里算子管的是「下雨」，不是「重要」。这条边界由
  `test_a_clause_operator_does_not_reach_past_the_delimiter` 守住；没有它，上一组
  弃答辩可以靠「看见算子就全丢」通过。

抑制对**所有 basis** 生效，降级式也不例外：`他说这件事不重要` 是别人的降级，记成
用户本人的就会把他没降的事实降级。该形式原本是 strict xfail，现在 marker 已删除。

探针 `clause_guard.py` / `clause-guard.txt`：**12/12** 小句作用域形式弃答、
**17/17** 对照保持（含 `这事很重要，你重不重视` 仍读 IMPORTANT、
`有人说这事不重要，但我觉得很重要` 仍读 IMPORTANT、`我不同意你的看法，这是我的底线`
仍读 CRITICAL）。

### `_ANAPHORIC_HEADS` 补 `这事`：这不是「读得保守一点」，是静默失效

指认前指的那条正则原先把词头写死成 `这(?:件事|个|件|点|些)?|它`，**不接受裸
`这事`**。看调用方才知道代价：`encoding.py:194-195` 在「有信号、但没匹配到事实、
且不算前指」时走 `pending_signal = None`——信号被**直接丢弃**。所以
`这事很重要` 排在已说过的事实后面时，那份重要度消失，而更长的
`这件事很重要` 正常生效。少一个词头不是保守，是无声的排名损失。

改成声明表 `_ANAPHORIC_HEADS` 走 `_alts()`，并把测试参数化到这张表上。同时补一条
**子集下限** `test_the_anaphoric_heads_still_cover_the_short_forms`——派生参数化
抓不住「删条目」，因为删掉条目会连带删掉它的用例；`{"这件事","这事","它"} <= 表`
才抓得住，同时不挡新头。

### 全量测试抓到的回归：`特别` 槽位只给了一半

本轮唯一一次「定向绿、全量红」：加完声明族后 `test_salience_cues.py` 全绿，
**全量 pytest 抓到 `这不用特别记住` 读成 IMPORTANT**——族重构时把降级式里那个可选
副词槽 `(?:特别)?` 只留在了 framed 分支，bare 分支的 `不用{w}记住` 接不住中间的
`特别`。基线本来有 `不用(?:特别)?记住`，所以这是回归不是缺口。

修法同样是对症不如对类：把副词表 `_RETENTION_ADVERBS` 声明一次，bare 与 framed
两个分支共用。守卫也按两类补：派生式
`test_an_adverb_between_the_negation_and_the_retention_word_keeps_the_polarity`
（10 词 × 3 副词，9 条 self-negating 明确 skip 而不是硬断言中文语法）与固定清单式
`test_the_retention_adverb_slot_is_a_floor_not_only_a_derivation`。

**教训是量法层面的**：一个模块自己的套件全绿，只证明它想到过的那些形式。族重构
动的是两侧共用的**槽位**，而被动的形式住在别人的测试文件里。

### 守卫：172 passed + 9 skipped + 1 xfailed，变异 15/15

`tests/test_salience_cues.py` 现有 182 个用例，本轮新增的几类各自固定一件事：

| 栅栏 | 固定的东西 |
|---|---|
| `FAMILY_POLARITY` 派生双向 | 往族里加一个词，必须两侧同时可读 |
| `test_no_bare_family_word_reads_as_a_deemphasis` | `_alts` 的 `(?:)` 分组 |
| `test_a_bare_stance_word_on_its_own_asserts_nothing` | 裸形容词/动词/边界名词不表态 |
| `test_a_bare_retention_word_is_an_instruction` | 上一行的**正向对照**（裸 `记住` 确实该触发） |
| `test_a_bare_priority_idiom_states_a_priority` | `重中之重` 是刻意不对称，不是漏网 |
| `test_an_empty_cue_table_asserts_nothing` | matcher 自己不许带词表（行为式，不是名字式） |
| `test_the_ranked_cue_is_chosen_by_span_start_not_span_end` | 末条取胜按**起点**排序 |
| `test_reported_speech_does_not_set_the_users_salience` | 11 条小句作用域形式，每条自带正向对照 |

变异 **15/15 CAUGHT / 0 SURVIVED**，且每次都由**预期那条**测试变红（驱动
`mutation_salience_r4.py`，报告 `mutation-salience-round4.txt`，跑完断言源文件
字节相等）。M01–M14 一次过；**M15 第一次存活**——把 `_RETENTION_ADVERBS` 从三个词
缩成一个，派生参数化跟着缩掉自己的用例，测试套照样全绿。补了上面那条固定清单下限
栅栏之后复跑，M15 才变红。这是本轮第二个「守卫是装饰」的实例（第一个是名字式栅栏）。

已知缺口如实留着：`我记住了` 是**完成态陈述**而非祈使，仍读 IMPORTANT，改成
strict xfail 挂着；`_BOUNDARY_FRAME` 的限定词槽（`一条|个|我的`）比
`_NEGATION_FILLER` 的窄，所以 `这是这条底线` 漏而 `这不是这条底线` 过——漏是便宜方向。
`_DOUBLE_NEGATION` 里 `(?:重要|要紧|关键)` 与否定头仍是硬写，没跟着族走，是同一
bug 类里剩下的实例，记为后续。

### 本轮的边界（round-3/4）

- 未改 dataset、未改 evaluator、未新增 SQL route 或索引；抽取端变化是纯内存正则。
- **本轮独立评审没有跑**：round-4 的评审子 agent 在开始前因额度上限终止
  （`Agent failed: You've reached your credit usage limit`）。上面所有数字都是
  自测（探针 + 变异 + 全量），**不是**第二方复核。这是缺口，不是已完成项。
- 极性仍只认**显式**语言；从偏好强度或情绪强度推断 salience 仍在范围外。

### Verification（2026-09-28，round-3/4）

```powershell
cd core
uv run ruff check src ../tests scripts ../scripts
uv run pytest -c pyproject.toml -q
uv run pytest -c pyproject.toml ../tests/test_salience_cues.py ../tests/test_memory_encoding.py -q
uv run python scripts/doc_claims.py
uv run python scripts/eval_all.py --json-out dist/eval-report.json
uv run python scripts/stmt_attribution.py --json-out dist/stmt-attribution.json
```

- Ruff（含 `scripts/`）：`All checks passed!`。
- `tests/test_salience_cues.py`：**172 passed, 9 skipped, 1 xfailed**（182 收集）。
- 全量 pytest：**1152 passed, 9 skipped, 1 xfailed**，exit 0（410.28s）。
  与本轮改动前那一次 **1 failed, 1129 passed, 1 xfailed**（1131 项）相差 **+31 =
  182 − 151**，正好是 salience 文件新增用例数；**收/跑一致，无未归因余数**。
  那一次红的是 `这不用特别记住`，即上面那节回归。
- `doc_claims.py`：`DOC_CLAIMS_OK`（32 索引 / 29 迁移 / 33 脚本 / 32 测试文件）。
  注意它只核对**文件名**存在，不核对测试函数名：上一节变异表里点名的
  `test_negatable_adjectives_are_the_declared_set` 本轮已被
  `test_the_polarity_pairs_cover_every_negatable_word` 取代（前者断言一段隐式拼接
  的字面量出现在源码里，而该字面量已随族重构删掉；对运行期值做源码子串断言本来
  就站不住）。历史表保留原样，此处说明位置。
- `eval_all.py --json-out dist/eval-report-r4.json`：`EVAL_ALL_OK`，16 total /
  **12 PASS / 0 failed / 4 Provider-SKIP** / 0 DIAGNOSTIC，**636 cases passed /
  0 failed / 14 cases skipped**。抽取端这一串正则改动**没有扰动任何一条评测用例**。
  与上一段记的 **534** 相差 **+102**：`test_salience_cues.py`（`c1-memory-retrieval-contract`
  已注册）由 71 passed 增至 172 passed，即 **+101**；`cases_skipped` 由
  1 条 xfail 增至 10 条（9 条 self-negating skip + 1 xfail）加 4 条 Provider
  skip = 14，对得上。当时据此写下「**剩 +1 条本轮未能归因**，记为开放账目」——
  **那个 +1 后来被证明是我的读数错误，不是缺口**：我拿一次运行后的汇总行去比
  改文件前手点的用例数（同一类错误在「双重否定」一节里复现并被否证，见该节
  Verification 末条）。因此这里的 534 参照值与 +102/+101 之差**不再当作待查项**，
  但也**没有重测过**，不写成已对齐。
- `stmt_attribution.py --json-out dist/stmt-attribution-r4.json`：
  `STMT_ATTRIBUTION_OK`，头条仍是 **66.3 条/轮**；四个形态的 steady state 逐位不变
  （plain_preference **55.0** / explicit_importance **55.0** / co_writing **56.0** /
  reminder **37.0**，cold-start delta 分别 +4 / +6 / +3 / +2）。
  `_record_assertion_importance` 只出现在 explicit_importance 的**第一轮** caller
  表里、稳态 caller 表里没有它，所以「+2」是首次写入成本这个纠正**复测成立**；
  两形态 steady state 相减确实是 **+0.0**。重要度侧本轮**零新增 SQL**（纯内存正则）。
- 探针（全部仓库外 `%TEMP%\sora-probe\`，输出写 UTF-8 再回读）：
  `clause_guard.py`/`clause-guard.txt`（29 ok + 1 noted，failures=0）、
  `derived_forms.py`/`derived-forms.txt`（130 ok + 3 skip，failures=0）、
  `mutation_salience_r4.py`/`mutation-salience-round4.txt`（15/15）。
- 本轮**未**触网、未配置任何 Provider；干净 Windows 机、代码签名、真实 Provider
  复跑、全量 `perf_all.py`（10 个长场景）**仍未做**——是「没跑」，不是「通过」。

## 第五轮独立评审：把上一步的守卫判为 DO NOT SHIP，并逐条纠正（2026-09-28）

上一节写了「本轮独立评审没跑」。这一轮跑了，结论是 **DO NOT SHIP**，而且站得住：
小句作用域守卫**弄坏了 12 条基线本来读对的说法**。

### 先不采信评审的标签

评审自带的探针把 `now == before == want` 的行也标成 REGRESSION，标签不可直接用。
所以先用 `verify_round5.py` 把 26 条形式同时跑「当前」与 `salience.py.pristine`
两份模块，按 `REGRESSION / PRE_EXISTING / STILL_WRONG / OK` 重新分类
（`verify-round5.txt`）。结果：**REGRESSION=12**（都是本轮引入、且基线本来正确）、
**PRE_EXISTING=4**（转述句漏抑制，改前也错）、OK=10。方向上 12 条全是「漏」不是
「反」，但漏是本项目自己造成的排名损失，必须修。

顺带一条夹具教训：`spec_from_file_location` 对 `.pristine` 后缀返回 `None`，
必须先复制成 `.py` 才能加载——不然「对照基线」这一步会静默变成崩溃或空对照。

### 四种释放规则，都是一行表能表达的

`ClauseOperator` 从一条正则改成**声明表**，每行带 `ends_at_ye`：

```python
_CLAUSE_OPERATORS = (
    ClauseOperator("concessive", ..., ends_at_ye=True),   # 就算 即使 哪怕 纵然 即便
    ClauseOperator("dispute",   ..., ends_at_ye=False),   # 不同意 不认为 不觉得 不承认
    ClauseOperator("reporter",  ..., ends_at_ye=False),   # 他/她/妈/老师/同事/专家 + 说/讲/觉得/认为/承认
    ClauseOperator("reportive", ..., ends_at_ye=False),   # 据说 听说 人家说 据了解
)
```

1. **让步关联词把小句劈成两半。** `就算…也` 是一个构式，**也之前的 cue 是被让步
   的内容**，也之后才是用户本人的断言。所以
   `即使很要紧也不能松口` 必须仍弃答（用户承认要紧，只为拒绝它），而
   `我就算熬夜也要记住这件事` 必须读 IMPORTANT。上一版把整条小句都算进管辖范围，
   四条这种形式全被吞掉。**只有关联词存在时**才劈；没有 也 时不劈。
2. **转折连词终结管辖**：`我不同意这个方案但这很重要` 里 但 之后的分句是用户自己的
   判断。`、` ：` …` —` 同样加入分隔符（原来只有 `，。；！？` 和 ASCII 标点）。
   **空格刻意不是分隔符**：`他说 这件事很重要` 仍然是转述，把空格当边界会把它复活。
3. **`它` 从转述主语里删掉**：`它说明` 是「it indicates」，不是 它 + 说；而 `它`
   本来还是 `_ANAPHORIC_HEADS` 的一员。删掉主语里的 `它` 同时修好两条，
   `他说明天这件事很重要` 仍被抑制（`(?!明)` 那种写法会把这条放回去，试过，不行）。
4. **紧贴不算管辖**：`这个就算我的底线` 是 就 + 算是，不是让步。cue 起点正好落在
   算子终点时，算子是在 cue 自己的框架里，没有管辖另一个小句。

PRE_EXISTING 那 4 条是**贵的那个方向**（别人的表态被当成用户的），一并补：主语表
加了关系/称谓名词（我妈/爸爸/老师/老板/领导/同事/朋友/专家/医生/哥哥/姐姐/儿子/
女儿…）与无人称转述标记（据说/听说/人家说/据了解）。**专有名词无法枚举**，
`张三说这个很重要` 仍然误报，改为 strict xfail 挂着，真实修法是「按小句找说话人
框架」，不是继续堆名词。

### 守卫自己的成本：两次都是平方，第二次才找对

评审量到 `extract_importance_signal` 在 144k 字符上要 **10 秒**，输入是用户文本。
第一次修法是「把 `finditer` 提到外面」——常数变小，**复杂度没变**：仍然是每条 cue
扫一遍所有算子。改成一个文本一次算好管辖区间、区间合并、二分查找之后，
`就算`×30000 仍要 **36 秒**：因为每个算子都要 `_SCOPE_BREAK.search` 往后找分隔符，
**找不到就扫到文本结尾**，还是 O(n)。
最终形态：一次收集全部分隔符位置与全部 `也` 的位置，算子用 `bisect_left` 取第一个
不早于自身的 break，区间排序合并。

实测（同一探针 `perf-after2.txt`，只报数不做毫秒断言）：

| 输入 | 修复前 | 修复后 |
|---|---|---|
| 4 498 字符 | — | 7.8 ms |
| 35 997 字符 | — | 39.7 ms |
| 143 988 字符 | 30 728 ms | **187.3 ms** |
| `就算`×30000（60 000 字符） | 35 966 ms | **84.2 ms** |

35 997→143 988 是 4 倍长、4 倍时间，线性。**测试里不断言毫秒**（AGENTS.md 禁的
正是这条），改成断言结构：`_clause_scope_intervals("就算" * 2000)` 必须只有
**1 个区间**——平方代价的来源就是「每个算子一个区间、每个区间一次向后扫描」。
区间的起点是 3 不是 2，因为没有 也 时紧贴豁免会削掉一格。

### 为什么我自己的套件没盖住这 12 条

`test_reported_speech_does_not_set_the_users_salience` 那 11 条全是
`assert reading(text) is None`。守卫写宽了，这些照样绿；**能盖住「管太宽」的只有
反向断言**，而反向断言当时只有 4 条 delimiter 例子和 2 条第一人称例子。这不是运气
问题，是套件的形状问题：只测抑制侧的弃答，等于只测自己想到过的方向。
本轮补的是从对侧写的 `REVIEW_ROUND5_RECOVERED`（16 条，每条同时断言
`他说这件事不重要` 仍弃答作为正向对照）与
`test_clause_scope_intervals_merge_rather_than_scan_per_operator`。

### Verification（2026-09-28，round-5）

- 独立复分类：**26/26 OK**（`verify-round5.txt`；改前是
  `OK=10 PRE_EXISTING=4 REGRESSION=12`）。
- `tests/test_salience_cues.py`：**200 passed / 9 skipped / 3 xfailed**
  （上一节是 172 / 9 / 1；新增的 3 条 xfail 是 2 条专有名词转述 + `我记住了`）。
- 消费侧 `test_memory_encoding.py` + `test_query_interpretation.py` +
  `test_cognition.py` 与 salience 合并跑：**378 passed / 9 skipped / 1 xfailed**
  （这是改动中途的数字，终值见下条全量）。
- 全量 pytest、`eval_all.py`、`stmt_attribution.py`、`explain_hotpaths.py`、
  `doc_claims.py` 与 Ruff 的结果以本轮门禁那次运行为准，见
  `handoff-20260922-perf-polish.md` §6.85/§6.86。
- 探针（仓库外 `%TEMP%\sora-probe\`）：`verify_round5.py` /
  `verify-round5.txt`、`sora_salience_pristine.py`（基线副本）、
  `perf-after.txt` / `perf-after2.txt`（第一、二次修复的实测对比）。
- 本轮**未**触网、未配置 Provider；干净机、签名、真实 Provider、全量
  `perf_all.py` 仍未做。

## 双重否定守卫也从声明族生成：48 个「贵方向」错读清零（2026-09-28）

这是同一条尺子的第三个实例（前两个是副词 `特别` 的槽位、以及 `_RETENTION_ADVERBS`）。
`_DOUBLE_NEGATION` 原来把**否定词头**和**形容词**都写成行内字面量：头只有 5 个
（`不是|并非|并不是|又不是|也不是`），形容词只有 3 个。而正片词表里 `_NEGATION_PREFIX`
声明了 13 个、`_IMPORTANCE_ADJECTIVES` 是形容词的唯一来源。两份清单靠人记得同步——
这就是它一定会漂移的原因。

### 先量错多少，再改

`double_negation.py` 把 13 个词头 × 3 个形容词的真双重否定形式全跑一遍：
改前 **48 个读错**，改后 **0**。更要紧的是错的方向：

```
未必不重要   -> UNSPECIFIED/explicit_deemphasis   （错）
算不上不重要 -> UNSPECIFIED/explicit_deemphasis   （错）
没那么不要紧 -> UNSPECIFIED/explicit_deemphasis   （错）
```

用户说「未必不重要」是在**替这件事说话**，系统却按「用户主动降权」存下来，把他刚
维护的事实降级。这不是漏答，是我们自己定的最贵那一类错。

### 改法

```python
_NEGATION_HEADS = ("不是","并非","并不","又不是","算不上","谈不上",
                   "不见得","未必","没那么","不太","不怎么","不再","不")
_NEGATION_PREFIX = _alts(_NEGATION_HEADS)          # 唯一来源
_DEEMPHASIS_VERB_PREFIX = _alts(_DEEMPHASIS_VERB_HEADS)
_DOUBLE_NEGATION_FILLERS = ("完全","说","一点儿","一点","那么", *_INTENSITY.split("|"))
_DOUBLE_NEGATION = re.compile(
    rf"{_NEGATION_PREFIX}\s*{_alts(_DOUBLE_NEGATION_FILLERS)}?\s*不{_ADJECTIVE_ALTS}")
```

词头原先是 `不(?:太|怎么|再)?`，现在分成 `不太`/`不怎么`/`不再`/`不` 四个条目，
语义不变，但变成**可枚举**的——测试能从它派生，而不是再抄一份清单。
副词槽复用 `_INTENSITY`：往强化词表里加一个词，双重否定守卫自动跟着放宽。
这一侧放宽只会多弃答，是便宜方向。

### 一次「测试写错了句子」，不是「代码写错了」

我第一版控制测试拿 `未必很重要` 当「用户仍在肯定」的例子，跑红。查清楚才发现
**代码是对的**：`未必很重要` = 不见得重要，本身就是降权。我改的是测试不是模块，
并把那个错例写进测试注释，免得下一个人再拿它当正面例子。

换成两条真正在测「会不会管太宽」的控制：`并不{形容词}` 必须仍读 DEEMPHASIS
（单重否定不能被当成双重），`这并不难，但这很重要` 必须仍读 IMPORTANT
（同一句里别处的否定词不能连坐后面的断言）。

### 派生测试的天生盲区，本轮第二次踩到

`test_every_negation_head_doubles_with_every_adjective` 从 `_NEGATION_HEADS`
参数化。**删掉一个词头，它自己的用例也一起消失**，测试套照样全绿——跟前面前指词头
`这事` 是同一个形状。所以补下限断言：

```python
assert {"未必", "不见得", "算不上", "没那么"} <= set(salience._NEGATION_HEADS)
```

这四个正是本轮证明旧守卫漏掉的词头。这条沉淀成本模块的固定做法：**凡是派生
参数化的词表，都配一条「关键条目仍在表里」的下限断言**。

一条要说清的**局限**：`_IMPORTANCE_ADJECTIVES` 目前恰好就是旧字面量里那三个形容词，
所以形容词这一侧「派生」与「硬写但刚好一致」**在行为上无法区分**，变异也测不出来。
形容词侧靠的是结构（只剩一个定义点）与派生测试将来会自动覆盖新词，
不是靠本轮某条测试跑红。别把这件事说成「两侧都已用变异固定」。

### 反向验证（变异）

把 `_DOUBLE_NEGATION` 还原成原来的手写清单（词表仍保持派生态），
**30 条测试立刻变红**，全部由预期那条派生测试变红；跑完源文件字节相等。

### Verification（2026-09-28，双重否定）

- `double_negation.py` / `double-negation.txt`：错读 **48 → 0**。
- 真实语料波及检查（`reviewer_blast.py`，对照 `salience.py.pristine`）：
  字符串级 **0/311**、端到端抽取 **0/311**、逐子句 **0/344** 处差异。
  修好 48 个合成形式的同时**没动真实语料任何一个读数**。
- `tests/test_salience_cues.py`：**243 passed / 9 skipped / 3 xfailed**
  （上一节 200 / 9 / 3）。
- 全量 pytest：**1231 passed / 9 skipped / 3 xfailed**，exit 0（401.04s）。
- `eval_all.py`：`EVAL_ALL_OK`，12 PASS / 0 failed / 4 Provider-SKIP，
  **707 cases passed / 0 failed / 16 skipped**（上一节 663，+44）。
- `stmt_attribution.py`：`STMT_ATTRIBUTION_OK`，头条 **76.7 条/轮不变**，四形态
  51.0 / 51.0 / 56.0 / 37.0 不变——重要度这串正则改动**零新增 SQL**。
- `doc_claims.py`：`DOC_CLAIMS_OK`。
- **上一条「一处没对上」是假的，是我自己造的**：写它的时候我拿 `--collect-only`
  的 256（已经包含后来补的下限断言）去比一次**更早**运行的 243 passed + 9 + 3。
  同一次运行、同一个文件状态下重取，两个数**完全相等**：
  收集 **256** = 通过 **244** + 跳过 9 + 已知缺口 3。
  真正的教训不是「pytest 计数有缺口」，而是：**手工点数不是对账**，而且
  **跨文件状态比的两个数根本没有可比性**。本轮前面两处「+1 未归因」（下面
  `eval_all` 534→636 那处、以及 round-5 的 182→212 那处）极可能是同一个错误——
  我确实是在改完文件之后再回头比之前记下的汇总行。
  两处都**没有重测**，所以既不写成「确有缺口」，也不写成「已对齐」。
  要结清就用同一份产物相减：`eval_all` 留了 JSON，直接对两次报告里
  逐 evaluation 的 `cases_passed` 相减，别再手数参数化用例。
- 未触网、未配置 Provider；干净机、签名、真实 Provider、全量 `perf_all.py` 仍未做。

## 真实浏览器 e2e 打回来的更正：前指继承只在一句话内有效（2026-09-28）

上面两节都说过「`_ANAPHORIC_HEADS` 补 `这事` 修好了静默失效」。这句**只在同一句话的
范围内成立**，而我当时没有把范围说清。跑了一次真实端到端（`shell/e2e/memory.e2e.mjs`，
9 步全绿：真 Core + 真 WS + 真浏览器），然后把 `report.json` 指的临时 SQLite 直接读出来：

```
存下的：sensitive_to 花粉 | active | importance=0
```

驱动方式是先说 `我对花粉敏感。`，**隔一轮**再说 `这事很重要。` —— 重要度没有挂上去。
再用直接调用把边界固定住：

| 输入 | 结果 |
|---|---|
| `我对花粉敏感，这事很重要。` | `imp=1/explicit_importance` ✅ |
| `我对花粉敏感。这事很重要。` | `imp=None` ❌ |
| 分两条消息发 | `imp=None` ❌ |

根因是 `encoding.py` 里 `sentence_keys` **声明在按句循环的内部**，所以每换一句就清空；
前指只在同句的分句之间生效。而真人恰恰是把「这事很重要」单独发一条 ——
**也就是说「把已说过的事实提权」这条能力，在实际对话里目前等于没有。**

这轮 e2e 另外证实的两件事：

1. `我今天有点累，喜欢恐龙。` 在真实路径上**一条都不存**（不是只停在单元边界），
   上一节 #18 判断的损失确实到了产品；
2. `我对花粉过敏。` 也**不存** —— 规则只认 `我对X…敏感`。这是最自然的中文说法之一，
   属于召回缺口，之前所有单元测试都没发现，因为我造的输入本身就是按规则写的。

教训值得单独记：**我构造单元测试时用的是「规则能匹配的句子」，所以永远测不出
「用户会怎么说」**。只有把真实前端接上、再把数据库读出来，才暴露了这一类。
`report.json` 导出临时数据目录这条接口因此是有价值的，别再只在单元层验证抽取器。

未改动行为：三条都只做**特征化**（记录现状），没有放宽。放宽会把「漏答」换成
「可能张冠李戴」，而本项目对后者的定价更高；跨轮继承还要先决定「这一条到底在说
哪件事」，属产品判断。已开 task #19。



