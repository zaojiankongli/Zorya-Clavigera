# 聊天预算护栏：真模型下的每回合记账与限额（2026-10-11）

状态：**已实现（2026-10-11）**——逐请求记账 + 三维度限额 + 超额拒绝 +
`autonomy.status` 可见性 + GLM usage 适配；壳面呈现（「今日聊天」行）
于 2026-10-12 补上，见 §4。验证见 §3。

## 0. 问题

F1 真模型已接入（glm-4-flash），但花钱主路径**不受任何护栏约束**：

1. **聊天回合的 usage 被丢弃**。`runs.py _consume` 的终端 chunk 带
   `ModelUsage`（request/input/output tokens，OpenAI 兼容流
   `stream_options.include_usage` 已在请求），但运行时不读它——
   普通聊天不进 `activity_budget_entries` 账本。
2. **账本只覆盖自主/手动步骤**（B4 R2 的 `StepCoordinator` 路径），
   scope=autonomy/manual；架构契约 §6.1 写明「预算分用户对话、后台反思、
   语音与 embedding」——用户对话是第一项，恰是没接的那项。
3. **限额只从 env 读**（`SORA_BUDGET_*`），provider-env.json 不参与，
   与模型 profile 的解析优先级不一致。

既有资产（全部复用，不建第二套账）：`ActivityBudgetStore`
（reserve/settle/mark_unknown/release/reconcile/snapshot，三维度
全有或全无，unknown 不退款）；`ModelUsage.tokens_are_exact` 语义；
受控调用上限收口（§6.90–6.92）已保证真模型流回真实 usage。

## 1. 设计

### 1.1 记账：scope=`chat`，每轮模型调用一账

- `_send` 创建 run 前 reserve（scope=chat，attempt_id=run_id）。
  估算单位：request_count=1（+ 预留工具轮次 max_tool_rounds 合计
  `1 + max_tool_rounds`，工具循环每轮是一次独立网关请求）；
  input_tokens 估算 = 系统提示 + 上下文项 + 历史字符数 // 4；
  output_tokens 估算 = 保守常数（首轮按 512）。
- `_consume` 每轮捕获终端 chunk 的 `usage`；`done` 后 settle：
  有 usage 的维度记精确值，没有的维度保守保留预留额（账本语义原样）。
- **工具循环每一轮单独一账**：attempt_id=`{run_id}:{round_no}`，
  reserve 在每轮 `_consume` 前、settle 在轮后——预留时不知道轮数，
  所以首轮 reserve 的是全轮预算，后续轮在首轮额度内逐轮记账
  （实现：首轮 reserve 大账，每轮 settle 以实际 usage 冲抵；见 §1.4）。
- 流超时/取消在途：mark_unknown（不确定是否计费→占住，账本原语义）。
- 网关错误没发出去（连接失败）：release。

### 1.2 限额：chat scope 独立三维度，默认保守

- 变量：`SORA_CHAT_BUDGET_REQUESTS` / `SORA_CHAT_BUDGET_INPUT_TOKENS` /
  `SORA_CHAT_BUDGET_OUTPUT_TOKENS`；解析优先级 env >
  provider-env.json > 默认值（与 `openai_settings` 同一序）。
- 默认值（保守起步，免费模型也先当有价管）：
  requests=200/日，input=2,000,000 tokens/日，output=200,000 tokens/日。
  按glm-4-flash 免费档量级（百万 token 级）仍有余量，但一个失控
  循环（每秒一轮、每轮 10k token）会在约 3 分钟内撞顶。
- `0` = 显式关闭该维度护栏（记账照记，限额视为无）——与 autonomy
  budget 语义一致（负数/不可解析回落默认，不静默变无限）。

### 1.3 超额行为：发送前拒绝，可操作错误

- reserve 失败（budget_exhausted）→ 用户消息不写入数据库、run 不创建，
  IPC 返回 error，消息含「今日聊天预算已用尽（维度明细），
  可在设置调整 SORA_CHAT_BUDGET_* 或明日恢复」。
