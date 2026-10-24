---
feature: goal-writers-broadcast
status: 已实现并复测（P-177：`goal.create` 是唯一不广播的写目标命令——P-176 的「假缺口」由此而来）
updated: 2026-10-25
---

# P-177：P-176 的「浏览器里看不到」不是卡片的问题

## 1. 诊断（先有读数，再改代码）

P-176 想在 `goal.e2e.mjs` 里证明「第 N/M 步」，两次超时。这一片先做了一件事：**把卡片收到的 DOM 打出来**，
而不是继续猜：

    DIAG create payload: {"goal":{"goal_id":"17cdc357…","title":"诊断用三步目标","status":"active",…}}
    DIAG dom: {"listCount":1,"foundInList":false,"testids":[],"rowText":null}

两行读数把问题定死了：**Core 创建成功了，但卡片的那张列表里没有它**。

## 2. 真因：`goal.create` 是唯一不广播的写目标命令

`_broadcast_goal` 这个 helper 的注释写着「a proposal made in one window … has to appear in the other
one, or the user has to reload to see it」，而**只有 `goal_create` 没调用它**（`advance` / `status` /
`propose` / `accept` 都调了）。于是：

- 另一个窗口（或她自己的客户端）创建的目标，要**刷新**才出现；
- P-176 的那条浏览器断言因此永远等不到——**它不是卡片的问题，也不是断言的问题**。

修法是一行：`await _broadcast_goal(ctx, goal)`（按 helper 的注释放在返回应答之前）。

## 3. 门：每个写目标的命令都必须广播，且要在应答之前

`tests/test_goal_writers_broadcast.py`（AST 版，不靠字符串匹配）：

- `goal_create` / `goal_propose` / `goal_accept` / `goal_advance` / `goal_status` **都必须**调用
  `_broadcast_goal`；
- 调用必须出现在 `return make_conversation_event(...)` **之前**（否则慢的推送会晚于「权威应答」到达）；
- 自检：一个不广播的假 handler 必须被判红。

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_goal_writers_broadcast.py ../tests/test_goal_progress_surface.py -q
    7 passed          # 五个写者都广播 / 广播在应答之前 / 门能红 / P-176 的四个计数用例

    $ cd core && uv run python scripts/e2e_goal.py
    PASS a goal created over the protocol reaches the card
    PASS the card shows 第 0/3 步 for a fresh plan
    PASS a goal created elsewhere reaches the card, and its step count moves
    goal e2e passed 15 step(s) / GOAL_UI_E2E_OK      (12 -> 15)

**负对照**：把 `goal_create` 的广播删掉 → `test_every_goal_writer_broadcasts` 当场红；还原后 7 passed。

这一举**同时关掉了 P-176 的缺口**：那个「部分实现」现在有了浏览器证据（目标进卡片、显示 0/3、推进到 1/3）。

## 5. 过程中另一处小缺陷（同一片内发现）

`goal.advance` 需要 `goal_id`；e2e 最初发的是空载荷，于是 Core 回 `not found`、计数**静静不动**。现在那行
带上了 id，并且断言应答不是 error——**空载荷的「成功」是这一片顺手关掉的第二个假象**。

## 6. 边界（这一片**没有**证明的）

- **没有真机双眼**：15 步是 headless Chromium；
- **多窗口**只在协议层与单窗口旅程里验过（广播本身由 `ctx.emit` 的 fan-out 保证，但**没有同时开两个**
  真实 Tauri 窗口并观察**两边同时更新**）；
- **门只覆盖「写目标」的五个 handler**：别的域若有同类的「写了不广播」，这条门看不到；
- P-176 的 `goal_completed` 事件仍不存在。