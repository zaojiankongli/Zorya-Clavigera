---
feature: memory-query-understanding
status: 已实现并复测（浏览器 E2E 未通过，见 Verification）
updated: 2026-11-22
---

# 记忆查询理解：口语问句、类别范围与限定词

## 1. 缺的是什么

同一份固定记忆内容下，18 条日常问句里有 4 条取到 0 条：`我喜欢喝什么`、
`我喜欢吃什么`、`我讨厌吃什么`、`我不喜欢吃什么`。共同形状是「谓词 + 限定词 +
什么」：词面解析器读出了谓词 `likes` / `dislikes`，把宾语清空，却把读法标成按对象
精确匹配；空对象没有任何一行能命中。

同一条链路上还有三处错误：

- 问饮品时，库里记录的 `冰美式` 不含声明标记词，被类别范围当作不相关对象删除。
- 问「我住在哪个城市」而记录是 `杭州` 时，粒度提示把城市级事实说成「记录粒度粗于
  所问」；记录值没有声明任何层级时也这样断言。
- `encode_query_for_embedding("我喜欢喝什么")` 与 `encode_query_for_embedding("我
  喜欢什么")` 产出同一段文本，向量通道无法区分吃、喝。

弃答也只有一种文案：库没有记录、问句没有被读成槽位、槽位有行但限定词无法核对，三种
情况说同一句话。

## 2. 这一片做了什么

### 2.1 对象域完整性

`MarkerObjectScope` 增加 `complete: bool = False`。默认注册表里 `color` 声明
`complete=True`，`food` 与 `drink` 声明 `complete=False`；`food.query_markers`
补入 `吃`。`ObjectScopeRegistry.is_complete(scope_id)` 读取声明，未知 scope 仍然
抛出 `ValueError`。

不完整 scope 只参与排序，不删除事实：`_fact_matches_parsed`、`facts_for_query` 与
`indexing._active_space_hits` 只对完整 scope 执行对象过滤；`_rank` 增加
`object_scope` 分值 30.0，低于 `user_predicate` 的 100.0，让同谓词里带声明标记的
对象排在前面。

### 2.2 查询读法与读法可答性

`_Query` 增加 `qualifier`。`query_qualifier(query)` 用有界语法取「吃 / 喝 + 点 /
些 + 什么 / 啥」中的限定词。`LegacyPatternInterpreter` 的对象槽是裸疑问词或限定词
疑问词时统一产出 `predicate_only=True`；`吃什么`、`喝点什么` 因此取到同谓词的事实，
`什么运动` 仍按具体类别拒答。

`reading_can_answer(parsed)` 定义了读法能否形成可答槽位：没有谓词返回 False，
`predicate_only` 返回 True，精确对象读法要求 anchor 非空。`query_needs_semantic_rewrite`
改为「读法不可答」，年龄等未记录属性仍不调用 Provider。

`QueryIntent` 增加可选 `qualifier`，原型与决策模型构造时填入；`as_trace()` 仍只输出
`object_scope`，不写限定词原文。所有重建 `_Query` 的分支显式保留 `granularity` 与
`qualifier`。

### 2.3 检索诊断与三种回应

新增 `RetrievalDiagnosis`、`RetrievalResult` 与
`retrieve_assertions_with_diagnosis`；`CognitionStore.search_active_with_diagnosis`
委托新函数，既有 `retrieve_assertions` 与 `search_active_with_trace` 的返回值不变。

弃答文案按 `RetrievalDiagnosis` 的字段组合分流：

| 判定 | 触发条件 | 回应 |
| --- | --- | --- |
| 同谓词候选为空 | `predicate` 非空且 `predicate_row_count == 0` | 明说这类记忆没有记录，不要编造或反问 |
| 有记录但读法取不到可答行 | `predicate` 非空、`predicate_row_count > 0` 且 `answerable_row_count == 0` | 先向用户确认在问哪一类记忆，不要凭相似内容猜测，也不要说没有记录 |
| 读法没有谓词 | `predicate is None` | 先向用户确认在问哪一类记忆，不要凭相似内容猜测 |
| 限定词无法核对 | `selected` 非空且 `qualifier_unverifiable` 为真 | 用这一组事实回答，并说明限定词没有记录 |

