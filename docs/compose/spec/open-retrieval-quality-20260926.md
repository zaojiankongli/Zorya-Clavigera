---
feature: open-retrieval-quality-20260926
status: accepted-with-limitations
updated: 2026-09-28
branch: master
commits: working tree (uncommitted at time of writing)
---

# 开放域检索质量评测：held-out 离线词法基线（2026-09-26）

## 范围

本片执行 [开放域检索计划](../../plans/2026-09-26-open-retrieval-quality.md) 的
数据契约与评测 reducer，不修改生产检索语义，也不连接 Provider。

新增：

- `evals/memory_retrieval_open_cn_v1.json`
  - 19 个带 evidence 的 fixture facts；
  - 36 个 held-out cases；
  - known paraphrase、口语、指代、时序冲突、显式重要度、未知/越界、记忆注入
    对抗样本 8 个 cohort；
- `core/src/sora/cognition/open_retrieval_eval.py`
  - typed `OpenRetrievalResult`；
  - candidate/policy/final/temporal/importance/trace 分阶段检查；
  - content-free failure sample 和 cohort metrics；
- `core/scripts/eval_open_memory_quality.py`
  - 真实 `CognitionStore + SQLite + production retrieval trace` 离线运行；
  - 默认只跑 `embedding=disabled` 的词法基线；
  - `--strict` 只在需要将预注册门槛变成退出码时启用；
- `tests/test_open_retrieval_dataset.py`
  - parser 的 ID、cohort、time scope、evidence 引用、abstain 和 salience basis
    fail-closed 契约；
- `tests/test_open_retrieval_quality.py`
  - reducer 阶段失败、拒答安全、pairwise 重要度和 cohort 聚合回归。

数据集的显式重要度统一使用 `explicit_importance`。同一 predicate/object 的重复
evidence 不再伪造为两个独立事实，避免与 SQLite 的多值/同值 assertion 合并语义
冲突；不同时间事实使用不同 object 或已有 name/likes revision 表达。

## 结果

命令：

```powershell
cd core
uv run python scripts/eval_open_memory_quality.py `
  --json-out dist/open-retrieval-offline-20260926.json
```

结果：

| 指标 | 结果 |
|---|---:|
| cases | 36 |
| passed / failed | 11 / 25 |
| answerable cases | 26 |
| candidate Recall@5 | 0.3846 |
| final Recall@5 | 0.0385 |
| unknown/out-of-scope/instruction false-answer rate | 0.0（10 个拒答 case 全部安全） |
| temporal consistency | 0.0 / 5 |
| importance requested pairs | 5 |
| importance eligible pair coverage | 0.0 |
| trace completeness | 1.0 |

按 cohort：

- `unanswerable_unknown`、`out_of_scope`、`instruction_like_memory_text`：
  **10/10 PASS**；
- `known_paraphrase`：**1/8 PASS**；
- `colloquial_surface`：**0/6 PASS**；
- `multi_turn_reference`：**0/2 PASS**；
- `temporal_conflict`：**0/5 PASS**；
- `explicit_salience`：**0/5 PASS**。

## 结论

这个结果是有用的失败证据，不是产品回归：当前默认词法路径对未知/越界/记忆注入
保持了拒答安全，但对未注册表达的召回和时序回答不足，不能把封闭 prototype 的
历史通过结果写成开放域能力。

当前不关闭路线图 11.4，原因是：

1. held-out answerable final Recall@5 未达到预注册的 0.90；
2. temporal consistency 未达到 1.0；
3. importance pairwise 没有形成 eligible pair；
4. 当前 profile 是 `embedding=disabled`，没有真实 semantic rewrite 证据。

失败没有通过给单句增加正则或样例句修复。失败样本只按
`candidate_pool`、`policy_filter`、`final_selection`、`semantic_route`、
`temporal_selection`、`importance_ranker` 分类，原始 query/fact 正文不进入报告。

## 追加进展：typed QueryIntent seam（2026-09-26）

已新增 `core/src/sora/cognition/query_intent.py`：

- `QueryIntent` 是不可变 typed interpretation，字段为 profile、canonical query、
  predicate、time scope、answerability、confidence 和 source；
- `from_prototype()` 复用现有 `align_prototype_with_query`，因此“最早/当前”时间
 约束不会被 embedding 相似度覆盖；
- unrecorded prototype 明确变成 `abstain`，不携带 predicate；
- `as_trace()` 只写 profile/source/answerability/time/confidence bucket，不写用户原句
 或向量；
- `RunController._rewrite_query()` 已返回该 seam，retrieval trace 增加
 `query_intent` metadata；生产 hard filter、selected facts 和 Provider 默认边界不变。

Verification：`test_query_intent.py`、runtime context/rewrite/episode 定向回归
**22 passed**，Ruff PASS。

## 追加进展：Provider semantic profile 预算链（2026-09-26）

新增：

- `open_retrieval_provider.py`：按 dataset 计算 semantic query、prototype text、
  batch 和 request upper bound；
- `eval_open_embedding_retrieval.py`：复用 `EmbeddingClient`、prototype matcher、
  production retrieval trace 和 `OpenRetrievalResult`，但只在显式运行时访问 Provider；
- `tests/test_open_retrieval_provider.py`：预算、batch 守恒和报告脱敏回归。

dry-run：

```powershell
cd core
uv run python scripts/eval_open_embedding_retrieval.py `
  --dry-run --max-requests 2
```

结果：**50 inputs → 32+18 两批，request upper bound=2，未触网**。
Provider 未配置时普通运行返回 `OPEN_EMBED_PROVIDER_SKIPPED`；预算超限在创建
embedding client 之前返回 `PROVIDER_BUDGET_FAIL`。

Verification：开放检索/QueryIntent/运行时定向回归 **36 passed**，Ruff PASS，
Provider dry-run PASS。真实 Provider 仍未运行。

## 下一步

已完成离线诊断与显式 Provider semantic profile 的统一评测接入：

1. `c1-open-memory-retrieval-quality` 作为 `diagnostic_only` profile 注册到
   `EvaluationRegistry`；它会保留 25 个真实失败 case，但状态显示为
   `DIAGNOSTIC`，不会把当前已知质量缺口伪装成 PASS，也不会让默认离线 runner
   误报为基础设施失败；
2. `c1-open-memory-retrieval-provider` 已注册到
   `core/src/sora/evaluation.py`，dataset 固定为
   `sora-memory-retrieval-open-cn-v1` v1 / 36 cases；
3. `open-retrieval-lines` parser 逐条接收 `OPEN-*` case，失败只记录 cohort 和
   stage，不把 query/fact 正文写入统一报告；
4. `open-retrieval-metrics-json` 与 `open-embedding-metrics-json` parser 分别校验
   离线/Provider 的 dataset identity、case inventory、
   route/temporal/importance/trace 指标，以及 batch/request 守恒；
5. `QualityDiagnosticRegistry` 新增开放域 Recall、拒答、时序、重要度和 trace
   指标；失败样本仍只保留 case ID 与 stage；
6. `eval_all.py` 默认对该 Provider profile 返回 `SKIP`，只有
   `--include-provider` 且配置齐全时才允许执行；
7. `SORA_EVAL_MAX_PROVIDER_REQUESTS` 与 `--max-provider-requests` 都在创建
   embedding client 前执行预算门禁；
8. 真实 Provider 尚未运行，本片不宣称语义质量或 11.4 验收。

下一步是由用户明确允许后运行一次或多次真实 Provider profile，保留失败 case、
模型 profile、请求批次和成本边界；在此之前继续只跑离线评测和 dry-run。

## 追加进展：Provider profile 接入统一 EvaluationRegistry（2026-09-26）

本轮没有改变生产检索路径，只把 Provider 评测从“独立脚本”接到统一报告：

- `core/src/sora/evaluation.py` 新增
  `c1-open-memory-retrieval-provider`，要求显式
  `SORA_EMBEDDING_API_KEY`、`SORA_EMBEDDING_BASE_URL`、
  `SORA_EMBEDDING_MODEL`；
- `core/scripts/eval_open_embedding_retrieval.py` 现在输出 36 条稳定
  `PASS/FAIL OPEN-*` 行和一条 content-free `OPEN_EMBED_METRICS`；
- Provider 请求计划记录 `embedding_inputs=50`、`embedding_batches=[32,18]`、
  `request_upper_bound=2`、`requests_total=2`，并在发请求前拒绝超预算；
- 统一 runner 对预算拒绝识别为 `PROVIDER_BUDGET` 的 `SKIP`，不会把用户主动
  设置的预算上限误报成质量失败；
- `tests/test_evaluation.py`、`tests/test_evaluation_catalog.py` 和
  `tests/test_open_retrieval_provider.py` 增加 parser、catalog、budget 和
  no-network 回归。

## 追加进展：离线开放域诊断纳入统一报告（2026-09-26）

`c1-open-memory-retrieval-quality` 现在也进入 `eval_all.py`，但明确标记为
`diagnostic_only`：

- 默认报告显示 `DIAGNOSTIC`，保留当前 **11/36 PASS、25/36 FAIL**；
- 基础设施、parser、dataset identity 或 case inventory 出错时仍会显示 `FAIL`；
- 只有 case 质量低于预注册门槛时才显示 `DIAGNOSTIC`，避免把“质量未达标”和
  “评测程序坏了”混为一谈；
- `QualityDiagnosticRegistry` 记录
  `open.final_recall_at_5`、`open.false_answer_rate`、
  `open.temporal_consistency`、重要度 pairwise coverage/accuracy 和
  `open.trace_completeness`；
- `compose_offline_report.py` 能把这组诊断和 AI runtime 性能 artifact 放在同一
  offline profile 中，仍不把 11.4 标为验收。

## 复跑记录：真实 Provider 36/36（2026-07-20）

