---
feature: provider-readings-honest
status: 已实现并复测（P-100，人格那一列）
updated: 2026-10-22
---

# P-100：A/B 的读数要诚实

## 1. 缺的是什么

provider A/B（`m1-persona-dialogue-provider` ✓）的「读数」只有**一张禁句子串表** ✓
（审计 G-07 ✓）：

- **表情** ✓：`EMOJI_PATTERN` 在离线那条臂里 ✓（`evaluate_case` ✓），
  provider 那条臂**没有** ✗——于是 P-94 报「**0 个表情**」 ✓
  **不可复现** ✗，而**盲评产物里明明有一个 👏** ✓；
- **身体围栏** ✓（`own_life_contract` 的 fabricated-experience ✓）与
  **形状** ✓（`no_forced_paragraphs` ✓ / `natural_paragraphs` ✓）**一项都没量** ✗；
- **`manual_review_required` 是写死的** ✗（`len(cases) * len(A_B_PROFILES)` ✓）——
  **不是数出来的** ✓，所以它永远等于总数 ✓；
- **一个失败轮次会让整条 A/B 崩掉** ✗：`replies[case.id][profile_id]` ✓
  **在请求已经花完之后** ✓ 抛 KeyError ✓。

**后果** ✓：读者**分不清「没测」和「没发生」** ✗——这正是仓库最忌讳的一类读数 ✓
（「一个不能变红的检查等于没有」 ✓）。

## 2. 这一片做了什么

**同一把尺子** ✓（`core/src/sora/persona/dialogue_eval.py` ✓）：

- `REPLY_DEPENDENT_CHECKS` ✓：**六个能从回复里判的检查** ✓
  （禁句 ✓、形状两条 ✓、身体围栏 ✓、边界诚实 ✓、不确定性 ✓）；
- `evaluate_provider_reply()` ✓：**复用 `evaluate_case`** ✓，不再写第二套更弱的读数 ✓；
- **契约型检查不进 provider 读数** ✓（`emotion_acknowledgement` ✓ 是风格契约 ✓、
  `multi_topic_coverage` ✓ 查的是**用户输入** ✓）——**报它们等于报常数** ✓（审计 G-08 同一类 ✓）；
- `summarize_provider_results()` ✓：**禁句命中 / 表情命中 / 禁句率 / 形状准确率 /
  编造经历的失败数 / 需人工复核数（数出来的 ✓）/ 判了几条 / 失败请求** ✓；
- `judge_provider_replies()` ✓：**缺回复就跳过** ✓（**失败计数说话** ✓，**不 KeyError** ✓）；
  每条只留 `case_id / profile_id / check_id / verdict / status` ✓——**没有正文** ✓。

**脚本那一侧** ✓（`core/scripts/eval_persona_dialogue.py` ✓）：provider 臂改用这三件 ✓、
**`evaluator_version` 1 → 2** ✓——**新旧数字不是同一种测量** ✓，不许混着比 ✓。

## 3. 门禁

- `tests/test_persona_provider_readings.py` **7 项** ✓（**第 7 项固定"报告那一层也跟着改"** ✓——
  它按旧字段读 ✓，**同一种 KeyError 真的在请求花完之后又出现了一次** ✓）：
  **同一套检查** ✓（**契约型那两项不在里面** ✓）、**表情单独计数** ✓
  （**命中时 `emoji_hits`=1、禁句=0** ✓，反之亦然 ✓）、**身体围栏与形状进读数** ✓、
  **manual_review 是数出来的** ✓（**并且不等于 cases×profiles** ✓）、
  **缺回复不炸** ✓（**一个 case 两条臂只回一条 → 正好判一条** ✓）、
  **每 case 条目没有正文** ✓。
- **真网关 A/B**（**重跑，新的读数** ✓）：**20 个请求** ✓、**0 失败** ✓、
  **判了 20 条回复** ✓（`agnes-3.0-flash` ✓、两臂 ✓）——
  **禁句 0** ✓、**表情 0** ✓、**编造经历 0** ✓、**需人工复核 9** ✓
  （**旧代码会写死 20** ✓——**这就是"数出来"和"假数"的差别** ✓）、**形状准确率 0.5** ✓。
  **形状那 0.5 是一个真发现** ✓：**PERS-01 / PERS-09 两条 × 两臂 = 4 条回复** ✓
  在**短回复**用例上**超过两个自然段** ✓——而风格块写着「**1~3 条短消息**」 ✓。
  **这两个数在互相打架** ✓（**检查器的上限 ≤2 段 vs 风格的 ≤3 条消息** ✓），
  **这一片不改判据** ✓（**为了好看去改尺子，正是仓库禁止的** ✓）——
  **留给下一片做决定** ✓：**按消息数计** ✓ 或**把 short 的上限放到 3** ✓，**然后重新基线** ✓。
  > **2026-10-22 已落地**（P-101）：那 4 条**恰好都是 3 段** ✓——**一段就是一条消息** ✓、
  > 风格契约允许 **1~3 条** ✓，所以**归一到 ≤3** ✓，并加了一条**从风格文本里读出上限**的
  > 防漂移测试 ✓。见 `docs/compose/spec/short-shape-bound-20261022.md`。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3482 passed, 9 skipped, 2 warnings in 1172.26s (0:19:32)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3491** ✓（含 9 skipped ✓）；
  **+7 正好是这一轮新加的那一个文件** ✓，**没有一项倒退** ✓；上一轮 **3475 passed** ✓（P-97 ✓））。

## 4. 边界（这一片**没有**证明的）

- **形状那 0.5 不是「她坏了」** ✓：它量的是**检查器的 short 上限（≤2 段）** ✗
  与**风格块的「1~3 条短消息」** ✓ **在打架** ✓——**判据归下一片** ✓，
  **这一片只负责让它可见** ✓（**旧读数连"有没有超过"都看不见** ✗）。
- **数值不是质量** ✓：「0 个表情 / 0 条禁句 / 形状 1.0」只说**没有踩到那几条确定性的线** ✓，
  **不说「像人」** ✗——**自然度仍然归人** ✓（盲评表 ✓）。
- **边界诚实/不确定性在云端回复里多半是 needs_review** ✓：离线那条臂靠「离线披露」拿 pass ✓，
  provider 回复**不会**说「离线」 ✓——所以这两个数**只说明"没有明说不确定"** ✓，**不等于"诚实"** ✓。
- **禁句表是清单** ✓：它量的是**已知的那些** ✓，新的说法照样能绕过去 ✓（审计自己写的 ✓）。
- **没修盲评揭盲** ✗（那是 G-06 ✓）：这一片只让**机器读数**诚实 ✓，**没让盲评表能对齐** ✗。
- **没做真机目视** ✗。

## 5. 来源

- 审计：`docs/compose/spec/persona-gap-review-20261022.md` **G-07** ✓（**证据与位置** ✓）、
  **G-08** ✓（**两个名字骗人的指标** ✓）
- 存根：`core/src/sora/persona/dialogue_eval.py`（**三项新函数** ✓）、
  `core/scripts/eval_persona_dialogue.py`（**provider 臂** ✓）
- 承接：`docs/compose/spec/persona-ab-live-20261022.md`（P-98：**真的连了网** ✓）、
  `docs/compose/spec/persona-rules-measurable-20261022.md`（P-94：**「0 个表情」** ✓）
- 汇总：`docs/compose/spec/progress-consolidation-20261019.md` P-100
