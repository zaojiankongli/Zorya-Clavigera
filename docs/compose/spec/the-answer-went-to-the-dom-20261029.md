---
feature: 「写今天这一页」按下去什么都不变——答案只存在 data 属性里，人看不见
status: done（用户可见缺陷）；含旅程断言与负对照
updated: 2026-10-29
---

# P-344 按钮的答案写给了 DOM，没写给人

## 1. 我是怎么找到的

这一轮本来想给日记补一条浏览器旅程（担心「卡片显示真实条目」没覆盖）。查了三处，**都已有覆盖**：

| 面 | 谁覆盖 |
|---|---|
| 空状态「她还没写过」 | `ui.e2e.mjs` 4f |
| 按下按钮写出记录页 | `inner-space.e2e.mjs`（等真实回答、读 `data-source-kind`）|
| 「看那天」读到不存在的日子 | `inner-space.e2e.mjs`（`diary-get-empty`）|

**所以原计划落空**——但这轮因此把 `DiaryCard.vue` 从头读了一遍，于是看到了另一件事。

## 2. 缺陷

`writeNow()` 的注释写着（P-254/P-256）：

> A button that does nothing must be distinguishable from one whose answer was "nothing to
> write".

它的做法是把回答写进 **`data-diary-last-write`** 这个属性：`{started:true}` → `{type, written,
kind}` 或 `{error}`。**测试能读，人不能读。**

于是今天的实际情况是：

- 今天没有任何 `life_day` 记录（例如零 Provider 新装、自主性关着）；
- 用户展开日记卡片，按「写今天这一页」；
- Core 如实回答 `written: false`；
- **卡片上什么都没变。** 按钮还在原地，没有页面、没有错误、没有一句话。

`life_day` 行只在 `author == "companion"` 时写（`activity_execution.py:1826`——「**用户驱动的步骤不是她的
一天**」），所以这个状态在**手动操作**下很常见，而旅程跑的正是手动步骤。

## 3. 改法

`writeNow()` 在收到 `written: false` 后设一句 `writeNote`，模板渲染出来：

```
今天没有值得写下来的事，她没有写。
```

- **只在 `!today` 时显示**（写出页面时这句话不该出现）；
- **每次点击先清空**（否则旧答案会挂在新一次尝试上）；
- **不是错误样式**：它不是失败，是「今天没有」。

## 4. 旅程断言（这才是原来缺的那一段）

`ui.e2e.mjs` 的空数据目录旅程里加一步：按按钮 → 等 `diary-write-answer` → **要求它包含「没有值得写」**
→ 并断言 `diary-today` 的数量为 0（**不能凭空造出一页**）。

## 5. 验证

```
$ uv run python scripts/shell_lint.py   -> SHELL_LINT_OK
$ uv run python scripts/shell_build.py  -> SHELL_BUILD_OK
$ uv run python scripts/e2e_ui.py       -> shell ui e2e passed 32 step(s) / SHELL_UI_E2E_OK
```

**负对照（实跑）**：把模板里那句删掉、重建壳、再跑同一条旅程 →

```
UI_E2E_FAIL locator.waitFor: Timeout 30000ms exceeded.
SHELL_UI_E2E_FAILED
```

恢复后重新 32 步通过。

## 6. 边界

- **只在空数据目录里验过**：`written:false` 还有另一种原因（今天已有页面 → `maybe_write` 直接返回
  `None`），那时按钮根本不该出现（`v-if="!today"`），所以那条路径不会经过这句话。**我没有单独验证
  它。**
- **文案是新写的**：`今天没有值得写下来的事，她没有写。` 与空状态那句（`…她就不写。`）刻意接近但
  **不完全一致**；两句话是否该合并成一句，我没有决定。
- **`writeNote` 不会被持久化**：刷新后消失。**这是有意的**（它是「刚才那次点击的回答」，不是状态），
  但刷新后就再也看不到那句话了。
- **没有覆盖「写成功」之后按钮消失**这条路径的 UI 断言**：`inner-space.e2e` 断言了 `diary-today`
  出现，但没有断言按钮消失。
- **无真机**；壳只在浏览器旅程里验过，没有跑 Tauri 原生窗口。