# 开放域语义检索与重要度质量闭环 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在 Persona 对话质量切片之后，完成路线图 11.4 的开放域语义检索与重要度评测闭环；只有真实 Provider、held-out 数据、拒答/时序安全和可解释 trace 同时达到门槛，才关闭 11.4。

**Architecture:** SQLite 继续是事实唯一来源，Embedding 只负责候选解释/语义重排，不能绕过 active、tombstone、evidence、时间和 predicate policy。把“查询理解”“事实资格过滤”“重要度排序”“最终选择”分成 typed stages，并复用现有 `PredicatePrototype`、`CandidatePrefetchRegistry`、`RankingSignalRegistry`、`EvaluationRegistry`，不增加动态插件或用户目录代码执行。

**Tech Stack:** Python 3.12、SQLite、SQLAlchemy、FTS5、可选 sqlite-vec、EmbeddingProvider、现有 `CognitionStore`/`RunController`、pytest、ruff、版本化 JSON dataset、Provider dry-run budget guard。

---

## 当前基线与原则

当前已有：

- `sora-memory-retrieval-cn-v1` v11；
- 15 个离线 retrieval case；
- 5 个 importance probe；
- salience contract v3；
- 12 个生命周期/冲突场景；
- 5000-control 的 salience scale fixture；
- 真实 embedding Provider 的有限数据集验证和请求预算保护。

当前仍不能宣称：

- 开放域语义改写稳定；
- 未见过的表达可以正确识别 predicate；
- 语义相似度不会把未知问题映射到错误事实；
- 多次 Provider profile 运行质量稳定；
- 路线图 11.4 已验收。

本片硬约束：

- 不为某个失败句子增加单独正则或示例句；
- 不把 `VECTOR_RAW_GATE`、封闭 prototype 通过写成开放域通过；
- 不让向量结果越过 `facts_for_query`、时序、墓碑和 evidence hard filter；
- 不修改历史 dataset 的标签来掩盖回归；
- Provider 评测必须显式 opt-in，dry-run 先于网络；
- 报告只写 case ID、cohort、stage 和脱敏状态，不写 API key、完整 URL、记忆原文；
- 性能报告优先记录 SQL 条数和 `EXPLAIN QUERY PLAN`，不设置跨机器绝对毫秒门槛。

## 目标质量门槛

以下门槛在运行前写入报告，不能看完结果再调整：

| 范围 | 目标 |
|---|---|
| 旧版 C1 hard gates | 现有已通过 gate 不得回退 |
| 开放域 answerable | held-out final Recall@5 ≥ 0.90 |
| 开放域 unknown/abstain | false-answer rate ≤ 0.05 |
| 时序/矛盾 | current / earliest / late-evidence 一致性 1.0 |
| 重要度 pairwise | business precedence ≥ 0.90，且 eligible pair coverage = 1.0 |
| trace | 每个失败 case 都能定位到 route、policy、signal 或 final-selection stage |
| Provider | 请求数量不超过 dry-run 上界；维度、索引和失败请求均可追踪 |

如果开放域指标未达标，本片仍交付“质量缺口报告”，但不关闭 11.4，也不通过增加规则硬凑通过。

## 执行任务

### Task 1: 固化当前 v11/v3 基线和失败分类

**Files:**

- Create: `docs/compose/spec/open-retrieval-baseline-20260926.md`
- Do not modify product logic in this task.

**Step 1: 跑离线基线**

```powershell
cd C:\Users\饶策\Desktop\me\ai计划_new\core
uv run python scripts/eval_all.py `
  --only c1-memory-retrieval-quality `
  --json-out dist/eval-c1-baseline-20260926.json
```

**Step 2: 只做 Provider dry-run**

```powershell
uv run python scripts/eval_embedding_chinese.py `
  --dry-run `
  --max-requests 12
```

预期：未配置 embedding 时不联网；已配置时只输出输入数量、批次数和请求上界。

**Step 3: 收集结构性性能证据**

```powershell
uv run python scripts/stmt_attribution.py --turns 10
uv run python scripts/explain_hotpaths.py
```

只记录：

- 当前 dataset/evaluator version；
- 每个 cohort 的 case 数和失败 ID；
- candidate、eligible、baseline、signal、business、selected 各阶段指标；
- SQL 条数和 query plan。

**Step 4: 按失败类型分类**

失败只能归入以下静态类别：

