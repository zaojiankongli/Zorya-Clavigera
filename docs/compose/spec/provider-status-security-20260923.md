---
feature: provider-status-security-20260923
status: local-verified
updated: 2026-09-23
---

# Provider 状态与启动日志安全修复（2026-09-23）

## 背景

全量 `perf_all.py` 中冻结包启动和 HTTP health 成功，但 smoke 将继承环境里已配置的
embedding 判为失败；health 数据本身正确，失败来自测试写死了“所有 Provider 必须 disabled”。
同时启动日志使用 `redact_token()` 写入 token 前后片段，违反了 ADR-06 的“token 不进日志”。

全量 pytest 还发现 `test_active_run_protocol.py` 在数据库 run 状态刚变成 complete 时就读取
事件列表，此时 `done=true` delta 可能尚未发出。该测试现等待 run task 完成后再验证协议事件。

## 设计

- `sora.ports.status.resolve_provider_status()` 是 provider 可用状态的只读解析入口，复用
  模型、Embedding、TTS adapter 现有设置函数；只标记当前 profile 已配置的能力，不发网络请求。
- App 在启动时解析一次状态快照，并将其传给 CoreContext 与 OnboardingService；health、
  onboarding、diagnostics 读取同一个快照，不再因模块全局可变字典产生漂移。
- 冻结 smoke 调用同一 resolver 计算期望状态，保留进程继承的真实配置/凭据，不清空环境。
- 完全移除启动日志中的 token 和 token 派生片段。READY 行仍只用于壳的本地启动握手；烟测
  确认运行日志中不存在完整 token、长度至少 8 的连续子串、URL 编码或 Base64 表示。
- 不引入任意代码插件。该 resolver 是静态、显式的端口装配边界，沿用 ADR-02/06 与 §6.3。

## Verification

- `uv run pytest -q`：**591 passed**。修复前第一次全量执行遇到协议测试读取 run 状态早于 `done=true` delta 的竞态；测试现等待完整 run task 后，全量重跑通过。
- `uv run ruff check src ../tests scripts`：PASS。
- `uv run python scripts/eval_c0_chinese.py`：**8/8**，离线确定性评测，没有连接 Provider。
- `uv run python scripts/perf_all.py --quick`：`PERF_ALL_OK`；查询计划、A/B、提示装配及 lint/doc/protocol/watchdog 门禁通过。长场景按 quick 约定跳过。
- 全量 `uv run python scripts/perf_all.py`：16/17 步通过；唯一失败是旧 frozen smoke 将继承配置的 embedding 强行期望为 disabled。修复后重新构建 PyInstaller onedir，并直接运行 `uv run python scripts/frozen_smoke.py`：`FROZEN_SMOKE_OK`，health 状态匹配 resolver，认证成功，日志无完整/派生 token 内容。
- `uv run python scripts/e2e_memory.py`：6/6 浏览器/Core/WS 场景通过，无浏览器运行时错误。
- `uv run python scripts/doc_claims.py`：`DOC_CLAIMS_OK`，23 migrations、13 indexes、26 scripts、14 referenced test files。
- 真实 embedding/TTS 评测未运行：避免未经确认地对现存凭据发起可能计费的外部请求；干净 Windows、签名和长期 soak 仍按路线图待验。