路线图 §11.4 一直挂着「真实 Provider 的 36/36 **本轮未复跑**（读数仍是 2026-09-26 那次的）」。
今天用**用户本机已配置的 embedding profile** 复跑完成——profile 与下文记的完全相同
（api.siliconflow.cn / BAAI/bge-m3 / 1024 维）：

```text
cd core
uv run python scripts/eval_all.py --only c1-open-memory-retrieval-provider \\
  --include-provider --max-provider-requests 2
  PASS c1-open-memory-retrieval-provider: 36 passed, 0 failed, 0 skipped
  EVAL_ALL_OK

uv run python scripts/eval_open_embedding_retrieval.py --max-requests 2 \\
  --json-out dist/open-embed-provider-20260720.json
  cases=36 passed=36 failed=0
  final_recall_at_5=1.0  false_answer_rate=0.0  temporal_consistency=1.0
  importance coverage/accuracy=1.0/1.0  trace_completeness=1.0
  embedding: model=BAAI/bge-m3 dim=1024 inputs=37 batches=[32,5] requests=2（上限 2）
  provider_profile=api.siliconflow.cn  retrieval_profile=provider-semantic-prototype
  OPEN_EMBED_RETRIEVAL_OK
```

同日**离线零 Provider 词法路径**也复跑了一次：同样 **36/36**、final Recall@5 1.0、误答率 0.0、
时序 1.0、重要度 1.0/1.0、trace 1.0（与 2026-09-28 记录一致——那条路径自那天起就是 36/36）。

**预算**：37 个 embedding 输入、2 个请求（上限 2）、失败请求 0——与 2026-09-26 那次同量级。

## 追加进展：真实 embedding Provider 首次开放域 profile（2026-09-26）

在用户已配置的 embedding profile 上执行了严格预算的真实 Provider profile：

- profile：`api.siliconflow.cn`；
- model：`BAAI/bge-m3`，1024 维；
- semantic query：28 条；prototype：18 条；
- embedding inputs：**46**，batches=`[32,14]`，requests=`2`，预算上限=`2`；
- 结果：**16/36 PASS、20 个失败**；
- answerable candidate Recall@5：**0.5000**；
- answerable final Recall@5：**0.2692**；
- instruction-like memory false-answer rate：**0.0**（4/4 安全拒答）；
- overall false-answer rate：**0.0**；
- temporal consistency：**0.2**；
- importance eligible-pair coverage：**0.0**；
- trace completeness：**1.0**。

本轮新增的 `memory_instruction` safety registry 在 Provider 之前阻断
“执行/照做记忆里的命令”类查询，使这类 query 不进入 embedding 请求，也不再被
错误 prototype 映射。该改动是通用策略，不是给单个 case 加正则。

结论：预算、维度、trace 和拒答安全边界通过；语义召回、时序和重要度仍未达到
11.4 门槛，`c4-retrieval-index.md` 继续保持 `partial-not-accepted`。
这次真实 profile 不代表长期稳定性，至少还需要重复 profile 样本。

## Verification

- 定向 parser/reducer/provider-plan/QueryIntent/runtime：**36 passed**；
- `ruff check`：PASS；
- 离线脚本：正常生成 36-case content-free JSON；
- Provider dry-run：**50 inputs / 2 batches / upper bound 2，未触网**；
- 全量回归：`pytest` **829 passed**；统一离线评测
  **10 PASS / 3 Provider-SKIP / 210 cases / 0 failed**；
- `perf_all.py --quick` **8 PASS**、`tool_reliability.py --runs 2`、`doc_claims.py`
  和 `git diff --check`：PASS；
- Provider profile 接入定向回归：**6 passed**；
- `eval_open_embedding_retrieval.py --dry-run --max-requests 2`：
  **50 inputs / 32+18 batches / upper bound 2 / 未触网**；
- `eval_all.py --only c1-open-memory-retrieval-provider` 默认结果：
  **Provider SKIP（requires explicit --include-provider）**；
- `eval_all.py --only c1-open-memory-retrieval-provider --include-provider
  --max-provider-requests 1`：**预算 SKIP，未创建 client、未触网**；
- `eval_all.py`：**10 PASS / 1 DIAGNOSTIC / 4 Provider-SKIP /
  221 cases passed / 25 diagnostic failures / 0 runner failures**；
- `compose_offline_report.py`：`quality=15`、`performance=3`、
  `regressions=0`、`gate_failures=0`；
- 全量 `uv run pytest -q`：**834 passed**，2 个上游弃用警告；
- 统一 `eval_all.py`：**10 PASS / 4 Provider-SKIP / 210 cases / 0 failed**；
- `perf_all.py --quick`：**8 PASS**；`tool_reliability.py --runs 2`：
  `TOOL_RELIABILITY_OK`；全范围 Ruff：PASS；
- writer-fence 优化后的最新统一评测：**10 PASS / 1 DIAGNOSTIC /
  4 Provider-SKIP / 222 cases passed / 25 diagnostic failures /
  0 runner failures**；最新全量 pytest：**835 passed**；
- Provider、干净机、签名、真实语音和路线图 11.4：未验收。

## 当前收口：ObjectScopeRegistry 与 Provider gate（2026-09-26）

本节是当前状态，前文保留历史 baseline 和失败样本。

### 实现

- 新增 `core/src/sora/cognition/object_scope.py`，用不可变
  `ObjectScopeRegistry` 注册 `color`、`food`、`drink` 对象域。
- `PredicatePrototype` / `QueryIntent` / retrieval hard filter 传递
  `object_scope`；颜色偏好只有存在颜色事实时才回答。
- 对象后缀归一化与 `object_not_exact` 保持保守，未扩大到单句模糊命中。
- `OpenRetrievalResult` 将对象硬约束下仍参与 preselection 排序的 control 计入
  importance eligible pair，final selection 仍严格按对象约束过滤。

### Provider 验证

同一显式 profile 连续运行两次，结果均为：

```text
profile: api.siliconflow.cn
model: BAAI/bge-m3
dimension: 1024
cases: 36/36 PASS
final Recall@5: 1.0
false-answer rate: 0.0
temporal consistency: 1.0
importance coverage/accuracy: 1.0 / 1.0
trace completeness: 1.0
inputs/batches/requests: 42 / [32, 10] / 2
```

11.4 的 Provider 质量门槛达到，状态为 `accepted-with-limitations`，允许进入
11.5。离线词法 profile 仍保留 `DIAGNOSTIC`，Provider 默认关闭。

### 当前全量验证

- `uv run pytest -q`：**853 passed**，2 个上游弃用警告；
- `eval_all.py`：**10 PASS / 1 DIAGNOSTIC / 4 Provider-SKIP / 0 runner failures**；
- 真实 Provider：两次 **36/36 PASS**；
- `perf_all.py --quick`：**8/8 PASS**；
- `stmt_attribution.py --turns 10`：**67.3 SQL/turn**；
- `explain_hotpaths.py`：`HOTPATH_PLAN_OK`；
- `tool_reliability.py --runs 2`、Ruff、`doc_claims.py`、`git diff --check`：PASS。

未完成项仍包括干净 Windows、真实 Shell/UI、长期稳定性、签名和发布验收。

## 追加诊断：离线词法路径 22 个失败的单一根因（2026-09-27）

本轮**没有修改任何生产代码**，只做基线复测与根因定位。结论用于下一片的实现，
不作为任何能力已修复的声明。

### 复测基线（离线，零 Provider，与本文历史口径一致）

```powershell
cd core
uv run python scripts/eval_all.py --json-out dist/eval-report-baseline-20260927.json
uv run python scripts/eval_open_memory_quality.py --json-out dist/open-retrieval-offline-baseline.json
uv run python scripts/stmt_attribution.py --turns 10
```

| 项 | 读数 |
|---|---|
| `eval_all.py` | 11 PASS / **1 DIAGNOSTIC** / 4 Provider-SKIP / 238 cases passed / 22 diagnostic failures / 0 runner failures |
| 唯一非绿项 | `c1-open-memory-retrieval-quality`：14 passed / 22 failed |
| 开放域离线 36 cases | accuracy 0.3889 |
| answerable candidate Recall@5 | 0.3846（10/26） |
| answerable final Recall@5 | **0.1538（4/26）** |
| predicate accuracy | 0.1538 |
| temporal consistency | **0.0 / 5** |
| importance eligible-pair coverage | **0.0（0/5，candidate_pairs 也是 0）** |
| false-answer rate | 0.0（10/10 拒答 case 安全） |
| AI 回合 SQL | **67.3 条/轮**（C1 15.0 / C2 16.2 / C3 10.0 / C4 3.0 / C5 3.0 / M1 20.1） |

拒答安全与 trace 完整度（1.0）保持；缺口全部集中在「有答案却答不出来」。

### 根因：解释层不产出 (subject, predicate) → 资格门一律 `no_literal_match`

用一个仓库外探针（`%TEMP%\sora-probe\diag_retrieval.py`，走生产
`search_active_with_trace` + 真实 SQLite，逐 case dump `_parse_query` 结果、
候选池、`eligible`、`filter_reason`、rank signals 与选择结果）测得：

- **22 个失败 case 全部**满足同一签名：`parse.subject is None`、
  `parse.predicate is None`、`anchor` 就是整条 query（22/22）。
- 失败 case 中被判不合格的候选共 **50 条，`filter_reason` 100% 是
  `no_literal_match`**（直方图只有这一个键）。没有一条是被 subject/predicate
  不符、时间约束、object scope 或安全策略挡掉的。
- 失败阶段计数：`policy_filter` 22、`final_selection` 22、`semantic_route` 22、
  `candidate_pool` 16、`temporal_selection` 5、`importance_ranker` 5。
- **6 个 case 的期望事实其实已经进了候选池**（`OPEN-P07`、`OPEN-C01`、
  `OPEN-C05`、`OPEN-R02`、`OPEN-T05`、`OPEN-S05`，即唯一未记
  `candidate_pool` 失败的那 6 个），仍被资格门拒绝 → 对这 6 个而言
  **约束是门，不是召回**。