- **不静默降级到离线模型**（契约 §6.1：「不能靠让角色突然冷淡来
  隐藏错误或账单限制」；零 Provider 纪律：未配置不连接 ≠ 超额偷切）。
- offline profile（offline-v1）不过预算（本地零成本，记账也是噪声）；
  provider 未配置同理（走既有 unavailable 路径）。

### 1.4 可见性：autonomy.status 扩展 + 账本 snapshot

- `autonomy.status` 载荷新增 `chat_budget`：
  `{limits: {...}, today: {request_count, input_tokens, output_tokens}}`
  （today 来自 `ActivityBudgetStore.snapshot(scope="chat")`）。
- 壳 AutonomyPanel 的预算区同一张表加一行「聊天」维度（本片只做
  Core 侧与协议字段，壳面呈现下一片——本片先保证 IPC 有真数）。

### 1.5 不做（本片边界）

- 不做价格表/金额换算（activity_budget 模块文档明确：没有真实单价
  快照就不做假金额；token 三维度照旧）。
- 不做 embedding/语音/decision 的预算接线（各自独立片；chat 先行
  因为它是唯一无上限的用户发起路径）。
- 不做按会话/按用户的细分 scope（单机单用户产品）。
- 不动 `SORA_BUDGET_*`（那是 autonomy/manual 步骤的，语义不变）。

## 2. 验收

- 真模型回合后 `activity_budget_entries` 有 chat scope 记账，
  charged 与网关 usage 一致（glm-4-flash 回真实 usage）。
- 限额调到 1 后第二条消息被拒，错误可操作；账本不因拒绝产生扣减。
- 工具循环多轮每轮记账（realmodel_smoke T6 后账本请求计数 ≥2）。
- offline-v1 全量测试不受影响（预算注入为 None 时不接线路径）。
- autonomy.status 出现 chat_budget 字段且数值与账本一致。

## 3. 实现与 Verification（2026-10-11 收口）

**实现要点（与 §1 设计的两处迭代，测试驱动）**：

1. **逐请求预留，不是逐回合**：§1.1 原设计一次预留全轮
   （`1+max_tool_rounds` 个请求），首测立即暴露缺陷——限额=1 时**第一条**
   消息就被拒（预留 4 > 上限 1），护栏只在破坏正常使用时生效。改为
   每次模型请求独立预留（attempt=`chat:{turn_key}:{round_no}`），工具
   循环每轮再预留；限额=1 恰好允许一条真实请求。
2. **usage 请求是选择加入的**：原想直接让适配器恒发
   `stream_options.include_usage`，被既有门测试
   `test_a_chat_call_without_limits_sends_no_ceiling` 当场拦下（「普通
   聊天不得发明参数」是对拒未知字段网关的既有保证）。改为
   `stream(want_usage=True)` 显式参数 + 适配器类属性
   `supports_usage_request` 探针：预算在 force 且适配器声明支持时才发，
   离线模型与既有 double 调用形状逐字节不变。
3. **GLM 的 usage 附着在最终 choice 事件上**（实测智谱行为），
   不是独立 usage-only trailer——适配器原只认 trailer 形状，于是首轮
   真模型复验的账本全是预留额结算（记账生效但无精确数）。补上
   「choice 事件携带 usage 也读走」后，真实 usage 才落到终末 chunk。

**接线**：`_send` 发送前预留 round-0（超额 ValueError → IPC
`conversation_error`，零写入数据库零扣减）；准备阶段失败 release；流循环每轮
reserve → 终末 settle（有 usage 精确、无 usage 保守留预留）；流超时/
取消/流错误 mark_unknown（占住不退）；工具轮超额在轮前拒绝、回合以
error 收尾。offline profile 装配时 budget=None，全路径 inert。

**Verification**：

