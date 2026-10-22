---
feature: initiative-stage-cap
status: 已实现并复测（P-107，人格那一列）
updated: 2026-10-22
---

# P-107：主动性的上限会随关系阶段变

## 1. 缺的是什么

人格标尺的阶段表有一列**主动性** ✓（character.md ✓）：
**陌生 极少主动 / 熟悉 一天 1–2 次 / 好友 一天 3–5 次 / 亲密 更高频**。
引擎里是**全阶段同一个日上限 5** ✓（P-93 照抄的语料成本政策 ✓）——
于是**刚认识的人和很亲近的人，主动频率一样** ✗（审计 G-03 的「主动性」列 ✓）。

**两份声明在打架** ✓：成本政策说「**一天 5 条**」 ✓（**预算** ✓），
阶段表说「**更高频**」 ✓（**关系** ✓）。这一片的选择是：
**预算当硬上限赢** ✓——**阶段只能往下压** ✓，**永不越过标尺的 5 条/天** ✓。
这样**成本承诺仍然是真的** ✓，而「**不熟**」会表现为「**话更少**」 ✓。

## 2. 这一片做了什么

- **一张声明的表** ✓（`persona/initiatives.py::STAGE_DAILY_CAP` ✓）：
  **新识 1 / 朋友 2 / 挚友 4 / 默契 5** ✓——顺序照标尺 ✓，**任何一档都不越过 5** ✓。
- **一个纯函数** ✓（`daily_cap_for_stage` ✓）：**未知阶段退回标尺上限** ✓
  （**不发明一个更小的数** ✓）；返回值**永远 ≤ DAILY_INITIATIVE_CAP** ✓。
- **挑选器收一个上限** ✓（`pick_initiative(..., daily_cap=None)` ✓）：
  **不传就等于旧行为** ✓（其它调用点不用动 ✓）。
- **两个入口都接上** ✓（`initiative_speaker` ✓）：开机那句 ✓ 与**时间触发**那句 ✓
  （P-95 ✓）都按**当前阶段**的上限 ✓。
- **没有新表、没有迁移** ✓：上限是**声明的内容** ✓，不是状态 ✓。

## 3. 门禁

- `tests/test_initiative_stage_cap.py` **4 项** ✓：**四档顺序对且都不越过 5** ✓、
  **未知阶段退回上限** ✓、**挑选器在阶段上限处停下** ✓、
  **真的说话时**：**朋友 2 条后第 3 条被挡** ✓、**挚友可以到 4 条** ✓。
- **相关测试** ✓：`-k "initiative_stage_cap or initiative_speaker or time_initiatives"`
  **20 passed** ✓（**旧行为没变**：不传 `daily_cap` 时仍是 5 ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3518 passed, 9 skipped, 2 warnings in 1070.71s (0:17:50)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3527** ✓（含 9 skipped ✓）；
  **+4 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3514 passed** ✓（P-106 ✓））。

## 4. 边界（这一片**没有**证明的）

- **陌生那一档的 1 条** ✓ 是「**第一次见面**」那句 ✓（第一次启动强制按新识 ✓，P-93 ✓）；
  **陌生不会再有第二条** ✓——这就是标尺的「极少主动」 ✓。
- **「更高频」封顶在 5** ✓：标尺的「亲密 更高频」 ✓ 与语料的「一天 5 条」 ✓
  在这一片**由预算赢** ✓；要真的更高，得先改**成本政策** ✓（那是产品决定 ✓）。
- **上限不是频率** ✓：还有**冷却 45 分钟** ✓ 与**钟点窗口** ✓ 在它下面 ✓——
  cap 只是**一天最多几句** ✓，**不是「她一定会说满」** ✓。
- **只影响主动消息** ✓：普通回合、QQ 渠道、被用户搭话都不受影响 ✓。
- **模型不参与决定** ✓（语料直接抽 ✓）；**「这个频率像不像人」仍然归人看** ✓。
- **没做真机目视** ✗。

## 5. 来源

- 规格：docs/persona/character.md（**阶段表 / 主动性列** ✓）、
  docs/persona/initiatives.json（**cost_policy：一天 5 条** ✓）
- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-03** ✓
- 承接：docs/compose/spec/initiative-speaker-20261022.md（P-93：**日上限 5** ✓）、
  docs/compose/spec/time-initiatives-20261022.md（P-95：**时间触发也走同一道闸** ✓）、
  docs/compose/spec/relationship-address-20261022.md（P-106：**称呼已经随阶段** ✓）
- 存根：core/src/sora/persona/initiatives.py（**STAGE_DAILY_CAP** ✓）、
  core/src/sora/application/initiative_speaker.py（**两个入口** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-107
