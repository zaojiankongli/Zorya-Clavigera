---
feature: m5-realmodel-integration
status: delivered
updated: 2026-09-19
branch: master
commits: 1d6a3c8..HEAD
---

# M1/M5：真实云模型联调（DashScope qwen-flash）

## Report

**What was built** —

- `core/scripts/realmodel_smoke.py`：可重复的真实模型全栈烟测（Key 只从环境变量读，
  脚本与报告均不含 Key）。五项测试：
  - **T1 流式**：真实网关流式回复，≥2 个 delta、非离线罐头文案、无网关错误
  - **T2 持久化**：回复后 `core.snapshot` 消息数 ≥2（SQLite 权威）
  - **T3 取消**：ack 后立即 cancel，收到终态 `cancelled`；短生成竞态有 3 次重试
  - **T4 取消纪律**：取消后新回合正常流式，且**零**上一 run 的残留 delta
  - **T5 记忆闭环**：第 N 轮说「我叫阿策」，第 N+1 轮问名字，真实模型经
    persona 断言槽准确答出「阿策」——「今天的经历改变以后的对话」首次在真模型上闭环
- 复用 `sora.runtime.soak` 的子进程拉起/READY 解析管线

**实测记录（本机，DashScope compatible-mode，qwen-flash）** —

```
t1_chunks=17 t1_chars=90 t1_offline_canned=false t1_gateway_error=false
t2_snapshot_messages=2
t3_attempts=1 t3_terminals=[cancelled×3]  # cancel()+task except 分支+排空副本
t4_stale_deltas=0 t4_delta_count=11 t4_has_text=true
t5_text_head="阿策"
REALMODEL_SMOKE_OK
```

运行方式（Key 由用户在环境变量提供，不入库）：

```powershell
$env:SORA_MODEL_PROFILE="openai-compatible-default"
$env:SORA_OPENAI_API_KEY="<用户 Key>"
$env:SORA_OPENAI_BASE_URL="https://dashscope.aliyuncs.com/compatible-mode/v1"
$env:SORA_OPENAI_MODEL="qwen-flash"
uv run python scripts/realmodel_smoke.py
```

**Verification** —

- 烟测 5/5 通过（REALMODEL_SMOKE_OK，上表）
- `uv run ruff check src ../tests scripts`：PASS；全量 pytest 151 passed（联调不新增单测，
  真实模型测试依赖外网与 Key，进 CLI 不进 CI）
- 探测记录：Key 首次探测 DeepSeek 返回 401（无效）、OpenAI 直连超时（本网络不可达），
  经用户确认为通义 DashScope 后联调成功

**发现的问题（诚实记录）** —

1. **profile 元数据与实现不符**：`openai-compatible-default` 标注 `tools: True`，
   但 `OpenAICompatibleModel` 的 payload 不含 `tools` 字段——真实模型路径**没有**
   模型发起工具调用的实现（工具批准流目前只在离线/测试模型上演练）。待办。
2. persona 文案告诉模型「你离线运行」；接真模型后该句与事实不符（T1 回复自称
   "未联网"），persona 装配需要把 offline 标志与实际 profile 对齐。待办。
3. 取消路径发 3 个 cancelled 终态（cancel() + 任务 except + 排空副本），协议上
   冗余但不致错；客户端需幂等处理终态。已记入烟测排空逻辑。

## [S1] Problem

M1 验收的「实际模型 profile 流式联调」从未在真实云模型上执行过；
「记忆改变对话」的产品核心承诺只在离线模型上验证。

## [S2] Design

- 烟测走真实子进程 + WS（与 soak 同管线），覆盖 persona 装配、记忆摄取、
  SQLite 持久化、取消链路在真实流式延迟下的表现
- 取消竞态诚实处理：重试 + 排空 + 如实报告，不伪造「取消成功」

## [S3] Out of Scope

真实模型的工具调用（tools 字段/多轮工具环）、结构化输出、MiMo TTS 音色评测、
长对话成本压测。

## Tasks

- [x] T1: 烟测脚本五项测试
- [x] T2: DashScope 实测 REALMODEL_SMOKE_OK
- [x] T3: 三项待办问题记录
- [x] T4: 切片报告（脱敏）
