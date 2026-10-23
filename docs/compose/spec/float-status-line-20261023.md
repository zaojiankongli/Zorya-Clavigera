---
feature: float-status-line
status: 已实现并复测（P-133，壳那一条线）
updated: 2026-10-23
---

# P-133：浮窗也有她的状态行

## 1. 缺的是什么

P-131 让「她正在忙」有一句话可说 ✓，可那句话挂在**主窗**的对话标题里 ✓（`App.vue` 的
`conversation-heading` ✓）。浮窗（桌面陪伴，380×600 ✓）**只有一个聊天面板，没有标题** ✗
——于是同一个状态在**最需要它的那个窗口看不见** ✗。慢首字的「等一下」提示在浮窗里也一样
看不见 ✗（它同样只挂在主窗标题上 ✓）。

## 2. 这一片做了什么

- `ChatPane` 收一个**可选**的 `statusLine` ✓，在**输入框上方**渲染成一行灰字 ✓
  （`data-testid="chat-status"` ✓、`role="status"` ✓）；**没传或空串就什么都不渲染** ✓
  （`v-if` ✓，主窗不受影响 ✓）。
- `FloatApp` 把 `awayLine || typingLine` 传进去 ✓（她自己的话优先 ✓；两句都为空就静默 ✓）。
- **不是消息** ✓：不进日志 ✓、不进历史 ✓（刷新后不会出现 ✓）、不新增数据库行 ✓。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_float_status_line.py -q
3 passed          # 面板声明+渲染在输入框上方 / 浮窗真的传了 / 空串不渲染

$ cd shell && pnpm lint && pnpm build
exit=0            # vue-tsc --noEmit 过；22 bundle

$ cd core && uv run python scripts/e2e_float.py
SHELL_FLOAT_E2E_OK   (5 步，无页错误；composer 在 380x600 里仍可达)
```

**负对照**：把浮窗的 `:status-line="statusLine"` 去掉，
`test_the_float_window_passes_her_own_words_through` 当场红 ✓；补回后 6 passed ✓
（含 P-131 的三条 ✓）。

## 4. 边界（这一片**没有**证明的）

- **没有 e2e 断言这行真的出现** ✗：要它出现得有「忙 / 慢首字」的真实状态 ✓，
  `e2e_float` 走的是即时模式 ✓；这一片靠壳的静态接线测试 ✓ + 浮窗旅程不回归 ✓。
- **主窗没有改成同一套** ✓：它本来就有那行 ✓，这一片只补浮窗 ✗。
- **长文本会换行** ✓（`overflow-wrap: anywhere` ✓），**没有做省略/截断** ✗。
- **没做真机目视** ✗。

## 5. 来源

- 承接：`docs/compose/spec/busy-notice-20261023.md`（P-131：**这句的状态对** ✓，
  **浮窗没显示** ✗）、`docs/compose/spec/slow-reply-notice-20261022.md`（P-109：同一行 ✓）
- 存根：`shell/src/components/ChatPane.vue`（`statusLine` ✓）、`shell/src/FloatApp.vue`（传入 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-133