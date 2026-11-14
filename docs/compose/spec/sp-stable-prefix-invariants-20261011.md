# SP 稳定前缀：跨轮字节不变量与失效事件枚举（H1，2026-10-11）

状态：[S1]–[S3] 设计与实现；[S4] 验证见 §5
上游调研：`hermes-borrowing-survey-20261010.md` §H1（SP 稳定前缀与缓存不变量，
F1 前置）；既有基础：`hermes-inspired-tool-registry-20261010.md` §6.1 已把
函数级确定性 / 无时间戳 / base 前缀结构 / 预算不侵 base 四条固定进
`tests/test_prompt_stability.py`（5 用例）。
本片补 H1 验收剩下的两件：**真实回合路径上的跨轮字节稳定**、**失效事件
枚举有测试**。

## 1. 代码侧核实（立项前置，2026-10-11）

调研的三个预设被逐条核实，两处修正、一处推翻：

1. **「拼接顺序与 section 选择逐轮可变，前缀必然逐轮漂移」——不成立。**
   chat SP 的 base 是 `assemble_system_prompt(nickname, offline)`
   （runs.py:117）→ `build_persona` → `PersonaSlots.to_prompt`：静态
   registry 块（conversation-v1 profile）+ 可选 nickname 行 + offline/
   online 行。所有 section/context items 全部在 base 之后追加（§6.1 已固定）。
   base 是 `(nickname 值, offline 位, profile 版本)` 的**纯函数**——值不变
   则字节不变。
2. **「vault 状态变」是失效事件——不成立。** vault 状态不进 chat SP
   （assembly.py 没有该输入）。调研的三事件清单收敛为两个：
   nickname 值变、offline 位变。
3. **「persona 基座做成会话级冻结快照（首轮构建、显式失效才重建）」
   ——不预建。** Sora 与 Hermes 的语境不同向：Hermes 每轮从 Context
   Files 重建 SP（first-match-wins 文件面），快照同时服务它的正确性与
   成本；Sora 的 base 是纯函数，逐轮重算只是一次字符串 join，成本可忽略，
   且**重算本身就是失效**——不存在「枚举漏一个失效事件就陈旧」的正确性
   风险（与 H2「每轮重读即失效」同一哲学，见 memory-frozen-baseline §2）。
   provider 侧 prompt 缓存匹配的是**发出的字节**：只要不变量被测试固定，
   F1 的缓存命中不需要任何本地冻结机制。每轮唯一昂贵输入是
   `prompt_nickname` 检索（~6.7ms，已挪出首 token 路径与 TTFT 重叠）——
   它是语义特性（称呼修正必须下一轮生效），不是缓存缺陷，不该缓存。

## 2. 设计决定（S1）

本片**零运行时改动**，把 H1 验收固定进测试，并对调研「学什么」的四条缓存
不变量逐条盘点：

| Hermes 不变量 | 盘点结果 |
|---|---|
| SP 字节稳定 | 本片固定：真实回合路径跨轮哈希一致 + 每轮 base 等于纯函数值 |
| 工具 schema 稳定 | 本片固定：`visible_openai_tool_defs()` 跨调用与跨轮逐字节相等（注册序即输出序，registry `generation` 语义已有测试） |
| 历史 api_content 可重放 | F1 工具循环落地时固定——现在没有 api_content 历史，无物可固定 |
| 工具调用 id 确定 | `call_id` 现取 provider 返回值（runs.py:1494，provider 未给则退工具名）；F1 立项时决定是否确定性派生，现在不预建 |

失效事件枚举（base 字节变更的**全部**合法原因）：

1. **nickname 值变**：`prompt_nickname` 每轮经生产检索解析（修正 outrank
   引导，`resolve_current_nickname`），值变 → base 变。分歧点从 nickname
   行开始——它在 base 尾部（静态身份层之后、模式行之前），符合 Hermes
   「易变内容靠后」的分层排序，缓存损失被推到最后一段。
2. **offline 位变**：派生自 `model.profile_id == "offline-v1"`（send 期
   判定，注释已声明「offline 是实际在用模型的属性」）；位变只改 base
   最后一行的模式行。

枚举的**执行化**：`inspect.signature(assemble_system_prompt)` 参数集固定为
`{nickname, offline}`——未来给它加任何参数都是新增失效事件，必须同时新增
对应的失效测试，否则该测试红。

明确不做：会话级冻结快照（§1.3）；Context Files first-match-wins（Sora
无 workspace 概念，调研已列不搬）。

## 3. 实现（S2）

新增测试全部进 `tests/test_prompt_stability.py`（同主题同文件，稳定前缀
不变量的唯一之家）。运行时路径用例复用 H2 的 harness 模式
（`_SilentModel` 逐轮记录到达模型的 system；真实 ConversationStore +
CognitionStore + RunController）：

1. `test_system_bytes_stable_across_real_turns`：同一会话 4 轮、不同
   user_text；断言每轮 system 以纯函数 base 开头，且 base 段 sha256 逐轮
   一致（H1 验收原文「同一会话 N 轮的 SP 字节哈希稳定」）。
2. `test_nickname_change_is_an_enumerated_invalidation_event`：建立
   sourced `name` 断言 → 轮 1 base 带称呼；更高置信度的修正断言 → 轮 2
   base 换新称呼且旧称呼消失；两轮 base 的静态层（除 nickname 行与模式行
   外）逐字节相同——分歧精确到易变槽。
3. `test_offline_flip_changes_only_the_mode_line`：`base(True)` 与
   `base(False)` 的行序列除最后一行外逐字节相同。
4. `test_assembly_signature_pins_the_enumeration`：签名固定
   `{nickname, offline}`（§2 的执行化枚举）。
5. `test_tool_schema_stable_across_turns`：`ToolRuntime.
   visible_openai_tool_defs()` 两次调用与一轮真实 send 前后逐字节相等
   （skills 未注入时门惯性放行，与 test_capability_gating 的既有语义
   一致）。

## 4. Verification（S4）

见 §5（读数回填）。

## 5. Verification 读数（S4，回填）

- `uv run ruff --version` = 0.16.8，与 `uv.lock` 一致；`ruff check`
  `../tests/test_prompt_stability.py` 全绿。
- 定向：`uv run pytest -q -c pyproject.toml ../tests/test_prompt_stability.py`
  → **10 passed**（既有 5 + 本片 5，3.89s）。
- 回归：`test_memory_runtime + test_capability_gating +
  test_critical_baseline + test_prompt_registry` → **28 passed**（nickname
  运行时语义、工具可见门、H2 同源 harness、prompt 注册表均不受影响）。
- 全量：`uv run pytest -q` → **1927 passed, 10 skipped, 3 xfailed**（6:53，
  exit 0；本片前基线 1896/10/3，增量为并行落地的 System One 与 Omni 语音
  两切片的用例）。

## 6. F1 留钩

F1 立项时：provider 缓存命中所需要的只有「发出的前缀字节稳定」——本片
测试即其验收，无需任何本地机制。若届时还要省掉本地 join（预计无必要），
再加 `(nickname, offline, profile 版本)` 键的 memo；`prompt_nickname`
检索是否缓存必须单独决策（语义新鲜度 vs 延迟——现有时序重叠结构已把
它挪出关键路径）。
