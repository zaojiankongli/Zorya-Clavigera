---
feature: presentation-reset-surface
status: 已实现并复测（P-152，外观/姿态那一条线）
updated: 2026-10-24
---

# P-152：她的姿态可以复位

## 1. 缺的是什么

她的表情 / 动作 / 口型来自 Core 的语义 Presentation ✓（ADR：壳只渲染 ✓）；壳**从来没有任何复位入口** ✗：
一次被打断的回合、一个没走完的动作，就可能把她留在一个姿态里 ✓，除**重启 Core** 之外没有别的办法 ✗。

`presentation.reset` 一直在协议里 ✓、Core 里也有实现 ✓（回到默认姿态 ✓，保留 renderer ✓），**壳里没有调用者** ✗
——同一族「能力在，入口不在」✓（P-142 / P-146 / P-147 / P-148 ✓）。

## 2. 这一片做了什么

一个**复位**按钮 ✓，刻意与主题/场景选择器分开 ✓：那些是**应用的样子** ✓，这个是**她的姿态** ✓。

- 文案**说清它不改什么** ✓：「这不会改变她的外观、记忆或情绪记录」✓（复位一个姿态不是重置一个人 ✓）；
- 成功显示「她回到默认姿态了。」✓；失败**显示 Core 的句子** ✓（不重试、不静默 ✗）；
- `App.vue` 把 socket 与登录状态传进去 ✓（否则按钮是死的 ✓）。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_presentation_reset_surface.py ../tests/test_shell_command_names.py -q
7 passed          # 按钮 + 声明的命令 / 「不改什么」的那句话 / App 传 socket / 旅程点它并读回报

$ cd core && uv run python scripts/e2e_appearance.py
PASS  her posture can be reset without restarting Core
appearance e2e passed 15 step(s) / APPEARANCE_UI_E2E_OK      (14 -> 15)

$ cd core && uv run python scripts/perf_all.py --component shell
15 个成员全绿（含这一步之后的 e2e_appearance 10.2s） / PERF_ALL_OK

$ cd shell && pnpm lint && pnpm build
exit=0
```

**负对照**：把命令名改成 `presentation.Reset` ✓ → 两条红 ✓（面板那条 + `test_shell_command_names` ✓）；
改回后 7 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **没有证明「复位能修好一个真的卡住的渲染」** ✗：Core 侧复位是确定的 ✓，但**壳的 Live2D 渲染器**是否
  会因此回到中位 ✓，这一片没有制造过「卡住」的状态 ✓，所以只是接线 + 一次真实点击 ✓；
- **按钮在外观页** ✓，而姿态是**顶层**的 ✓：如果一个窗口正显示着陪伴场景 ✓，用户要先去设置 ✓——
  这不是最优位置 ✓（更贴的是场景旁边 ✓），但这一片选择了「与外观设置同页」以保持面板内聚 ✓；
- **没有真机目视** ✗。

## 5. 来源

- 能力：`core/src/sora/presence/presentation.py`（`apply_patch` / `default_presentation` ✓）、
  `core/src/sora/ipc/handlers/presentation.py`（`presentation_reset` ✓）
- 存根：`shell/src/components/AppearanceSettings.vue`（`presentation-reset` ✓）、`shell/src/App.vue`（传 socket ✓）、
  `shell/e2e/appearance.e2e.mjs`（点击 + 回报 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-152
