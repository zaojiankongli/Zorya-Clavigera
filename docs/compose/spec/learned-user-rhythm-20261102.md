# 学习式作息与空闲谷巩固 — 2026-11-02

调研来源：`ai-companion-market-survey-20261102.md` §3 第 2 条（Persisto
Mate/Gatebox：从本机交互时间戳学活跃相位，空闲谷执行记忆巩固，「关机不等于
睡眠」）。她不再在用户自己的深夜里主动开口——这个相位是用户的时间戳教她的，
不猜测用户在不在电脑前。

## 范围

- `core/src/sora/presence/rhythm.py`（新增）：`UserRhythm` 无表读取投影
  （EnergyStore 同一纪律，messages 已是事实库）。最近 28 天用户消息按本地
  小时分布；数据充分门槛 20 条消息 + 5 个活跃日；最长连续安静段（小时计数
  ≤ 峰值 5%、至少 4 小时、跨午夜环形）即休息谷。`phase(now)` 返回
  `unknown / active / valley`。`consolidation_due` 是巩固的每日节流谓词。
- `core/src/sora/application/initiative_speaker.py`：`rhythm` 构造参数；
  `maybe_speak_on_tick` 在 no_user 检查之后加休息谷门——谷里记
  `silence reason="user_valley"` 并安静。boot/return 问候不受此门（用户主动
  在场）。`SILENCE_REASONS` 新增 `"user_valley"`。
- `core/src/sora/app.py`：装配 `UserRhythm(engine, clock=clock)` 交给 speaker；
  生活快照 pump 在休息谷里每天最多一次跑 `reflection.maybe_induct_from_assertions()`
  （空闲谷巩固，零 Provider、幂等键）。
- `shell/src/composables/useCompanion.ts`：`initiativeSilenceText` 新增
  `user_valley: "这个点你在休息"`。
- `tests/test_user_rhythm.py`（新增，7 条）与 `tests/test_initiative_speaker.py`
  （3 条新测试）。

## 诚实语义

- **关机不等于睡眠**：Core 关停期间没有任何状态推进；重启后相位由当前时间 +
  学到的分布现算，不假装她睡了一觉，也不补跑关停期间的巩固。
- **数据不足不声称**：消息少于 20 条或活跃日少于 5 天，相位是 `unknown`，
  不加门、不巩固。
- **全活跃无谷**：24 小时均匀活跃时没有休息谷（环形检测要求对比），相位
  `active`。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_user_rhythm.py
  ../tests/test_initiative_speaker.py ../tests/test_architecture_layers.py
  ../tests/test_core_context_contract.py` → 47 passed（休息谷学习、跨午夜、
  均匀无谷、窗口外不教、数据不足不声称、谷里 tick 安静且原因可查、
  unknown/active 不加门、巩固每日节流、装配接线固定）。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- `cd core && uv run python scripts/shell_lint.py && uv run python scripts/shell_build.py`
  → SHELL_LINT_OK / SHELL_BUILD_OK。
- `cd core && uv run python scripts/e2e_memory.py && uv run python scripts/e2e_life_project.py`
  → 各 17 步全 PASS（生活 pump 加入巩固块后无回归）。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_life_loop.py
  ../tests/test_persona_self_life.py ../tests/test_initiative_reflection.py` → 104 passed。
- `cd core && uv run python scripts/perf_all.py --quick` → PERF_ALL_OK
  （20 步；1 个既有已知失败 privacy-restore-drill；frozen 产物待重建）。

## 诚实清单（未做项）

- 困倦的表现层投影（表情/语气随相位变化）未做；本片只做主动性门与巩固时机。
- 巩固目前复用归纳（重复 predicate → insight）；合并/降权形态的巩固由既有
  保留策略与记忆强度衰减承担，本片不新增清理逻辑。
- 真模型 e2e 未做；全部验证在真实 SQLite 上。