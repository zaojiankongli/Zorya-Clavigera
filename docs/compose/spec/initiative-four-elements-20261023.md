---
feature: initiative-four-elements
status: 已实现并复测（P-125，人格那一列）
updated: 2026-10-23
---

# P-125：主动候选的四要素

## 1. 缺的是什么

产品规格 :128 写得很清楚 ✓：候选必须带 **原因、相关事件、有效期与希望发生的结果** ✓。
P-114 把**原因**落进了消息行 ✓（迁移 0056 ✓），**另外三个没有** ✗：
一个主动句能回答"为什么说" ✓，却回答不了"跟哪件事有关 ✓、什么时候失效 ✓、她想达成什么" ✗。

## 2. 这一片做了什么

- **希望发生的结果** ✓（`WANTED_OUTCOMES` ✓）：**15 个语料 trigger 各一句** ✓
  （「想让他早点睡。」✓、「想知道他答应的事有没有做。」✓…），
  **双向契约** ✓（新 trigger 不写愿望 → 测试红 ✓，孤儿条目也红 ✓）。
- **相关事件** ✓（`relates_to` ✓）：**纪念日 → landmark id** ✓、**到期约定 → 约定 id** ✓、
  **自己的念头 → reflection id** ✓；**钟点/回来/冷落这几句没有相关事件** ✓（`None` ✓）——
  **没有来源就不编一个 id** ✓。
- **有效期** ✓（`expires_at` ✓）：**纪念日到当天结束** ✓、**约定到宽限期结束** ✓、
  **念头到 3 天后** ✓、**钟点句到当天结束** ✓——三种来源三种窗口 ✓。
- **落在一行上** ✓：迁移 **0057** ✓ 加 `initiative_relates_to` / `initiative_expires_at` /
  `initiative_wanted_outcome` ✓；**插入写** ✓、**历史读** ✓、**snapshot 带** ✓、
  **IPC 载荷带** ✓、**广播带** ✓、**返回值带** ✓——**刷新之后四要素仍然在** ✓。
- **没有新表** ✓（只加列 ✓），**ADR §5 不用改** ✓。

## 3. 门禁

- `tests/test_initiative_four_elements.py` **4 项** ✓：**愿望表双向** ✓、
  **纪念日三处一致**（返回值/广播/历史行 ✓：relates_to = landmark id ✓、
  expires = 当天 23:59:59 ✓、wanted_outcome = 声明 ✓）、
  **约定候选的 relates_to = 约定 id、expires = due+3 天** ✓、
  **钟点句有愿望但没有相关事件、expires = 当天结束** ✓。
- **结构门禁** ✓：`-k "migration or schema or adr_tables or initiative or conversation or goal_types"`
  **180 passed** ✓（**迁移两份声明都改** ✓、位置 pin 到 0057 ✓、**只加列** ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓（**迁移计数 55 → 56** ✓）。
- 全量 pytest：**3586 passed, 9 skipped, 2 warnings in 1377.09s (0:22:57)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3595** ✓（含 9 skipped ✓）；
  **+4 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3582 passed** ✓（P-124 ✓））。

## 4. 边界（这一片**没有**证明的）

- **有效期只是记录，不是运行时闸门** ✓：候选**在说之前**用窗口筛过 ✓（P-116/118/120 的
  grace/3 天/24 小时 ✓）；说了之后 `expires_at` **不再用来撤回一句话** ✓
  （说出去的话不能假装没说 ✓）。
- **愿望是声明的，不是生成的** ✓：15 句是**人写的** ✓，**不是模型对每句话现编的** ✓。
- **relates_to 只是 id，没有外键/级联** ✓：被指向的行**被遗忘后** ✓，消息行仍然留着那个 id ✓
  ——**这是有意的** ✓（消息是历史 ✓）。P-127 起 Core 另给一句可读的
  `initiative_relates_to_text`，悬停显示「相关事件：…」；原始 id 仍然不展示，因为把行键当答案
  只是看着像回答（`tests/test_initiative_relates_text.py`）。
- **界面在这一片之后补齐**（P-126 / P-127）：气泡下面只显示「她先开口：原因」，另外三个要素
  在悬停提示里——「她想的是：…」「相关事件：…」「这句话的有效期到：…」。四要素都在，只是不占
  气泡的位置（`tests/test_four_elements_surface.py`）。
- **没有 e2e** ✗（壳与协议未改 ✓）；**没做真机目视** ✗。

## 5. 来源

- 规格：docs/spec/desktop-companion-revival.md:128-129（**四要素** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-11** ✓
- 承接：docs/compose/spec/initiative-why-20261023.md（P-114：**原因** ✓）、
  docs/compose/spec/initiative-candidates-20261023.md（P-116 ✓）、
  docs/compose/spec/initiative-reflection-source-20261023.md（P-118 ✓）、
  docs/compose/spec/return-greeting-20261023.md（P-120 ✓）
- 存根：core/src/sora/persona/initiatives.py（**WANTED_OUTCOMES** ✓）、
  core/src/sora/store/db.py（**迁移 0057** ✓）、
  core/src/sora/application/conversation.py（**三列** ✓）、
  core/src/sora/application/initiative_speaker.py（**计算与写入** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-125
