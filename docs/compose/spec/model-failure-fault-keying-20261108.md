# 模型失败旅程的故障判定改按用户回合 — 2026-11-08

全档 `verify_tree.py` 的 25 步里 `e2e_model_failure` 红了：等待
`chat-run-error` 超时 30s。单独重跑稳定复现，不是偶发时序。

## 测到的形状

失败时的页面文本里有「恢复回复 2」，事件流里没有任何
`conversation.run_state` 的 `error`，本地故障服务收到 2 次请求：
第一次返回 429，第二次返回 200。Core 在启动阶段为她主动开口的那句话
做模型改写（P-117）时先取走了第一次 429，用户发的合成限流消息拿到的是
第二次 200，于是整个回合成功、错误提示没有产生。

`model-failure.e2e.mjs` 原来按 `requestCount === 1 / 3` 决定 429 与
中途断流，隐含假设「第一次请求就是用户回合」。启动改写让这个假设不成立。

## 改动

- 故障服务读请求体，取最后一条 `role=user` 的文本：含「这是合成限流测试」
  返回 429，含「这是合成中断测试」返回一段 SSE 后断开连接，其余请求
  （含启动改写）返回正常 SSE。恢复回复的文本也按用户文本映射，
  「限流后再次发送」→「恢复回复 2」、「中断后再次发送」→「恢复回复 4」，
  与次数解耦。
- 结尾断言从 `requestCount === 4` 改为 `rateLimitCount === 1` 与
  `cutCount === 1`：两个故障各命中用户回合一次。`requestCount` 仍写进
  report 作为观测数据。
- 产品代码零改动。P-233 / P-366 的契约保持：HTTP 429 显示为「忙、稍后」，
  不指向 API Key；中途断流保留片段、不标记完成；刷新后错误状态仍可读。

## Verification（真实跑过的命令与读数）

- `uv run python scripts/e2e_model_failure.py` → **7 步全 PASS**，
  `MODEL_FAILURE_UI_E2E_OK`（onboarding、429 错误可读、失败后恢复、
  中途断流、恢复、message_id 与旧版终端兼容、刷新保持状态）。
- `shell_lint.py` → SHELL_LINT_OK；ruff 全范围 → All checks passed；
  `test_verify_tree_gate` / `test_shell_testid_inventory` /
  `test_command_surface_inventory` / `test_progress_index_current` →
  **51 passed**。
- 全档 `uv run python scripts/verify_tree.py` → **VERIFY_TREE_OK 25 gate(s)**，
  退出码 0（1272.4s，`output/verify-tree-full-20261108-final.log`）；
  11 道门 + 14 条旅程全绿，含第 11 道的 `ONEBOT_CHANNEL_E2E_OK` 与
  修复后的 `MODEL_FAILURE_UI_E2E_OK`。
