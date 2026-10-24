---
feature: identity-comparison-surface
status: 已实现并复测（P-154，身份那一条线）
updated: 2026-10-24
---

# P-154：两版身份可以对比

## 1. 缺的是什么

`identity.compare` 与 `history` / `revert` 一样 ✓，一直在协议里 ✓、Core 里有实现 ✓（token 差异 ✓、
drift 关联 ✓），壳里没有调用者 ✗。P-153 让版本可看、可回 ✓，但**「她变了什么」**只能靠人逐字读两版 ✗。

## 2. 这一片做了什么

每一条**非当前**版本多一个「和现在比」✓ → `identity.compare {from_version, to_version: current}` ✓ →
对比块显示：

- 「多了：…」「少了：…」✓（最多 8 个词，超出说「等 N 个」✓）；
- 两边都没有增删 → 「措辞没有增删（也许只改了备注）。」✓；
- 这两个版本之间记过一次变动 → 「这两个版本之间记过一次变动。」✓（**不显示 severity 数值** ✓）；
- **刻意不显示重合百分比** ✓：`token_overlap` 是措辞相似度 ✓，在她的身份旁边放一个数字，正是这个项目
  拒绝做的那种「分数」✗。词是事实 ✓，让人自己判断 ✓——e2e 甚至断言这块**不含 `%`** ✓。

## 3. 门禁（实跑）

```text
$ cd core && uv run pytest -c pytest.ini ../tests/test_identity_comparison_surface.py ../tests/test_shell_command_names.py -q
6 passed          # 命令 + 两个 testid / 只显示词与 drift 句、不含分数 / 空差异有话说 / 旅程禁百分比

$ cd core && uv run python scripts/e2e_ui.py
PASS  settings: two identity versions can be compared
shell ui e2e passed 23 step(s) / SHELL_UI_E2E_OK      (22 -> 23)

$ cd shell && pnpm lint && pnpm build
exit=0
```

**负对照**：把命令名改成 `identity.Compare` ✓ → 两条红 ✓（面板那条 + `test_shell_command_names` ✓）；
改回后 6 passed ✓。

## 4. 边界（这一片**没有**证明的）

- **没有展示重合度** ✓（这是有意的 ✓），所以「两个版本的措辞有多接近」这件事**在界面上不可读** ✗——
  只能从「多了/少了」自己判断 ✓；
- **只与当前版对比** ✓：没有「任选两版对比」✗（Core 的 `compare` 支持任意两版 ✓，但界面只给了一个方向 ✓）；
- **token 是 Core 的分词** ✓：中文按字/词切 ✓，界面**原样显示** ✓、不重新分词 ✓；
- **没有真机目视** ✗。

## 5. 来源

- 能力：`core/src/sora/cognition/care_identity.py`（`compare` ✓：`added_tokens` / `removed_tokens` /
  `token_overlap` / `drift_recorded` ✓）
- 存根：`shell/src/components/SettingsPanel.vue`（`identity-compare` / `identity-comparison` ✓）、
  `shell/e2e/ui.e2e.mjs`（对比步 ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-154
