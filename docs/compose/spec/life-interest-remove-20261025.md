---
feature: life-interest-remove
status: 已实现并复测（P-170：兴趣能加就该能删；新 IPC 命令 + 两段式确认）
updated: 2026-10-25
---

# P-170：兴趣能加，就该能删

## 1. 缺的是什么

P-156 只做了「加」：生活卡能记下一个兴趣，却**永远删不掉**——一个打错的标签会一直挂在她卡上，
而且**越加越多**（Core 的 `add_interest` 不查重，这是当时明确留下的产品判断）。

不对称本身就是问题：人可以说「忘掉这条」（记忆有删除）✓，也可以在生活卡里加兴趣 ✓，
却没有任何办法收回一个兴趣 ✗。

## 2. 这一片做了什么

- **Core**：`CompanionLifeStore.remove_interest(id) -> bool`（`DELETE`，返回 `rowcount > 0`——
  **如实回答「删没删到」**，不假装成功）；
- **IPC**：新命令 `life.interest.remove {id}`（`CommandType` + `HANDLERS` 表 + 协议重生成），
  回 `life.state {life, removed}`；
- **壳**：兴趣行上一个「整理」开关 → 每个兴趣尾巴出现「×」→ 第一次点变成「确定删？」→ 第二次才发命令；
  删光了那一行自己消失（不是空行）；`removed === false` 说人话「这一条已经不在她的兴趣里了。」；
- **账本**：登记命令 168→**169**、壳引用 126→**127**，`USER_FACING_GAP` 仍是空。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_life_interest_remove.py -q
    5 passed          # store 删/再删/空 id；handler 两种结果；命令已声明且已派发；卡片两段式

    $ cd core && uv run pytest -c pytest.ini ../tests/test_command_surface_inventory.py ../tests/test_shell_command_names.py -q
    6 passed          # 新命令有归宿、名字对、账本数字与代码一致

    $ cd core && uv run python scripts/protocol_drift.py
    PROTOCOL_DRIFT_OK

    $ cd core && uv run python scripts/e2e_busy.py
    PASS  an interest can be taken back from the card
    busy e2e passed 11 step(s) / SHELL_BUSY_E2E_OK      (10 -> 11)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

**负对照**：把「第一次点只是上膛」那段删掉（一次点击就删）→ `e2e_busy` 当场红（旅程断言第一次点只
进入确认态）✓；还原后 5 passed + `pnpm lint`/`tsc` exit 0 ✓。

## 4. 过程中撞到的两件事

1. **`now_local` 的导入位置**：邻居 handler 都是**函数内**局部导入（`sora.ipc.handlers` 会 import
   本模块，模块级导入会成环）。第一版照抄了模块级的想法 → `NameError`；改成局部导入 ✓。
2. **首条兴趣删掉后那一行会消失**：e2e 里「等它消失」原本读 `innerText`，行没了就**超时**（读失败
   被读成「没消失」）。谓词改成「行不存在 **或** 不含这个词」✓。

## 5. 边界（这一片**没有**证明的）

- **没有「改」**：改一个兴趣的标签/类别仍做不到（只有加与删）；
- **不查重照旧**：同一个词加两次仍是两行，删要删两次（这是 P-156 留下的产品判断，本片没有替它决定）；
- **删除没有 undo**：删掉不会进回收站，也不会问「要不要留个记录」；
- **移动端没实测**：「整理」模式在 390px 下会换行，理论上卡内滚动，没有量；
- **没有真机目视**。