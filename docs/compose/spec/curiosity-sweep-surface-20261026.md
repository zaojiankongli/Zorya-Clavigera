---
feature: curiosity-sweep-surface
status: 已实现并复测（P-207：面板说清「最近一次整理」，两种空不再长得一样）
updated: 2026-10-26
---

# P-207：两种空不能长得一样

## 1. 缺的是什么

P-206 把 sweep 接到心跳，但**没有任何界面能分辨两种空**：

- 「她没什么要问」（sweep 跑过，没东西可加）；
- 「她从来没看过」（自主性关着，sweep 一次没跑）。

两种空长得一模一样，而第二种会被读成第一种——**把闲置当成默契**。这是我在 P-206 边界里自己写下的问题。

## 2. 这一片做了什么

- **runner 记住最后一次成功的 sweep**（`last_run_at` / `last_added`，内存）；
- **`curiosity.list` 的回复带上 `sweep: {at, added}`**——`at` 为 `null` 就是「从来没跑过」；
- **面板**两种句子分开说：有 `at` 就写「最近一次整理：MM-DD HH:MM（· 新增 N 条）」；没有就写
  「她还没自己整理过。自主性关着的时候，她不会主动想这些。」——**把原因也说出来**，而不是 shrug。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_curiosity_sweep_surface.py -q
    3 passed          # 从未扫过 -> at 为 null / 扫过 -> at 与 added 都对 / 面板两种句子分开且说出原因

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_testid_inventory.py ../tests/test_curiosity_sweep_surface.py -q
    7 passed

## 4. 边界（这一片**没有**证明的）

- **`last_run_at` 只在内存里**：进程重启后又是「从来没跑过」——而这句话在**刚启动**时是**错的**，
  只是错在保守的一侧（不是「她动过了」而是「她还没动过」）；本片没有把它写入数据库；
- **没有区分「自主性关着」与「开了但还没到第一次 tick」**：两者都显示同一句「还没自己整理过」，
  而句子里提到自主性只是**可能原因**，不是读到的状态；
- **没有在浏览器里看过这句话**：旅程没有覆盖「从未扫过」与「扫过一次」两种渲染；
- **`added` 只反映最后一次**：不是累计；
- 移动端与视觉没做。