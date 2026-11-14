# 触发式记忆通道（世界书借题）— 2026-11-02

调研来源：`ai-companion-market-survey-20261102.md` §3 第 3 条（SillyTavern
world info：对话内容被动触发条目 + sticky/cooldown/delay）。查询驱动检索
回答「用户此刻问了什么」；本通道回答「最近聊到的事里，有哪些事实值得留在
上下文」：上一轮聊到咖啡，这一轮问天气，咖啡事实仍进入本轮上下文。

## 范围

- `core/src/sora/cognition/triggers.py`（新增）：`triggered_assertions`。
  对话文本经与查询路由同一个 `preprocess_chinese`（cjk-space-v1）分词，
  FTS5 OR 匹配活动断言，与查询路由同一套 answerable 过滤（tombstone、
  证据存活——被遗忘的事实不会因对话提到而复活），按显著性排序。
- `core/src/sora/cognition/store.py`：`CognitionStore.triggered_by_context`
  公共入口（延迟 import，同既有模式）。
- `core/src/sora/runtime/runs.py`：`_build_memory_context` 接收
  `conversation_id`/`user_message_id`；在基线合并之后读最近 9 条
  `for_model` 历史、排除当前消息，触发事实并入 `merged` 事实管线，
  优先级比查询检索事实低一档（预算紧张先丢触发的）；trace 的
  `context_candidates` 新增 `triggered_ids`。abstain 是硬边界，触发通道
  同样不得绕过。
- `core/src/sora/runtime/timing.py`：注册 `retrieval.triggers` 阶段
  （顺序 55，retrieval 组）。
- `tests/test_memory_triggers.py`（新增）：9 条测试，含 runs 级正负对照。

## 条目级语义（无状态形式）

- **sticky**：关键词窗口即持续期——关键词留在最近 8 条消息里就保持触发。
- **delay**：只有历史消息触发；当前消息归查询通道，深度天然 ≥ 1。
- **cooldown**：无独立冷却状态。窗口离开即失效、关键词回来即重新触发；
  每轮 2 条上限（`TRIGGER_LIMIT`）与记忆段预算让反复进入有界。独立的
  条目级冷却状态需要新表，本片不引入。

## 预算与性能

- 触发事实共用 `memory` 段预算（2048 tokens），不新增预算段；优先级
  `MEMORY_FACT_PRIORITY - 1 + importance`，查询事实优先。
- 每个 answer 回合新增两条有界 SQL：一次 9 行历史读、一次 FTS 匹配
  （候选池 8 行）。无新索引；FTS5 与显著性索引沿用查询路由的既有索引。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_memory_triggers.py
  ../tests/test_runtime_timing.py ../tests/test_performance_catalog.py`
  → 全绿（关键词触发、无关键词不触发、已入选不重复、2 条上限、被替代
  事实不复活、被遗忘事实不复活、显著性优先；runs 级：历史提及进入下一轮
  上下文，无历史提及时同一查询的上下文没有该事实）。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/explain_hotpaths.py` → HOTPATH_PLAN_OK，
  新增 `retrieval.triggers.context` 检查：FTS VIRTUAL TABLE INDEX 与
  `idx_assertion_salience_active` 都被选中。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_runtime_context_trace.py`
  → 3 passed（fixture 的 cognition double 补上 `triggered_by_context`，
  返回空列表；真实通道的行为由 test_memory_triggers.py 固定）。

## 诚实清单（未做项 → 收口记录）

- 条目级 cooldown 的持久状态未做（见上）。
- 真模型 e2e 未做；runs 级验证用 CapturingModel 端口与真实 SQLite。
- ~~触发事实的 evidence quote 未单独评测~~：runs 级用例
  `test_a_triggered_fact_carries_its_evidence_quote` 固定触发事实的
  上下文行带 q 字段（引文来自 evidence 原话）——quote 管线对触发通道
  的覆盖由该测试持续验证。