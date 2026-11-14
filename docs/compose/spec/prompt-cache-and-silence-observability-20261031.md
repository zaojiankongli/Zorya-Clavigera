# 缓存可见性与沉默可读（P0 两片，2026-10-31）

- 状态：**实现完成，本机验证见 §6**。零新增表、零新增迁移、零新增依赖。
- 上游：`new-architecture-and-astrbot-survey-20261031.md` §3.1 P0-1；
  `astrbot-proposal-review-20261031.md` §4.1（抑制原因可观测的重述版）。
  两份独立调研都指向这两项，且都不与既有 ADR 冲突。
- 一句话：**「缓存到底有没有命中」和「她今天为什么没说话」两件事，此前在系统里都查不到。**

## 1. 立项前先测量（结论推翻了调研的一半假设）

调研假设「SP 前缀每轮漂移，所以缓存必然不命中」。实测（真实 `RunController`，
5 轮同会话，检索结果逐轮不同）**推翻了这一条**：

| 实测项 | 读数 |
|---|---|
| base 长度 | 472 字节，`sha256` 跨 5 轮恒定 |
| `system` 是否 `startswith(base)` | 5/5 为真 |
| 最长公共前缀 | **770 字节**（= base 472 + stable 段 298） |
| 分歧点位置 | 落在 `memory.policy` 之后，**从未进入 base** |
| 最短整串 | 770（turn1 无检索事实），可缓存占比 **100%** |

所以 `sp-stable-prefix-invariants-20261011` 那一轮的 H1 是**真的**：
base 是 `(nickname, offline, profile)` 的纯函数，逐轮重算即失效，不需要冻结快照。
本片**不重做那件事**——重新做一遍就是复制一份已有机制。

真正缺的是另一半：**没有任何地方记录 provider 到底命中了多少缓存**。
`ModelUsage` 里只有 `input_tokens/output_tokens/reasoning_tokens`，
Hit 与否只存在于网关响应里，读不回来。

## 2. P0-1 缓存命中可观测

### 2.1 数据侧：`ModelUsage.cached_input_tokens`

新增一个**非加性**字段，语义与 `reasoning_tokens` 同族：

- 它是 `input_tokens` 的**子集**，所以 `encumbers()` 不变（账单不改）；
- `None` 与 `0` **不是同一个事实**：`None` = provider 没报（可能根本没有缓存），
  `0` = 报了且本轮零命中。两者都计 0 会被读成「每次都全 miss」。

解析覆盖两种真实形状（`_cached_input_tokens`）：

| 形状 | 字段 | 来源 |
|---|---|---|
| OpenAI 式 | `prompt_tokens_details.cached_tokens` | 自动前缀缓存 |
| DeepSeek 式 | `prompt_cache_hit_tokens` | 顶层，已含在 `prompt_tokens` 内 |

`True` / 负数 / 字符串 / 浮点一律**丢弃而不是钳到 0**——不可用的数与缺失的数是同一个
「没报」，都不许被当成 miss。

### 2.2 观测侧：三个计数器

`_record_prompt_cache()` 把每轮的读上报到 timing trace（`counters` 是既有通道，
内容无关、已进 `summarize_runtime_timing`）：

| counter | 含义 |
|---|---|
| `prompt_cache_reported` | 本轮 provider 报了 cached 数（**分母**） |
| `prompt_cache_hit_tokens` | 命中 token 数 |
| `prompt_cache_hit_rounds` | 命中 > 0 的轮数 |

分母单独成项是这一片的重点：没有它，一个根本没有缓存的网关会让「命中率 = 0/0」
看起来像「每次都 miss」，于是任何基于它设的闸门都在量空气。

## 3. P0-2 沉默原因可读

### 3.1 现状核实

