---
feature: conversation-new
status: 已实现并复测（P-197：可以开一段新对话——新 IPC 命令 + 面板入口 + 真浏览器两证）
updated: 2026-10-25
---

# P-197：可以开一段新对话

## 1. 缺的是什么

`ConversationStore.create_conversation` 一直都在，但**壳从来没有调用过**：一个人没有办法开始新的一段，
所有说过的话都挤在同一条时间线里。这也是「看更早的」（P-193）有一半存在的原因——一条线程装着全部历史。

## 2. 这一片做了什么

- **IPC**：新命令 `conversation.new {title?}` → `conversation.new_state {conversation_id, title}`；协议已重生成；
- **壳**：store 的 `startNewConversation()` 把 `conversationId` 换成新的一段、清空面板、清掉高亮与翻页游标；
  面板上多一个「新对话」按钮；
- **旧的那一段不会被删**：搜索仍然找得到（P-192 的读面不按对话筛）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_conversation_new.py -q
    4 passed          # 命令已声明且派发 / 新对话被创建且有名字 / 旧的仍可搜 / 面板有入口

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS a new conversation starts empty and takes the next line
    PASS the old conversation is still searchable after starting a new one
    INNER_SPACE_E2E_OK 40 step(s)      (38 -> 40)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

两条浏览器证据是这一片的关键：**空**（面板真的清空、下一句真的落在新的一段）与**不丢**（旧的还能搜到）。
只证明「按钮点了没报错」是不够的——那正是「看起来做了、其实没发生」的形状。

## 4. 边界（这一片**没有**证明的）

- **没有对话列表/切换**：能**开**新的，不能**回到**旧的那一段（要靠搜索跳行，P-196）；
- **标题只由 Core 的默认值决定**：壳的「新对话」不带标题，`conversation.new` 的 `title` 参数没有 UI；
- **旧线程的标题不会被自动改写**：`touch_conversation` 只更新时间，标题一直是建时的那个；
- **没有「删掉这一段」**：本片只开不删；
- 移动端与视觉没做；没有真机目视。