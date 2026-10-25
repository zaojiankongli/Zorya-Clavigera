"""搜索命中可以跳回对话的那一行（P-196）。

P-194 让命中可以**就地**看前后几句，但人想做的往往是**回到现场**：切到对话，滚到那一行，看清它在哪。

这一片：

- **壳**：store 加 `focusMessageId` + `jumpToMessage(seq)`——面板里已有那一行就只标它，没有就用 P-194 的窗口读取
  把那一页装进来；`ChatPane` 监听 `focusId`，找到 `[data-message-id]` 就 `scrollIntoView` 并加 `focused` 高亮；
- **App**：`onJumpToMessage` 先切到 `chat` 视图再调用它；
- **面板**：每条命中多一个「跳到对话」。

## 2. 两处「看起来做了、其实没发生」（都是旅程抓出来的）

1. **清高亮太早**：第一版滚动后**立刻** `clearFocus()`，于是类名在浏览器画出来之前就被清掉——`focused` 行
   在 DOM 里**从未出现过**，旅程等到超时。改成「滚动后停留 4 秒再清」。
2. **只从一个 watcher 落地**：视图切换与窗口加载是两步，`focusId` 与「包含它的那些行」谁先到都有可能。
   第一版只在 `focusId` 变化时尝试落地，落在空列表上就放弃；现在**两个 watcher 都尝试**，且**找不到行时不清标记**
   （清了就再也不会重试）。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS a hit can take the person back to the conversation, on that line
    INNER_SPACE_E2E_OK 38 step(s)      (37 -> 38)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. 边界（这一片**没有**证明的）

- **高亮只持续 4 秒**：之后只剩滚动位置，人回头看时已经没有标记；
- **只在同一个对话里跳**：命中的 `conversation_id` 与当前对话不同时，窗口读取会拿到别的对话的行（本片没有
  做对话切换，也没有拦住这种情况）；
- **`scrollIntoView` 的行为在 `compact`（浮窗）里没验**：浮窗的日志更短，居中对齐可能把输入框挤出视野；
- **没有「再跳一次」**：连续点两条命中时，第二次的标记会覆盖第一次（预期，但没有测）；
- 移动端与视觉没做；没有真机目视。