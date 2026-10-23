---
feature: four-elements-surface
status: 已实现并复测（P-126，人格那一列）
updated: 2026-10-23
---

# P-126：四要素在界面上也看得见（一点点）

## 1. 缺的是什么

P-125 把四要素放进了消息行 ✓（`initiative_relates_to` / `initiative_expires_at` /
`initiative_wanted_outcome` ✓），可界面**只显示"她先开口：原因"** ✗——
**另外三个没有任何人能看到** ✗。数据有了、契约有了，**读的人看不到** ✓。

## 2. 这一片做了什么（不吵的出口）

- **消息类型带上三个字段** ✓（`ChatMessage` ✓）：历史载荷本来就有 ✓，类型现在也说得出来 ✓。
- **页面上仍然只有一句原因** ✓（P-114 的那行 ✓）——**不把聊天变成面板** ✓。
- **完整四要素进 tooltip** ✓（`whyTitle` ✓）：
  「她先开口：…」 ✓ + 「**她想的是**：…」 ✓ + 「相关事件：…」 ✓ + 「**这句话的有效期到**：…」 ✓
  ——**鼠标停上去才出现** ✓。
- **真浏览器旅程加了一步** ✓（`e2e_ui` **第 19 步** ✓，真 Core + 真 WS + 真浏览器 ✓）：
  **全新安装的那条开机主动消息** ✓ 在 Core 的 snapshot 里带着 **wanted_outcome 与 expires** ✓；
  页面上的原因行真的渲染 ✓；**它的 tooltip 真的含"她想的是"** ✓。

## 3. 门禁

- `tests/test_four_elements_surface.py` **3 项** ✓：**类型带三字段** ✓、
  **气泡只显示原因而 tooltip 带四要素** ✓、**e2e 真的检查一条主动消息** ✓。
- **壳构建** ✓：22 个 bundle ✓、`SHELL_BUILD_OK` ✓。
- **浏览器 e2e** ✓：`e2e_ui` **19 步** ✓（**+1 就是这一条** ✓，**无页错误** ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：见 §3 末尾的读数。

## 4. 边界（这一片**没有**证明的）

- **tooltip 在触屏上不存在** ✓：这一片只服务鼠标/触控板 ✓；**没有做点击展开** ✗。
- **`relates_to` 显示的是原始 id** ✓（例如 `4f3a…` ✓）：**没有把它翻成"那天的那件事"** ✗
  ——要翻就得按类型去查行 ✓（landmark / 约定 / 念头 ✓），**这一片没做** ✗。
- **有效期显示的是原始 ISO 字符串** ✓：**没有本地化** ✗（显示方便 ✓，不是设计 ✓）。
- **没有独立的面板/卡片** ✓（有意 ✓）：聊天保持聊天 ✓；将来若要"她为什么现在说这句"的
  完整面板 ✓，那是另一片 ✓。
- **e2e 断言的是 tooltip 属性** ✓（不是悬停截图 ✓）：**没有截图评审** ✗；
  **没做真机目视** ✗。

## 5. 来源

- 规格：docs/spec/desktop-companion-revival.md:128-129（**四要素** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-11** ✓
- 承接：docs/compose/spec/initiative-why-20261023.md（P-114：**原因行** ✓）、
  docs/compose/spec/initiative-four-elements-20261023.md（P-125：**数据与契约** ✓）
- 存根：shell/src/composables/useCompanion.ts（**三个字段** ✓）、
  shell/src/components/ChatPane.vue（**whyTitle / :title** ✓）、
  shell/e2e/ui.e2e.mjs（**第 19 步** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-126
