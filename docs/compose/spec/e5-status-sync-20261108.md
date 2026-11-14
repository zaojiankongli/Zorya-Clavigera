# §11.4 状态快照与 E5 当前实现对齐 — 2026-11-08

`docs/spec/sora-overall-plan.md` 的 §11.4 状态快照按当前代码与实测更新：
离线零 Provider 词法路径 36/36、`validate_refs` 2.0 条/轮、S-B/S-C 两类
质量债已闭，E5 的双重否定守卫已由声明族生成并覆盖形容词与 regard 动词
两个族。11.4 仍不关闭：真实 Provider 复跑与开放域语义质量保持开放。

## 依据

- `core/src/sora/cognition/salience.py` 的 `_DOUBLE_NEGATION` 由
  `_NEGATION_PREFIX`、`_DOUBLE_NEGATION_FILLERS`（含 `_INTENSITY` 派生）、
  `_IMPORTANCE_ADJECTIVES + _REGARD_VERBS` 拼出，
  `extract_importance_signal` 在命中时选择 abstain。
  `tests/test_salience_cues.py` 的
  `test_the_double_negation_guard_covers_both_negatable_families()` 与
  held-out 清单固定两个族。
- §11.4 的 append-only 历史增量行保持原样，顺读仍以状态快照与节末
  最新增量为准。

## Verification（真实跑过的命令与读数）

- `uv run pytest -q -c pyproject.toml ../tests/test_salience_cues.py
  ../tests/test_memory_encoding.py` → **468 passed / 9 skipped**。
- `doc_claims.py` → DOC_CLAIMS_OK；ruff 全范围 → All checks passed；
  进度索引双向门全绿；`perf_all.py --quick` → PERF_ALL_OK。
- 全档 25 步与完整性能门 49 步的读数分别见
  `output/verify-tree-full-20261108-overview-final.log` 与
  `output/perf-all-full-20261108.log`。

## 诚实清单（未做项）

- 真实 Provider 复跑、开放域语义质量、干净机安装、连续使用与发布证据
  （F1/F2/F3）仍需外部条件。
- 真实 QQ 账号端到端仍需运行中的 SnowLuma 实例并登录。
