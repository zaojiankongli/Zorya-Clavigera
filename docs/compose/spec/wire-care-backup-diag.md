---
feature: wire-care-backup-diag
status: delivered
updated: 2026-09-17
branch: wire-care-backup
commits: 0f7218cd3c82cc1bb0668a03bce02bf71ef9ba17..HEAD
---

# 接线：Care / Identity / Backup / Diag

## Report

**What was built** —
- Care/Identity/Backup 进入 CoreContext 与 IPC
- 对话提示注入关怀非依赖边界 + 偏好 + 近期反思
- 「对X敏感」→ care preference
- `diag.get` 汇总诊断；health 增加 voice_profile
- WS：care.* / identity.snapshot / identity.drift / backup.* / diag.get
  （更正 2026-10-12：`identity.snapshot` 当时只声明未实现，见 architecture-evolution v2.1 §9）

**Verification** — ruff PASS；pytest **126** PASS。

## [S1] Problem