运行时 `_build_memory_context` 先调用 `search_active_with_diagnosis`；规则读法为空、
诊断显示 `predicate_only`、本次 `object_scope` 缺失或声明不完整且本轮没有使用过
`interpreted_as` 时，调用一次 `_rewrite_query(..., allow_when_lexical_empty=True)`
并重试一次。完整 scope（颜色）不触发重试。重试只有取到事实时才改写
`query_intent`、`interpreted_as` 与 `policy_text`；重试为空时保留第一次的三个字段，
第二次读法单独写进 trace 的 `retry_interpreted_as`。`RunController` 用私有方法
`_search_active_with_diagnosis` 统一「取检索结果与诊断」这一条阶梯，`_build_memory_context`
主检索、`_post_commit_derived` 与 `_ingest_user_memory` 三处都走它，不再存在探测加降级。
`TurnMemoryRead` 增加可选 `diagnosis`，`context_candidates` 写入内容受限的诊断字段。

### 2.4 粒度提示

`granularity_gap` 的返回值由字符串改为 `GranularityGap(asked_level, recorded_level)`：

- 问题没有声明层级，或谓词没有粒度声明：`None`。
- 所问层级等于该谓词声明的最宽层级：`None`。
- 记录值的对象文本含所问层级的 marker：`None`。
- 记录值声明了比所问更宽的层级：`GranularityGap(asked, 更宽的记录层级)`。
- 记录值只声明了更窄的层级：`None`。
- 记录值没有声明任何层级：`GranularityGap(asked, None)`。

`render_memory_fact` 按 `recorded_level` 输出两段 `g` 文案；未知层级不再说「记录粒度
粗于所问」。

### 2.5 查询编码

`encode_query_for_embedding(query, *, predicate=None)` 的文本是谓词标签、时效词与
归一化问句原文；运行时向量通道传入 `user_text` 与 `query_intent.predicate`，词法资格
仍使用 `policy_text`。新增 `QUERY_EMBED_TEXT_VERSION = "query-words-v1"`，
`EMBED_TEXT_VERSION` 保持 `status-predicate-v3`，事实编码函数不改。

## 3. 本机测量读数

需求阶段的只读测量（`.scratch/prompt-relevance/`，真实记忆库 214 轮对话、56 天）：

| 读数 | 值 |
| --- | --- |
| 18 条日常问句中原 0 条 | 4 条（`我喜欢喝什么`、`我喜欢吃什么`、`我讨厌吃什么`、`我不喜欢吃什么`） |
| 只保留谓词标签编码的正例最低 / 负例最高 | 0.5918 / 0.6891（分离度 −0.0972） |
| 只保留问句原文编码的正例最低 / 负例最高 | 0.5564 / 0.6891（分离度 −0.1327） |
| 谓词标签 + 原文编码的正例最低 / 负例最高 | 0.5982 / 0.6891（分离度 −0.0909） |
| 原句编码下「喜欢喝什么」的排序 | 半糖奶茶 0.6355 > 乌龙茶 0.6141 > 冰美式 0.5489 > 跑步 0.5356 |

三种编码的分离度都是负值，因此余弦只用于排序，回答资格仍由谓词、对象与 scope 规则
决定。

## 4. Verification

修复轮在 `core` 下实际执行：

```bash
uv run pytest -c pytest.ini -q ../tests/test_memory_query_understanding.py ../tests/test_memory_context_responses.py
uv run pytest -c pytest.ini -q ../tests/test_memory_query_understanding.py ../tests/test_memory_context_responses.py ../tests/test_object_scope.py ../tests/test_object_scope_hierarchy.py ../tests/test_query_intent.py ../tests/test_memory_retrieval.py ../tests/test_episode_shared_history.py ../tests/test_memory_runtime.py ../tests/test_memory_injection.py ../tests/test_memory_system_upgrade.py ../tests/test_order_by_tiebreak_sweep.py
uv run pytest -c pytest.ini -q
uv run pytest -c pytest.ini -q ../tests/test_architecture_layers.py ../tests/test_ddl_single_source.py ../tests/test_adr_tables.py ../tests/test_core_context_contract.py ../tests/test_ipc_dispatch.py ../tests/test_provider_env_schema.py
uv run ruff check src ../tests scripts ../scripts
uv run python scripts/doc_claims.py
uv run python scripts/lint_scripts.py
```

