---
feature: blind-review-revealable
status: 已实现并复测（P-102，人格那一列）
updated: 2026-10-22
---

# P-102：盲评表要收得回来

## 1. 缺的是什么

**「像不像人」当前唯一的判词通道是盲评** ✓（A/B 不是验收 ✓，自然度归人 ✓）。
而这条路**是断的** ✓（审计 G-06 ✓）：

- 盲评表**已经生成** ✓（293 行 ✓、10 个 case ✓、两臂回复都在 ✓），
  但**每一张打分表都是空的** ✓、末尾「揭盲」区 **10 行全是占位** ✓；
- **揭盲在产物里做不到** ✗：composer 用固定 seed 打乱两臂顺序 ✓，
  **却从不把顺序写出来** ✗（mapping 只在内存 ✓）——**评审人没有任何办法知道变体 A 是哪个 profile** ✗；
- **两臂的静态人格逐字相同** ✓：v1 与 v2 的唯一差别是**可丢的** persona.output_rules ✓。
  **紧窗口下它被丢掉时，两臂提示词完全相同** ✓——**那时「没差别」是窗口的结论，不是人格的结论** ✗；
- 表头**也没说这两件事** ✗。

**结果是：表能生成，分收不回来** ✗——而这是「像不像人」这件事**当前唯一**的判定通道 ✓。

## 2. 这一片做了什么

1. **揭盲落盘** ✓：composer 新增 --mapping-out ✓（默认就在表旁边：
   <表名>.mapping.json ✓），写 {seed, dataset, profile_ids, mapping{case: {A/B: profile}}} ✓。
   **表里不印答案** ✓——**印了就不算盲评** ✓（审计建议里「表末自动填」那一半**没有做** ✓，
   因为一页纸的距离不算盲 ✓；表末只写**去哪个文件看** ✓）。
2. **顺序与揭盲共用一个函数** ✓（shuffle_plan ✓）：表与 mapping **不可能不一致** ✓；
   **seed 同时写进表头和揭盲文件** ✓——**同一种子重放同一顺序** ✓。
3. **表头声明两臂差量** ✓（**从已发货的注册表算** ✓，不是散文 ✓）：
   **静态人格完全相同** ✓、**可丢的那一半只在一臂上** ✓；并给出**本轮生效读数** ✓
   （cases_with_differing_arms / cases_judged ✓）——**产物里没有这个读数就说「无法确认」** ✓，
   **不假装** ✓。
4. **provider 臂记录每回合真正的 system prompt** ✓（_PromptCapture ✓）：
   只把「**这一块在不在**」变成布尔进 metrics ✓（output_rules_seen / 两组 case 计数 ✓），
   **提示词正文不出进程** ✓——**这是「两臂真的不同吗」的机器读数** ✓。
5. **测试** ✓：composer **8 项** ✓（**盲态** ✓、**揭盲还原顺序** ✓、**同种子重放** ✓、
   **不同种子换边** ✓、**表头差量** ✓、**两臂相同被点名** ✓、**旧产物说无法确认** ✓、
   **默认揭盲路径** ✓）；provider readings **+2 项** ✓（**臂在场计数** ✓、**缺回合跳过** ✓）。

## 3. 门禁

- tests/test_persona_review_composer.py **8 项** ✓。
- tests/test_persona_provider_readings.py **9 项** ✓（**新增 2 项** ✓）。
- **真网关 A/B（带臂在场读数）**：**20 个请求** ✓、**0 失败** ✓（`agnes-3.0-flash` ✓，两臂 ✓）——
  **10/10 个 case 的两臂提示词真的不同** ✓（**output_rules_seen：v1 = 0 / v2 = 10** ✓）、
  **两臂相同的 case = 0** ✓；形状 **1.0** ✓、禁句 **0** ✓、表情 **0** ✓、编造经历 **0** ✓、
  需人工复核 **6** ✓。
  （**旧产物没有 cases_judged 这个字段** ✓——composer 退回用 dataset_case_count ✓，
  脚本把它设成本轮实际跑的 case 数 ✓；新产物两者都有 ✓。）
- **本地产物** ✓（不进库 ✓）：重新生成的盲评表 + 揭盲文件，
  这次**表能收回来** ✓（mapping 里有每个变体对应的 profile ✓）。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3493 passed, 9 skipped, 2 warnings in 918.94s (0:15:18)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3502** ✓（含 9 skipped ✓）；
  **+10 正好是这一轮新加的两个文件** ✓（composer 8 ✓ + provider readings 2 ✓），
  **没有一项倒退** ✓；上一轮 **3483 passed** ✓（P-101 ✓））。

## 4. 边界（这一片**没有**证明的）

- **分数只能人打** ✓：脚本只保证**看得见两臂、能揭盲、知道差量** ✓；
  **自然度结论仍然不存在** ✓，直到**有人真的填表** ✓——这一片**没有**替人判 ✓。
- **「两臂本轮相同」只对记录到的那一轮成立** ✓：它说的是**那次窗口** ✓，
  **不是"人格永远没差"** ✓；换窗口策略会有不同读数 ✓。
- **揭盲文件是本地产物** ✓（dist，不进库 ✓）；**打开它就不算盲评** ✓（表里写着 ✓）。
- **没有自动评分** ✓，也没有对评审人的输出做校验 ✓（那是下一片的可选工作 ✓）。
- **没做真机目视** ✗。

## 5. 来源

- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-06** ✓
  （**证据与三条建议** ✓）
- 规格：docs/compose/spec/persona-ab-live-20261022.md（**盲评表** ✓）、
  docs/compose/spec/persona-dialogue-quality-20260926.md（**评分表五项** ✓）
- 存根：core/scripts/compose_persona_review.py（**揭盲落盘 + 表头差量** ✓）、
  core/scripts/eval_persona_dialogue.py（**_PromptCapture** ✓）、
  core/src/sora/persona/dialogue_eval.py（**summarize_arm_presence** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-102
