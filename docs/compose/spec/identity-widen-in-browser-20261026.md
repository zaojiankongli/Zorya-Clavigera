---
feature: identity-widen-in-browser
status: 已实现并复测（P-222：「看更早的版本」第一次真的被点开）
updated: 2026-10-26
---

# P-222：「看更早的版本」第一次真的被点开

## 1. 缺的是什么

版本历史有**两个窗口**：默认 20，点「看更早的版本」换成 100。第一条路径刚刚有了浏览器证据（P-221），
**第二条从来没有**——`identity-show-older` 一直在 `ASSERTED_ELSEWHERE`（「行为被测过，但断言走的是别处」），
而它需要的条件（**20 版以上**）旅程里从来没造出来过。

## 2. 这一片做了什么

- 旅程在身份步骤里**连推 20 次 `identity.drift`**，把版本数推过窗口上限；
- 点 `identity-refresh` 后断言列表**恰好 20 行**（窗口满）；
- 点 `identity-show-older`，断言列表**超过 20 行**，且「显示 N 版」里的 **N 跟着变**（加宽后那句话仍说真话）；
- 钩子账本里 `identity-show-older` 从 `ASSERTED_ELSEWHERE` **移除**：被引用 187→**188**、`ASSERTED_ELSEWHERE` 45→**44**。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_ui.py
    PASS  the identity history says how many versions it is showing
    PASS  the identity window can read older versions on request
    UI_E2E_OK

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_testid_inventory.py -q
    4 passed          # 钩子 273 / 被引用 188 / STATIC_ONLY 6 / ASSERTED_ELSEWHERE 44

## 4. 边界（这一片**没有**证明的）

- **只到 21 版**：100 的上限本身没有被碰到（要造 101 版，旅程会慢很多）；
- **没有断言列表内容**：只数了行数，没核对最老那版是哪一条；
- **加宽后没有回退到默认窗口**：`identityShowOlder` 一旦为真就一直是 100，界面没有「收起」；
- **`identity.drift` 连推 20 次**是测试手段，不是产品行为：真实漂移是低频的；
- 移动端与视觉没做。