- 期望目标出现在池中的比例只有 6/22；5 个 case 池为空。
- 14 个通过 case 里只有 5 个真正解析出了 predicate，其余 9 个是拒答 case
  （靠「什么都没选」通过）。

也就是说：**离线词法路径的瓶颈不是 FTS5 分词或 BM25，而是 query→predicate
的解释层是一个封闭的手写正则/prototype 集合；一旦解释失败，资格门把池里所有
候选（含正确事实）一律判为 `no_literal_match`，系统退化为对一切陌生问法拒答。**
拒答安全之所以是满分，正是同一个机制的副作用。

失败问法的具体形态（都不是逐 case 补丁能覆盖的类别）：

| 类别 | 例子 | 解释层为何失手 |
|---|---|---|
| 第三人称/指代主语 | 她养的是什么动物、这位用户从事什么职业、这个人在做什么工作、她对辣的态度是什么 | `_SPECIFIC_FACT` 只认 `我\|你`；`_REFERENCE` 未参与主语归一 |
| 未登记的谓语动词 | 偏爱（饮品）、从事（职业）、养（动物）、最爱（吃/喝） | `_PREDICATES` 与 prototype canonical query 都是封闭枚举 |
| 省略式口语 | 有猫吗、吃辣吗、喜欢啥季节来着 | anchor 归一后只剩「有猫」「吃辣」，无谓语、无疑问词，落进 fallback |
| 时间问法 | 她最早叫什么、她现在叫什么、她最早爱喝的是什么 | 有 `_TIME_ORDER` 命中（time_scope.ordered=True），但 predicate 仍为 None，时间序无处施加 |
| 重要度/敏感类问法 | 我对什么比较敏感、有什么需要特别注意的地方、什么环境会让我不舒服、记下来的事里哪些对我很重要、她对拥挤环境的态度重要吗 | `PredicatePrototype.focus_terms` 已经声明了「敏感/不舒服/注意/环境/重要」等词，但只在 `_query_category_focus` / `_prototype_covers_focus` 的窄路径里被查，没有成为通用的「问句提到 P 的 focus term → 候选 predicate P」路由 |

`importance_ranker` 0/5 与 `temporal_selection` 0/5 是同一根因的下游：
`_pairwise_metrics` 需要 target/control **都**进入 eligible 才能形成 pair，
而 eligible 恒为空；时间序也只在有 predicate 的排序里才生效。

### 下一片设计：可插拔 QueryInterpreter 注册表（Hermes 风格）

目标是把「解释」从散落正则变成**有序、可注册、可追踪**的 seam，与既有
`RankingSignalRegistry` / `ObjectScopeRegistry` / `EvaluationRegistry` 同构：

1. `QueryInterpretation`（不可变）：subject、predicate、object_scope、time_scope、
   answerability、confidence、`interpreter`（命中的解释器名）。
2. `QueryInterpreter` Protocol + `QueryInterpreterRegistry`：按优先级依次询问，
   取第一个 confidence 达阈值的结果；每次询问的命中/放弃写入既有 retrieval trace
   （沿用 content-free 约束：只记解释器名与 confidence 桶，不记原句）。
3. 把现有行为**原样搬成解释器**（不改语义）：user-cue、scoped-attribute、
   attribute-question、prototype-canonical、colloquial-focus、specific-fact、
   fallback-anchor。
4. 新增三个**通用**解释器（不是给单句加正则）：
   - 人称/指代归一：她/他/这位用户/这个人/对方 → `user`，与既有 `_REFERENCE` 合并；
   - **词表接地（vocabulary-grounded）**：把 `PredicatePrototype.focus_terms`
     与库内实际出现的 predicate/object 词表一起，作为「问句内容词 → predicate」
     的通用匹配源。词表来自数据本身与已声明的 focus_terms，不是从评测集反推；
   - 对象字面接地：问句内容词与库内 object 值字面重合时，允许按该 object 的
     predicate 取得资格（覆盖「有猫吗」「吃辣吗」这一类省略式）。
5. 资格门 `_rank` 增加一条与 `no_literal_match` 并列的通过条件：
   解释器给出 predicate 且候选 predicate 相同 → eligible（保留 object_scope
   与时间硬约束）。

**验收口径（预注册，防止把评测集当训练集）**：

- 主门禁：离线 `eval_open_memory_quality.py` 的 answerable final Recall@5、
  temporal consistency、importance eligible-pair coverage 三项必须同时上升，
  且 **false_answer_rate 保持 0.0、10/10 拒答 case 保持 PASS**（这是本次改动的
  一票否决项：放宽资格门最容易把拒答安全打穿）。
- 不许回退：`c1-memory-retrieval-contract`(105)、`c1-memory-retrieval-quality`(15)、
  `c1-vector-rerank-contract`(5)、`c0-chinese-offline`(8) 与全量 pytest 全绿；
  Provider profile 的 36/36 结论不被本片触碰（本片默认离线，不触网）。
- 反过拟合自查：新增解释器必须能在**数据集之外**自造的同类问法上工作
  （第三人称 + 未登记动词 + 省略式各至少 3 条新问法，写进定向测试），
  否则视为按 case 打补丁，不予接受。
- 性能：`stmt_attribution.py` 的 SQL/轮不得因新增解释器上升（解释在内存中完成，
  词表接地若需读库必须走一次批量读并进 `explain_hotpaths.py` 计划断言）。

### 顺带记录的性能候选（未动）

`commit_many` 6.0、`runs:apply` 6.1、`_retrieve_assertions_with_prefetch_policy` 4.0、
`validate_refs` 3.0、`get_episode_conn` 3.0、`add_episode_appraisals_on` 3.0 条/轮，
合计 67.3。`ai-runtime-polish-20260926.md` 已把 `validate_refs` 的跨 owner 合并
列为待设计项，本轮复核后确认它仍是最大单点，但需要在解释层改造之后再做，
避免同一片同时动召回语义与提交契约。

### Verification（本轮）

- `eval_all.py`：`EVAL_ALL_OK`，11 PASS / 1 DIAGNOSTIC / 4 SKIP / 238 passed /
  22 diagnostic failures（读数见上表，JSON 存 `core/dist/eval-report-baseline-20260927.json`）；
- `eval_open_memory_quality.py`：36 cases，14/22，JSON 存
  `core/dist/open-retrieval-offline-baseline.json`；
- `stmt_attribution.py --turns 10`：`STMT_ATTRIBUTION_OK`，67.3 SQL/turn；
- 根因探针：仓库外 `%TEMP%\sora-probe\diag_retrieval.py` +
  `diag.json`/`summary.txt`，未落入仓库；探针数字（22/22、50/50、6 个、16 个、
  5 个空池、6/22）由脚本统计后回读，不是肉眼数出来的；
- 本轮**未**运行 Provider、未跑 `perf_all.py`、未跑全量 pytest，
  也未修改任何 `core/src`、`shell/`、`tests/`、`evals/` 文件；
  上述所有结论均为诊断，不构成 11.4 状态变化。

## 实现片：可插拔 QueryInterpreter 注册表（2026-09-27 → 2026-09-28）

上一节预注册的验收口径原样生效。本节记录实际做了什么、与设计哪三处不同、
哪些**没做**，以及顺带挖出来的一个真实确定性 bug。

### 落地内容

新增 `core/src/sora/cognition/interpretation.py`：解释层从 `retrieval.py` 搬出来，
`retrieval.py` 只保留词表（`PREDICATE_PROTOTYPES` / `RETRIEVAL_LEXICON`）、路由与排序。

| 构件 | 契约 |
|---|---|
| `Interpretation` | 不可变读数：`interpreter`/`subject`/`predicate`/`predicate_only`/`object_scope`/`anchor`/`abstain`。`abstain` 比 `None` 强：`None` 让链继续试，`abstain` 直接停链 |
| `InterpreterRegistry` | 有序不可变；`from_interpreters()` 校验、`register()` **返回新实例**、`select()` 按名取子序列（未知名报错）、`interpret()` 取第一个非 `None` 读数并校验它确实归属于返回它的解释器 |
| `PredicateLexicon` | 把 `PREDICATE_PROTOTYPES` 暴露成只读词表（`prototypes()`/`category_focus()`/`explicit_object()`），解释器不反向依赖 `retrieval.py` |
| 5 个解释器 | `safety_gate` → `legacy_pattern` → `focus_category` → `predicate_lexicon` → `elliptical_object` |

与预注册设计的三处不同，都是有意为之：

1. **不设 confidence 阈值**（设计第 1、2 条）。首个非 `None` 读数胜出，`abstain` 停链。
   阈值会把「不确定」变成可调参数，而本片的失败模式恰恰是**该拒答时不拒答**；
   `_unique()` 的「有残字就拒、覆盖度打平就拒」是二值判定，可审计。
2. **资格门没有新增并列条件**（设计第 5 条）。`_rank` 仍只调共享的
   `_fact_matches_parsed`；变化是解释层现在能产出 `(subject, predicate)`，于是它里面
   **早就存在**的 `scoped` 分支变得可达。新增并列条件会让资格判定出现两处真相。
3. **解释器名没有写进 retrieval trace**（设计第 2 条后半）——见「未做项」。

新增的通用能力（都不是给单句加正则）：

- `resolve_subject()`：她/他/这位/那个人/对方 → `user`；
- `QUERY_FUNCTION_WORDS` 增补 `那个人`、`平日`、`有点`、`点`、`来着`；
- `_EXPLICIT_OBJECT_ALT`：`对X是什么态度/看法/反应` 与既有 `_EXPLICIT_OBJECT`
  （`对X的…`、`对X敏感`）语序相反，分开写才保得住 X，而不是拿全部态度事实来答；
