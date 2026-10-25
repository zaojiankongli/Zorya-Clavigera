---
feature: curiosity-decided-cap
status: 已实现并复测（P-214：已决定的那半也有上限，也说实话）
updated: 2026-10-26
---

# P-214：已决定的那半也有上限，也说实话

## 1. 缺的是什么

P-213 让「她问过的」可见，但只回**最近 10 条**且**没有任何「还有 N 条」**——P-187/P-188/P-189 一路立下的
规矩（余数按总数算、截断要说）在这一条列表上**还没落地**。

## 2. 这一片做了什么

- **`CuriosityStore.count_decided()`**：真的 `COUNT(*)`（`status != open`）；
- **`curiosity.list` 回复带 `decided_total`**；
- **面板**在列表下方说实话：「还有 N 条更早的没列出。」

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS the decided list caps at ten and says how many more exist
    INNER_SPACE_E2E_OK 44 step(s)      (43 -> 44)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

旅程**造了 11 条已决定的问题**，断言：列表**恰好 10 行** + 「还有 N 条」出现。这是真浏览器里的证据。

## 4. 这一片撞出的两处（都是 P-213 的连带）

1. **旧断言不再成立**：P-203 那条「决定后文本从面板消失」——P-213 之后，那段文字**仍然在**（只是搬到了
   「她问过的」下面）。于是旅程改成断言**它离开 open 列表、出现在 decided 列表**——更强的形状。
2. **作用域写错**：我第一次把 count 挂在 `chat-search` 上（那是搜索框），拿到 0 行。改成挂在 `curiosity` 卡片上。
   ——**「元素不存在」和「元素不在你以为的父节点下」症状一样**。

## 5. 边界（这一片**没有**证明的）

- **只能看最靠前的 10 条**：没有翻页，也没有「展开」；
- **`count_decided` 没有上限**：一条一条数完；数据量大时是 O(n) 的全表数（本片没量）；
- **没有排序选项**：固定 `decided_at DESC`；
- **`dropped` 与 `asked` 混在一个列表里**：只有左侧两个字区分，没有分组；
- 移动端与视觉没做。