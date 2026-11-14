# 记忆强度排序的时钟快照 — 2026-11-03

`MemoryStrengthRanker`（ACT-R 借题）的分数由「被选中次数」与「距上次被选中
多久」决定。`score()` 每对一条断言就现读一次墙钟，于是**同一批被选中的断言**
（它们写在一个事务里，`last_selected_at` 完全相同）拿到的是纳秒级不同的年龄：

- 强度差 ~1e-9，足以压过 `event_time_order` / `id` 这两级真正的 tie-break；
- 孰先孰后由「谁先被评分」决定，也就是调度顺序；
- 实测同一份数据连续两次 `search_active()` 有 **5/40** 轮顺序不同
  （`output/probe-retrieval-order.py`），单测
  `test_exact_entities_rank_ahead_of_lexical_matches_deterministically`
  单跑 20 次红 2 次。

这不是测试抖动，是「读一次就把排序输入改了一半」的检索被自己的时间戳抖动
干扰。用户可见的后果是同一句问话在不同回合召回不同记忆。

## 范围

- `core/src/sora/cognition/ranking.py`
  - `MemoryStrengthRanker` 增 `CLOCK_WINDOW_SECONDS = 2.0`。
  - 新增 `_reading()`：真实时钟下同一个读数在窗口内复用，一次排序（毫秒级）
    必然共享同一个 `now`；注入时钟时**每次调用都现读**，测试推进时钟的行为
    保持不变。
  - `score()` 改用 `_reading()`，锚点相同的断言强度逐位相等。
- `tests/test_memory_strength.py`（新增 2 条）：真实时钟下重复 50 次、
  相同锚点的两条断言强度必须相等；注入时钟仍然每次现读。

## 语义

- 排序只在**数据**上分胜负：次数、锚点、置信度、事件时间、`id`。墙钟只提供
  「现在是什么时候」这一件事，不该成为决胜因素。
- 2 秒窗口对衰减没有影响：衰减尺度是小时，而一次排序是毫秒级。
- 注入时钟的语义不变：调用方给的是一个「现在」的读数源，测试推进它就应当
  看到推进后的值。

## Verification（真实跑过的命令与读数）

- 修前：`uv run python ../output/probe-retrieval-order.py 40` → `flips=5/40`；
  单测单跑 20 次 → `fails=2/20`。
- 修后：同一探针 → `flips=0/40`；同一单测 20 次 → `fails=0/20`。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_memory_retrieval.py
  ../tests/test_memory_strength.py` → 121 passed。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。
- 全量：`cd core && uv run pytest -q` → 4349 passed / 10 skipped / 0 failed。

## 诚实清单（未做项）

- 2 秒窗口是常量，不可配置；它只影响「同一排序内的一致性」，不影响任何
  小时级衰减读数。
- 探针 `output/probe-retrieval-order.py` 是诊断脚本，不进门禁；真正的回归
  门是新增的两条单测与既有的事序 tie-break 测试。它在 `output/probe-retrieval-tmp/`
  下建库（`output/` 已在 `.gitignore`），跑完请删掉该目录——临时目录写进
  `core/` 会被 `tests/test_temp_root.py` 当场拦下。
