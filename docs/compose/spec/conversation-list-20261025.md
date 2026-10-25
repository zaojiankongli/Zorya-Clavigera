---
feature: conversation-list
status: 已实现并复测（P-198：旧的对话可以回去——新 IPC 命令 + 面板下拉 + 真浏览器证明）
updated: 2026-10-25
---

# P-198：旧的对话可以回去

## 1. 缺的是什么

P-197 让「开一段新对话」成为可能，但那之后**回不到旧的那一段**：`list_conversations` 在 store 里躺了很久，
**没有任何调用者**。能开不能回，等于把历史锁进抽屉。

## 2. 这一片做了什么

- **IPC**：`conversation.list {limit?}` → `conversation.list_state {conversations}`（`bounded_int` 守上限）；协议已重生成；
- **壳**：store 的 `conversations` + `refreshConversations()` + `switchConversation(id)`——**普通**历史读取（不带 `before`）
  会**替换**面板，这正是切换语义（P-193 的前插语义靠 `before:true`，两者不冲突）；
- **面板**：**多于一段时**才出现下拉（标题 + 更新时间），选中即切换；回到对话视图时刷新列表。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_conversation_list.py -q
    4 passed          # 命令已声明且派发 / 最新的在顶 / 切换只读到那一段 / 只有多于一段才有下拉

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS an old conversation can be returned to from the list
    INNER_SPACE_E2E_OK 41 step(s)      (40 -> 41)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

**负对照（靠断言本身钉住）**：`test_the_pane_offers_the_list_only_when_there_is_more_than_one` 直接断言
`conversations.length > 1` 在那段模板里——把条件删掉就红；`test_a_switched_conversation_reads_its_own_rows`
断言普通读取只返回那一段的行——把切换改成不换 `conversation_id` 就红。

## 4. 边界（这一片**没有**证明的）

- **没有删除或改名**：列表只能用来切换，标题与条目数都不能在壳里改（改名要新命令）；
- **没有条数/未读**：下拉只显示标题与更新时间，没有「这段里有几条」；
- **列表上限 20**：更多的对话在壳里看不到（`bounded_int` 也挡住了更大的请求）；
- **切换不校验权限**：任何 `conversation_id` 都会被 `conversation.history` 读（单用户单机的前提）；
- 移动端与视觉没做；没有真机目视。