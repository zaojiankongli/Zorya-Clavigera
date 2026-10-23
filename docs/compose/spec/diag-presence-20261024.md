---
feature: diag-presence
status: 已实现并复测（P-145，在场信号的产品面）
updated: 2026-10-24
---

# P-145：在场信号终于在界面里有一个读面

## 1. 缺的是什么

P-134 加了只观测窗口的在场信号 ✓，P-137 加了 `presence.status` 这个读命令 ✓——但这个读
**没有任何界面在读它** ✗。从用户的角度看，它仍然是**只写**的 ✗：

- 出问题的人会去「设置 · 诊断」问「这个应用到底看见我了吗」✓，那里没有这一行 ✗；
- 一个悄悄停止上报的窗口，与「没有人开过窗口」，在**任何界面**上都分不开 ✗。

## 2. 这一片做了什么

**只加一行** ✓：`diag.get` 的载荷多一个 `presence` ✓（有 store 时给 `{windows, continuous_minutes}` ✓，
没有时给 `null` ✓），诊断页把它读成「屏幕在场：连续可见 N 分钟（主窗、浮窗）」 ✓。

- **`null` 不写成 0** ✓：「0 分钟」是**量到 0** ✓，「没量到」是另一件事 ✓——这两者在诊断页上必须长得不一样 ✓；
- **窗口名翻译** ✓：`main` → 主窗 ✓、`float` → 浮窗 ✓、其它**原样显示** ✓（壳不替 Core 编名字 ✓）；
- **读失败不让诊断页失败** ✓（与同页的 clock 读同一条纪律 ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_diag_presence.py -q
4 passed          # 载荷带真读数 / 无 store 时是 null 不是 0 / 面板翻译窗口名 / 旅程断言

$ cd core && uv run python scripts/e2e_ui.py
PASS  settings: diag      # 含「连续可见 N 分钟」与「主窗」两条断言
shell ui e2e passed 20 step(s) / SHELL_UI_E2E_OK

$ cd shell && pnpm lint && pnpm build
exit=0            # vue-tsc --noEmit 过
```

**两条负对照**：

| 负对照 | 改动 | 结果 |
|---|---|---|
| 静态 | 删掉诊断页那一行 | `test_the_panel_names_the_windows_it_is_holding` 红 ✓ |
| 真浏览器 | 同上，跑 `e2e_ui` | 诊断那一步超时（`waiting for locator([data-testid=diag-presence])`）✓；还原后 20 步全过 ✓ |

## 4. 边界（这一片**没有**证明的）

- **只证明「有一个读数」** ✓：诊断页不解释「这个数字意味着什么」✗（也不是它该干的事 ✓）；
- **e2e 里的数字必然很小** ✓（页面刚加载 ✓，不去断言具体值 ✓——那是假精确 ✗）；
- **浮窗的在场**仍只在 `e2e_float` 的第二条 WS 上断言 ✓（诊断页只显示窗口名 ✓，`float` 出现在那里
  没有在旅程里断言 ✗）；
- **没有真机目视** ✗。

## 5. 来源

- 承接：`docs/compose/spec/screen-presence-20261024.md`（P-134：**信号** ✓）、
  `docs/compose/spec/presence-read-and-proof-20261024.md`（P-137：**读命令** ✓）
- 存根：`core/src/sora/ipc/handlers/system.py`（`diag_get` 带 `presence` ✓）、
  `shell/src/components/SettingsPanel.vue`（`diag-presence` 行 ✓）、`shell/e2e/ui.e2e.mjs`（诊断步 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-145
