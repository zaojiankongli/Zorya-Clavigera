---
feature: m0-m1-professional-review
status: delivered
updated: 2026-09-17
branch: m1-conversation
commits: 
---

# 专业审查：M0 + M1（agent 工程视角）

## Report

**What was built** — 审查后修复三处会破坏路线图契约的问题：

1. **工具状态机错误**：需批准的 `open_link`/`save_note` 曾在 `claim` 时写成 `running`；现为 `proposed → (approve) running → succeeded`。
2. **多窗口事件单播**：`CoreContext` 只保留最后一个 WS emitter，后开的窗会抢走流式；改为 emitter 列表广播。
3. **save_note 双路径**：`RunController.run_save_note` 与 `ToolRuntime` 并存；IPC 已走 ToolRuntime，legacy 标注并加 `initial_state`。

**Verification** — `uv run pytest -q` PASS **54**；ruff PASS。

**对计划的整体判断**

| 阶段 | 开发基线 | 相对路线图验收 |
|---|---|---|
| M0 | 可用（骨架/Vault/对象仓/壳/Onboarding/表现端口/音频探针/冻结 exe） | 缺干净机、真 NSIS 实包、真 Live2D 模型 |
| M1 | 可用（对话权威/取消/profile/persona/工具批准/证据/snapshot） | 缺真实云模型联调、独立浮窗壳 |

**Journey log**
1. 审查不能只看测试绿：工具状态与 emitter 拓扑属于验收契约，测试原先没固定住。
2. 多窗口一致性应通过广播 + `core.snapshot`，不能靠单连接“碰巧是最新”。

## [S1] Problem

M0/M1 代码量已大，需要对照 ADR/M1 验收找会阻塞后续阶段的缺陷。

## [S2] Design

修复不改变协议语义，只纠正状态与投递拓扑。

## [S3] Out of Scope

干净机矩阵、真实 Key 联调、浮窗 UI。

## Tasks

- [x] T1: 修复 tool proposed 状态 — acceptance: 测试断言 DB state=proposed
- [x] T2: 修复 multi-emitter 广播 — acceptance: 两 emitter 均收到
- [x] T3: 全量测试 — acceptance: pytest 54 绿
