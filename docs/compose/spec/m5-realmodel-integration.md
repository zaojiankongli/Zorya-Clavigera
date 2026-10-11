---
feature: m5-realmodel-integration
status: delivered
updated: 2026-10-11
branch: master
commits: 1d6a3c8..HEAD
---

# M1/M5：真实云模型联调（DashScope qwen-flash；2026-10-11 增补智谱 glm-4-flash）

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

## 增量（2026-10-11）：智谱 GLM-4-flash 网关切换与六项复测

**背景**：F1 真模型路径推进，用户指定网关切到智谱
`glm-4-flash`（OpenAI 兼容端点 `https://open.bigmodel.cn/api/paas/v4`）。

**配置落位**（密钥不进源码/日志/仓库，符合 Mimosa 凭据约束）：

- 写入 `<数据根>/config/provider-env.json`：
  `SORA_MODEL_PROFILE=openai-compatible-default`、
  `SORA_OPENAI_BASE_URL=https://open.bigmodel.cn/api/paas/v4`、
  `SORA_OPENAI_MODEL=glm-4-flash`、Key 以 DPAPI 当前用户加密
  （`sora.config.encode_provider_secret`，`{"dpapi": "<b64>"}`）；
  旧 SiliconFlow 配置备份为 `provider-env.json.bak-siliconflow-20261011`。
- `SORA_OPENAI_DISABLE_THINKING` 移除：glm-4-flash 无思维链，
  默认不发未知 body 字段（对会拒绝未知字段的网关最稳）。
- embedding/rerank 配置（SiliconFlow bge-m3）未动——通道独立。

**复测（两次连跑，均 REALMODEL_SMOKE_OK；烟测现为六项，T6 工具循环为
2026-10 后续增量补齐，原切片「五项」计数随之过时）**：

```
profile=openai-compatible-default model=glm-4-flash
t1_chunks=29 t1_chars=49 t1_offline_canned=false t1_gateway_error=false
t2_snapshot_messages=2
t3_attempts=1 t3_terminals=[cancelled×3]
t4_stale_deltas=0 t4_delta_count=128 t4_has_text=true
t5_text_head="阿策~"
t6_tool_results=[{state=succeeded, logged=true}] t6_text_head="通知发送成功啦！…"
```

**Verification** — 全量 pytest **1954 passed / 10 skipped / 3 xfailed**；
ruff 全范围绿；两次烟测可重复。F1 后续项（prompt 缓存策略、预算护栏、
长对话成本压测）仍未立项，本增量只闭「GLM 网关可达 + 六项全栈绿」。

**原切片待办核对（2026-10-11）**：

1. ~~profile 元数据与实现不符（tools 未实现）~~——已闭：适配器现发
   `payload["tools"]` 并流式拼装 tool_calls（`ports/model.py`），T6 实测通过。
2. persona 文案「你离线运行」与真模型不符——**仍开放**（T1 回复自称"联网"，
   persona 装配需把 offline 标志与实际 profile 对齐；F1 立项时一并处理）。
3. 取消路径 3 个 cancelled 终态冗余——协议层面仍如此（客户端已幂等处理），
   维持既有判定。
