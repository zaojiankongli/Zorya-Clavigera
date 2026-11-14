# P0-1 · 前缀稳定的运行期证据（F1 前置）

> 调研出处：`new-architecture-and-astrbot-survey-20261031.md` §3.1 · P0-1（「F1 真模型上线前必须做」）
> 既有验收：`sp-stable-prefix-invariants-20261011.md`（H1）· `tests/test_prompt_stability.py`

## 1. 调研结论的一处修正（先核实再动手）

调研 P0-1 说「没有任何 cache_control 标记」「缺执行层」。逐条核实后：

- **字节不变量测试已存在**。H1（2026-10-11）已把「跨轮 sha256 一致」「失效事件枚举
  （nickname / offline）」「签名固定 `{nickname, offline}`」固定进 `test_prompt_stability.py`；
  会话级冻结快照被设计文档**明确否决**（重算即失效，不存在漏枚举陈旧的风险）。
- **Provider 缓存命中计数已存在且在真实路径上**：`_record_prompt_cache`（runs.py:1892
  在每个模型回合的 terminal usage 上调用）→ `prompt_cache_reported` /
  `prompt_cache_hit_tokens` / `prompt_cache_hit_rounds` 三个 counter，并经 B3 总线进诊断窗口。

所以「执行层」不缺的是**机制**，缺的是**运行期证据**：测试证明组装函数是纯函数，
但那只在这台 CI 机器上成立。一个只在生产破坏稳定性的贡献者（环境相关的 section、
locale 字符串、时区读取）会通过全部测试，同时悄悄让每个 provider 缓存回合全价重算。
F1 上线后没有任何手段回答「这个用户的前缀到底稳不稳」。

## 2. 实现位置：每回合记录前缀摘要

| 环节 | 位置 |
|---|---|
| 计算 | `_run_stream_body`：`sha256(prompt_context.base)`——builder 的 `base` 就是渲染时 items 追加其后的那段，即 provider 能缓存的前缀本身；摘要取自**即将发出的字节**，记录的事实与发出的字节不可能不一致 |
| 携带 | `timing.set_stable_prefix_digest(...)`（新方法 + `sp_base_bytes` counter） |
| 发布 | `publish_turn_observation(..., prefix_digest=...)`——`TurnObservation` 新增**类型化字段** `prefix_digest: str`，不进 `counters`（那是 int-only） |
| 窗口 | `TurnSummary.prefix_digest` → `diag.state.turns[].prefix_digest` |
| 页面 | 设置页「前缀稳定：…」，四种读数：还没记录 / 只有 1 个回合，还不能比较 / 最近 N 个回合前缀一致 / 前缀变了（N 种） |

**内容自由边界**：总线和窗口都是 content-free 的设计，摘要不是前缀——persona 文本
无法从 sha256 恢复。`test_the_digest_is_content_free` 用昵称探针固定这一点。

## 3. 验证

| 项 | 读数 |
|---|---|
| `tests/test_prompt_stability.py` | **18 passed**（15 既有 + 3 新增） |
| 负对照（实现前） | 3 条新测试**全红**：`sp_base_sha256` 字段不存在，`None != None` |
| `test_runtime_timing` / `turn_diagnostics` / `turn_observation` / `prompt_registry` | **37 passed** |
| `shell_build` / `shell_lint` | `SHELL_BUILD_OK` / `SHELL_LINT_OK` |
| `scripts/e2e_settings_form.py` | **21 steps, SHELL_SETTINGS_FORM_E2E_OK**（新增前缀行断言；旅程现在真实发送一个离线回合，使窗口非空） |
| 钩子库存 | 298 / 209，4 passed |
| `ruff` | `All checks passed!` |
| 全量 `uv run pytest -q` | **4138 passed, 10 skipped, 0 failed in 1383.56s (0:23:03)**（4135 → 4138，+3 即本片新测试） |

### 3.1 三条新测试各自固定什么

1. `test_every_turn_records_its_prefix_digest`：真实回合发布的摘要 == 纯函数 base 的
   sha256——**运行期事实与组装期事实是同一个事实，每回合核对**，而不是只在 CI。
2. `test_the_digest_is_content_free`：观察载荷里搜不到昵称原文，摘要是 64 位。
3. `test_a_prefix_change_is_visible_in_the_window`：nickname 修正后两回合摘要**必须不同**——
   如果窗口跨失效事件还报同一个摘要，这份证据就在撒谎（把「变了」报成「稳」）。

### 3.2 e2e 断言的选择（为什么断「还不能比较」而不是「一致」）

这条旅程只发**一个**回合，诚实的读数就是「还不能比较」。断言「前缀一致」需要两个回合，
会让旅程为一点归因收益变得 flaky；同时拒绝 16 位以上裸哈希出现在页面上——
**页面说人话，不展示摘要值**。「前缀一致」的正向读数由
`test_every_turn_records_its_prefix_digest`（同会话两回合）在单测层证明。

### 3.3 本片踩的坑（如实记）

- 把新方法插在 `increment` 的**中间**（锚点行选了上一行），语法错误当场被收集期抓住。
- e2e 第一次红：`diag-prefix` 不渲染——这条旅程**不发聊天消息**，窗口是空的，
  `v-if="diag.turns?.turns.length"` 不成立。修法是旅程真实发送一个离线回合，
  并等回复行离开 streaming 态（`.chat-st` detached，ui.e2e 的同一结构钩子）再读诊断页——
  **turn_end 在运行结束时发布**，过早读取会把「还没发生」误读成「没实现」。
- 导航标签想当然写了「对话」，实际是「相伴」；发送后回设置页还要再点一次「设置」。

## 4. 诚实清单（未做）

- **没有每会话的累计统计**（如「本会话 95% 回合前缀一致」）——窗口只有 20 回合，
  且这是诊断页不是账本。若 F1 需要命中率报表，应当落表并有保留策略，不是加长窗口。
- **`sp_base_bytes` counter 只进 timing trace，不进页面**——字节数会随 profile 变化，
  展示它是给评测脚本用的（trace 消费者），不是给人看的。
- **Provider 侧命中率（`prompt_cache_hit_tokens`）已有 counter，但页面不展示**：
  离线模型从不报 usage，页面会永远是「没有回合报告过缓存」——这句话没有行动价值，
  等 F1 真模型上线时再决定它该出现在哪。
- **没有验证 DeepSeek/OpenAI 两种 usage 形状在真网关上的解析**——
  `ports/model.py:_cached_input_tokens` 的双形状读取是既有代码，本片没有真模型可测。