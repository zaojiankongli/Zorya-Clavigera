# 记忆冻结基线：CRITICAL 断言进每轮 prompt（H2，2026-10-10）

状态：[S1]–[S4] 完成并验证
上游调研：`hermes-borrowing-survey-20261010.md` §H2（记忆「冻结基线 + 逐轮增量」）
前置调研结论：本片立项前先做了代码侧核实（见 §1），发现 Sora 的缺口
与 Hermes 的语境**不同向**——这决定了本片的形状。

## 1. 代码侧核实（立项前置，2026-10-10）

调研文档说「立项时先做失效粒度设计」。核实发现失效粒度其实**已存在**：
`assertion_salience` 表逐断言记 level/basis/status，`forget_assertion` /
`retract_assertion` / `upsert` 修订都走断言级状态机（active/superseded/deleted），
`memory_context_state.revision` 提交栅栏已在。Sora 不需要 Hermes 式
「整文件重建」的失效设计——断言本来就按行失效。

真正的缺口在**路由**：CRITICAL 断言（显式边界「别提工作」、用户明说
「这对我很重要」）只有两条进 prompt 的路——

1. 检索路由（`retrieval.py`）：问句相关才命中。无关问句下，「别提工作」
   整轮不进 prompt。`ExplicitImportanceRanker` 只在候选集内排序，
   **不能把断言带进候选集**（`fuse_ranked_assertions`：secondary 不能加事实）。
2. 预算竞争（`context.py`）：进了候选集也只是 priority=70+2×10=90 的
   **可选项**，与 required 项争预算时可被 section_budget/global_budget 挤掉。

即：Hermes 的「冻结」是缓存优化（省 token/延迟）；Sora 的问题是
**正确性**——她最该记住的边界，在恰好不该忘的场合（无关闲聊）最可能
不在场。伴侣语义下这是不能接受的：边界不是「相关时才存在」的东西。

对照：相处约定（`relationship_agreements`）已是 required=True 的
prompt source（`activity.active_agreements`）。本片把**类似待遇**给到
显式 CRITICAL 断言。

## 2. 设计（S1，含实现过程中的一次方向修正）

**冻结层 = CRITICAL 断言与检索事实同管线、同 ID、单点在场**：

- `CognitionStore.critical_baseline_assertions(limit=8)`：active 断言 ×
  active salience level=2，updated_at DESC，上限 8。
- 检索段的 fact 管线把「未被检索命中的 baseline 断言」**并入**
  `merged` 列表：同 `assertion:{id}` 身份、同 `render_memory_fact`
  渲染、同 E6 probe/引文机制。被检索命中的 CRITICAL 断言**不重复渲染**
  ——同 ID 单点在场（用户决策：检索侧去重 + baseline 带引文）。
- `render_memory_fact` 新增 `baseline: bool` 参数：baseline 事实带
  `"b":1` 字段（一个字节的层级标注；解释随字段走——frame 行声明层名，
  b=1 让模型分辨「一直持有的边界」与「刚想起的事实」）。
- **abstain/clarify 轮**（无检索事实）：`_append_baseline_facts` 直接渲染
  baseline 事实（无引文）——在场不依赖元认知判决。
- **失效 = 每轮重读**：forget/supersede/tombstone 的下一轮立即反映。
  断言级粒度，无需失效事件枚举。
- **独立 `baseline` section 预算（256）**：baseline 事实与 frame 行不占
  memory section 预算——常驻层与逐轮检索互不挤占（Hermes 的 stable 层
  不占 context 层预算的同构）。frame 行本身是可选 prompt source
  （`memory.critical_baseline`，priority=88）：**frame 在事实之前让位**
  （E6 规则的延伸——装饰永不驱逐它装饰的东西；175 档实测 base 119 +
  policy 29 + fact 27 = 175 压线时 frame 先掉、事实留下）。

### 2.1 为什么不缓存字节（F1 留钩）

