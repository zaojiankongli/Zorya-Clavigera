# 保留策略用例的造数时间窗 — 2026-11-08

`cognition/reflection.py` 的 `plan()` 用 `datetime.now(UTC) - keep_days`
算 cutoff，`RetentionPlan.would_remove` 把老化行计入下一次清理的读数。
保留策略用例造数时间取当前时刻前一天，证据处于保留窗口内，
预览的 `would_remove` 只反映 `max_rows` 的影响。固定日期会随日历
越过 `keep_days` 窗口，让「5 行远低于上限」的用例读到全量清理。

## 改动

- `tests/test_retention_policy.py` 增 `_recent_stamp()`，用
  `datetime.now(UTC) - timedelta(days=1)` 生成真实时间戳。
- `_seed_traces` 与 observe-only 用例里的 `evidence_events` 造数都用它，
  两条 `max_rows` 预览断言（5 行 / 上限 2000 → 0，上限 2 → 3）与
  `apply_retention()` 的清理行数都不再受日历影响。
- 产品代码零改动：`plan()` 的老化判定与设置页预览保持原样。
  `tests/` 里已无相同的固定日期造数。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_retention_policy.py` →
  **6 passed**；ruff 全范围 → All checks passed。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1169.4s，`output/verify-tree-full-20261108-overview-final.log`）；
  11 道门 + 14 条旅程全绿，内含全量 pytest **4510 passed / 10 skipped /
  0 failed**（838.58s）。
