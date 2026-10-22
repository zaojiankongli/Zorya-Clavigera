---
feature: diary-surface
status: 已实现并复测（P-111，人格那一列；日记的壳那一半）
updated: 2026-10-22
---

# P-111：日记的主窗口那一面

## 1. 缺的是什么

P-110 把日记的 **Core 半边**做完了 ✓（表 + 写入器 + `diary.today`/`diary.recent` +
`diary.state` ✓）。可产品规格说**主窗口包含日记** ✓（desktop-companion-revival:137 ✓），
而壳里**一个字节都没有** ✗：命令在 Core 里答得好好的 ✓，**人在主窗口看不到任何一页** ✗
（**审计 G-09 剩下的那半** ✓）。

## 2. 这一片做了什么

- **一张卡片** ✓（`DiaryCard.vue` ✓），挂在聊天列上方那排「你们的事」里 ✓——
  **不占设置页** ✓（日记不是设置 ✓），**默认折着** ✓（日记不是信息流 ✓）。
- **今天一篇 + 以前的列表** ✓：今天那块显示 **day · stage · mood · activity** ✓、
  正文按空行分段落 ✓、**锚点** ✓；以前那些用同一批存储行 ✓（`diary.recent` 的前 10 篇 ✓）。
- **空日说清楚** ✓：没有今天那篇、也没有以前的 → **「她还没写过日记。今天没有值得写下来的事，她就不写。」** ✓
  ——**不是 spinner、不是假页面** ✓（写入器本来就拒绝编 ✓，界面照说真话 ✓）。
- **读面接上** ✓：`useCompanion` 在**连上时**读一次 ✓（`diary.today` + `diary.recent` ✓），
  之后**只认 `diary.state` 广播** ✓（`!reply.reply_to` ✓——**自己的应答不算广播** ✓，
  否则每次读都会再触发一次读 ✓）；卡片里还有个「再看看」 ✓。
- **浏览器旅程真的走一遍** ✓（`e2e_ui` ✓）：真 Core 上 **`diary.today` → entry 为 null** ✓、
  **`diary.recent` → 空数组** ✓，**卡片在页面上** ✓，点开 → **显示「还没写」** ✓。

## 3. 门禁

- `tests/test_diary_surface.py` **5 项** ✓：**卡片真的挂上**（导入 + 渲染 + 参数 ✓、
  在聊天列里 ✓）、**照存储渲染**（正文/四标签/锚点/旧页 ✓）、
  **空日说清楚**（**不是 spinner、没有编的句子** ✓）、
  **两条命令 + 广播接上**（**只认广播** ✓）、**e2e 真的走** ✓。
- **壳构建** ✓：22 个 bundle ✓、`SHELL_BUILD_OK` ✓。
- **浏览器 e2e** ✓：`e2e_ui` **17 步** ✓（**+1 就是日记这一步** ✓，**没有页错误** ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3532 passed, 9 skipped, 2 warnings in 852.49s (0:14:12)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3541** ✓（含 9 skipped ✓）；
  **+5 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3527 passed** ✓（P-110 ✓））。

## 4. 边界（这一片**没有**证明的）

- **卡片只显示存储里的行** ✓：页面内容**归 Core** ✓（壳不编、不润色、不改标签 ✓）。
- **这个数据目录里为什么是空的** ✓：**没有 Provider**（离线 ✓）、**没有记录下的一天的事** ✓、
  **自主开关关着** ✓——所以 `diary.today` 是 null 是**诚实** ✓，不是界面坏了 ✓。
  配置了 Provider 并开着自主的用户才会看到页面 ✓。
- **没有真模型成稿** ✗：仍然**没有一篇由真网关写出来的日记被人读过** ✗——
  **三条硬要求达没达到归人看** ✓（标尺那 10 篇样例 ✓）。
- **列表只取最近 10 篇** ✓，**没有翻页** ✓；**一天一条** ✓（Core 的 UNIQUE(day) ✓）。
- **排版/阅读体验没有人看过** ✗（字号、折行、长文可读性 ✓——**这一片只证明它存在且诚实** ✓）。
- **e2e 用稳定钩子** ✓（`data-testid` ✓），**没有截图评审** ✗。
- **没做真机目视** ✗。

## 5. 来源

- 规格：docs/spec/desktop-companion-revival.md（**主窗口包含日记** ✓）、
  docs/persona/diary-samples.md（**日记的样子** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-09** ✓
- 承接：docs/compose/spec/diary-core-20261022.md（P-110：**Core 半边** ✓）
- 存根：shell/src/components/DiaryCard.vue（新 ✓）、
  shell/src/composables/useCompanion.ts（**两条读命令 + 广播** ✓）、
  shell/src/App.vue（**挂在聊天列** ✓）、shell/e2e/ui.e2e.mjs（**第 17 步** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-111
