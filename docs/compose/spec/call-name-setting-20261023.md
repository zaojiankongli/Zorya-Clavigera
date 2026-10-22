---
feature: call-name-setting
status: 已实现并复测（P-119，人格那一列；G-03 的最后一块）
updated: 2026-10-23
---

# P-119：称呼可以由人自己设定

## 1. 缺的是什么

人格标尺的称呼列写着「**亲密 → 自定义**」 ✓（character.md ✓）。可引擎只有两条路：
**onboarding 的昵称** ✓、或**聊天里说「叫我小策」** ✓（编码成 `name` 事实 ✓）——
**设置里没有任何入口** ✗。所以"自定义"只在**某次聊天恰好说过**时才存在 ✗，
而且 **用户不知道它存在** ✗（**审计 G-03 的最后一块** ✓）。

## 2. 这一片做了什么（入口，不是第二个真相源）

- **两条命令** ✓：`relationship.call_name.get` ✓ / `relationship.call_name.set` ✓
  （协议重新生成 ✓）。
- **set 写入的是和聊天同一种事实** ✓：**一条 evidence 行**（`source="user_setting"` ✓，
  「用户在设置里把称呼改成「小策」」 ✓）+ **同一条 `name` 断言** ✓（`subject="user"` ✓）——
  **不是第二份状态** ✓。
- **get 走和提示词同一个解析器** ✓（`cognition.prompt_nickname` ✓）：
  所以**之后在聊天里说「叫我阿策」仍然会赢** ✓（**一条事实** ✓，测试钉住 ✓）；
  没有事实时回落到 onboarding 昵称 ✓。
- **校验** ✓：**空白 / 超过 16 字 / 控制字符**一律拒绝 ✓（`invalid_name` ✓），
  名字前后引号与多余空白会被去掉 ✓。
- **壳的一个入口** ✓（`AddressCard.vue` ✓，挂在「你们的事」那一排 ✓）：
  显示当前称呼 ✓、输入框 ✓、「记住」 ✓、保存成功的提示 ✓；
  **文案自己说清楚**：不去用了就在聊天里跟她说一声，**那个会覆盖这里** ✓。
- **浏览器旅程真的走一遍** ✓（`e2e_ui` **第 18 步** ✓）：真 Core + 真 WS + 真浏览器里
  **填入「小策」→ 点记住 → 用 Core 自己的解析器读回「小策」** ✓。

## 3. 门禁

- `tests/test_call_name_setting.py` **4 项** ✓：**没有事实时用 onboarding 昵称** ✓、
  **设置写入并读回、且证据有来源** ✓、**之后聊天的纠正会覆盖设置** ✓、
  **坏名字被拒** ✓。
- `tests/test_call_name_surface.py` **2 项** ✓：**卡片真的挂上** ✓、
  **两条命令都被调用且文案承认聊天会覆盖** ✓。
- **协议重新生成** ✓（`envelope.ts` ✓）；**壳构建** ✓（22 bundle ✓、SHELL_BUILD_OK ✓）。
- **浏览器 e2e** ✓：`e2e_ui` **18 步** ✓（**+1 就是设置称呼这一步** ✓，**无页错误** ✓）。
- **一处被门禁抓住的遗漏** ✓：新错误码 `invalid_name` 没有中文句子 ✓，
  `test_core_error_text_covers_codes` **当场红** ✓——补进
  `shell/src/lib/coreErrorText.ts`（「这个名字不太合适，换一个吧」 ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3568 passed, 9 skipped, 2 warnings in 1116.67s (0:18:36)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3577** ✓（含 9 skipped ✓）；
  **+6 正好是这一轮新加的两个文件** ✓，**没有一项倒退** ✓；上一轮 **3562 passed** ✓（P-118 ✓））。

## 4. 边界（这一片**没有**证明的）

- **只有"名字"这一件事** ✓：`name` 事实 ✓；**设置里没有"清除"按钮** ✗——
  想换就覆盖 ✓，想禁用某个叫法可以在聊天里说「别叫我 X」 ✓（`name_avoid` ✓，
  这条路径由记忆编码负责 ✓，**本片没在设置里做** ✗）。
- **onboarding 昵称是 fallback** ✓：设置从不改写它 ✓（它是"她第一次认识的你" ✓）。
- **覆盖方向只验了一条** ✓（聊天覆盖设置 ✓）；**设置覆盖旧聊天** ✓ 同理走 upsert ✓，
  但**没有单独的测试** ✗。
- **e2e 只验了设置这一条** ✓：**聊天里纠正的浏览器路径没有 e2e** ✗。
- **文案"像不像她/清不清楚"归人看** ✗；**没做真机目视** ✗。

## 5. 来源

- 规格：docs/persona/character.md（**称呼列：亲密 → 自定义** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-03** ✓（最后一块 ✓）
- 承接：docs/compose/spec/relationship-address-20261022.md（P-106：**随阶段的分寸** ✓）、
  docs/compose/spec/relationship-growth-20261022.md（P-113：**关系会长** ✓）
- 存根：core/src/sora/ipc/handlers/self_model.py（**两条命令** ✓）、
  core/src/sora/protocol/messages.py（**协议** ✓）、
  shell/src/components/AddressCard.vue（新 ✓）、shell/src/App.vue ✓、
  shell/e2e/ui.e2e.mjs（**第 18 步** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-119