`initiative_candidates` 已经记了**提出来的**候选及其理由（`reason NOT NULL`，
`initiative_speaker.py:379` 还上屏）。没记的是**另一层**：`maybe_speak()`
在四种情况下直接 `return None`（时段不允许／配额用完／冷却未过／该小时无条目），
`maybe_speak_on_tick()` 还有 `busy`／无用户消息／无阶段／无触发四条。
这八条**是被算出来、没有写下来的**。

### 3.2 为什么没有加表

`initiative_candidates` **不能**复用：`life.py:829` 的去重查询是
`WHERE kind = :kind AND state != 'cancelled'`，写进 `suppressed` 行会让未来
真正提出的同一 kind 候选被静默判定为重复。

也没有新开表：沉默与发言是**同一天的同一份记录**，两行各自写同一天必然出现分歧——
这正是 `presence/energy.py:16-20` 记下的 second parallel mechanism。
已有的 `app_meta` 键 `initiative_state` 就是那一行。

### 3.3 `explain_pick`：一次决策，不是两次

把 `pick_initiative` 的五个 `return None` 换成带标签的返回，
`pick_initiative` 改为**委托** `explain_pick`。理由词表闭集：

```
daily_cap | cooldown | no_entry | signal_window | hour_window | empty_variant
```

speaker 层再补四条（`SILENCE_REASONS = SUPPRESSION_REASONS + 四条`）：
`episode_spoken / no_user_message / no_stage / no_trigger`。

词表越界**抛异常而不是写入数据库**：一个什么都接受的理由字段没法计数，而它存在的唯一
目的就是被计数。

### 3.4 只计「变化」，不按 tick 计

presence pump **每 60 秒一次**，而「没触发」是**持续状态**而非事件：一个安静的上午
480 次相同理由会把两次真实决策淹掉。所以同一 (reason, trigger) 连续出现时**不累加**，
只推进 `silence_last.at`，`since` 保留第一次的时刻。

## 3.5 真实 Core 上第一次没渲染出来——两处接线缺陷

这段值得单列，因为两处都是**单元测试全绿时依然错**的那一类：

1. **`ctx.initiative_speaker` 根本没被赋值。** `app.py` 里
   `initiative_speaker=speaker` 出现在 **`RunController(...)` 的参数表**里
   （第 1076 行），不是 `CoreContext(...)` 的（第 880 行）。`RunController` 用它做
   「欢迎回来」，而 context 上从来没有过这个属性。于是 `initiative.list` 读到的
   一直是 `None`，`silence` 字段不存在，面板什么都不显示。
   这不是靠读代码发现的——**e2e 在真实 Core 上等不到 `[data-testid="initiative-silence"]`**，
   截图里只有空状态。
2. **speaker 在 `ctx` 之后才构造**（它要 model profile 与 presence/energy stores），
   所以只能构造后赋值。这需要进 `tests/test_core_context_contract.py` 的
   `LATE_BOUND`，并写清理由；该门禁当场把我第一次的 `getattr` 写法判红
   （`ctx attributes not declared on CoreContext: ['initiative_speaker']`）。

修完之后补了一道**门禁**（`tests/test_core_context_contract.py::
test_a_late_bound_attribute_is_actually_assigned_in_app`）：
`LATE_BOUND` 里的每个名字都必须在 `app.py` 里有一条 `ctx.<name> = ...`。
原来的两道门各只查一半——「声明了吗」「写它有没有登记」——都不查
**「到底有没有这一行赋值」**，所以一个 `None` 能一路绿到用户面前。

修完之后 e2e 打印出的那一行是**真句子**：
`initiatives panel says why she stayed quiet: 今天她主动开过 1 次口。`
——这是本片唯一一处「端到端可读」的证据，也是它存在的意义。

顺带修正：`getattr(ctx, "initiative_speaker", None)` 已改为直接
`ctx.initiative_speaker`。用 `getattr` 兜底会让「属性忘了接」这件事
静默降级成「功能不存在」，而它正是这次的真因。

## 3.6 连全量跑出来的三处红，也都是真的

第一次全量跑出 `3 failed, 4052 passed`。三处都不是抖动：

