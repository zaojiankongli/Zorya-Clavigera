---
feature: m1-tools-persona-alignment
status: delivered
updated: 2026-09-19
branch: master
commits: 438b0bd..HEAD
---

# M1 收尾：真实模型工具调用环 + persona 运行模式对齐

## Report

**What was built** —

- **persona offline 标志修复**（`runs.py` + `assembly.py`）：
  `send()` 的 `offline` 不再默认 True，而是从实际使用的模型推导
  （`profile_id == "offline-v1"`）；persona 文案为联网模式新增诚实说明
  （"通过用户配置的模型网关生成回复；身份、记忆与约定都来自本机，不因换模型而改变"）
- **真实模型工具调用环**：
  - `OpenAICompatibleModel`：支持 OpenAI function-calling——`tools` 参数、
    跨 delta 的 tool_calls 分片重组（按 index 聚合 id/name/arguments）、
    assistant tool_calls 与 tool 结果消息在 history 中透传；测试用 MockTransport 钩子
  - 工具清单新增 JSON Schema 参数定义（`openai_tool_defs()` 转换为 OpenAI tools 格式）
  - `RunController`：有界（默认 3 轮）模型发起工具环——
    低风险工具（notify）自动执行并把结果回传模型继续同一回合；
    需批准工具（open_link/save_note）发起 `tool.approval_required` 后**诚实结束回合**
    （"在你确认前我不会假设它已执行"），不虚构成功；超限停止并说明
  - `app.py`：ToolRuntime 先于 RunController 构造并注入

**实测（DashScope qwen-flash，REALMODEL_SMOKE_OK 6/6）** —

```
t1_chunks=18 t1_chars=96 t1_offline_canned=false t1_gateway_error=false
t2_snapshot_messages=2
t3_cancelled=true（1 次尝试捕获成功）
t4_stale_deltas=0 t4_delta_count=11
t5_text_head="阿策"
t6_tool_results=[{state: succeeded, logged: true}]
t6_text_head="通知已成功发送，标题为「喝水」，正文为「该喝水了」。"
t6_offline_claim=false   # persona 修复生效：模型不再自称离线
```

**Verification** —

- `uv run ruff check src ../tests scripts`：PASS；`uv run pytest -q`：**155 passed**
  （新增 4：自动工具环、高风险工具诚实停、工具 defs 格式、适配器 tool_call 分片重组）
- 真实烟测 6/6（上表）
- 修复回归：test_conversation 的桩模型签名随协议更新（stream 增加 tools 参数）

**设计边界（诚实记录）** —

- 需批准的工具在批准前**不阻塞回合**：批准是用户主导的既有流程（tool.approve IPC），
  结果经 `tool.result` 事件送达；模型不会在批准前继续虚构执行结果
- 工具调用审计在 tool_operations 表；跨回合的工具结果记忆（下一轮模型可见）留待
  会话上下文规格承接
- 仅 openai-compatible profile 声明 supports_tools；离线/pydantic-test 保持 False

## [S1] Problem

真实模型联调记录的两个待办：profile 元数据声称 tools=True 但适配器不发 tools 字段；
persona 始终按离线装配导致真模型自称"未联网"。

## [S2] Design

- offline 是模型的属性而非调用方可遗忘的标志位
- 工具环放在 RunController（核心持有批准权），适配器只做协议编解码；
  高风险工具的"停机等待批准"优先于"继续生成"，与零信任工具规范一致

## [S3] Out of Scope

MiMo TTS 音色评测（仍缺 Key）、跨回合工具结果记忆、并行工具调用、
open_link 批准后的自动续写。

## Tasks

- [x] T1: persona offline 推导 + 联网文案
- [x] T2: 适配器 function-calling + 工具清单 schema
- [x] T3: RunController 有界工具环 + 诚实停机
- [x] T4: 4 项单测 + 真实烟测 6/6
- [x] T5: 切片报告