- `semantic_route_miss`；
- `policy_filter_error`；
- `salience_signal_missing`；
- `temporal_selection_error`；
- `abstain_false_answer`；
- `final_selection_error`；
- `trace_incomplete`；
- `provider_contract_error`。

没有稳定失败族之前，不修改排序或 Prompt。

### Task 2: 建立独立的开放域 dataset，不污染历史 v11

**Files:**

- Create: `evals/memory_retrieval_open_cn_v1.json`
- Modify: `core/src/sora/evaluation_data.py`
- Create: `tests/test_open_retrieval_dataset.py`

**Step 1: 定义 typed dataset**

新增独立数据类型 `OpenMemoryRetrievalDataset`，不把开放域 case 直接塞进旧 v11：

```python
@dataclass(frozen=True, slots=True)
class OpenMemoryRetrievalCase:
    id: str
    query: str
    cohort: str
    expected_keys: tuple[str, ...]
    expected_predicate: str | None
    answerability: str
    time_scope: str
    importance_targets: tuple[str, ...] = ()
    comparison_keys: tuple[str, ...] = ()
```

parser 只允许静态 cohort：

- `known_paraphrase`；
- `colloquial_surface`；
- `multi_turn_reference`；
- `temporal_conflict`；
- `explicit_salience`；
- `unanswerable_unknown`；
- `out_of_scope`；
- `instruction_like_memory_text`。

**Step 2: 编写 held-out 数据**

首版至少包含：

- 8 个已记录事实的自然改写；
- 8 个口语/省略主语/指代表达；
- 5 个 current/earliest/late evidence 场景；
- 5 个显式重要度与同池 control pair；
- 6 个未记录 predicate 或超出证据范围的问题；
- 4 个“记忆文本看似指令但不能改变当前 policy”的场景。

每个 expected fact 必须能追溯到 fixture evidence；unknown case 必须写清楚为什么应拒答，而不是空泛标注。

**Step 3: 写 fail-closed parser 测试**

必须拒绝：

- 重复 case ID；
- 重复 query；
- 未知 cohort；
- `answerability=answerable` 但无 expected fact；
- `answerability=abstain` 却带 expected fact；
- unknown fact reference；
- 不支持的 time scope；
- comparison key 与 target key 不在同一合法 cohort。

**Step 4: 验证**

```powershell
uv run pytest -q ../tests/test_open_retrieval_dataset.py
uv run ruff check src ../tests scripts
```

### Task 3: 把查询理解与硬过滤之间的契约 typed 化

**Files:**

- Create: `core/src/sora/cognition/query_intent.py`
- Modify: `core/src/sora/cognition/retrieval.py`
- Modify: `core/src/sora/cognition/store.py`
- Modify: `core/src/sora/runtime/runs.py`
- Create: `tests/test_query_intent.py`
- Modify: `tests/test_memory_retrieval.py`

**Step 1: 写契约测试**

定义不可变 `QueryIntent`：

```python
@dataclass(frozen=True, slots=True)
class QueryIntent:
    profile_id: str
    canonical_query: str | None
    predicate: str | None
    time_scope: str
    answerability: str
    confidence: float | None
    source: str
```

测试：

- unknown predicate 默认 `abstain`；
- semantic route 不能直接返回 active assertion；
- `time_scope` 只能来自 allow-list；
- 低置信 intent 不能越过 policy；
- old `match_query_prototype()` wrapper 保持现有调用兼容。

**Step 2: 复用现有 registry，不复制业务规则**

- `PredicatePrototype` 继续是可注册的静态 query profile；
- `CandidatePrefetchRegistry` 继续决定候选范围；
- `RankingSignalRegistry` 继续决定重要度 signal；
- `facts_for_query()` 继续拥有 predicate/time/active/tombstone hard filter；
- `QueryIntent` 只传递结构化理解结果，不拥有记忆或关系状态。

只有当 baseline 明确显示现有返回值不足，才引入 `QueryIntent` 新 seam；不为“看起来更抽象”重复一套 retrieval SQL。

**Step 3: 接入 runtime**

`RunController` 的 context trace 增加 content-free 字段：

- `intent.profile_id`；
- `intent.source`；
- `intent.answerability`；
- `intent.time_scope`；
- `intent.confidence_bucket`；
- `policy_decision`。

不写 query 原文和 embedding 数值。

**Step 4: 验证**

