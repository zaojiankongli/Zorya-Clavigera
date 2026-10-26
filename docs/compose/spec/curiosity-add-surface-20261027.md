---
feature: curiosity-add-surface
status: 已实现并复测（P-238：你可以亲手把一个问题交给她）
updated: 2026-10-27
---

# P-238：你可以亲手把一个问题交给她

## 1. 缺的是什么

`curiosity.add` 从 P-205 起就在 IPC 里，账本把它记成 `NO_UI_MODEL_FACING`（「模型/内部用，人点不到」）。
结果是**队列只能单向流入**：她想知道的事只来自 producer sweep，**人没有办法把一件想问的事交给她**。

## 2. 这一片做了什么

- 「她想知道的事」下面多了输入框 + 「**记下来**」按钮（`curiosity-draft` / `curiosity-add`）；
- `useCompanion` 新增 `addCuriosity(text)` → `curiosity.add`（`source: "person"`）→ 立刻重读队列；
- **失败不吃字**：只有写成功才清空输入框（注释写在代码里）；
- **账本反着改**：`curiosity.add` 从 no-UI 桶移除，命令账本 `壳引用 135→136`、`没有界面 42→41`。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_inner_space.py
    PASS  a question the person hands her joins the queue
    INNER_SPACE_E2E_OK 46 step(s)     (45 -> 46)

    $ cd core && uv run pytest -c pytest.ini ../tests/test_command_surface_inventory.py ../tests/test_shell_testid_inventory.py -q
    7 passed          # 命令账本：壳引用 136 / 没有界面 41；钩子 285 / 被引用 195

    $ cd shell && pnpm lint && vue-tsc --noEmit
    exit=0

## 4. 边界（这一片**没有**证明的）

- **只有 3 个钩子被旅程引用**：输入、按钮、列表项；**「记下来」在 Core 拒绝时**（空文本、过长）的界面反应
  **没有旅程覆盖**（只有 `maxlength=200` 与 `!draft.trim()` 两道前端闸）；
- **重复的问题不会被拦**：同一句话可以进两次（Core 没有去重，本片也没加）；
- **提交后没有提示**：成功只是列表多一行，没有「已记下」的确认文案；
- **`source: "person"` 在界面上不可见**：人看不出哪条是自己提的、哪条是她想到的；
- 移动端与视觉没做。