# 只记录主动模式（Super-agent 借题）— 2026-11-03

调研来源：`super-agent-borrowings-20261103.md`；DeepSeek Harness Super-agent
哲学「只在被要求时行动；未请求的工作需要书面规则并先进入 record-only 模式」。
Sora 的主动性此前只有「说」与「安静」两态：安静时用户看不到她本来想说什么，
也就无法在开启主动开口前校准她。本片补第三个模式：只记录。

## 范围

- `core/src/sora/application/initiative_speaker.py`：
  - 开口模式闭词汇 `speak / record_only / off`，持久化在 app_meta
    （`initiative_mode`，重启后生效）；读取缺失或未知一律按 speak。
  - 三个入口（`maybe_speak`、`maybe_speak_return`、`maybe_speak_on_tick`）
    接入模式：`off` 不评估不开口（沉默原因 `off`）；`record_only` 照常评估与
    选取，发送前改走 `_record_would`——不插入消息、不占当日额度、不消耗
    episode，只把「本会说什么」写进有界的 `would` 清单（最近 5 条），沉默
    原因 `record_only`。
  - `would_report()` 供面板读取模式与清单。
  - `SILENCE_REASONS` 增 `record_only`/`off`。
- `core/src/sora/protocol/messages.py`：`initiative.mode.set`（读取随
  `initiative.list` 的 payload 下发，不单设 get 命令）。
- `core/src/sora/ipc/handlers/autonomy.py`：`initiative.mode.set` 处理器；
  `initiative.list` 的 payload 增 `mode` 与 `would`。
- `shell/src/composables/useCompanion.ts`：`initiativeMode`/`initiativeWould`
  状态、`setInitiativeMode`、沉默原因文案（`只记录，没有开口`/`她把主动开口
  关上了`）。
- `shell/src/components/InitiativesPanel.vue`：开口模式选择器
  （`initiative-mode` + 三个动态芯片）与「本会说什么」列表
  （`initiative-would`，仅在有记录时出现）。
- `shell/src/App.vue`：接线。
- `tests/test_initiative_mode.py`（新增 8 条）；memory 旅程增模式往返步骤；
  命令账本 181/141；testid 账本 304/213（`initiative-would` 入 STATIC_ONLY）。

## 语义

- 只记录不发送：不占额度、不消耗 episode、不写消息表——与本相册的「额度只按
  实际发送扣减」一致。
- off 在入口处短路，连评估都不做（省算力，也让沉默原因直接可读）。
- 模式归 Core（app_meta），壳只读写；面板选择器不自行推断。
- 模式的读取随 `initiative.list` 一起下发，避免多一条只读命令。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_initiative_mode.py
  ../tests/test_initiative_speaker.py` → 41 passed（默认 speak、持久化、未知
  模式拒绝、off 不评估且沉默原因可查、record_only 不发送/不占额度/不消耗
  episode 且 would 有记录、would_report 形状、清单有界、壳接线固定）。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_shell_testid_inventory.py
  ../tests/test_command_surface_inventory.py ../tests/test_protocol_surface.py`
  → 9 passed（账本 181/141、304/213）。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。
- `cd core && uv run python scripts/e2e_memory.py` → 18 步全 PASS（新增
  「initiative mode: record-only and speak round-trip through Core」）。
- `cd core && uv run pytest -q` → **4291 passed, 0 failed**（10 skipped）。

## 诚实清单（未做项）

- 只记录的结果目前不参与任何评分或自动切换；是否「观察一段时间后建议开启」
  属于产品决策，未做。
- would 清单随 speaker 状态行保存，保留最近 5 条；更长的历史检索未做。