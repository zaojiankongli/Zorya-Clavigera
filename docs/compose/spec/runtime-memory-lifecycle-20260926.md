---
feature: runtime-memory-lifecycle-evaluation-20260926
status: local-verified
updated: 2026-09-26
---

# 真实运行时记忆生命周期评测（2026-09-26）

## 目标

补上只直接调用 `CognitionStore` 无法覆盖的跨层回归：同一套用例必须经过真实
`RunController`、SQLite、检索、`PromptContextBuilder` 和 fake offline model。
fake model 只用于结束流式回合，不连接 Chat/Embedding/TTS/ASR/Vision Provider。

## 版本化数据与扩展边界

- 数据集：`evals/runtime_memory_lifecycle_v1.json`
- 数据集 ID：`sora-runtime-memory-lifecycle-v1`
- 数据集版本：`2`
- 评测 ID：`c1-runtime-memory-lifecycle`
- evaluator 版本：`1`
- 指标模式：`runtime_memory_lifecycle_v1`

`evaluation_data.py` 将 case 解析为 typed `RuntimeMemoryLifecycleCase`，只允许五个
静态 scenario：`correction_next_turn`、`forget_context_and_retrieval`、
`late_evidence`、`critical_boundary_budget`、`relationship_agreement_revision`。数据文件只能声明文本、时间、预算和
检查 ID，不能承载可执行步骤；新增场景需要同时扩展 allow-list、执行器和契约测试。
`runtime/lifecycle_eval.py` 只负责 content-free case/check 聚合，便于未来增加
Provider-neutral 的生命周期场景而不复制报告格式。

## 当前五个场景

| Case | 场景 | 真实链路检查 |
|---|---|---|
| `LIFE-01` | 用户纠正称呼 | 下一轮 system prompt 使用最新称呼、旧称呼不再出现、检索返回最新值 |
| `LIFE-02` | 遗忘边界 | forget 成功；检索为空；下一轮 prompt 与 model history 不再带被遗忘值 |
| `LIFE-03` | 迟到旧 evidence | 当前事实继续被检索；迟到事实为 superseded；下一轮 prompt 不被旧值覆盖 |
| `LIFE-04` | 关键边界预算压力 | `stress` profile / 128 token 生效，噪声被丢弃，但 critical boundary 与 `memory.policy` 保留 |
| `LIFE-05` | 相处约定替代 | 旧约定被 supersede，下一轮 prompt 只有当前 replacement，active view 不返回旧约定 |

报告只写 case/check ID、状态和 `present/absent/current` 等标签，不复制用户消息、
记忆对象、prompt 正文或 evidence 内容。

## 质量诊断与趋势

`QualityDiagnosticRegistry` 注册：

- `c1.runtime_lifecycle.accuracy`
- correction / forget / late-evidence / critical-boundary / relationship-agreement 五个 scenario accuracy

整体 accuracy、forget、late-evidence、critical-boundary 默认是 gate；correction
scenario 保留为诊断项。`compose_offline_report.py` 会自动把带 `metrics` 的质量
评测挂入 `quality.metrics`，`compose_offline_trend.py` 可对这些路径做相邻 profile
delta/regression。顶层 `failed_case_ids` 也进入 compact failure samples，不写原文。

## Verification（2026-09-26）

- `uv run python scripts/eval_runtime_memory_lifecycle.py`：**5/5 PASS**
- `uv run python scripts/eval_all.py --only c1-runtime-memory-lifecycle`：
  **1 PASS / 5 cases passed**
- `uv run python scripts/eval_all.py --json-out dist/eval-runtime-lifecycle-full.json`：
  **9 offline PASS / 2 Provider SKIP / 201 cases passed / 0 failed**
- 诊断 projection：6 个 runtime lifecycle diagnostics 均为 `ok`，当前值均为 `1.0`
- `uv run pytest -q`：**772 passed**，2 个上游弃用警告
- `uv run python scripts/perf_all.py --json-out dist/perf-suite-runtime-lifecycle.json`：
  **18/18 PASS**
- 全范围 Ruff、`doc_claims.py`、`git diff --check`：PASS
- `compose_offline_report.py --baseline-profile --fail-on-gate`：
  **2 series / 34 diagnostics / 0 regressions / 0 gate failures**；当前 profile
  含 **11 quality evaluations**，runtime lifecycle 6 项诊断均为 `1.0`

Provider 默认关闭；真实模型回答质量、开放域语义检索和长期真人使用不由这组
deterministic lifecycle checks 验收。
