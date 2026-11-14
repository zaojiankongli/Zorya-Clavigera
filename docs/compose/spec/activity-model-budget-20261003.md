# 自主一步 R2：受限模型端口与原子预算（2026-10-03）

接[单步执行设计](companion-step-runtime-design-20260929.md) §12 的 **R2** 子切片：
「限制端口 + 原子预算 + 安全失败，支持 story/reading」。
R1（[本地手动一步](activity-step-runtime-20261003.md)）已把幂等与原子提交做实；
R2 打开付费路径，因此本片的主角是**账目**。

**本片仍然不宣称自主性。** 心跳没有发起 step 的入口，预算只是"如果发起要花多少"的
上限；见 §S8。

## [S1] Problem

R1 留下两个空洞：

1. `ConversationModel.stream()` 没有单次输出上限，`ModelChunk` 没有 usage 契约。
   于是"预算"只能是本地的一行数字——provider 照常生成 3000 token，账上却按
   800 记。**这正是设计 §8 说的"预算变成虚构"。**
2. `activity_budget_entries` 只有表，没有写入路径。没有记账就没有"可负担"，
   而 B4.1 要求"开启需授权范围、允许时段、单步/累计调用预算"。

另外有一个必须先答的问题：**未配置 Provider 时，`story`/`reading` 这两个 kind
到底存不存在？** 如果注册一个 OfflineModel 驱动的执行器，那么"没配模型"和
"配了但离线"就都变成"能跑"，零 Provider 规则（AGENTS 硬约束）就靠一层
`if` 维持而不是结构保证。

## [S2] Design

### 端口：可选 limits + 可验证能力 + 可缺省 usage

`core/src/sora/ports/model.py` 新增三个类型，**全部向后兼容**
（`limits` 有默认值，现有调用与测试替身无需改动）：

| 类型 | 作用 | 关键决定 |
| --- | --- | --- |
| `ModelRequestLimits` | 单请求上限 | `max_output_tokens` / `deadline_s` / `max_transport_attempts=1` |
| `ModelUsage` | 一次调用的计量 | `tokens_are_exact` 是承重字段 |
| `ModelAdapterCapabilities` | 适配器**实际强制**了什么 | 由适配器声明，可被测试 |

`ModelAdapterCapabilities.missing_for()` 让"这个适配器能不能跑无人值守调用"
变成一次**数据查询**而不是 `hasattr` 试探——`hasattr` 会让一个忽略上限的
适配器悄悄通过，那比直接拒绝更糟。

`OpenAICompatibleModel` 之所以声明 `supports_request_limits=True`，
是因为它真的做了两件事（测试读的是 HTTP 请求体，不是承诺）：

- `max_tokens` 进 payload → 预算记的输出上限是**真的** provider 侧上限；
- `stream_options.include_usage=True` → usage 才会回来。

`OfflineModel` / `PydanticAITestModel` 声明**空能力**，因此在任何付费路径上被拒。
测试替身永远不该满足付费检查。

**usage 缺失记为 `None`，绝不记 0。** 0 会把一次已经发生的调用退款。
`ModelUsage.encumbers()` 在不精确时返回 0，含义是"别退款"，不是"没花钱"。

### 预算：三维度全有或全无

`core/src/sora/application/activity_budget.py`：

```text
encumbered(reserved)              = reserved_units
encumbered(dispatched / unknown)  = max(reserved_units, charged_units)
encumbered(settled)               = charged_units
encumbered(released)              = 0
```

- **三维度分别记**（`request_count` / `input_tokens` / `output_tokens`），
  一个维度的上限说明不了另一个。
- **同一事务内检查全部维度再一起预留**，否则会存在"占了输出没占请求"的
  半预算 step——那正是下一次派发超支的状态。
- **`unknown` 不是 `released`**。超时/崩溃后可能已计费，唯一安全的读法是继续占用。
  释放它等于让日预算靠累积不确定性回满。
- **预留量由执行器自己的策略推出**，不是硬编码常量：`_budget_units(executor)`
  读执行器的 `max_output_tokens`。写死会两头错——估高了让可负担的 step 显得
  负担不起，估低了让真实调用越过它即将被约束的上限。
- 释放只可达于**未派发**状态。这个区分是 `released` 存在的全部理由。

`settle()` **按维度**判断：provider 只报了 output，那 42 就该按 42 结算，
input 保持预留。一次判断会让已测的一侧多收、未测的一侧少收。

`reconcile()` 追加到 `reconciled:<scope>` 而不是原地改写——抹掉"这个数字曾经不确定"
正是读者判断账本可信度所需要的信息。