1. **`test_person_voice_surface`：模板被我自己截断了。**
   那道门用 `text[find("<template>"):find("</template>")]` 取「用户能读到的部分」。
   我在沉默块里写了嵌套 `<template v-if>`，于是切片停在**内层**收尾标签，
   它再也看不到文件后半段——「原始 code 不许直接插页面」这条断言因此对着一段
   看不到的代码失败。改成 `v-if / v-else-if / v-else` 的 `<p>` 链后恢复。
   这类「门读文件的方式」本身也是一种契约，注释里写清了，免得下次再踩。
2. **`test_shell_testid_inventory`：账本数字过期。**
   新增 2 个钩子、且都被 e2e 引用，所以 `钩子总数 291→293`、
   `被旅程引用 202→204`、`待覆盖` 仍为 1。这是好红——它逼着账本跟上。
3. **`test_temp_root`：仓库里躺着我今天几轮全量留下的 `core/tmp*`。**
   9 个目录，全是 13:13–14:03 之间那几次被 `job_kill` 掉的套件写的
   （进程被砍在半路，临时根没来得及清）。确认没有活进程后逐个删掉；
   这道门自己也提示了「先确认树是安静的，别删别人正在用的」。
   **不是产品缺陷，是我自己的运行残留**——但写下它，因为「门红了先怪门」
   是这类问题最容易走错的一步。

## 4. 写这段测试时抓到的真 bug

`_write()` 原先写死一个全新的 dict：

```python
await self._save({"day": ..., "count": ..., "last": ..., "episodes": ...})
```

它与 `_note_silence()` 写**同一行**。先记沉默、后发言时，这次覆盖会把
`silence` / `silence_last` 整个抹掉——也就是**她越常说话，沉默记录越不准**。
改成先 `_state()` 再 `update()`。这个缺陷由
`test_a_changed_reason_counts_as_a_new_decision` 抓到（首版红）。

## 5. 对外可见

- `initiative.list`（IPC）的 `initiative.state` 载荷新增 `silence`：
  `{day, recorded_day, reasons[{reason,count}], last, spoken_today}`。
- 读是**纯投影**，不写行，问两次不会改变读数（有测试固定）。
- 昨天的记录不会被标成今天的：`recorded_day` 与 `day` 不一致时 `reasons` 为空、
  `last` 为 None，让面板能说「今天的记录还没开始」而不是拿昨天的理由充数。
- 已接壳：`InitiativesPanel.vue` 渲染一块 `[data-testid="initiative-silence"]`，
  位置刻意在空状态**之上**——列表为空时这块就是全部答案。
  句子表是**独立**的 `initiativeSilenceText`，不复用 `initiativeReasonText`：
  后者解释「已存在候选为什么被压住」，前者解释「为什么根本没有候选」，
  两者只共用 `cooldown` 一个词，合并会让一边的兜底悄悄回答另一边的问题。

## 6. Verification

| 门 | 结果 |
|---|---|
| `uv run ruff check src ../tests scripts ../scripts` | **All checks passed** |
| `uv run pytest -q ../tests/test_model_controlled_call.py` | 新增 2 项：缓存是子集不计费、缺失≠0、`True`/负数/字符串/浮点不算计数 |
| 同上，**走真实 SSE** | 再加 3 项（§6.2）：trailer 与 final-choice 两个读取点各一项，加「整条流没缓存字段 → None」一项 |
| `uv run pytest -q ../tests/test_runtime_timing.py` | 新增 2 项：命中进 trace；**报了 miss 与没报是不同 trace** |
| `uv run pytest -q ../tests/test_initiative_speaker.py` | 20 项通过（新增 12 项） |
| `uv run pytest -q ../tests/ -k initiative` | **96 passed** |
| 负对照（缓存） | 注掉 `_record_prompt_cache` 调用 → 2 项红（`KeyError: 'prompt_cache_reported'`） |
| 负对照（沉默） | 注掉 `_note_silence` 调用 → 5 项红 |
| `uv run python scripts/shell_build.py` | `SHELL_BUILD_OK`（22 bundles） |
| `uv run python scripts/shell_lint.py` | `SHELL_LINT_OK` |
| `uv run pytest -q ../tests/test_core_context_contract.py` | 4 项（新增「late-bound 必须真被赋值」一项，负对照删掉赋值即红） |
| `uv run python scripts/e2e_memory.py` | `SHELL_E2E_OK`，**17 步**全过（真实 Core + 真实 WS + 真实浏览器）；新增那一步断言沉默块**渲染出真句子** |
| 迁移数 | **61**，未变 |
| 全量 `uv run pytest -q` | 见 §6.1 |

