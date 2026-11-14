# 主动开口的锁内额度复核 — 2026-11-09

ocr-review-triage-20261107.md 的延后项 #2 收口：开口 cap 的门在 tick 的
state 快照上判定，从快照到写入隔着 history 读、改写、复核等多个 await——
另一个入口（boot、return、第二个 pump）在这段窗口里 commit 一句，把当日
额度用满。现状是罕见竞态下超一天上限一句。

## 改动

- core/src/sora/application/initiative_speaker.py：_write 里把额度复核、
  insert_message、计数更新并进同一个 _state_lock 临界区。临界区里先读
  当日计数，已达 daily_cap_for_stage(stage) 就放弃这一句；插入与计数
  （含 episode 标记合并）都在同一临界区内完成。另一个入口的插入只能在
  本次临界区之前或之后完整发生，临界区之后进来的读到 count 已含这一句——
  超一天上限一句的竞态从根上消失。
- 放弃路径：不 insert、计数不动、episode 标记不持久化（没有说出口的话
  不算「这段沉默里说过」），silence 记账在锁外做（_note_silence 拿同一把
  锁，不可重入），新增词表项 cap_recheck。
- shell/src/composables/useCompanion.ts：initiativeSilenceText 补
  cap_recheck 的中文文案（复用 daily_cap 的那句：今天说得已经够多）。
- tests/test_initiative_speaker.py 增 2 条：额度用满时 _write 放弃、
  无消息行、沉默理由 cap_recheck、episode 未持久化；额度有余量时照常
  入库并计数（正对照）。既有 75 条保持绿。

## Verification（真实跑过的命令与读数）

- 主动开口八套件合跑（test_initiative_speaker / rewrite / rejudge /
  mode / cooldown_jitter / stage_cap / arbitration / message_stamp）
  → **77 passed**（新增 2 条）。
- uv run ruff check src ../tests → All checks passed。
- 全量 `cd core && uv run pytest -q` → **4550 passed / 10 skipped /
  0 failed**（2046.34s，`output/suite-20261110-caprecheck.log`）。
- shell_lint.py → SHELL_LINT_OK（文案表随词表同步）。

## 诚实清单（未做项）

- 两入口真并发插入的竞态无法在进程内复现（窗口是几个 await）；测试用
  「额度已满的库状态 + 一次 _write」驱动放弃路径，正对照驱动放行路径。
- record_only 路径不经 _write，无需复核。
