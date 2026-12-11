# 记忆词表登记（2026-11-23）

## 1. 缺的是什么

同一个谓词在五个地方各声明一次：`retrieval.py` 的 `_PREDICATE_EMBED`（20 项）与 `PREDICATE_PROTOTYPES`（22 项）、`predicates.py` 的 `MULTI_VALUED_PREDICATES`（14 项）与 `VERB_PHRASE_PREDICATES`（4 项）、`extractors.py` 的 `_SEMANTIC_SEEDS`（4 组）。问句线索再散成六张表：`_USER_CUES`（3 条）、`_ATTRIBUTE_QUESTIONS`（12 条）、`_SCOPED_ATTRIBUTE_QUESTIONS`（1 条）。时间线索两份（`retrieval.py` 与 `query_intent.py` 各一份 `_EARLIEST_TOKENS`）。情绪词三份（`memory/encode.py` 8 项、`memory/salience.py` 8 项、`presence/group_chatter.py` 9 项，第三份多一个 `烦`）。

结果是新增一个关系要改六个文件；同一个判定在三个位置维护，已经有一处不一致。

## 2. 这一片做了什么

### 2.1 一份声明

新增 `core/src/sora/cognition/vocabulary.py`，是唯一声明点。`PredicateSpec` 带 `id`、`label`、`multi_valued`、`verb_phrase`、`embed_seeds`、`query_cues`、`prototypes`、`user_question_patterns`、`question_patterns`；`PredicatePrototypeSpec` 带 `id`、`canonical_query`、`exemplars`、`focus_terms`、`object_scope`；`LanguageResource` 带 `id` 与 `terms`。20 个谓词、22 个原型、3 份语言资源都在这里。`predicate_spec()` 与 `language_terms()` 在未声明时就地抛错。

### 2.2 派生视图

以下全部由声明生成，数据不复制：

- `retrieval.py` 的 `_PREDICATE_EMBED`、`PREDICATE_PROTOTYPES`、`_USER_CUES`、`_ATTRIBUTE_QUESTIONS`、`_EARLIEST_TOKENS`。
- `predicates.py` 的 `MULTI_VALUED_PREDICATES` 与 `VERB_PHRASE_PREDICATES`。
- `extractors.py` 的 `_SEMANTIC_SEEDS`。
- `query_intent.py` 的 `_EARLIEST_TOKENS` 与 `_CURRENT_TOKENS`。
- `memory/encode.py`、`memory/salience.py`、`presence/group_chatter.py` 的情绪词。

`_ATTRIBUTE_QUESTIONS` 按模式长度降序展开。这不是排版：`不喜欢的东西` 必须排在 `喜欢的东西` 之前，否则否定被正面那条先匹配掉，`她讨厌什么` 会读成 `likes`。

### 2.3 新增的关系只加数据

登记里加一行 `PredicateSpec`，抽取器的封闭菜单、问句线索、原型句、编码标签、单值/多值、动词短语判定同时生效。`tests/test_vocabulary_registry.py` 的 `test_derived_views_match_the_declaration` 保证派生视图与声明逐项相等，漏改任何一处都会变红。

## 3. Verification

在 `core` 下实际执行：

```
uv run pytest -c pytest.ini -q
uv run pytest -c pytest.ini -q ../tests/test_architecture_layers.py ../tests/test_ddl_single_source.py ../tests/test_adr_tables.py ../tests/test_core_context_contract.py ../tests/test_ipc_dispatch.py ../tests/test_provider_env_schema.py
uv run ruff check src ../tests scripts ../scripts
uv run python scripts/doc_claims.py
uv run python scripts/lint_scripts.py
```

- 全量 pytest：**5511 passed, 9 skipped, 0 failed**（28 分 08 秒）。上一片结束时为 5501，本片新增 `tests/test_vocabulary_registry.py` 的 10 条。
- 结构门禁：40 passed。
- `uv run ruff check src ../tests scripts ../scripts`：All checks passed。
- `scripts/doc_claims.py`：`DOC_CLAIMS_OK`。
- `scripts/lint_scripts.py`：`LINT_SCRIPTS_OK`。

## 4. 限制与未做

- 本片只搬声明，不改任何判定语义。谓词、原型、种子、问句线索的内容逐项照搬，唯一的语义变化是情绪词统一：`presence/group_chatter.py` 原来独有的 `烦` 现在三处都认得。
- `encoding.py` 的十二张词表（约 250 项：`_HEDGES`、`_KINSHIP`、`_EVENT_VERBS`、`_FUTURE_TIME`、`_HEALTH_TERMS`、`_OCCUPATION_SUFFIX`、`_MILESTONES`、`_POSSESSION_CLASSIFIERS`、`_DISAVOWALS`、`_ROUTINE_ADVERBS`、`_HABIT`、`_DEGREE`、`_REACTIONS`）与 `persona/registry.py` 的八张围栏词表仍在原处。它们的判定权还没有交给声明或模型，属于后续切片。
- `QUERY_FUNCTION_WORDS`（120 项）与 `_NEGATION_HEADS`（13 项）仍是模块内字面量。它们是中文语言资源而不是产品判定，但还没有进 `LANGUAGE_RESOURCES`。
- 抽取产出率没有变化：真实数据上 214 轮对话仍只产出 1 条断言。原因不在词表，见 `.scratch/memory-query-understanding/issues/03-batch-header-eats-facts.md`。

## 5. 来源

- 声明：`core/src/sora/cognition/vocabulary.py`。
- 派生：`core/src/sora/cognition/retrieval.py`、`predicates.py`、`extractors.py`、`query_intent.py`、`core/src/sora/memory/encode.py`、`memory/salience.py`、`presence/group_chatter.py`。
- 测试：`tests/test_vocabulary_registry.py`。
- 真实数据读数：`.scratch/devflow/probe-real-memory.py`、`probe-real-questions.py`、`probe-real-parse.py`、`probe-real-retrieval.py`、`probe-batch-header.py`、`probe-batch-yield.py`。
