---
feature: identity-offer-follows-fact
status: 已实现并复测（P-224：还有一个版本可看的提议，也改成看事实）
updated: 2026-10-26
---

# P-224：还有一个版本可看的提议，也改成看事实

## 1. 缺的是什么

P-223 的边界里留着第二处**基于长度的猜测**：「看更早的版本」按钮的出现条件是
`identityHistory.length >= IDENTITY_WINDOW`——**列表看起来满了**就提供更多。这有两处会说错：

- 恰好 20 条、**没有更早的**时，按钮仍然出现（点了什么也不会多）；
- 加宽到 100 之后若恰好 100 条，按钮又出现一次，同样没有更多。

## 2. 这一片做了什么

- 条件改成 **`identityMore`**——与「显示 N 版」后面那半句来自**同一次 `limit+1` 读**；
- 旅程补一条：加宽到 21 条之后，**「看更早的版本」必须消失**（事实说没有了），再收回 20 条；
- 门 `test_no_contradictory_disclosures` 加一条断言：模板里不许再出现那个按长度判断的条件。

## 3. 顺带纠正上一片的一处说法

P-223 的边界写着「宽窗口 100 仍然没有上限披露」。**这句是错的**：`identity-shown` 后面那半句读的就是
`identityMore`，而 `more` 来自 `limit+1`，与窗口是 20 还是 100 无关——**100 条时它会说「还有更早的没列出」**。
本片没有为它改代码，只在这里更正记录。

## 4. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_ui.py
    PASS  the offer to read more disappears when there is no more
    PASS  the identity window can go back to the recent versions
    UI_E2E_OK

    $ cd core && uv run pytest -c pytest.ini ../tests/test_no_contradictory_disclosures.py ../tests/test_truncated_lists_disclose.py ../tests/test_truncated_lists_open.py -q
    9 passed

## 5. 边界（这一片**没有**证明的）

- **`identityMore` 只在最近一次读里有效**：切换窗口会重读，所以它始终对应当前窗口；但没有单独测「切换中」的时序；
- **「看更早的版本」只出现一次**：没有更多时它消失，但**没有任何地方说「已经到头了」**——
  沉默与「还有」是靠按钮的有无来区分的，这比一句话弱；
- **没有 100 条以上的数据**：`more` 在 100 这一档仍然没被真数据验证（P-222 也只到 21）；
- **`identity.drift` 连推仍是测试手段**；
- 移动端与视觉没做。