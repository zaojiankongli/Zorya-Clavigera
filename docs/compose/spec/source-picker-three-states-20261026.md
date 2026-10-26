---
feature: source-picker-three-states
status: 已实现并复测（P-229：来源选择器的三种状态，每一种都说话）
updated: 2026-10-26
---

# P-229：来源选择器的三种状态，每一种都说话

## 1. 缺的是什么

P-228 给「下一步来源」选择器加了「显示 N 条可选来源」。但我试着在旅程里证明它时**失败了两次**，
调试后才发现真正的问题不是断言写错，而是**选择器有第三种状态从来没有被测试看见**：

- `n > 0` → 有 P-228 的那一行；
- **没有对话作用域** → **什么也不显示**（旧行为）；
- **有对话、但没有可引用证据** → 有一句「还没有可引用的来源」，**却没有钩子**，测试无法断言它。

## 2. 这一片做了什么

- 三个状态各自有了钩子与说法：`evidence-no-scope`（还没有打开任何对话，所以选不到来源）／
  `evidence-empty`（这段对话里还没有可引用的来源）／`evidence-shown`（显示 N 条…）；
- 旅程 `life-project` 补一条：它落在**中间那个状态**，断言选择器**说出为什么是空的**——
  这个状态过去是「有文字但没钩子」，测试根本看不见。

## 3. 门禁（实跑）

    $ cd core && uv run python scripts/e2e_life_project.py
    PASS  the source picker says when a conversation has nothing citable
    LIFE_PROJECT_E2E_OK 17 step(s)     (16 -> 17)

    $ cd core && uv run pytest -c pytest.ini ../tests/test_shell_testid_inventory.py -q
    4 passed          # 钩子 281 / 被引用 192 / STATIC_ONLY 10

## 4. 三次失败（都记下来，因为读书的都是下一次的我）

1. 把断言放进 `inner-space`：那一页**没有对话作用域**，`citableSources` 恒为空、连「空」那句话都不出现；
2. 放进 `life-project` 但在项目选中之前：面板还是列表态，`innerText` 只有 `PROJECTS`；
3. 找到位置了，却用 `projects.getByTestId(...)` 去查——**选择器不在面板根节点下**；改成 `page.getByTestId` 之后，
   才看到真正的状态是「有对话、没有可引用证据」。

## 5. 边界（这一片**没有**证明的）

- **`n > 0` 那一支仍然没有浏览器证据**（P-228 的边界依旧）：旅程里那段对话没有任何可引用证据；
- **`evidence-no-scope` 也没有证据**：这个视图里 `conversationId` 总是有值；
- **没有「给对话造出 9 条证据」的能力**：要证明「更早的没列出」，需要在旅程里连续记录 9 条以上可引用事件；
- 移动端与视觉没做。