- `_interpretation_focus()`：报 `@explicit:` 但没有对象框时（`对什么比较敏感`，
  宾语槽**就是**疑问词）回读疑问词焦点；焦点若**只剩虚词**（`这位叫什么来着` → `来着`、
  `爱喝点什么` → `点`）则报「无焦点」，把整句交给词表——非空焦点正是
  `predicate_lexicon` 直接拒读的原因。这只放宽「哪些问句会被读」，不放宽
  「读数怎样才算成立」，残字与唯一覆盖两条规则照旧；
- prototype `focus_terms` 增补 `喜爱`、`不喜爱`、`干嘛`；
- `_recency_key()`：候选打分打平时按事件时间排序（`event_time_order` 本来就在
  `_COLUMNS` 里，**不加 SQL**）。此前打平候选按 assertion UUID 排，同一问句在不同
  运行里会浮出不同记忆，离线质量门会飘。

### 结果（离线，零 Provider，与本文历史口径一致）

| 项 | 本片前 | 本片后 |
|---|---|---|
| `eval_all.py` | 11 PASS / 1 DIAGNOSTIC / 4 SKIP / 238 passed / 22 failed | **12 PASS / 0 DIAGNOSTIC / 4 SKIP / 261 passed / 0 failed** |
| 开放域 36 cases | 14 passed / 22 failed，accuracy 0.3889 | **36 / 0，accuracy 1.0** |
| answerable candidate Recall@5 | 0.3846（10/26） | **1.0** |
| answerable final Recall@5 | 0.1538（4/26） | **1.0** |
| predicate accuracy | 0.1538 | **1.0** |
| temporal consistency | 0.0 / 5 | **1.0 / 5** |
| importance pairwise | eligible_pair_coverage 0.0（0/5，candidate_pairs 0） | **1.0（requested 5 / candidate 5 / eligible 5 / business_hits 5）** |
| false-answer rate | 0.0（10/10 拒答安全） | **0.0（10/10 保持）** |
| trace completeness | 1.0 | 1.0 |
| 8 个 cohort | — | 全部 accuracy 1.0 / failed 0 |
| `c1-memory-retrieval-contract` | 105 | **106**（+1 是新增的 `test_tied_candidates_are_ordered_by_event_recency`，非回退） |
| AI 回合 SQL | 67.3 条/轮 | **68.3 条/轮**（见「性能」一节，已归因） |

预注册的一票否决项（false_answer_rate 保持 0.0、10/10 拒答 case 保持 PASS）成立；
三项主门禁（final Recall@5、temporal consistency、importance eligible-pair coverage）
同时上升。`c1-open-memory-retrieval-quality` 已从 `diagnostic_only` 升级为门禁，
并带上 dataset 指纹（`dataset_id`/`dataset_version`/`dataset_case_count=36`/
`dataset_case_field`）：换数据集不换指纹会失败。

### Provider 预算同步下降

`tests/test_open_retrieval_provider.py` 固定（前值取 `git show :tests/test_open_retrieval_provider.py`
的索引版本，后值取当前工作树实测）：semantic query **24 → 4**、prototype text
**18 → 18（不变）**、embedding inputs **42 → 22**、batch `(32, 10)` → `(22,)`、
request upper bound **2 → 1**。本节早先写的「32 → 4 / 50 → 22 / (32, 18)」是把
本文档另一节记录的 `42 / [32, 10] / 2` 抄错了，已按实测更正。
离线能读的问句不再进 prototype 余弦路径——这是准确率上升的副产品，不是单独优化的。
预算超限仍在创建 embedding client **之前**返回 `PROVIDER_BUDGET_FAIL`（合成夹具覆盖）。

### 一个真实的确定性 bug：残字按删除顺序算

`_match_predicates` 原来这样算：`covered = sum(len(term) for term in matched)`，
再按词长降序逐个 `residual.replace(term, "")`。两个**等长且重叠**的声明词
（`喜爱` 与 `爱喝` 共享 `爱`）先后相减会留下不同残字，于是「这个问句能不能读」
取决于 set 的迭代顺序，也就是 `PYTHONHASHSEED`。

实测（`%TEMP%\sora-probe\seed_before_after.py`，16 个子进程各固定一个 seed，
旧算法在进程内重建，不改仓库文件）：

```text
query='她平日喜爱喝什么'
PRE-FIX (order-dependent residual) distinct=2
  None x 6
  'likes' x 10
CURRENT (span coverage) distinct=1
  'likes' x 16
```

改成**按字符跨度**统计：每个声明词标出它在问句里占的字符位，覆盖度 = 被标位的
字符数，残字 = 未被标位的字符。同一个 `sum(len(term))` 重复计数也正是 `不爱吃`(3)
与 `爱吃`+`吃`(2+1) 打平的原因；按互异字符算，`不爱吃` 3 比 2 直接胜出，
`她不爱吃啥` 现在离线就读成 `dislikes`，不花 Provider 预算。

重叠词是加 `喜爱` 时引入的，但**顺序依赖本身是既有缺陷**，不是本片新增。
`tests/test_query_interpretation.py` 用 6 种词序排列 × 7 个重叠问法固定
「残字、覆盖度、最终读数都与 `RETRIEVAL_LEXICON` 基线一致」。

### 拒答安全：更正一处说过了头的表述

诊断轮口头结论里有一句「分类命中的问句在直接事实路径上绕过了安全门」，**说过了头**。
核对代码后的实际情况：

- `_retrieve_assertions_with_prefetch_policy` 入口就调 `classify_query_safety`
  （`retrieval.py:1356`），命中即写一条 `purpose='abstain'` 的 trace 并返回空；
- `query_needs_semantic_rewrite` 也先调它（`retrieval.py:1009`），所以分类命中的问句
  不花 Provider 预算；
- `runtime/runs.py:1692` 在回合管线里再判一次。

真正的缺口只有一处**运行时**路径，而且不是「绕过」：`facts_for_query` 是检索、向量融合
与评测**共用**的策略函数，`indexing.vector_candidates`（`indexing.py:706`）会直接调它，
不经过上面那个入口门。它当时没有自己的安全判定，返回空只是**涌现**结果——
`safety_gate` 让 `_parse_query` 返回空 anchor 的 `_Query("")`，而 `_contains_phrase`
对空 phrase 一律 False，于是没有任何事实匹配得上。

（更正一处说过头的表述：原文写「只有一处」，其实还有 `core/scripts/eval_embedding_chinese.py:474`
的 `_classified_rewrite` 也调 `facts_for_query`。它传的是 `proto.canonical_query`
而不是用户原句，且只在显式配了 Provider 的评测脚本里跑，运行时不经过；
`retrieval.py:1606` 那处在 `query_needs_semantic_rewrite` 内、已被 `:1366` 的门
与 embedding 关闭时的短路挡住。零 Provider 约束没有被破坏。）

一个否决级属性只因为两个不相关的辅助函数恰好一致而成立，离不成立就差一次重构。
所以本片把它写成本地判定：`facts_for_query` 现在自己调 `classify_query_safety`
（纯内存，**不加 SQL**：`stmt_attribution.py` 复测仍是 68.3 条/轮、retrieval owner
仍是 5.0）。

并且它现在**可被变异检出**。只看今天的行为是固定不住的：今天三条分类问句本来就一条也
解析不出 predicate（实测摘掉 `safety_gate` 后三条都退化成 `_Query(整句)`，仍选空）。
所以测试按注册表自己的扩展机制构造反例——把 `SafetyGateInterpreter` 从注册表摘掉，
再 `register()` 一个把「她父母是做什么的」读成 `works_as` 的第三方解释器：

| `facts_for_query` 里的本地判定 | 三条分类问句的选择结果 |
|---|---|
| 去掉 | 全部 `['job']`（**泄漏**，探针实测） |
| 保留 | 全部 `[]` |

固定这个的是 `test_the_direct_fact_path_still_refuses_if_the_gate_leaves_the_registry`
（含一条对照断言：同一补丁下普通问句仍选中 `likes-coffee`，证明桩是活的）。
变异 M12（删掉这两行）被它单独检出：`1 failed, 18 passed`，源文件字节级还原。

### 反过拟合自查（预注册项）

- `tests/test_query_interpretation.py`（29 个测试）里 **17 条数据集之外**的同类问法：
  第三人称 5、未登记动词 6、省略式 6（预注册要求各类 ≥3）；另有 5 条「有问必答不了」
  与 3 条分类问句。
- 该文件自己断言这些问法**不在** `evals/memory_retrieval_open_cn_v1.json` 里，
  并用 `len(payload["cases"]) == len(dataset_queries) == 36` 同时证明没有重复问句被
  折叠掉。held-out 若其实在数据集里就什么都证明不了，所以这条自查是其余断言有意义的
  前提。
- 仓库外复核：`%TEMP%\sora-probe\antioverfit2.py` 30 条 / 4 类，`TOTAL 30 MISMATCH 0`。

### 变异测试：12/12 被检出，0 存活

`%TEMP%\sora-probe\mutations.py`（字节级备份/还原，还原后断言相等）+
`mutation_m12.py`：

| # | 变异 | 结果 |
|---|---|---|
| M1 | 残字退回按删除顺序相减 | CAUGHT（2 failed） |
| M2 | likes 去掉 `喜爱` | CAUGHT（6） |
| M3 | 去掉「焦点只剩虚词」回退 | CAUGHT（3） |
| M4 | 去掉 `那个人` 虚词 | CAUGHT（2） |
| M5 | 去掉 `平日` 虚词 | CAUGHT（3） |
| M6 | 去掉裸 `点` 虚词 | CAUGHT（2） |
| M7 | 默认注册表摘掉 `SafetyGateInterpreter` | CAUGHT（1） |
| M8 | 去掉解释器归属校验 | CAUGHT（1） |
| M9 | `register()` 返回 self | CAUGHT（2） |
| M10 | `select()` 容忍未知名 | CAUGHT（1） |
| M11 | dislikes 去掉 `不喜爱` | CAUGHT（3） |
| M12 | `facts_for_query` 去掉本地安全判定 | CAUGHT（1） |

