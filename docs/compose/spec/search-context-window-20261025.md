---
feature: search-context-window
status: 已实现并复测（P-194：搜索结果可以就地看前后的几句；顺带修掉「消息没有 seq」这个根因）
updated: 2026-10-25
---

# P-194：命中可以就地看上下文（并修掉它的根因）

## 1. 缺的是什么

P-192 让对话可以被搜到，但结果只有**一行摘要**：读到「阳台的薄荷该换盆了」却看不见前后说了什么，
而「那句话是什么意思」几乎总取决于上下文。P-193 已经有了按 `seq` 取窗口的能力，这一片把它接到搜索上。

## 2. 这一片做了什么

- **Core**：`search_messages` 的命中里加 `seq`（窗口读取要的游标）；
- **壳**：store 加 `loadAround(seq, size=7)`——`before_seq = seq + 1`（游标**排他**，+1 才包含命中那行），
  返回那几行但**不动**当前对话；设置面板每条命中加「看上下文」，展开成小列表，**命中那行有标记**。

## 3. 浏览器把它逼出来的根因（本片最重要的一条）

第一次跑旅程，「看上下文」点下去**什么都没有**（诊断读数 `lines: 0`，没有报错）。往下追：

**`messages.seq` 一直是 0**——`insert_message` 的 `seq` 参数默认 0，**所有调用方都没传**。于是：

- P-194 的窗口 `before_seq = 1` 拿到空；
- **P-193 的「看更早的」其实也一直是死的**：`oldestSeq` 恒为 0 → `historyExhausted` 立刻为真 → 按钮永不出现。
  P-193 的单元测试没能发现，因为**测试自己塞了显式 `seq`**；而旅程到不了「100 条」那个条件，也发现不了。

修法：`insert_message` 在没有给定 `seq` 时取**该对话内 `MAX(seq)+1`**（同一事务里）。这让「位置」成为消息的
真实属性，P-193 与 P-194 的游标同时成立。**历史行（本片之前写入的）仍然 seq=0，不能按行翻页**——这一点写在边界里。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_search_context.py -q
    3 passed          # 命中带 seq / 窗口以命中结尾且包含它 / 面板就地把上下文展开

    $ cd core && uv run pytest -c pytest.ini ../tests/test_conversation_paging.py ../tests/test_conversation_search.py -q
    10 passed

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS a past line can be found by its words      # 先发一句话，再搜它——不再是「空答案」
    PASS a hit can be opened with the lines around it
    INNER_SPACE_E2E_OK 37 step(s)      (36 -> 37)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 5. 顺带补上 P-192 的边界

P-192 的旅程只证明了「答了 hit 或空答案」。这一片在搜索之前**先用输入框发一句话**（「阳台的薄荷该换盆了」），
于是搜索**必然命中**，`看上下文` 也就必然有东西可开——**P-192 的 hit 分支现在有真浏览器证据**。

## 6. 边界（这一片**没有**证明的）

- **历史行没有 seq**：本片之前写入的消息仍然是 0，那些行不能按行翻页／看上下文（新消息可以）；
- **窗口是固定 7 行**：没有「再往前/往后各要 3 行」的分页；
- **只在设置面板里就地展开**：没有跳到对话视图、没有把命中行滚到眼前（那是下一步）；
- **`MAX(seq)+1` 在并发写入下会重号**：单机单写者成立，多写者不成立（本片没有加锁）；
- 移动端与视觉没做；没有真机目视。