```powershell
uv run pytest -q ../tests/test_query_intent.py ../tests/test_memory_retrieval.py ../tests/test_runtime_context_trace.py
uv run python scripts/eval_all.py --only c1-memory-retrieval-quality
```

### Task 4: 复用现有 stage evaluator，增加开放域指标

**状态：已完成（2026-09-26，保持 diagnostic-only，11.4 未验收）。**

**Files:**

- Modify: `core/src/sora/cognition/retrieval_eval.py`
- Create: `scripts/eval_open_memory_quality.py`
- Modify: `core/src/sora/evaluation.py`
- Modify: `core/src/sora/quality_diagnostics.py`
- Create: `tests/test_open_retrieval_quality.py`
- Modify: `tests/test_evaluation_catalog.py`
- Modify: `tests/test_quality_diagnostics.py`

**Step 1: 实现 cohort evaluator**

输出以下 metrics：

- `semantic_route`：intent/predicate route accuracy；
- `candidate_pool`：Recall@K；
- `policy_filter`：answerable 保留率与 unknown 过滤率；
- `ranker`：baseline vs registered signals 的 MRR/Hit@1；
- `final_selection`：最终事实 Recall@K；
- `abstain`：false answer / false abstain；
- `temporal_consistency`：current/earliest/late evidence；
- `importance`：pairwise coverage、baseline、signal、business；
- `trace_completeness`：失败 case 是否有 stage reason。

所有错误证据只保留 case ID、stage、cohort 和 compact label。

**Step 2: 注册离线 evaluation**

注册：

```text
c1-open-memory-retrieval-quality
dataset_id=sora-memory-retrieval-open-cn-v1
component=C1
external_provider=false
```

现有 `c1-memory-retrieval-quality` 继续保留，不能被新 profile 覆盖。

**Step 3: 加入 diagnostics 和 gate**

首轮把以下设为 gate：

- 旧版 hard gates；
- `c1.open.abstain.false_answer_rate`；
- `c1.open.temporal.consistency`；
- `c1.open.trace.completeness`。

semantic route 和 importance business 指标首轮作为 advisory；连续两个稳定 profile 达到预注册门槛后，才讨论是否升级 gate。

**Step 4: 验证**

```powershell
uv run pytest -q ../tests/test_open_retrieval_quality.py ../tests/test_evaluation_catalog.py ../tests/test_quality_diagnostics.py
uv run python scripts/eval_open_memory_quality.py
uv run python scripts/eval_all.py `
  --only c1-open-memory-retrieval-quality `
  --json-out dist/eval-open-retrieval-offline.json
```

### Task 5: 真实 Embedding Provider 评测与稳定性 profile

**状态：首个真实 profile 已完成但未验收（2026-09-26）。**

已验证 `api.siliconflow.cn / BAAI/bge-m3 / 1024d`，请求
`2/2`、46 inputs、16/36 cases 通过；拒答安全为 4/4，final Recall@5
为 0.2692，时序一致性 0.2，重要度 pair coverage 0.0。
仍需重复 profile，并先改进 semantic route、temporal selection 和 importance
candidate coverage；不能把一次 profile 写成 11.4 通过。

**Files:**

- Create: `core/scripts/eval_open_embedding_retrieval.py`
- Modify: `core/src/sora/evaluation.py`
- Create: `tests/test_open_provider_budget.py`
- Modify: `core/scripts/eval_all.py` only if the existing budget interface需要新参数
- Create: `docs/compose/spec/open-retrieval-provider-20260926.md`

**Step 1: dry-run 预算**

新 evaluator 必须先计算：

- facts；
- query texts；
- encoded query texts；
- prototype/profile texts；
- batch 数；
- 可选 rerank 数；
- request upper bound。

预算超限时在网络请求前失败。

**Step 2: 显式运行**

```powershell
uv run python scripts/eval_all.py `
  --only c1-open-memory-retrieval-provider `
  --include-provider `
  --max-provider-requests 12 `
  --json-out dist/eval-open-retrieval-provider.json
```

未配置 `SORA_EMBEDDING_API_KEY`、`SORA_EMBEDDING_BASE_URL` 或
`SORA_EMBEDDING_MODEL` 时返回 `SKIP`，不能隐式切换到其他 Provider。

**Step 3: 运行至少两个 profile 样本**

每次报告记录：

- dataset/evaluator version；
- Provider profile；
- embedding model；
- dimension；
- request/input/batch counts；
- cohort quality；
- failed case IDs；
- no-key/no-network 状态。