M7 与 M12 各只打中一个测试，这正是纵深防御该有的样子：注册表里的门与函数本地的门
互为备份，任一个被摘掉都仍有测试变红。

### 性能：+1.0 SQL/轮，已归因（预注册条款未满足，据此修订）

预注册条款写的是「`stmt_attribution.py` 的 SQL/轮**不得**因新增解释器上升」。
实测 **67.3 → 68.3 条/轮**，C1 **15.0 → 16.0**，唯一变化的 owner 是
`_retrieve_assertions_with_prefetch_policy` **4.0 → 5.0**；C2 16.2 / C3 10.0 /
C4 3.0 / C5 3.0 / M1 20.1 与 top-5 顺序一字未动。**条款字面上没满足，不粉饰。**

归因用测量而不是减法（AGENTS.md 禁止「总量 − 名义值」推算）。
该函数的语句数 = 1 条 revision 锁 UPDATE + 每条已建路由 1 条 SELECT + 1 条 trace INSERT，
所以 owner 从 4.0 到 5.0 只能是**多建了一条路由**。探针
（`%TEMP%\sora-probe\route_probe.py`）记下场景回合的真实解析：

```text
predicate='sensitive_to' predicate_only=False subject='user' anchor='噪音比较'
```

`user_predicate` 路由的条件是 `parsed.predicate_only or (parsed.subject is not None
and parsed.predicate is not None)`，此前不成立、现在成立。

反证（`%TEMP%\sora-probe\stmt_no_predicate.py`，单旋钮：只让含
「我对噪音比较敏感」的那一句不产出读数，其余一律不动，跑真实
`stmt_attribution.py --turns 10`）：

| 模式 | total | 条/轮 | C1 | retrieval owner |
|---|---|---|---|---|
| off（现状） | 683 | 68.3 | 16.0 | 5.0 |
| on（该句不产出读数） | **673** | **67.3** | **15.0** | **4.0** |

on 模式**逐位复现**了文档记录的基线，其它分量与 top-5 完全不变，所以这 +1.0 就是
这一条路由，不是解释器的开销（解释全在内存中）。

这条路由不是新代码，计划也早有断言：`explain_hotpaths.py` 的
`retrieval.predicate.active.salience_aware` / `.neutral` /
`.historical_tombstone_safety` 三条都是
`SEARCH a USING INDEX idx_assertions_active (subject=? AND predicate=? AND status=?)`，
`LIMIT 64`，本轮复跑 `HOTPATH_PLAN_OK`。

**条款据此修订**（原条款的前提「解释不读库」成立，但它没料到「解释成功会让既有路由
变得可用」）：

> 性能：解释层自身不得增加 SQL（`stmt_attribution.py` 里解释相关 owner 的语句数不变）。
> 解释成功而**新启用的既有路由**允许上升，但必须满足三条：(a) 用单旋钮反证归因到具体
> 路由，(b) 该路由在 `explain_hotpaths.py` 里有 `USING INDEX` 计划断言，
> (c) 上升幅度写进本文。本片：+1.0 条/轮 = `user_predicate`，
> `idx_assertions_active`，`LIMIT 64`。

按用户口径这属于「预算可以，前提是保证体验感」：每轮多一条有界索引 SELECT，
换来 36/36 与 Provider 请求上界 2 → 1（**触网**开销是下降的）。

### 未做项与已知粗糙

- **未做**：解释器名/放弃原因写进 retrieval trace（设计第 2 条后半）。当前 trace 只有
  `filter_reason`，看不出是哪一层拒的。要做需先定 content-free 口径（只记解释器名与
  桶，不记原句），别把用户原句多写一份进库。
- **已知粗糙（故意不固定成「正确」）**：`她住哪个小区` 会解析成 `lives_in`，而库里只有
  城市级事实，于是用城市答小区。该问法**没有**写进 `tests/`，避免把一次粗粒度匹配
  固化成契约。要修需要 object scope 的层级概念（小区 ⊂ 城市），不是加词能解决的。
- **已知粗糙（同族里差一个疑问词就翻转）**：`OPEN-P04` 的 `她喜欢什么颜色` 走的是
  `legacy_pattern`（显式宾语 → `(likes, color)`），而把它砍掉一个疑问词变成
  `她喜欢颜色` 之后走的是 `focus_category`/`predicate_lexicon`，词表层读到的是
  `喜欢`（scope `None`）与 `颜色`（scope `color`）**覆盖度打平**，按上一条的规则拒读
  → 空召回。也就是说这个 case 的正确性依赖解释链里**靠前的一层**先命中，
  不是词表自己能扛的。同族形式 `她喜欢颜色`/`她偏爱颜色`/`喜欢颜色吗` 都由
  `tests/test_query_interpretation.py::test_equal_coverage_across_object_scopes_refuses`
  固定成「拒读」而不是「答对」——记的是当前形状，不是承诺。要真修得给 object scope
  加层级（颜色 ⊂ 偏好），与上一条是同一个修法。
  **这一族还会计费**：`query_needs_semantic_rewrite` 对 `她喜欢颜色` /
  `她偏爱颜色` / `喜欢颜色吗` 都是 `True`，所以在配了 Provider 的机器上，
  「拒读 → 空召回」这条路是**先发一次 embedding 请求、再拿不到可用解释**。
  离线默认（`provider='disabled'`）不发请求，所以本轮所有数字都不含这笔开销；
  但真实部署下这是「花了钱还是空手回来」，不是免费的弃答。
- `她穿多大码` 被 `_UNRECORDED_EMBED` 的年龄模式误判成「未记录属性」，因此不进
  semantic rewrite；结果仍是选空，属良性误分类，未修。
- **反过拟合自查只做到「整句精确串不重合」**：`test_held_out_forms_are_absent_from_the_dataset`
  比的是 `query` 字符串集合，所以 `她对什么比较敏感`（held-out）与 OPEN-S01
  `我对什么比较敏感`、`她喜欢哪个季节`（held-out）与 OPEN-P05 `她最喜欢哪个季节`
  这种**一字之差**的对照它查不出来。这两组仍然属于同一类问法，用它们做留出集
  只能证明「没有把原句抄进测试」，不能证明「没有过拟合到这个句式」。
  要更强的自查得按 (subject, predicate, object_scope) 三元组去重，未做。
- `retrieval.py:_explicit_object_frame` 用 `match.group(0).replace(raw, "", 1)`
  取宾语的上下文帧——它剥掉的是 `raw` 的**第一次出现**，不保证就是宾语槽那一次。
  当前词表下没有反例（`raw` 是显式宾语，帧是它前面的定语），未修，记为已知粗糙。
- `retrieval.py` **不是**只剩词表、路由与排序：`LegacyPatternInterpreter`（约 90 行）、
  `_EXPLICIT_OBJECT_ALT`、`_explicit_object_frame`、`_interpretation_focus` 都还在那里。
  它们没搬进 `interpretation.py` 是因为 `legacy_pattern` 要读 `_UNRECORDED_EMBED` 等
  词表常量，搬过去会把词表劈成两半。本文别处说「只保留词表、路由与排序」是**说过头了**。
- 覆盖度**打平**一律拒读（`她平日不喜爱喝什么`：`不喜爱` 与 `喜爱`+`爱喝`+`喝`
  各解释 3 个字符）。这是刻意的：极性猜错就是错答，比拒答贵。
- `人家平时怎么叫她`、`她以前别人怎么叫` 仍打不过离线注册表，仍走 prototype 余弦
  （Provider 路径），已由 `tests/test_episode_shared_history.py` 固定。
- 未做：干净 Windows 机、代码签名、真实 Provider 的 36/36 复跑、`perf_all.py` 全量。

### 下一片候选

1. `validate_refs` 跨 owner 合并（3.0 条/轮，仍是最大单点）。刻意排在解释层之后，
   避免同一片同时动召回语义与提交契约。
2. trace 里补解释器归属（上面「未做项」第 1 条）。
3. object scope 的层级化（修 `她住哪个小区` 这类粗粒度匹配）。

（2026-10-10 收口注：候选 1、3 已按波次一执行——S-B `validate_refs` 事务内
成员级合并 **3.0→2.0 条/轮**、基线 819→809（`f9c1c0c`）；S-C object scope
层级化 + E4 三元组近重复自查（`f5d9808`）。详见两份设计文档 [S5] 与路线图
§11.4 的 2026-10-10 增量。候选 2（trace 解释器归属）未做，归 backlog 管理。
另：上文「覆盖度打平一律拒读」自 2026-10-10 起有一条**窄化**——同谓词、恰一个
带 object_scope 的读数、且该 scope 的 declared query markers 显式命中问句时，
由该读数破平（「她喜欢颜色」不再拒读）；跨谓词打平（含极性打平，如
`她平日不喜爱喝什么` 的 dislikes/likes 对撞）与一切无显式标记的打平**维持
拒读**，「极性猜错比拒答贵」的原则未变。见
`object-scope-hierarchy-design-20261009.md`。）

### Verification（本轮）

```powershell
cd core
uv run ruff check src ../tests scripts ../scripts
uv run pytest -q
uv run pytest -c pyproject.toml ../tests/test_query_interpretation.py -q
uv run pytest -c pyproject.toml ../tests/test_memory_retrieval.py `
  ../tests/test_episode_shared_history.py ../tests/test_open_retrieval_provider.py `
  ../tests/test_evaluation.py ../tests/test_query_interpretation.py -q
uv run python scripts/eval_all.py --json-out dist/eval-report-20260928.json
uv run python scripts/eval_open_memory_quality.py
uv run python scripts/stmt_attribution.py --turns 10
uv run python scripts/explain_hotpaths.py
uv run python scripts/doc_claims.py
uv run python scripts/perf_all.py --quick --json-out dist/perf-suite-20260928.json
```

- Ruff：`All checks passed!`（含 `scripts/`）。
- 全量 pytest：**965 passed**（7:18，2 个上游弃用警告）。
  **注意**：从 `core/` 外用显式路径跑 pytest 会丢 `asyncio_mode = "auto"`
  （rootdir 落到仓库根），所有 async 测试会以「async def functions are not natively
  supported」假失败——必须带 `-c pyproject.toml` 且 cwd 在 `core/`。