F1（真模型 + prompt 缓存）未立项，字节冻结无消费者。本 source 逐轮重读
但渲染确定（同断言集 → 同字节）。F1 立项时挪进 base 层、挂
memory_revision 失效——栅栏已存在，不需要新机制。

## 3. 实现（S2）

- `cognition/store.py`：`critical_baseline_assertions()`（salience join）。
- `runtime/context.py`：`render_memory_fact(baseline=)`；`baseline` section
  预算 256。
- `runtime/prompt.py`：`CRITICAL_BASELINE_PRIORITY = 88`（位于 CRITICAL
  fact 90 之下、普通 fact 70 之上——frame 是装饰，让位序高于一切事实）；
  `memory.critical_baseline` prompt source（order 35，section=baseline）。
- `runtime/runs.py`：检索段 `merged` 合并 + `baseline_ids` 集合驱动
  b=1 标注与 section 归属；`_append_baseline_facts`（abstain/clarify）。
- `runtime/context_eval.py`：`summarize_context_trace(baseline_ids=)` ——
  abstain 无断言判定豁免 baseline 断言（不变量是「**检索**不得泄漏进
  弃答轮」，不是「常驻边界从 prompt 消失」）；eval 脚本从
  `importance_tier == "critical"` 推导豁免集。
- `scripts/eval_memory_quality.py`：stress 档 256→296——基线层是每轮
  常量开销（frame 12 + fact ~27），stress 预算显式吸收它，保持
  「stress 测检索质量」的度量语义不变（不是放宽门：期望 recall 仍 1.0）。

## 4. 测试（S3）

`tests/test_critical_baseline.py`（新增 9 用例）：无关问句下 frame 在场
（真缺口闭合）；端到端无关问句事实单次渲染；检索命中 CRITICAL 不重复
渲染；forget 下一轮消失；salience 降级反映；IMPORTANT 不进 baseline；
stress 端到端事实幸存（frame 可让位）；上限 8 最新优先；无 CRITICAL
无块。

钉住值更新（行为变化均为设计使然，逐条注明原因）：
- `test_prompt_registry.py` 顺序表 +1 项（新 prompt source）。
- `test_runtime_context_trace.py` fake 补 `critical_baseline_assertions`
  （fail-soft 吞点教训：缺方法时整段记忆上下文静默消失，见 AGENTS.md）。
- eval stress 预算 256→296（§3）。

## 5. Verification（S4）

- `uv run ruff check src ../tests scripts ../scripts` 全绿（ruff 0.16.8 = uv.lock 锁版）。
- 定向：`test_critical_baseline` 9 passed；`test_cognitive_commit`（E6 引文
  stress）passed；`test_prompt_registry` passed；回归组
  `test_memory_retrieval + test_prompt_stability + test_prompt_context +
  test_cognition + test_context_budget_eval + test_cognitive_commit` 154 passed。
- eval：`test_evaluation.py::test_eval_all_memory_quality_reports_stable_...`
  passed（stress recall 1.0 维持，经 §3 预算吸收与 abstain 豁免）。
- 全量：`uv run pytest -q` → **1896 passed, 10 skipped, 3 xfailed**（exit 0；
  本切片前 1887 passed / 3 failed 由本切片引入后修复）。

## 6. 实现过程中的三个弯路（过程缺陷如实记录）

1. 首版 baseline 是捆绑大块（frame+8 事实一个 ContextItem）：175 档连
   自身都放不下，破坏 E6「事实永不被挤」——捆绑项没有让位序。
2. 第二版 frame 行 priority=92 高于事实：预算紧时 frame 挤掉事实——
   装饰驱逐了它装饰的东西。修正为 88（低于 CRITICAL fact 的 90）。
3. 首版 baseline 事实与检索命中的同 ID 断言双重在场：E6 引文测试与
   eval stress recall 双红。用户裁决「检索侧去重 + baseline 带引文」
   ——同 ID 单点在场后全绿。
