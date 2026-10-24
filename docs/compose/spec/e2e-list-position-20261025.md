---
feature: e2e-list-position
status: 已实现并复测（P-175：列表位置假设要能自证；修掉一处真险的 `.last()`）
updated: 2026-10-25
---

# P-175：列表位置假设要能自证

## 1. 这一片接的是 P-168 的另一半

P-168 与 P-174 讲的是同一件事的两半：

- **P-174**：断言点名「那个按钮」，而不是「那一行」；
- **P-168 / 本片**：断言点名「最后一个」，而不是「那一个」。

P-168 当时是**修了一处**（`chat-time` 的 `.last()`），没有把这一类变成门。这一片补上。

## 2. 门：`.last()` 必须带锚，或者在白名单里说明为什么安全

`tests/test_e2e_list_position.py`：

- 旅程里出现 `.last()` 时，同一个表达式附近必须有**锚**：文本锚（`hasText`）、结构锚（`:has(`）、
  或 `filter(` / `getByTestId`；
- 否则必须进**白名单**，且白名单每条写清**为什么这里安全**（测试会检查理由不是空话）；
- 门的**自检**：一个裸的 `.locator(".chat-row").last()` 必须被判红；带 `hasText` 的链必须通过。

白名单目前两条，都是可核对的断言：

| 文件 | 为什么安全 |
|---|---|
| `memory.e2e.mjs` | 用户行只被这个 helper 追加，且上一行刚断言过「用户行数 +1」 |
| `ui.e2e.mjs` | 身份版本是 Core 给的静态有序列表（最旧一条），没有东西在它后面追加 |

## 3. 顺带修掉一处**真险**的

`model-failure.e2e.mjs` 用 `.chat-row.assistant.last()` 断言「失败那轮没有气泡」。**她的开场白也是
assistant 行**；只要有一条消息在失败之后落地，`.last()` 就变成那条——断言会去读**她的气泡**。

改成锚在**带运行错误标记的那一行**：

    const failedRow = page.locator('.chat-row.assistant:has([data-testid="chat-run-error"])');
    assert.equal(await failedRow.locator(".chat-body").count(), 0);

## 4. 门禁（实跑）

    $ cd core && uv run pytest -c pytest.ini ../tests/test_e2e_list_position.py -q
    4 passed          # 位置必须带锚 / 白名单要有理由 / 失败行结构锚定 / 门能红（自检）

    $ cd core && uv run python scripts/e2e_model_failure.py
    model-failure e2e passed 7 step(s) / MODEL_FAILURE_UI_E2E_OK

**负对照**：把 `model-failure` 的结构锚改回 `.chat-row.assistant.last()` →
`test_the_failed_row_is_anchored_structurally` 当场红；还原后 4 passed、旅程 7 步绿。

## 5. 边界（这一片**没有**证明的）

- **白名单是两条人工判断**：如果哪天用户行能被别处追加，`memory` 那条就不成立了，门不会自己发现；
- **门只认字面锚**：用变量提前存好的锚（`const row = ...hasText...)` 再 `.last()`）会被误判为裸位置；
- **`ui.e2e.mjs` 那两处没有改**：它们安全靠「Core 给的是静态有序列表」，这一点**只由人读代码确认**，
  没有自动化断言；
- 移动端与视觉仍没做；没有真机目视。