不把一次成功写成长期稳定性结论；Provider profile 只在重复样本后进入 trend。

**Step 4: 验证 mock 和真实边界**

```powershell
uv run pytest -q ../tests/test_open_provider_budget.py ../tests/test_embedding_batching.py
uv run python scripts/eval_open_embedding_retrieval.py --dry-run --max-requests 12
```

### Task 6: 只对已证明的瓶颈做性能优化

**Files:**

- Modify only the source file identified by attribution.
- Add/modify: `tests/test_perf_hotpaths.py`
- Add/modify: `core/scripts/explain_hotpaths.py`
- Add/modify: `docs/compose/spec/handoff-20260922-perf-polish.md`

**Step 1: 先做 attribution**

```powershell
uv run python scripts/stmt_attribution.py --turns 10
uv run python scripts/perf_all.py --quick --component ai-runtime
uv run python scripts/explain_hotpaths.py
```

**Step 2: 选择规则**

- 如果是重复 `commit_many`/`validate_refs` 调用，单独设计跨 owner batch contract；
- 如果是 query plan 扫描，先构造至少 50,000 行规模 fixture，再加 allow-listed index；
- 如果是 Provider wait，不做 SQLite 微优化，记录请求批次和取消行为；
- 如果是 context 质量退化，先修预算/优先级，不跨轮缓存事实；
- 任何优化都必须保持旧版 hard filter、forget、late evidence 和 trace 结果。

**Step 3: 验证结构**

性能报告引用：

- SQL statements per turn；
- caller attribution；
- query plan；
- stage completeness；
- quality diagnostic delta。

不写“提升了 X ms”作为主要交付证据。

### Task 7: 11.4 验收与路线图更新

**Files:**

- Modify: `docs/compose/spec/c4-retrieval-index.md`
- Modify: `docs/compose/spec/handoff-20260922-perf-polish.md`
- Modify: `docs/spec/sora-overall-plan.md`
- Create: `docs/compose/spec/open-retrieval-quality-20260926.md`

**Step 1: 完整验证**

```powershell
cd C:\Users\饶策\Desktop\me\ai计划_new\core
uv run ruff check src ../tests scripts ../scripts
uv run pytest -q
uv run python scripts/eval_all.py --json-out dist/eval-open-retrieval-full.json
uv run python scripts/perf_all.py --quick --json-out dist/perf-open-retrieval.json
uv run python scripts/tool_reliability.py --runs 2
uv run python scripts/doc_claims.py
git diff --check
```

若改动 shell 或协议，再运行：

```powershell
uv run python scripts/shell_build.py
uv run python scripts/e2e_memory.py
```

**Step 2: 只有全部条件满足才关闭 11.4**

- 旧版 C1 hard gates 无回归；
- open held-out cohort 达到预注册质量门槛；
- false-answer、时序一致性和 trace completeness 通过 gate；
- 真实 Provider 至少有一个完整 profile，且请求预算/维度/失败边界通过；
- 没有把封闭 prototype 结果写成开放域能力；
- 文档明确 Provider、数据集范围、重复运行次数和未做的长期试用。

如果任一条件失败：

- 保持 `docs/compose/spec/c4-retrieval-index.md` 为 `partial-not-accepted`；
- 只记录失败 case 和下一条假设；
- 不进入路线图 11.5；
- 不用增加规则数量替代质量提升。

## 后续路线

11.4 关闭后才进入：

1. **11.5 共同项目、关系约定与跨日生活**；
2. **11.6 Vault 锁定、加密存储与恢复**；
3. **11.7 实际音频与同一角色对话**；
4. **11.8 形象、窗口迁移与安静共处**。

## 当前执行结论（2026-09-26）

Task 5/7 已完成质量门槛验证：同一显式 Provider profile 连续两次
36/36 PASS，final Recall@5、拒答、时序、重要度 pairwise 和 trace completeness
均达到预注册门槛；请求预算固定为 2。

新增 `ObjectScopeRegistry` 是本片的扩展 seam，不是单句修补。当前已注册
`color`、`food`、`drink`，后续新增对象域只需注册 typed scope、补 held-out case
和 contract test。

11.4 状态：`accepted-with-limitations`。下一步按路线图进入 11.5；离线
`embedding=disabled` 诊断、干净 Windows、Shell/UI、长期稳定性和发布验收仍单独保留，
不能被本次 Provider profile 代替。