- 新测试 `tests/test_chat_budget.py` 7 条：精确结算/无 usage 保守/超额
  拒绝零写入数据库/无预算零行/工具循环逐请求开账/取消占 unknown/探针
  （支持适配器+预算才发 want_usage）。
- 全量 **1961 passed / 10 skipped / 3 xfailed**（1954→1961）；ruff 全范围绿。
- 真模型三跑 `REALMODEL_SMOKE_OK`；持久数据目录查账：**6/6 成功请求
  以网关精确数结算**（input 1036–1297、output 4–32，预留 8000+ 被
  settle-down），T3 取消轮保持 reserved 占额；T6 工具循环两轮各自
  开账（`:0`/`:1`）。
- `autonomy.status` 载荷新增 `chat_budget: {limits, today}`；today 与
  账本 snapshot 同源（`ActivityBudgetStore.snapshot(scope="chat")`）。

**默认限额**（env > provider-env.json > 默认；负数/不可解析回落默认，
0=显式关该维度限额）：requests 200/日、input 2,000,000 tokens/日、
output 200,000 tokens/日——按 glm-4-flash 免费档量级留足日常余量，
失控循环（每秒一轮 ×10k token）约 3 分钟撞顶。

**诚实边界**：输入预留是估算（用户文本 + 8000 token 上下文津贴），
真实输入以网关数 settle-down，但**预留瞬间的限额判断**用的是估算——
一个实际 20k 输入的请求在限额 2M 下按 8008 预留，可能放行后结算出
超限（账本如实记录超额，不回滚已发生的回答）。
~~壳面呈现（设置页/预算条）未做，`autonomy.status` 已有真数，下一片接线。~~
**壳面已接线（2026-10-12）**，见下文「壳面呈现」节。

## 4. 壳面呈现（2026-10-12，原「下一片」）

`AutonomyPanel` 的「每日预算」区下新增「今日聊天」一行，读
`autonomy.status` 的 `chat_budget`。三条约束：

1. **离线档位不假装备预算**：`chat_budget === null`（offline-v1，
   无网关）时渲染说明句，不渲染零值预算条。为此 `chat_budget` 的存在性
   本身就是分支条件——Core 只在有网关时才发这个字段。
2. **未设维度不造分母**：`limits.output_tokens === null`（该维度不限）
   时只显示已耗 `180`，不显示 `180 / Infinity`。`chatDaily()` 只在
   `limits.request_count` 有值时才给「还可发起约 N 轮」。
3. **不同账目不混一行**：与上面的步骤预算（scope=autonomy/manual）
   分开展示，因为它们是两个 scope 的两本账（`ActivityBudgetStore.
   snapshot(scope=...)`），合成一行会把「她自己的推进」和「你发起的
   聊天」说成同一件事。

验证（临时探针壳，已删）：vite dev server + Playwright 挂载真实组件，
两种 payload（offline 与配了网关）各跑一次——离线分支出说明句且
`chat-budget` 行数为 0；配置档显示 `调用 12 / 200 · 输入 34500 /
2000000 · 输出 180（今日还可发起约 188 轮）`，无限额度无分母。
`shell_build` 绿。

**e2e 未跑（如实记）→ 已被后续旅程补全**：`chat-budget-inert` 断言落在 life-project 旅程（离线 profile 渲染 inert 分支、不渲染零值预算条），该旅程 17 步全绿；当时的沙箱 `%TEMP%` 限制已由 scratch 栅栏修复。以下为当时的记录：本机沙箱对 Python 子进程拒发 `%TEMP%` 文件创建
（`PermissionError: WinError 5`，`policy/config.py` 的 `path.mkdir`），
四条浏览器旅程（含本片要加的 `chat-budget-inert` 断言）都在 Core 数据根
写出处起不来。已在**未改动的 HEAD** 上复现同一失败，确认是环境限制而非
本片回归——不据此声称 e2e 通过。
