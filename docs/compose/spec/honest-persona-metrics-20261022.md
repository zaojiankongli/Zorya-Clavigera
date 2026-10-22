---
feature: honest-persona-metrics
status: 已实现并复测（P-108，人格那一列）
updated: 2026-10-22
---

# P-108：两个名字骗人的指标

## 1. 缺的是什么

对话质量的报告里摆着两个数 ✓（审计 G-08 ✓），**它们都不是回复的读数** ✗：

- **`coverage_accuracy`** ✓：它率的检查是 `multi_topic_coverage` ✓，
  而那个检查只核对 **`case.user_text` 里有没有 topics** ✓——**回复一个字都不参与** ✗。
  解析器**本来就保证** topics 在 user_text 里 ✓（`test_coverage_topic_must_appear_in_user_text` ✓），
  所以它**恒为 1.0** ✓：**一个打扮成"质量"的常数** ✗。
- **`emotion_acknowledgement`** ✓：它读的是 **`persona_style_contract_ok()`** ✓
  ——**一个全局常量** ✓。于是**每一条回复都 pass** ✓：离线替身的
  「（离线模式）我听到了。」 ✓ pass ✓，**空回复也 pass** ✓。
  把它算成"逐 case 的情绪承接" ✗，就是**用一个常量冒充判词** ✗。

## 2. 这一片做了什么

- **`coverage_accuracy` 这个指标没了** ✓：
  - 从 `summarize_metrics` ✓、评测注册表的 `required_metrics` ✓、
    指标解析器 ✓、`quality_diagnostics` 的诊断项里删掉 ✓（**四处一起改** ✓——**读者不跟着改** ✓
    就会像 P-100 那样在请求花完之后炸 ✓）。
  - **检查本身留着** ✓（`multi_topic_coverage` ✓）：它仍然审计**数据集自己**的 topic 声明 ✓，
    **只是不再被叫作"准确率"** ✓。
- **`emotion_acknowledgement` 从逐 case 检查降级为一次性的契约** ✓：
  - 从 `evaluate_case` ✓、允许的 check 词表 ✓、数据集 JSON ✓ 里删掉 ✓；
  - 评测脚本**单独报一条** ✓ `persona.style_contract` / `style_contract_present` ✓，
    metrics 里给一个**布尔** ✓ `style_contract_ok` ✓——**契约存在与否，不是准确率** ✓。
- **版本号跟着走** ✓：契约评测 spec **v2 → v3** ✓、离线评测 `evaluator_version` **1 → 2** ✓
  ——**旧的数与新的数不是同一种测量** ✓。
- **测试跟着改** ✓：数据集解析器现在**拒绝** `emotion_acknowledgement` ✓
  （旧数据集会**当场红** ✓，不会静默产生常数 pass ✓）；`evaluate_case` 对它**不再编判词** ✓；
  metrics 里**没有** `coverage_accuracy` ✓；provider 臂的 `_ALL_CHECKS` 也不含它 ✓。

## 3. 门禁

- `tests/test_persona_dialogue_eval.py`：**风格契约是"一次检查"** ✓
  （**解析器拒绝旧 check** ✓、**evaluate_case 返回空** ✓）、
  **metrics 里没有 `coverage_accuracy`** ✓。
- `tests/test_persona_provider_readings.py`：契约型检查不再出现在逐 case 集合里 ✓。
- **离线评测** ✓：**15 项 PASS** ✓（多了一条 `persona.style_contract` ✓）、
  metrics 里 **`style_contract_ok: true`** ✓、**没有 `coverage_accuracy`** ✓、
  `manual_review_required: 2` ✓。
- ruff 全范围 **All checks passed** ✓。
- doc_claims **DOC_CLAIMS_OK** ✓。
- 全量 pytest：**3518 passed, 9 skipped, 2 warnings in 998.81s (0:16:38)** ✅
  （exit 0 ✅，在 `core/` 下跑 `uv run pytest -q` ✓，不带路径参数 ✓；总数 **3527** ✓（含 9 skipped ✓）；
  **没有新增测试文件** ✓（改的是既有测试 ✓，一换一 ✓），**没有一项倒退** ✓；
  上一轮 **3518 passed** ✓（P-107 ✓））。

## 4. 边界（这一片**没有**证明的）

- **没有新增"情绪承接"的机器判词** ✗：它**仍然归人看** ✓（盲评表的"情绪承接"那一栏 ✓）；
  这一片**只是停掉了一个假判词** ✓，**没有造一个真判词** ✓。
- **`multi_topic_coverage` 检查还在** ✓：它是**数据集自查** ✓，**不是回复覆盖度** ✓；
  名字在 check 里、**不在任何 accuracy 里** ✓。
- **契约变化是 breaking 的** ✓：依赖 `coverage_accuracy` 的旧报告/消费者会**少一个键** ✓
  （注册表、解析器、诊断三处都改了 ✓；**评测 spec 与 evaluator 版本都升了** ✓）。
- **诊断面板少了一项** ✓：`persona.coverage_accuracy` 被删 ✓——**因为它量的不是她** ✓。
- **没做真机目视** ✗。

## 5. 来源

- 审计：docs/compose/spec/persona-gap-review-20261022.md **G-08** ✓
  （**证据与建议**：移出 accuracy / 降级为一次性契约 ✓）
- 承接：docs/compose/spec/provider-readings-honest-20261022.md（P-100：**读数要能分辨** ✓）
- 存根：core/src/sora/persona/dialogue_eval.py（**删分支 / 删指标** ✓）、
  core/src/sora/evaluation_data.py（**词表** ✓）、
  core/src/sora/evaluation.py（**required_metrics / spec v3** ✓）、
  core/src/sora/quality_diagnostics.py（**删诊断项** ✓）、
  evals/persona_dialogue_v1.json（**数据集 checks** ✓）、
  core/scripts/eval_persona_dialogue.py（**一次性契约 + evaluator v2** ✓）
- 汇总：docs/compose/spec/progress-consolidation-20261019.md P-108