**全量**：`4055 passed, 10 skipped`，0 failed（§6.1）。

## 7. 没有做的

- **没有设「缓存命中率闸门」**。计数器有了，但还没有一个 provider 真跑过、没有阈值，
  现在设阈值就是猜。按仓库纪律（性能门不许有绝对毫秒断言）应先用真网关量出基数。
- **没有真网关读数**——但已不再是「没验证过形状」。补了三个走
  `OpenAICompatibleModel.stream` 的 SSE 用例（§6.2），证明缓存数在**流式循环的两个
  读取点**都能活到终块。仍然**没有任何一条真实 provider 响应被观察过**：
  MockTransport 造的是字节，不是网关。
- 没有改 `assembled` prompt 的字节（§1 实测证明它已经是对的，动它就是退步）。
- 没有新增迁移（仍 **61**，`MIGRATION_IDS` 实测）、没有新增依赖、没有改
  `packages/protocol`。

## 6.1 全量结果

```
uv run pytest -q   →   4058 passed, 10 skipped, 2 warnings in 1298.05s (0:21:38)
```

**0 failed。** 在此之前的三次全量都红过（`3 failed` 那次的三处已在 §3.6 逐条处理），
所以这一行不是「第一次就跑过」，而是**修完三类问题之后的读数**。
4055 → 4058 多出来的三项就是 §6.2 补的流式用例。

同批次同时绿的还有：
- `uv run ruff check src ../tests scripts ../scripts` → `All checks passed!`
- `uv run python scripts/shell_build.py` → `SHELL_BUILD_OK`
- `uv run python scripts/shell_lint.py` → `SHELL_LINT_OK`
- `uv run python scripts/e2e_memory.py` → `SHELL_E2E_OK`，17 步，含沉默块那一步（真句子）

## 6.2 补上的那块：缓存数确实能活过流式循环

原先的三个缓存测试都直接调 `_usage_from_payload`——它们证明的是**解析器**对不对，
不是**数字有没有送到终块**。而流式循环里读 `usage` 的地方有**两处**
（`ports/model.py:381` 的 usage-only trailer，与 `:392` 的 Zhipu 式 final-choice 事件），
一个字段完全可能解析正确却在某一处被丢掉。

补的三个用例走真实 SSE 字节（既有 `recorder` + `MockTransport`，不碰网络）：

| 用例 | 固定的是 |
|---|---|
| trailer 里的 `cached_tokens` | 读取点一：usage-only trailer |
| **final choice 事件**上的 `prompt_cache_hit_tokens` | 读取点二——本机实测网关就是这一族 |
| 整条流都没有缓存字段 | 端到端地「没报 ≠ 0 次命中」 |

负对照：把 `cached_input_tokens=_cached_input_tokens(raw)` 改成 `None`，
**4 项红**（其中 2 项是新增的流式用例），恢复后 43 项全绿。

### 这一步仍然证明不了的

- 全量是在**开发机**上跑的。没跑冻结产物（`frozen_smoke`）、没跑
  `acceptance_smoke`、没跑 `perf_all`。
- 没有真网关，所以**缓存计数器从来没被一条真响应驱动过**；
  它的正确性目前只有「两种 provider 形状能解析」+「计数进 trace」两类证据。
