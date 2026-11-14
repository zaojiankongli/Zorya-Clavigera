# open-code-review 26 条发现处置（2026-11-02）

审查：`ocr --concurrency 8`（provider 走本机 magpie 网关），工作区 31 文件，
原始发现 `output/ocr-findings.md`。纪律：只改核验为真的问题，误报原样保留并
附代码证据。逐条判定以当前工作树代码为准（行号随修改漂移，按内容定位）。

## 逐条判定

| # | 判定 | 处置与证据 |
|---|---|---|
| 1 | 真，已修 | `_note_silence` 写入前重新 `await self._state()`，只合并 silence 字段（`initiative_speaker.py` `_note_silence`）；tick 顶部快照不再整行写回。并发写入测试 `test_a_silence_note_keeps_what_a_concurrent_writer_committed`。 |
| 2 | 真，已修 | 同一原因持续期间 `at` 刷新节流到 `SILENCE_REFRESH_SECONDS = 300`；不足 5 分钟直接返回不写库。测试 `test_standing_silence_refreshes_the_timestamp_at_most_every_five_minutes`；既有重复沉默测试改为 6 次分钟级 tick 跨越一次刷新。 |
| 3 | 真，已修 | `InitiativesPanel.vue` 跨日提示只保留「今天的记录还没开始。」，归属旧日期的从句删除。 |
| 4 | 真，已修 | `retrieval.py` 注解改为 `time_window: dict[str, float] \| None = None`，与 `_time_window_sql` 返回类型一致。 |
| 5 | 真，已修 | `_julian_of`：naive 输入 `replace(tzinfo=UTC)`，fraction 计入微秒；`test_the_bound_conversion_matches_sqlite_julianday` 拿真实 SQLite 读数对照。 |
| 6 | 真，已修 | 窗口下推进三条路由的 WHERE（`_time_window_clause` 共享片段，`_EVENT_TIME_ORDER` 单源表达式），LIMIT 只数窗口内行；删除池后过滤与 `_in_window`。回归测试 `test_the_window_applies_before_the_route_limit`：70 条窗口外显著事实占满前 64，窗口内事实仍被检索到。 |
| 7 | 真，已修 | `content_pack.py` 导入 `PersonaProfileRegistry`。 |
| 8 | 真，已修 | `blocks.json` 必须是声明过的资源，否则转换抛出（`persona_profile_from_pack`）。 |
| 9 | 真，已修 | 转换失败跳过前 `logger.warning` 记录 pack_id 与原因；捕获面 `(ValueError, OSError)`。 |
| 10 | 真，已修 | `scan_packs` 先 `child.resolve()` 检查 containment，拒绝后才 `inspect_pack`。 |
| 11 | 真，已修 | 沉默原因优先取 `declined[-1]`，无候选才 `no_trigger`；时间触发拒绝路径同。 |
| 12 | 真，已修 | `ProviderConfig.vue` `loadedOk` 仅在 load 成功时置位，`save()` 入口与按钮 disabled 双重门。 |
| 13 | 真，已修 | switch 值按 `PROVIDER_ENV_SWITCH_TRUTHY`（`provider_env.py` 声明，生成产物同步）归一为 `"1"`/`""`。 |
| 14 | 真，已修 | `inputType` 对 `widget === "number"` 返回 `"number"`。 |
| 15 | 真，已修 | `settings-form.e2e.mjs` payload 键集合与 `PROVIDER_ENV_KEYS` 精确相等；可见行数由 schema 的 visibleWhen 与默认值推导。 |
| 16 | 真，已修 | 页面正则键名字符类扩为 `[a-z0-9_]`（`field_sha256_missing` 含数字）；`test_content_pack.py` 的门禁加强为用验证器真实使用的每个键实例化动态码逐个过页面正则。 |
| 17 | 真，已修 | 无调用方的 `provider_env_keys()` helper 删除，各处直接用 `PROVIDER_ENV_ALLOWLIST`。 |
| 18 | 真，已修 | `generate_provider_env.py` 的 `_ts_string` 用 `json.dumps(ensure_ascii=False)` 全量转义。 |
| 19 | 真，已修 | `persona_selection` 接入 RunController 与提示词组装；`fallback_reason` 进 `diag.get`（`ipc/handlers/system.py`）；`test_persona_pack_runtime.py` 三条真实装配测试。 |
| 20 | 真，已修 | `app.py` import 块恢复字母排序。 |
| 21 | 真，已修 | `runs.py` 发布 turn_end 时 `at_ms=float(trace.get("elapsed_ms") or 0.0)`。 |
| 22 | 真，已修 | 截断分支的 note 追加 nudge，重复调用劝退语不随截断丢失。 |
| 23 | 真，已修 | `_record_prompt_cache` 与 `_publish_timing_trace` 之间补空行。 |
| 24 | 真，已修 | 资源路径先 `replace("\\", "/")`，拒绝前导 `/`、`..` 成分、`PureWindowsPath` 驱动器号；UNC 与驱动器号形式均覆盖（参数化测试含 `C:/`、UNC、反斜杠 traversal）。 |
| 25 | 真，已修 | `persona_registry_from_scan` 返回 `(profiles, failures)`；失败清单经 `CoreContext.persona_pack_failures` 进 diag `packs.unusable`；设置页显示「不可用 N 个」并逐包列出原因。测试 `test_a_verified_but_unconvertible_pack_is_reported`（哈希正确、order 形状非法的包 scan 通过、转换失败、清单可见）。 |
| 26 | 真，已修 | `memory.e2e.mjs` 断言同时拒绝空白与兜底句，仅接受 Core 派生分支文案。 |

26 条全部核验为真并修复，无误报。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_initiative_speaker.py
  ../tests/test_memory_time_window.py ../tests/test_memory_retrieval.py
  ../tests/test_memory_strength.py ../tests/test_query_interpretation.py
  ../tests/test_open_retrieval_quality.py ../tests/test_soullink_idle_adapter.py`
  → 199 passed。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_persona_pack.py
  ../tests/test_content_pack.py ../tests/test_core_context_contract.py
  ../tests/test_persona_pack_runtime.py ../tests/test_goal_types.py
  ../tests/test_order_by_tiebreak_sweep.py` → 通过。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_initiative_speaker.py
  ../tests/test_evaluation.py::test_eval_all_memory_quality_reports_stable_temporal_case_and_metrics
  "../tests/test_tool_reliability.py::test_fast_measurement_scripts_exit_zero[doc_claims.py]"
  ../tests/test_goal_types.py ../tests/test_order_by_tiebreak_sweep.py` → 37 passed
  （含窗口下推后的 C1 评测与更新后的 MRR 固定值）。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → 均通过。
- `cd core && uv run python scripts/e2e_appearance.py` → 20 步全 PASS。

## 连带修复（全量 pytest 暴露的既有红）

- `test_goal_types.py` 迁移尾部的固定更新到 `0063_assertion_retrieval_stats`（记忆强度
  切片新增迁移时漏改）。
- `test_order_by_tiebreak_sweep.py` KNOWN_SAFE 位点 837 → 848（同一 retract
  单行选择，上方新增检索统计方法导致行号漂移，附漂移记录）。
- `test_evaluation.py` 的 `reranked_mrr` 固定值 0.95 → 0.9333：MemoryStrengthRanker
  的真实时间衰减把 RET-02 的 name-middle 排在 name-old 之前（通用重排阶段），
  时间问题最终选择仍命中 name-old（final_selection recall 1.0、RET-02 PASS）。
- 交接文档迁移计数声明处更新到 62（`doc_claims.py` 对账门）。