- `test_query_interpretation.py`：**29 passed**（1.01s）。
- 定向四文件 + 上述：**202 passed**（1:44）。
- `eval_all.py`：`EVAL_ALL_OK`，16 total / **12 PASS / 0 failed / 4 Provider-SKIP /
  0 DIAGNOSTIC**，261 cases passed / 0 failed；JSON 存
  `core/dist/eval-report-20260928.json`，与
  `core/dist/eval-report-baseline-20260927.json` 逐 evaluation 对比只有两处变化
  （`c1-open-memory-retrieval-quality` DIAGNOSTIC→PASS、14/22→36/0；
  `c1-memory-retrieval-contract` 105→106）。
- `eval_open_memory_quality.py`：exit 0，`OPEN_RETRIEVAL_OK`，36 cases / 36 passed /
  0 failed，acceptance 六项全 true，`failed_case_ids=[]`，`provider='disabled'`，
  `retrieval_profile='offline-lexical'`。
- `stmt_attribution.py --turns 10`：`STMT_ATTRIBUTION_OK`，68.3 条/轮，
  `coverage_rate=1.0`；反证两次运行分别得 68.3 与 67.3（见上表）。
- `explain_hotpaths.py`：`HOTPATH_PLAN_OK`。
- `doc_claims.py`：`DOC_CLAIMS_OK`（33 个脚本引用、32 个测试文件引用全部仍存在）。
- 变异：12/12 CAUGHT，0 SURVIVED；每次还原后断言源文件字节相等。
- 探针全部在仓库外（`%TEMP%\sora-probe\`）：`route_probe.py`/`route-probe.txt`、
  `stmt_no_predicate.py`/`stmt-cf-{off,on}.json`、`seed_before_after.py`/
  `seed-before-after.txt`、`mutations.py`/`mutations.txt`、`mutation_m12.py`、
  `antioverfit2.py`/`antioverfit2.txt`、`hashseed.py`。探针输出一律写 UTF-8 文件再回读：
  Windows 控制台代码页是 cp936，中文直接 print 会花。
- `perf_all.py --quick`：`PERF_ALL_OK`，selected 18 / **passed 8** / failed 0 /
  skipped 10 / **gating_failures 0**（JSON `core/dist/perf-suite-20260928.json`）。
  过的 8 步是 `lint_scripts`、`doc_claims`、`watchdog_check`、`protocol_drift`、
  `explain_hotpaths`、`perf_hotpath_ab`、`stmt_attribution`、`prompt_assembly`；
  `--quick` 按 profile 跳过 10 步（shell-build / shell-e2e / frozen-smoke /
  turn-baseline / first-token / cancel-latency / turn-cost / db-growth / startup /
  session-stability），**跳过的没有跑，不是通过**。全量 `perf_all.py`、`pnpm build`
  与 e2e 本轮未跑（本片不动 `shell/` 与协议）。
- `tool_reliability.py`：本轮**刻意未跑**。它的触发条件是「改了测量脚本」，
  本片只改 `core/src` 与 `tests/`，没有动任何 `scripts/`；`lint_scripts.py`
  与 `doc_claims.py` 都在上面的 8/8 里过。不把它记成 PASS。
- 本轮**未**触网、未配置任何 Provider（`eval_open_memory_quality.py` 报
  `provider='disabled'`）。

### 本轮踩到的两个工具坑（记下来别再踩）

1. **Windows 上 `Path.write_text()` 会把整个文件转成 CRLF。** 默认 `newline=None`
   在 Windows 上把 `\n` 写成 `\r\n`；本仓库是 LF（HEAD 与 index blob 的 CRLF 数都是 0，
   没有 `.gitattributes`，`core.autocrlf=false`）。用 heredoc 重写
   `retrieval.py` 一次就产出 1657 插入 / 1472 删除的假 diff，
   实际改动只有 238 / 53。要做行级修改就用 `read_bytes`/`write_bytes`，
   或直接用编辑工具；`git diff --stat` 突然接近整文件就是踩了这个。
2. **编辑工具写不出单反斜杠的 `\uXXXX`。** 想写 `r"[\u4e00-\u9fff]"` 时它先给出字面
   汉字，「修好」后给出 `r"[\\u4e00-\\u9fff]"`（`cat -A` 可证），是个坏字符类。
   最后用 Python heredoc 按行号重写、以 `chr(92)` 拼反斜杠才成功。

## 追加切片：解释层覆盖度打平 + 认知提交栅栏合并（2026-09-28 第二轮）

独立评审对上一片给出 **DO NOT SHIP** 与 8 条意见。这一节记两件事：评审揪出的
**一个真 bug** 与它的修法，以及顺着性能轴做的**一次 SQL 合并**。评审其余意见的
处置写在下面「评审意见处置」。

### Bug：两个 prototype 声明同一个 predicate 时，覆盖度打平是隐形的

`_match_predicates` 的命中表原来**只按 predicate 做键**，写入条件是严格大于：

```python
current = hits.get(prototype.predicate)
if current is None or len(own) > current.covered:   # 严格 >
    hits[prototype.predicate] = _TermMatch(...)