### 零 Provider 是结构，不是约定

`app.py`：

```python
if provider_status["chat"] == "configured":
    for kind in (STORY_KIND, READING_KIND):
        steps.register_executor(ModelStepExecutor(...))
```

没配 Provider 时 `story`/`reading` **压根没有注册**，`normalize` 直接
`unknown activity kind`。测试通过数 `model.calls` 而不是信任一个标志来固定这一点。

### 配置

`config.autonomy_budget_limits()`，环境变量可覆盖
（`SORA_BUDGET_REQUESTS` / `_INPUT_TOKENS` / `_OUTPUT_TOKENS`）。
默认刻意小：20 次 / 4 万输入 / 8 千输出 token per day per scope。
**默认值宽一点就意味着一个 bug 在被人发现之前先花掉真钱。**
解析失败或负值回退默认，绝不静默变成"无限制"。

## [S3] Scope / Out of Scope

**做**：受限端口（limits/usage/capabilities）、预算存储（预留/结算/未知/释放/对账）、
`ModelStepExecutor`（story/reading）、step 服务接入预算、app 装配、配置、28 条测试。

**不做**：心跳发起 step（R4）、`project.step.retry`、step 状态事件推送（R3）、
UI 与设置页暴露预算、`cancel_latency` 类的前台抢占接线。
**钱**：没有价格表，所以没有费用估算门槛——按虚构单价批准付费预算是比没有预算更坏的事。

## [S4] Files

- `core/src/sora/ports/model.py`：`ModelUsage` / `ModelRequestLimits` /
  `ModelAdapterCapabilities`（含 `missing_for`）、`ModelChunk.usage`、
  `_usage_from_payload`、`OpenAICompatibleModel` 真正强制 limits；
- `core/src/sora/application/activity_budget.py`（新）：`BudgetLimits`、
  `ReservationResult`、`ActivityBudgetStore`、`period_id_for`；
- `core/src/sora/application/activity_model_step.py`（新）：`ModelStepExecutor`、
  `ControlledCallPolicy`、两个 kind 常量；
- `core/src/sora/application/activity_execution.py`：预算预留/结算接线、
  `_budget_units(executor)`、`_fail_in_conn` 接受 queued 源相位；
- `core/src/sora/config.py`：三个默认上限 + `autonomy_budget_limits()`；
- `core/src/sora/app.py`：预算装配 + 仅在 `chat == configured` 时注册模型执行器；
- `tests/test_activity_budget.py`（新，17 条）、
  `tests/test_model_controlled_call.py`（新，11 条）。

## [S5] Evaluation dataset and gates

无新增 eval 数据集。本片判定全在单测里，因为要证明的是"账目不能自欺"，
不是"检索/抽取准不准"。

## [S6] Performance evidence

未做独立性能测量。诚实说明：一次 step 的预算操作是**固定语句数**
（预留 1 次读 ×3 维度 + 3 插入，结算 1 读 + 3 更新），与历史长度无关；
`ix_activity_budget_usage(scope, period_id, accounting_state)` 服务按 scope/周期聚合的读。
**未跑 50000 行规模的保留/清理审查**——本片没有改动任何保留策略，所以不触发该门槛；
若后续 R3/R4 让预算表开始积累历史，这一项必须补上。

## [S7] Verification（实际执行结果）

| 检查 | 结果 |
| --- | --- |
| `uv run pytest -c pytest.ini ../tests/test_activity_budget.py` | **17 passed**：全维度全有或全无（半个预算 step 不存在）；预留至少 1 次请求；未上报 usage 按**全额**结算；精确 usage 按实报结算；unknown 继续占用且下一 step 拿不到；released 归零且**不可被 unknown 复活**；两个 scope 互不抢占；**未测维度不按 0 结算**（input 保持预留而 output 用 42）；reconcile 追加不覆写；本地日历周期；默认上限小且拒绝乱值（含负数） |
| `uv run pytest -c pytest.ini ../tests/test_model_controlled_call.py` | **11 passed**：能力声明与缺口报告；**`max_tokens=321` 与 `include_usage` 真的进了 HTTP 请求体**；无 limits 的普通聊天**不新增任何参数**；usage 抵达终块；部分 usage 按部分传递（不声称精确）；缺失 usage 为 `None` 非 0；受控调用不带 tools；失败不泄漏 key/URL；超时归类且**只发一次**；OfflineModel/测试替身声明空能力 |
| `uv run pytest -c pytest.ini`（R1+R2+模型/对话/网关/项目/生命线邻近回归） | **126 passed** |
| `uv run python scripts/eval_shared_project_lifecycle.py` | **13/13 PASS**（未回退） |
| `uv run ruff check src ../tests scripts ../scripts` | All checks passed |
| `SORA_DATA_ROOT=<隔离目录> uv run python scripts/acceptance_smoke.py` | **ACCEPT_SMOKE_OK**（真实 Core 进程 + WS：六类 Provider 全 disabled、零联网、鉴权与 stdio 隔离成立） |
| 全量 `uv run pytest -q` | **1567 tests / 3 failed / 12 skipped**（junit 精确统计）。3 条失败仍是 R1 已用 stash 对照证明的既有 C1 评测问题（`c1-memory-retrieval-quality: expected 15 cases, parsed 8`），与本片无关 |

