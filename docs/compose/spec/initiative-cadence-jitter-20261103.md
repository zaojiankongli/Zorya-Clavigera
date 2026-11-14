# 开口冷却的多档节奏 — 2026-11-03

`explain_pick` 的冷却一直是一个固定值（45 分钟）。这意味着她每天开口的间隔
像节拍器：上一句之后正好 45 分钟又一拍。人对「隔多久才又说」没有这么整齐。

## 范围

- `core/src/sora/persona/initiatives.py`
  - 新增 `COOLDOWN_JITTER_LOW = 0.7` / `COOLDOWN_JITTER_HIGH = 1.3`。
  - 新增 `jittered_cooldown(day, trigger, used_today, base_minutes)`：
    以 `sha256(f"{day}|{trigger}|{used_today}")` 的首字节取 0.7–1.3 之间的
    因子，四舍五入到整分钟，且不小于 1。
- `core/src/sora/application/initiative_speaker.py`：两处开口入口
  （单触发路径与候选路径）都把 `cooldown_minutes=jittered_cooldown(...)`
  传给 `explain_pick`。
- `tests/test_initiative_cooldown_jitter.py`（新增 5 条）：同输入恒等、
  全年样本都落在声明的区间、29 天里出现至少 5 个不同档位、基准值放大时
  整段区间跟着放大、两处入口都真的传了抖动值。

## 语义

- **确定性**：同一天、同一触发、同一天第几句，永远得到同一个门。反复评估
  不会让「刚才还能说」变成「下一拍又说不了」——主动性名单自己打摆子比节拍器
  更糟。
- `used_today` 参与种子：同一天她说得越多，门就越换一档，而不是一直卡在
  同一个数字上。
- 抖动只改变冷却，不改当日额度：额度仍是 `min(阶段额度, ruler 上限)`，
  并且**在实际写入之后**才 +1（`_write` 里 `insert_message` 成功后才更新
  state 的 `count`），被重复拦截或复核否决的开口不占额度。

## Verification（真实跑过的命令与读数）

- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_initiative_cooldown_jitter.py`
  → 5 passed。
- `cd core && uv run pytest -q -c pyproject.toml ../tests/test_initiative*.py
  ../tests/test_autonomy*.py ../tests/test_life_loop.py` → 188 passed。
- `cd core && uv run ruff check src ../tests scripts ../scripts` → All checks passed。

## 诚实清单（未做项）

- 抖动只作用在冷却上；更长的「今日已说几句」节奏（一天里前几句更密、
  后几句更疏）没有单独建模，仍由当日额度截断。
- 种子只取哈希首字节（256 档），同一触发在一年内可能重复同一个门；
  这不影响确定性，只影响「档位的丰富度」。
