---
feature: hooks-not-copy-2
status: 已实现并复测（P-185：把两处「测了但是读文案」的断言改成读钩子，其中一处顺手固定了「承诺带时间」）
updated: 2026-10-25
---

# P-185：再转两条「读文案」的断言

## 1. 为什么继续做这件事

P-184 的账本里 **ASSERTED_ELSEWHERE 有 50 条**：行为被测过，但断言走的是父钩子或可见文案。
那一整桶都是**人工判断**——没有一条被机械保证。每转一条，就有一条从「判断」变成「保证」。

## 2. 这一片转了两条

1. **仪式的列表**：原来只断言「文本里有 每天早安」。现在断言 `temporal-ritual-list` 存在、里面**恰好一行**
   `temporal-ritual`，并且那一行的 `.ritual-when` **带一个钟点**（`/\d{1,2}:\d{2}/`）。
   后者是**顺手多出来的一条真断言**：P-82 修的就是「每天九点的承诺漂走了」，而只断言标题不会发现它。
2. **相处约定的卡片**：原来只读 `agreement-list` 的文本；现在先等 `agreement-card` 出现——
   **列表在而卡片不在**是一种真实存在的断裂，读文本读不出来。

账本随之更新：被引用 157 → **159**，ASSERTED_ELSEWHERE 50 → **48**（门会拦「桶里的条目已经被引用」这种过期声明）。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS the ritual list shows the promise with its clock time
    INNER_SPACE_E2E_OK 34 step(s)      (33 -> 34)

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_testid_inventory.py -q
    4 passed          # 桶无过期条目、数字与文档一致

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

**负对照**：把仪式行里的 `whenText(...)` 去掉（那一行不再带钟点）→ 旅程当场红（`the ritual row carries no
clock time`）；还原后 34 步绿。

## 4. 边界（这一片**没有**证明的）

- **只转了 2 条，还剩 48 条**：`ASSERTED_ELSEWHERE` 仍然是整本账里最大的一桶，且仍是人工判断；
- **`agreement-card` 那条只证明「卡片在」**：卡片内部两栏的内容仍然按文本断言；
- **钟点断言的格式是 `/\d{1,2}:\d{2}/`**：只证明「像个时间」，不证明它等于承诺的那个时刻（那要先固定时钟）；
- 移动端与视觉没做；没有真机目视。