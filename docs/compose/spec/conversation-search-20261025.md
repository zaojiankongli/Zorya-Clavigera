---
feature: conversation-search
status: 已实现并复测（P-192：对话可以按原话找回——新 IPC 命令 + 记忆视图里的入口 + 真浏览器证明）
updated: 2026-10-25
---

# P-192：对话可以按原话找回

## 1. 缺的是什么

面板里原来只有 `memory.search`——**搜的是记忆条目**。想找「以前说过的那句话」的人没有办法，只能自己翻对话。
和 P-191 一样，这**不是显示问题，是少了一条读能力**。

## 2. 这一片做了什么

- **Core**：`ConversationStore.search_messages(query, limit)`——有界 `LIKE`（上限 50），**转义 `%` / `_`**
  （用 `!` 作转义符，省掉反斜杠与 SQL 引号的纠缠）；返回 `id / conversation_id / role / snippet / created_at`，
  `snippet` 走上游同一条 `sanitize_injected_fences` 并在 280 字截断；
- **IPC**：`conversation.search {query}` → `conversation.search_state {query, hits}`；空 query 回 `invalid_request`；
  协议已重生成；
- **壳**：记忆视图里一块「找一句以前说过的话」，空答案说「没找到那句话。」而不是转圈；
- **账本**：登记命令 170→**171**、壳引用 129→**130**；钩子账本新增 `chat-search-error` 进 `FAULT_ONLY`
  （总数 242→248、被引用 165→170）。

## 3. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_conversation_search.py -q
    6 passed          # 能找到 / 通配符是字符 / 空 query 不读 / 命令已声明且已派发 / 处理器答 hits / 面板有入口

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS a past line can be found by its words
    INNER_SPACE_E2E_OK 36 step(s)      (35 -> 36)

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

`PROTOCOL_DRIFT_OK`；账本/命令门 16 passed。

## 4. 这一片自己踩的坑（都记下来）

1. **`CoreContext` 上的名字是 `ctx.conversations`，不是 `ctx.conversation`**。处理器写成后者 → 运行时
   `AttributeError`，而**壳只看到「核心内部出错」**。抓法是去读**该次旅程的 Core stderr**，不是猜。
2. **面板挂在哪种模式里**：`SettingsPanel` 的 `mode` 由 `view` 决定——「设置」与「记忆」是两个视图。
   第一次旅程走「设置」，`chat-search` 根本没渲染（诊断打印 `present:false` 才确认）。
3. **诊断脚本不能靠「删到某个 `}`」来清理**：我用行级删除留下了两段残片，其中一段把 `passed()` 的闭合
   花括号删掉了，于是整份 `.mjs` 在**第 162 行**报 `Unexpected reserved word`——**报错位置与损坏位置无关**。
   教训：清理诊断用**精确的整块字符串替换**，不要用启发式行删除。

## 5. 边界（这一片**没有**证明的）

- **只搜消息正文**：不含记忆条目、日记、项目轨迹（那是 `memory.search` 与各自读面的活）；
- **没有排序/高亮**：按时间倒序给原句，不标出命中的词，也没有「跳到那段对话」；
- **CLIKE 不是 FTS**：数据量大时是全表 `LIKE` 扫描；本片没量规模（`messages` 上万行时该有索引或 FTS）；
- **旅程只证明「答了 hit 或空答案」**：没有构造一个必然命中的词，也没有构造必然不命中的词；
- 移动端与视觉没做；没有真机目视。