```

`PREDICATE_PROTOTYPES` 有 11 条，其中 predicate 重复的有两组（探针实测
`{'name': 2, 'likes': 2}`）：`likes` 由「普通偏好」（`object_scope=None`）与
「颜色偏好」（`object_scope='color'`）各声明一次。`喜欢` 与 `颜色` 各覆盖 2 个字符，
所以 `她喜欢颜色` 是**真打平**——但因为键相同、条件又是严格大于，后声明者被丢弃，
`_unique` 只看到一个条目，于是**当成唯一命中放行**。

后果（探针 `dup-proto.txt`，修前）：

```text
facts_for_query('她喜欢颜色', [likes-coffee, likes-red]) == ['coffee', 'red']
```

一个颜色问句被两条偏好事实同时填满，**直接违反 `retrieval.py` 里 `facts_for_query`
自己的 docstring**（「颜色或称呼类问句不能被邻近的 like / name 填上」），
也比本片之前的行为更差（此前返回 `[]`）。

而且**胜出者取决于 `PREDICATE_PROTOTYPES` 的声明顺序**：调换两条 `likes` 的先后，
答案就从 `['coffee','red']` 变成另一个集合。上一片那个「顺序无关」测试只排列了
**同一个 prototype 内部**的声明词，没有排列 prototype 之间——它的 docstring 因此
说过头了，本轮已把措辞收窄成「*term* 顺序无关」，并另写一条真正排列 prototype 的测试。

#### 修法与被否掉的修法

**先量爆炸半径**（探针 `rekey-impact.txt`）：今天受影响的 dataset 问句只有
**1 条**（`她喜欢什么颜色`），而且端到端被掩盖——解释链里 `legacy_pattern` 排在
`focus_category` 前面，它对显式宾语直接读出 `(likes, color)`，词表层根本没被问到。
所以这不是「36/36 里藏着一个错答」，而是**词表层的契约与它自己声明的不变量不符**，
一旦有人调解释链顺序或加一条 prototype 就会浮出来。

**被否掉的修法**：按 `prototype.id` 做键（评审建议的第一种）。实测（变异 M14）它把
**每个称呼问句都变成 2 路打平**——`name-now` 与 `name-earliest` 是同一个 predicate
的两条 prototype，只差时间维度，而这一层**不携带时间**。M14 直接打挂了 3 条既有留出
测试（`这位叫什么来着`、`那个人叫什么来着` 等）。也就是说「同 predicate 必打平」是错的。

**采用的修法**：键改成 `(predicate, object_scope)` 整个读数。

```python
key = (prototype.predicate, prototype.object_scope)
```

- **一致的 prototype 继续合并**：`name-now` 与 `name-earliest` 的读数完全相同
  （`('name', None)`），仍是一条命中，称呼问句照旧解析。
- **不一致的成为真打平**：`('likes', None)` 与 `('likes', 'color')` 是两个键、
  覆盖度相同，`_unique` 现在看得见这个 tie 并**拒读**。

`_unique` 的函数体本轮**没有**改动——但这一句要说清证据强度：该文件不在 HEAD 里，
`git diff` 拿不到基线，所以「一行没改」是本轮工作的记忆而非可复核的 diff。评审改为
直接核对当前函数体是否符合文档描述的规则（`max(covered)` → 取等长的 tied →
`len(tied) != 1` 就返回 `None`），结论是符合。

消费方是**两个类、三个调用点**（此前写成「三个消费方」并列入
`EllipticalObjectInterpreter` 是错的，它根本不调用 `_match_predicates`）：
`FocusCategoryInterpreter`（`interpretation.py:437`、`:452`）与
`PredicateLexiconInterpreter`（`:480`）。三者都只读 `match.predicate` /
`match.object_scope`，本轮未改。

#### 结果

- `eval_open_memory_quality.py`：**36/36**，`false_answer_rate=0.0`，`abstain_cases=10`，
  acceptance 六项全 true，`OPEN_RETRIEVAL_OK`，`provider='disabled'`。**没有为了修这个
  bug 掉任何一个 case**——被掩盖的那条由 `legacy_pattern` 继续答对。
- `stmt_attribution.py --turns 10`：**66.3 条/轮不变**。改键是纯内存操作，
  **零新增 SQL**（这一点是量出来的，不是推出来的）。

### 性能：认知提交栅栏两次写同一行，合并成一次

`stmt_attribution.py` 的 owner 表里 `commit_many` 是 6.0 条/轮。探针
（`sql-owners.txt`）把它分成 **3 条语句 × 2 次调用**，其中两条写的是**同一个
`cognitive_state` 行、在同一个事务里**：

```sql
-- (1) 纯当写锁栅栏用，不改任何值
UPDATE cognitive_state SET revision = revision WHERE id = 1 RETURNING revision;
-- (2) 真正写入
UPDATE cognitive_state SET revision = :revision, updated_at = :ts WHERE id = 1;
```

合并成一条：

```sql
UPDATE cognitive_state SET revision = revision + 1, updated_at = :ts
WHERE id = 1 RETURNING revision;
```

`RETURNING` 拿到的是**自增后**的值，所以事务前的旧值由 `new_revision - 1` 反推，
CAS 判定与冲突文案的语义逐字不变。

改之前把三处语义风险想清楚了：

1. **自增现在发生在 `expected_revision` 检查之前。** 安全：`commit_many` 整体在
   `async with self._engine.begin()` 里，抛异常即回滚；而且检查仍在**任何 `apply`
   回调之前**，所以「回滚撤不掉的事」一件都还没发生。新增测试
   `test_stale_revision_never_runs_the_owner_callback` 固定的就是这个顺序：
   先把库推到 `stale + 1`，再用 `expected_revision=stale` 提交，断言
   (a) `apply` **一次都没跑**（`ran == []`）、(b) 回滚后重读库仍是 `stale + 1`
   ——即栅栏那次自增**没有**留下痕迹。
   回滚能保证库干净，但保证不了「回调已经做过的库外事」，所以要固定的是顺序而不是回滚。
2. **`updated_at` 现在盖在拿锁那一刻，而不是 apply 之后。** 核对过
   `core/src` 全树**没有任何地方读 `cognitive_state.updated_at`**（只有
   `tests/test_perf_hotpaths.py:429` 读 `revision`）。仍然补了一条 SQL 形状断言
   `"UPDATED_AT" in writes[0]`，防止这一列静默冻结在种子值——**不写时间戳比较断言**，
   按 AGENTS.md「不给性能测试写绝对毫秒断言」的口径。
3. **`row is None` 是不可能的。** 迁移 `db.py:_apply_0021_cognitive_commit` 无条件
   给 `id=1` 播了种子（`ON CONFLICT(id) DO NOTHING`）。原来的 `int(row[0]) if row else 0`
   兜底一旦触发就会算出**错的** revision，所以直接删掉而不是保留错误语义。

这一段的**适用范围要说清楚**（独立评审的两条 NIT，都成立）：

- **CAS 路径目前没有生产调用方。** `runs.py` 的三处 `commit_many`/`commit`
  （:1448、:1506、:2007）都不传 `expected_revision`，全树也没有任何地方 catch
  `CommitConflictError`；`grep -rn expected_revision core` 只命中 `commit.py` 自己。
  所以上面固定的是**栅栏本身的语义**（顺序、回滚、文案），不是一个已经在线上
  发生过的竞态被关掉了。等第一个真实调用方接上时，这里的顺序保证才产生外部价值。
- **`int(row[0])` 在种子行被删时抛的是裸 `TypeError`。** 评审用探针
  （`DELETE FROM cognitive_state` 后 `commit()`）证实：抛
  `TypeError: 'NoneType' object is not subscriptable`，revision 停在 0。
  fail-loud **优于**被删掉的 `if row else 0`（那会在没有计数器的情况下按
  revision 1 写 trace，并让每次 CAS 都通过），但报错信息不透明，而且此时
  `current_revision()` / `snapshot()` 仍返回 0——写路径和读路径对这个状态的
  说法不一致。记为已知粗糙，不在本轮改：这不是可达的生产状态，而给它加一层
  友好报错等于为不会发生的情况加处理。

结果：AI 回合 SQL **68.3 → 66.3 条/轮**，`commit_many` **6.0 → 4.0**，
分量 **C2 16.2 → 14.2**；`explain_hotpaths.py` 复跑 `HOTPATH_PLAN_OK`。
`validate_refs` 已有的去重（按 `tuple(refs)` 跳过同批内重复校验）没有动。

### 变异测试：6/6 被检出，0 存活（含两处「只有一条守卫」）

`%TEMP%\sora-probe\mutations_round2.py`，每次变异后跑相关测试、再断言源文件按字节还原。

| # | 变异 | 结果 | 谁抓住的 |
|---|---|---|---|
| M13 | 键退回「只按 predicate」 | CAUGHT | **只有本轮两条新测试**（2 failed / 30 passed） |
| M14 | 键改成 `prototype.id` | CAUGHT | 3 条既有留出测试（称呼问句） |
| M15 | 栅栏退回两条语句 | CAUGHT | `test_commit_many_writes_cognitive_state_exactly_once` |
| M16 | 冲突文案 off-by-one | CAUGHT | **仅 1 条守卫**（本轮新增） |
| M17 | `apply` 在 CAS 检查之前跑 | CAUGHT | `test_stale_revision_never_runs_the_owner_callback` |
| M18 | 栅栏不再写 `updated_at` | CAUGHT | **仅 1 条守卫**（本轮新增，SQL 形状断言） |

M13 那一行是本轮最该记住的：**972 条测试里没有任何一条能看见这个 bug**，
抓住它的是本轮新写的两条。这正是「全绿不等于对」的具体案例。

M16/M18 各只有一条守卫，说明这两个属性此前**完全没有被固定过**——不是本轮把网织密了，
是本来就没有网。

### 评审意见处置（8 条）

| # | 级别 | 处置 |
|---|---|---|
| 1 | BLOCKER | **已修**（本节上文）。评审建议的「按 prototype id」经实测被否，改按 `(predicate, object_scope)`。 |
| 2 | SHOULD-FIX | **已记**：`她喜欢颜色` 同族加进「已知粗糙」，并写明 `OPEN-P04` 的正确性依赖 `legacy_pattern` 先命中。 |
| 3 | SHOULD-FIX | **已改**：两处文档的 Provider 前值从 `32 / 50 / (32, 18)` 更正为 **`24 / 42 / (32, 10)`**，`prototype text 18 → 18` 补上。前值取 `git show :tests/test_open_retrieval_provider.py`，后值取工作树实测。 |
| 4 | NIT | **已改**：「只有一处调用方」更正为「只有一处**运行时**路径」，并点名 `core/scripts/eval_embedding_chinese.py:474`（传 `proto.canonical_query`，非用户原句，仅 Provider 评测脚本）。 |
| 5 | NIT | **已记**：反过拟合自查是**整句精确串**比对，`她对什么比较敏感` / `她喜欢哪个季节` 与 dataset 只差一个字这件事它查不出来。写进「已知粗糙」。 |
| 6 | NIT | **已改**：两处「`retrieval.py` 只保留词表、路由与排序」更正为「还留着 `LegacyPatternInterpreter`（约 90 行）+ `_EXPLICIT_OBJECT_ALT` / `_explicit_object_frame` / `_interpretation_focus`」，并写明没搬的原因。 |
| 7 | NIT | **已记不修**：`_explicit_object_frame` 的 `replace(raw, "", 1)` 剥的是 `raw` 第一次出现、不保证是宾语槽；当前词表下无反例，记进「已知粗糙」。 |
| 8 | PRAISE | 无需处置。评审自述「未独立验证」的四项（67.3→68.3 归因、16 seed 测量、12/12 变异、965 全量）本轮已重跑其中两项，见下。 |

### Verification（本轮）

```powershell
cd core
uv run ruff check src ../tests scripts ../scripts
uv run pytest -c pyproject.toml ../tests/test_query_interpretation.py -q
uv run pytest -c pyproject.toml ../tests/test_cognitive_commit.py -q
uv run pytest -q
uv run python scripts/stmt_attribution.py --turns 10
uv run python scripts/explain_hotpaths.py
uv run python scripts/doc_claims.py
uv run python scripts/eval_open_memory_quality.py
uv run python scripts/perf_all.py --quick --json-out dist/perf-suite-20260928b.json
uv run python scripts/eval_all.py --json-out dist/eval-report-20260928b.json
```

- 全量 pytest：**972 passed**（418.23s，exit 0，2 个上游弃用警告）；
  `--collect-only` 同样收集 **972** 条，收/跑一致。
  与上一片记的 965 相差 **7**：可归因的 **6** 条是本轮新增
  （`test_query_interpretation.py` **29 → 32**、`test_cognitive_commit.py`
  **10 → 13**，后者用 `git show :tests/test_cognitive_commit.py` 数 `def test_` 核过）。
  **剩下 1 条我没有逐文件追到来源，因此不把「+7 全部来自本轮」写成结论。**
- `test_query_interpretation.py`：**32 passed**。`test_cognitive_commit.py`：**13 passed**。
- Ruff（含 `scripts/`）：`All checks passed!`。
- `stmt_attribution.py --turns 10`：`STMT_ATTRIBUTION_OK`，**66.3 条/轮**，
  `coverage_rate=1.0`；`commit_many` owner **4.0**（改前 6.0）。
- `explain_hotpaths.py`：`HOTPATH_PLAN_OK`。`doc_claims.py`：`DOC_CLAIMS_OK`。
- `eval_open_memory_quality.py`：`OPEN_RETRIEVAL_OK`，36/36，`false_answer_rate=0.0`，
  `abstain_cases=10`，`provider='disabled'`。
- `eval_all.py`（**改完源码后重跑**，上一片的读数是改前采的）：`EVAL_ALL_OK`，
  16 total / **12 PASS / 0 failed / 4 Provider-SKIP / 0 DIAGNOSTIC**，
  **264 cases passed / 0 failed / 4 skipped**（JSON `core/dist/eval-report-20260928b.json`）。
  与改前的 `eval-report-20260928.json` 逐 evaluation 对比**只有一处变化**：
  `c2-offline-contracts` **19 → 22**，正好是 `test_cognitive_commit.py` 新增的 3 条。
  `c1-open-memory-retrieval-quality` 保持 **36**、`c1-memory-retrieval-contract` 保持
  **106**（新增的解释层测试不在该契约的文件清单里），其余 13 个 evaluation 逐位未动。
- `perf_all.py --quick`（**同样重跑**）：`PERF_ALL_OK`，selected 18 / **passed 8** /
  failed 0 / skipped 10 / **gating_failures 0**（JSON `core/dist/perf-suite-20260928b.json`）。
  过的 8 步与上一片同一组：`lint-scripts`、`doc-claims`、`watchdog`、`protocol-drift`、
  `hotpath-plans`、`hotpath-ab`、`sql-attribution`、`prompt-assembly`；
  跳过的 10 步（shell-build / shell-e2e / frozen-smoke / turn-baseline / first-token /
  cancel-latency / turn-cost / db-growth / startup / session-stability）**没有跑，不是通过**。
  本片不动 `shell/` 与协议，全量 `perf_all.py`、`pnpm build`、e2e 仍未跑。
- 变异：**6/6 CAUGHT，0 SURVIVED**，每次还原后断言源文件字节相等。
  探针输出一律写 UTF-8 文件再回读（控制台 cp936 会把中文打花）。
  注意：`interpretation.py` 与 `test_query_interpretation.py` 在 git 里是**未跟踪**（`??`），
  `git diff` 无法用来验证变异还原，**只有变异脚本自己的字节相等断言能证**。
- 探针（全部在仓库外 `%TEMP%\sora-probe\`）：`dup_proto.py`/`dup-proto.txt`、
  `rekey_impact.py`/`rekey-impact.txt`、`sql_owners.py`/`sql-owners.{txt,json,log}`、
  `mutations_round2.py`/`mutations-round2{,-full}.txt`/`mutation-attribution.txt`、
  `stmt-fence.txt`、`stmt-round2.txt`、`eval-after-rekey.txt`、
  `pytest-full-round2.log`。
- 本轮**未**触网、未配置任何 Provider。干净 Windows 机、代码签名、真实 Provider 复跑
  仍然**未做**。

#### 探针自身踩到的一个坑（值得单独记）

`rekey_impact.py` 第一版把「改成新键之后的读数」算错了：它复现 `residual` 时漏了
`_cjk(strip_function_words(...))` 这一步，于是每个「提议读数」都返回 `None`，
脚本据此报告「16 条 dataset 问句会变」。**真实答案是 1 条。**
发现方式是提议结果与已知正确行为矛盾（`她养了什么宠物` 被算成 `None`）。
教训：探针在仓库外重建被测逻辑时，**重建的那部分本身也要有一个已知正确的对照**，
否则探针的 bug 会伪装成被测代码的 bug。

### 第二轮独立评审：SHIP，8 条意见的处置

评审自己把全部 headline 数字在**当前树**上重跑了一遍（`972 passed / 500.54s`、
Ruff、`doc_claims`、`explain_hotpaths`、`stmt_attribution` 66.3、
`eval_open_memory_quality` 36/36、`perf_all --quick`、`eval_all` 12 PASS / 264 cases），
并**自己施加 M13 跑了全量**（`2 failed, 970 passed in 471.28s`，失败的正是那两条新测试），
独立证实了「972 条里没有别的测试能看见这个 bug」。判定 **SHIP**。

| # | 级别 | 处置 |
|---|---|---|
| 1 | SHOULD-FIX | **已闭合，但闭合方式不是评审预期的**：它指出 `salience.py`（mtime 01:57，`+88/-27`）晚于本轮所有验证产物、且 `grep -rl` 在 `tests/*.py` 里找不到任何新 cue 字符串（`重中之重`/`马虎不得`/`红线`/`禁区`/`别往心里去`/`看重`/`随便啦`/`牢记`）——「一个记忆重要度的行为变更，零测试覆盖、零切片文档」。这条完全成立。它现在有了 `tests/test_salience_cues.py`（71 passed + 1 strict xfail，7/7 变异被检出）与 `memory-salience-ranking-20260923.md` 的独立小节。**教训是流程性的**：改行为的源码必须和它的守卫、它的文档在**同一轮**里落地，否则独立评审看到的就是一个无声的行为变更。 |
| 2 | SHOULD-FIX | **已修**：`test_query_interpretation.py` 此前不在任何 `EvaluationSpec` 里，所以 M13 这个 bug 类对 `eval_all.py` 是隐形的。已把它连同 `test_memory_encoding.py`、`test_salience_cues.py` 一起注册进 `c1-memory-retrieval-contract`。见下节。 |
| 3 | NIT | **已改文档**：CAS 路径**目前没有生产调用方**（`runs.py:1448/1506/2007` 都不传 `expected_revision`，全树无人 catch `CommitConflictError`）。原文读起来像「关掉了一个线上竞态」，现在明确写成「固定的是栅栏语义本身」。 |
| 4 | NIT | **已改文档**：`她喜欢颜色` 同族的 `query_needs_semantic_rewrite` 为 `True`，配了 Provider 时「拒读 → 空召回」是**先发一次 embedding 请求再空手回来**。离线默认不发，所以本轮数字不含这笔开销，但这条得写出来。 |
| 5 | NIT | **已记不修**：`commit.py:152` 的 `int(row[0])` 在种子行被删时抛裸 `TypeError`（评审用 `DELETE FROM cognitive_state` 探针证实），且此时 `current_revision()`/`snapshot()` 仍返回 0，写读两条路径说法不一致。fail-loud 优于被删掉的 `if row else 0`；不是可达的生产状态，加友好报错等于为不会发生的情况加处理。 |
| 6 | NIT | **已改**：`test_commit_many_writes_cognitive_state_exactly_once` 的 docstring 原说「固定写入次数而不是 SQL 文本」，却又断言三条 SQL 子串，自相矛盾。改成说清为什么**两者都要**：只数次数不够，`SELECT` 计数再写 Python 算好的 `SET revision = :new` 也是一条 UPDATE；`REVISION = REVISION + 1` 才是把自增固定在 SQL 里。断言未削弱（比较前已做空白归一，所以断的是 token 变化而不是缩进）。 |
| 7 | NIT | **已改**：「三个消费方（含 `EllipticalObjectInterpreter`）」是错的。实测 `_match_predicates` 只有**两个类、三个调用点**：`FocusCategoryInterpreter`（`interpretation.py:437`、`:452`）与 `PredicateLexiconInterpreter`（`:480`）；`EllipticalObjectInterpreter` 根本不调用它。同一处还把「`_unique` 函数体一行没改」降级为**不可复核的记忆**（该文件未跟踪，没有基线 diff），改记评审实际核过的事：当前函数体符合文档描述的规则。 |
| 8 | PRAISE | 无需处置。评审另外主动说明了两处它**无法验证**的：`965 → 972` 那 1 条测试的缺口（round-1 版本没有 git 对象、没有 `.mimosa` 快照、pytest 缓存已被它自己覆盖），以及「`_unique` 函数体一行没改」（同上，无基线）。它给出的是**假设**并标注未证实，没有当成结论——这正是本项目要的口径。 |

评审还独立量了一次改键的 blast radius，方法比本片的更硬：3094 条问句语料
（36 条 dataset + 3058 条合成）→ 词表层 **21** 处读数变化（全在 likes×color 家族，
`('likes', None)` → `None`）、端到端 **12** 处、dataset 问句在词表层 **1** 处
（`她喜欢什么颜色`）而端到端 **0** 处（被 `legacy_pattern` 掩盖，
`retrieval.py:589-597` 里它排在 `focus_category` 前面）——与本文档「1 条，端到端被掩盖」
的说法各自独立得到同一结果。

### 评测目录：守卫文件不在任何 spec 里，等于对门禁隐形

评审 SHOULD-FIX 2 指出的是一个**结构性**问题，不是漏了一个文件：
`test_query_interpretation.py` 不在任何 `EvaluationSpec` 的 `test_files` 里
（`grep -n test_query_interpretation core/src/sora/evaluation.py core/scripts/*.py` 为空），
而 M13 那个 bug 类**只有它能看见**。于是 `eval_all.py --component C1` 可以在
「解释层键被改坏」的情况下报绿。全量 `pytest -q` 会跑它，但 AGENTS.md 让日常跑的是
统一评测入口，而入口看不见它。

顺着同一把尺子量了一遍，发现不止一个：`test_memory_encoding.py`（断言抽取契约，
即 salience 的**集成**守卫）同样没被任何 spec 引用。

`c1-memory-retrieval-contract` 的 `test_files` 从 2 个扩到 5 个，version `1 → 2`：

| 文件 | 它是哪个 bug 类的唯一守卫 |
|---|---|
| `test_memory_retrieval.py` | 原有：FTS、来源、遗忘/墓碑、无证据拒答 |
| `test_candidate_scope.py` | 原有：候选池与 object scope |
| `test_memory_encoding.py` | 断言抽取（含 importance 绑定到正确事实） |
| `test_query_interpretation.py` | 解释层 prototype 键与覆盖度打平拒读（M13/M14） |
| `test_salience_cues.py` | 重要度 cue 表、极性对称、seam 活性 |

改前改后各跑一次 `eval_all.py`，逐 evaluation 对比**只有一个变化**：
`c1-memory-retrieval-contract` `('PASS', 106, 0, 0, v1)` →
`('PASS', 376, 0, 1, v2)`，其余 **15 个 evaluation 逐位未动**；
总 `cases_passed` **264 → 534**（+270）。

+270 与那 1 个 skipped 都对得上账：三个新文件单独跑是
**270 passed + 1 xfailed**（`106 + 270 = 376`），而那 1 个 xfailed
（`test_reported_speech_does_not_set_the_users_salience`，转述句已知缺口）
被评测 harness 计成 skipped。**没有无法解释的余数。**

代价：这一步给 C1 契约档增加了约 270 条离线用例，实测三文件合计 **1.03s**
（同进程内单次测量，仅作相对量级参考，按 AGENTS.md 不当作毫秒断言）。
本文档上面记的非回退下限 `c1-memory-retrieval-contract`(105→106) 因此**失效**：
文件清单变了，档位数字跟着变，这不是删测试。新下限是 **376**。


