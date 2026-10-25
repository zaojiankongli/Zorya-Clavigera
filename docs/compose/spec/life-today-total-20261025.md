---
feature: life-today-total
status: 已实现并复测（P-187：「还有 N 条」按真总数算，展开能看到的也变多）
updated: 2026-10-25
---

# P-187：「还有 N 条」要按总数算

## 1. 缺的是什么

P-157/P-158 给「她今天」加了「还有 N 条」与展开。可这两条都建立在一个**错的输入**上：

- Core 的 `life_status` 只把 `today` **截到 4 条**发给壳；
- 壳的 `moreToday = len(today) - 3`，于是**一天有十条时，「还有」只有 1**。

**这不是显示问题，是读数问题**：界面在用一个**被截断的列表**去回答「还有多少」——正是 P-137/P-145/P-149
那一条纪律要禁的事，而它是我自己在 P-157 引入的。

## 2. 这一片做了什么

- **Core**：`LifeDayStore.count_today()`（真的 `COUNT(*)`）；`life_status` 发 `today_total`；
  读取上限从 4 提到 **20**（卡片最多展示这么多，更早的仍在总数里）；
- **壳**：`moreToday = today_total - 3`；「收起」的判据改成**实际加载条数**（`todayLoaded`）；
- 失败路径照旧：读不到就把 `today` 与 `today_total` 都当 0，不编。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_life_today_total.py -q
    3 passed          # COUNT 忽略读取上限 / 载荷带真总数且上限 20 / 卡片不再用切片算余数

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

    $ cd core && uv run python scripts/e2e_busy.py && uv run python scripts/e2e_life_project.py
    busy e2e passed 11 step(s) / SHELL_BUSY_E2E_OK
    life-project e2e passed 15 step(s) / LIFE_PROJECT_E2E_OK

**负对照**：把 `count_today()` 改成 `min(total, 4)`（退回旧的截断口径）→ `test_the_count_is_the_whole_day`
当场红（`assert 4 == 10`）；还原后 3 passed。

## 4. 边界（这一片**没有**证明的）

- **浏览器里没有十条的「她今天」**：旅程的数据根不会自然长出十条，所以「还有 7 条」这种文案**没有在真浏览器
  里看到过**（静态门 + Core 单测各自成立）；
- **20 条之后仍然是死路**：`today_total > 20` 时「还有 N 条」会指向**展开也看不到的**条目——本片没有
  「看全部」（Core 的读取上限就是 20）；
- **`today_total` 只在 `life.state` 里**：别处（如 `core.snapshot`）没有一并带上，若将来有别的读面要这个数，
  还得再发一次；
- 移动端与视觉没做；没有真机目视。