结果：

- 新行为测试（`test_memory_query_understanding.py` + `test_memory_context_responses.py`）：
  36 passed。
- 验收文件集（上列第二个命令的 11 个测试文件）：271 passed。
- 全量 pytest：5501 passed, 9 skipped, 0 failed（29 分 05 秒）。修复轮结束时为 5469 passed；
  TEST 阶段新增 `tests/test_memory_query_acceptance_independent.py` 的 32 条独立验收后为 5501。
  修复轮第一次全量运行有 1 个失败：`test_temp_root.py` 命中审查轮遗留的
  `core/review-probe2-muno4cay` 探针目录；删除该目录后单项复跑通过，全量复跑 0 failed。
- 结构门禁：40 passed。
- `uv run ruff check src ../tests scripts ../scripts`：All checks passed。
- `scripts/doc_claims.py`：`DOC_CLAIMS_OK`。
- `scripts/lint_scripts.py`：`LINT_SCRIPTS_OK`。
- `uv run python scripts/eval_all.py --component C1`：`EVAL_ALL_OK`，5 passed / 0 failed / 3 skipped，
  679 cases passed / 0 failed / 12 skipped。三个 skip 是需要 `--include-provider` 的评测项，
  本片没有跑，真实 Provider 上的排序与主观质量仍未测量。
- 记忆管理页 E2E：本片不取得 `MEMORY_UI_E2E_OK`，豁免依据见 §5。

## 5. 限制与未做

- `drink` 与 `food` 声明为不完整 scope，只参与排序、不删除事实。限定词已被识别，缺的是事实侧的类别标注；问「我喜欢喝什么」时非饮品事实（例如 `跑步`）会一并进入上下文。
- 本片不取得 `MEMORY_UI_E2E_OK`。豁免依据：记忆管理页搜索失败的判定点在未改动的 `core/src/sora/memory/text.py` 与独立 provider 的 `core/src/sora/memory/providers/independent/store.py`，2026-11-19 的 E2E 数据库里 `我喜欢什么` 一类短查询的 `hits` 已经是 `[]`，早于本片且路径不在本片 diff 内；后续工单在 `.scratch/memory-query-understanding/issues/01-memory-page-search-returns-nothing.md`。
- `core/src/sora/runtime/runs.py:3417-3420` 的弃答兜底分支在当前链路不可达（`action == "abstain"` 时 `answerable_row_count` 必为 0），文案与「没有记录」相同，审查列为 P2；当前没有用户可见影响，测试未覆盖。后续调整检索出口时应删除该分支或在出错位置直接失败。
- 真实模型（bge-m3 之外的模型）上的排序变化未验证；本片只保证固定夹具与既有测试基线。
- 18 条夹具不依赖向量通道；向量通道对限定词排序的收益需要在真实 Provider 环境中另行测量。
- 标记表完整性由声明方逐条判断，后续新增 scope 不自动获得正确分类。
- 非目标：扩类别成员词表、扩属性问句短语表、新增同义词表、用余弦阈值判定能否回答、
  用 embedding 判定对象类别、改 IPC / 协议 / HTTP、改独立记忆库表结构与迁移、
  恢复 native provider。

## 6. 来源

- 需求：`artifacts/memory-query-understanding/01-requirement/requirement-report.md`。
- 设计：`artifacts/memory-query-understanding/02-design/tech-design.md`、
  `artifacts/memory-query-understanding/02-design/execution-plan.md`。
- 代码：`core/src/sora/cognition/object_scope.py`、`core/src/sora/cognition/retrieval.py`、
  `core/src/sora/cognition/query_intent.py`、`core/src/sora/cognition/store.py`、
  `core/src/sora/cognition/indexing.py`、`core/src/sora/runtime/runs.py`、
  `core/src/sora/runtime/context.py`。
- 测量：`.scratch/prompt-relevance/probe-dead.py`、`probe-separation.py`、
  `probe-vector.py`、`probe-raw.py`。