### 关于 `acceptance_smoke.py` 的运行方式

直接跑会失败在 `assert set(providers.values()) == {"disabled"}`——因为本机
`%LOCALAPPDATA%\Sora` 里有持久化的 Provider 配置。**同样用 `git stash` 对照过：
撤掉本片文件后失败一模一样**，属既有环境状态而非代码回归。
按 §P0「建隔离数据根」的要求，用 `SORA_DATA_ROOT=<临时目录>` 跑即通过。
这一点值得写下来：它不是偶发环境问题，而是**只要本机配过模型，
零 Provider 门禁就必然失败**——该脚本需要固定隔离才可复用。

### 实现过程中被测试抓到的四个真问题

1. **`_fail_in_conn` 只接受 `dispatched` 源相位**，而预算不足/适配器被拒都发生在
   派发**之前**，attempt 永远停在 `queued`——看起来像"还有活没干"，
   实际上决定已经做完了。这是把内部相位机暴露成了产品谎言。
2. **`snapshot` 用 `max(reserved, charged)`**，于是向下结算被吞掉：真实用 120
   token 结算后仍按 800 占用，日预算被静默收紧。这与设计的"结算后可释放"矛盾。
3. **`settle` 按 usage 对整体判断精确性**，导致只报了一侧的 usage 被整体退回全额。
   改成按维度判断。
4. **`_budget_units` 硬编码 2000/800**，与执行器真实成本脱钩：测试限额 1000/500
   时每步都"超支"，第一版测试全红。硬编码估高会让可负担的 step 显得负担不起。
5. 另：`reconcile` 原本 `INSERT ... SELECT` 复制同一 `(attempt, dimension, scope,
   period)`，撞上 0032 的唯一索引。改为写入独立的 `reconciled:<scope>`。

## [S8] Limitations / not accepted

- **不宣称"她在自己做事"**：心跳回调仍只跑 B3 生产器，没有任何代码从调度
  发起一个 step。这是 R4，也是 B4 真正的产品意义所在。
- **不宣称预算已接入 UI/设置**：`SORA_BUDGET_*` 是环境变量，启动级决定；
  设计要求"开启需授权范围与预算"的用户可见配置未做（D2）。
- **不宣称前台抢占已接线**：`design §6.2` 的协调器顺序（锁定/撤权/抢占与派发
  排队）本片只做了"预算预留先于派发"这一条，跨切片的取消传播仍属 R3。
- **不宣称 exactly-once**：本地最多一次成功可验证；远端计费最多一次
  **不能**由客户端保证。`max_transport_attempts=1` 只保证适配器不自发重发。
- **钱没有单价**：预算是 token 数量上限，不是金额上限。
- ~~`recover_interrupted()` 依旧**未在 app.py 启动时调用**（R1 起就记着）。~~
  **此条已过时（2026-10-17 核实）**：`app.py:388` 确实调用它。这正是本轮追出
  缺陷的前提——它**真的**在跑，所以每次非正常退出都会把在途 step 的预留改成
  `unknown`。该状态的收尾入口（`reconcile` 的 IPC 命令）与可见面（`autonomy.status`
  的 `stranded`）见 `budget-unknown-reconciliation-releases-20261017.md` 与
  `stranded-holds-visible-and-reconcilable-20261017.md`。
  **教训**：一条"未做"的限制记录会**悄悄变成假话**——功能被别人接上了，而限制清单
  没人回头改。限制清单本身也需要被验证，不能只往下追加。
- 真模型、干净机、原生双窗、签名照旧未验收。C1 记忆检索评测的
  `expected 15 cases, parsed 8` 仍是接手前既有问题（见 R1 切片 §S7 的 stash 对照）。
