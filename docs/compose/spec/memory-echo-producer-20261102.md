# 主动回响生产者（memory_echo，2026-11-02）

## 范围

市场调研 `ai-companion-market-survey-20261102.md` §3.5 第 5 项（Replika 形态）：
把「很久以前开始、至今没有聊完的话题」变成主动消息候选，作为现有候选 +
配额体系的新候选源。选题完全来自本地数据库查询，这条路径上不存在 model
port，Provider 无法从这里被计费。

改动文件：

- `core/src/sora/application/life_loop.py`：新增 `MEMORY_ECHO_KIND`、
  `DEFAULT_MEMORY_ECHO_MIN_AGE`、`MEMORY_ECHO_TTL` 与
  `run_memory_echo_producer`。
- `core/src/sora/app.py`：导入新生产者，新增 `_run_memory_echo` 包装，
  在 ProducerRegistry 注册 `producer_id="memory_echo"`，
  `requires=("initiatives", "episodes")`；CoreContext 构造处传入
  `episodes=episodes`。
- `core/src/sora/ipc/server.py`：CoreContext 声明并持有 `episodes`
  （构造参数，可选）。注册表的 `requires` 名字会被
  `tests/test_core_context_contract.py` 当作 ctx 读取来核对，经历库必须
  在 CoreContext 上声明，否则生产者每一拍都会因缺少依赖被跳过。
- `tests/test_memory_echo.py`：新增 7 个测试，全部用真实 store 写入
  SQLite，无 mock。

## 设计

`run_memory_echo_producer(*, now, initiatives, episodes, min_age=timedelta(days=14))`
完全照既有生产者形状：纯数据库读加 `InitiativeStore.propose`，返回
`ProducerReport`。

1. 读 `EpisodeStore.list_open()`（`status='active'` 且
   `closure_state='open'` 的经历）。
2. 只挑 `started_at` 早于 `now - min_age` 的经历；开始时间无法解析的经历
   跳过（年龄无法证明）。恰好等于门槛的经历还不算「早于」。
3. 用 `initiatives.candidate_payloads("memory_echo")` 按 `episode_id`
   去重：同一经历已有存活候选（proposed/surfaced/accepted/rejected）时
   计入 `skipped_existing`，每一拍不会重复提出。cancelled 行是 A1 遗忘
   边界，来源已消失，重新提出是正确的。
4. 谱系：用现有方法 `EpisodeStore.get_episode()` 读经历详情，其
   `evidence` 列表按 `evidence_events.recorded_at` 排序，取第一条的 id
   作为 `source_evidence_id`。没有证据的经历计入 `skipped_no_source`
   并跳过。A1 遗忘传播会随来源证据退休候选。
5. `propose(kind="memory_echo", reason="很久没聊完的话题：{title[:40]}",
   payload={episode_id, title, started_at}, expires_in=timedelta(days=7))`。

注册后由既有心跳 `_life_tick` 驱动：候选经 `surface_new_candidates`
广播 `initiative.surface`，并计入 `_tick_state["others_proposed"]`，
因此本拍有回响候选时 `goal_wait` 会让位。

## Verification

在 `core/` 下执行（ruff 0.16.8，与 `uv.lock` 一致）：

- `uv run pytest -c pyproject.toml ../tests/test_memory_echo.py -q`
  → **7 passed in 2.38s**。覆盖：旧 open 经历产出候选（含 reason、
  payload、expires_at、谱系断言）；年轻经历不产出；恰好 14 天边界不产出、
  多一秒产出；closed 不产出；同经历第二拍 `skipped_existing == 1`；
  无证据经历 `skipped_no_source == 1`；续聊追加证据后谱系仍指向最早记录
  的证据。
- `uv run pytest -c pyproject.toml ../tests/test_core_context_contract.py
  ../tests/test_memory_echo.py ../tests/test_life_loop.py
  ../tests/test_initiative_speaker.py ../tests/test_initiative_producers.py
  ../tests/test_architecture_layers.py ../tests/test_ipc_dispatch.py -q`
  → **59 passed in 13.24s**。
- `uv run pytest -c pyproject.toml ../tests/test_life_schedule.py
  ../tests/test_companion_life.py ../tests/test_life_day.py
  ../tests/test_agenda_view.py ../tests/test_episode_shared_history.py
  ../tests/test_curiosity_producer.py ../tests/test_memory_time_window.py
  ../tests/test_initiative_candidates.py -q`
  → **101 passed in 26.33s**。
- `uv run ruff check src/sora/application/life_loop.py src/sora/app.py
  src/sora/ipc/server.py ../tests/test_memory_echo.py`
  → **All checks passed!**
- `uv run ruff check src ../tests scripts` 全量范围有 1 个 F401，位于
  `tests/test_persona_selection.py`（另一个 agent 新建的文件，未跟踪，
  本片未触碰）。本片改动的文件全部通过。

## 诚实清单

- 候选只是提出。是否真正开口仍由 InitiativeSpeaker 的配额、冷却与时段门
  决定；本片没有让任何消息绕过这些门直接发出。
- 14 天门槛与 7 天存活时长是声明的默认值，未经真实数据标定；
  `min_age` 是参数，调用方可以覆盖。
- `list_open()` 默认 `limit=10`，一次最多考虑最近开始的 10 条 open 经历；
  更旧的 open 经历排在后面时本拍看不到。这是既有读取方法的边界，
  本片沿用。
- 谱系取 `get_episode()` 证据列表的第一条（按 `recorded_at` 排序）。
  证据被遗忘时 `invalidate_projections` 会把整条经历置为 invalidated，
  `list_open()` 随之不再返回它；已提出的候选由 A1 按
  `source_evidence_id` 退休。
- 未做：真模型网关下的端到端主动发消息验收、干净机验证。本片验证到
  「候选正确入库并进入既有心跳与广播路径」为止。