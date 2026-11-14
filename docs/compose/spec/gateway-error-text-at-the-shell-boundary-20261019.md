---
feature: gateway-error-text-at-the-shell-boundary
status: 量掉并修在边界；33 个错误码 + 8 个状态标签全部中文；10 项测试；变异 18 杀 / 1 无操作；真渲染 12 步
updated: 2026-10-19
baseline: 未提交工作树（HEAD 6f2bd46 之后）
---

# 网关/适配器的英文错误码与状态标签：§6.183 写"未量"，本轮量掉

## 1. 起因：上一轮自己写下的"未做"

§6.183 结尾原文：

> shell 里还有别的地方自己拼 Core 文本（例如 `ChannelsPanel` 的
> `连接失败：${adapter.error}`——**适配器**的错误，不是 IPC code，**本轮没管、没量它是否英文**）。

本轮量掉。**结论：缺陷成立，而且比我预想的大一个量级**——不是"几处文案"，是 **33 个码**，
其中 **17 个**是我第一版扫描器**看不到**的（见 §3）。渲染时又当场看见第二个同族缺陷（见 §4.3）。

## 2. 测量：这些值从哪来、到哪去

**出口**（全仓 grep 确认 ChannelsPanel 是唯一消费者）：

- `core/src/sora/ipc/handlers/system.py:60` `gateway.status` → `ctx.gateway.status()`
  （`core/src/sora/gateway/service.py:82-104`）：`"error": self.error`、`"state": self.state`、
  `"adapters": {name: adapter.status()}`；零配置走 `disabled_status()`（`config.py:369-383`，error 恒 None）。
- 适配器态：`core/src/sora/gateway/adapters/qq_bot.py:202-232`，`"error": self.last_error`。

**入眼的三处**（`shell/src/components/ChannelsPanel.vue`）：

| 行 | 原来的样子 | 问题 |
|---|---|---|
| 告警行 | `{{ error \|\| gateway?.error \|\| adapterError }}`（`role="alert"`） | 网关起不来时**整句就是这个英文码** |
| 适配器聚合 | `out.push(\`${id}: ${adapter.error}\`)` | 裸码 |
| 行详情 | `detail: \`连接失败：${adapter.error}\`` | 有中文前缀，但后面是裸码 |
| 状态芯片 | `localState` 落到 `label: value.state` | **渲染时看见"misconfigured"**（§4.3） |

**值不是句子，是英文 snake_case token**——没有一个含空格或句末标点。

## 3. 两条独立证据链（本轮最重要的方法）

**第一版我写了一个 AST 扫描器，只看到 16 个码，测试全绿。** 派出的独立审计（另一个 agent，
**不复用我的探针**）用两种方法各来一遍：逐行读源码 + **真跑**（坏配置、真占端口、
桩 listener、适配器的会话失败阶梯，把 `.error` 读回来）。结论：**33 个**。

差的 17 个全在我扫描器的**形状盲区**里：

1. **由异常携带的码**：`self.last_error = code`（`_fail` 的形参）← `self._fail(exc.code)`
   ← `raise _SessionFailure("token_rejected")`。只认"直接写字面量到字段"的扫描器
   于是把 `token_*` / `gateway_*` / `hello_timeout` / `heartbeat_timeout` 等**全部漏掉**。
2. **元组赋值**：`self.state, self.error = "unavailable", "bind_failed"`（`service.py:165`）——
   整体看右值会把 `"misconfigured"` 这种**状态**当成错误码。

**这已经是同一类错误第二次咬人**：§6.183 的手工清点漏了 `not_found`。
所以本轮的测试**不靠单一探针**：静态扫描 + **一份独立枚举出来的声明式期望表**，
两者取并集双向核对；扫描器本身再用"每种形状的夹具"单元自检。

**并集 33 个码**（9 个走 `gateway.status.error`，27 个走 `adapters[*].error`，重叠 3 个）；
**状态 7 个**（`disabled`/`misconfigured`/`starting`/`listening`/`unavailable`/`stopping`/`stopped`，
表里另有 `ready`——旧壳渲染过它、契约写的是 `listening`，`ChannelsPanel` 两个都收，故作为**声明式容差**）。

**取值集合是封闭的，不是开放的**（我第一版注释里写反了，已更正）：
`last_error = exc.code` 存的是**我们自己的** `GatewayError.code`（字面量都在 `service.py`）；
平台自己的 `code` 在 `_access_token` 里被映射成 `token_rate_limited`/`token_rejected`
（`qq_bot.py:431-434`），且**故意不落 message**；唯一存进状态的载荷码来自
`row["error_code"]`，写入值只有 `"run_failed"` 或空。兜底句仍然保留：
将来新增适配器注册进 `LocalChannelGateway.adapters` 时必须还能读。

**顺带量到一个更直接的英文句子**：`ChannelsPanel.vue` 的
`error.value = String(e)` 包着 `invoke("provider_config_set")`，
而 Tauri 命令是以**纯英文字符串** reject 的（`shell/src-tauri/src/core_process.rs:146`
`"CryptProtectData failed"`、`:252` `"provider config round-trip lost values; refusing to write"`）——
这一处**不是码、是句子**，同样会成为告警的全部内容。

## 4. 修法：仍然修在边界

### 4.1 错误码

新增 `shell/src/lib/gatewayErrorText.ts`：**33 个码 → 一句中文**，加兜底
`GATEWAY_ERROR_FALLBACK = "平台连接出现异常"`，以及 `describeGatewayError(code)`
→ `"<中文句>（技术原因：<code>）"`。**码一个都不丢**：它是用户能报给支持的唯一凭据，
而"连接失败"三个字说不清是令牌、名单还是端口。

接在**三处渲染点**（行详情 / 逐适配器聚合 / `role="alert"`），外加采纳失败那条
Tauri 句子前面补一句中文（`渠道设置没能生效（技术原因：…）`）。

### 4.2 状态标签

`GATEWAY_STATE_TEXT`（8 条）+ `gatewayStateLabel(state)`：已知状态给短中文标签，
**未知状态保留原 token 并标注"技术原因"**——同样的边界形状，因为同一个芯片。

### 4.3 这一处是"看一眼渲染结果"才发现的

第一版改完、测试全绿、e2e 也过之后，**截图里状态芯片写着 `misconfigured`**——
审计早就把它标为"同族泄漏，未修"，而我原本把它写进了"未做"。
是**自己录的那张截图**把它变成了必须处理的事实（§6.181 的教训：读一段链 ≠ 渲染它）。
修完重渲：芯片显示 **"配置有误"**。

## 5. 测试（`tests/test_gateway_error_text_covers_codes.py`，10 项）

| 测试 | 断言 |
|---|---|
| `the_scanner_sees_every_shape_a_code_can_arrive_in` | 夹具同时含五种形状，**逐一命中**；负对照：字典键 `"error"`、非 error 字段、未被 taint 的 return、元组里的 **state** 半、**`retry=True`**、无处理器绑定的类——都**不得**被收集 |
| `the_scan_still_covers_the_shapes_that_need_a_second_pass` | 正向控制：`bind_failed`/`listener_failed`/`core_unavailable`/`storage_unavailable` 必须在扫描结果里（丢形状就红） |
| `every_gateway_error_value_has_a_chinese_sentence` | `扫描 ∪ 期望表 ⊆ 表` |
| `no_entry_core_cannot_produce` | `表 ⊆ 扫描 ∪ 期望表`（"谁都不能产生"的条目是死条目） |
| `every_expected_code_still_exists_in_the_package` | **防腐烂**：期望表里每个码必须仍是包里的 **AST 字符串常量** |
| `every_sentence_is_chinese_and_distinct` | 中文、互不相同、**不得等于 fallback** |
| `every_gateway_state_has_a_chinese_label` | 状态表覆盖扫描到的状态；多出 `ready` 之外的状态就红；**唯一允许共享标签的是 `listening`/`ready`（同一个事实的两个名字）** |
| `the_configs_really_produce_the_codes_the_shell_covers` | **行为**：真跑 `GatewayConfig.from_env`/`QqBotConfig.from_env` 的 10 条坏输入路径，断言产出的码与表一致 |
| `the_panel_renders_gateway_errors_through_the_mapping` | 三处接线确实走映射；**负对照**：旧的裸码形状不得回来；采纳失败仍带中文句 |
| `the_panel_renders_the_gateway_state_through_the_mapping` | 芯片走状态映射；`label: value.state` 不得回来 |

**期望表是"声明式期望"而不是快照**：它来自**驱动真实代码**的独立枚举，
且每个码都要在包里仍以字面量存在——Core 改名就红，而不是悄悄留一条什么都不描述的条目。

## 6. 真渲染（本轮把 §6.183 的"没在浏览器里验过"补上了）

`shell/e2e/ui.e2e.mjs`（**在 perf_all 门里**）现在以"**启用但配置错误**的网关"启动 Core
（`SORA_GATEWAY_ENABLED=1` + 太短的 `SORA_GATEWAY_TOKEN` → `invalid_token`；
这种状态下 Core 照常启动，不监听、不拒绝，见 `service.py:132-143`），并在第 9 步进"渠道"页：

```text
PASS  channels: gateway error reads as a sentence, code kept as detail —
      网关令牌不合法（技术原因：invalid_token） / 配置有误
UI_E2E_OK        （12 step(s)）
```

截图：`dist/ui-e2e/06-channels-gateway-error.png`（本切片就是靠它发现 §4.3 的）。
断言写在**语义**上：主句必须含中文、**必须仍带 `invalid_token`**（诊断不许丢）、
状态芯片同样必须含中文——**不是**匹配某句写死的文案。

## 7. 变异：18 杀 / 1 无操作（两个幸存者各教了我一件事）

```text
MUT1  删一个条目                          -> KILLED [every_gateway_error_value_has_a_chinese_sentence]
MUT2  加一个孤儿条目                      -> KILLED [no_entry_core_cannot_produce]
MUT3  条目改成英文                        -> KILLED [every_sentence_is_chinese_and_distinct]
MUT4  条目写成 fallback 原文              -> KILLED [every_sentence_is_chinese_and_distinct]
MUT5  回退告警接线                        -> KILLED [the_panel_renders_gateway_errors_through_the_mapping]
MUT6  回退行详情                          -> KILLED [同上]
MUT7  期望表少一个码                      -> KILLED [no_entry_core_cannot_produce]
MUT8  扫描器丢掉元组配对                  -> KILLED [scanner_sees_every_shape + 正向控制]
MUT9a 把一个现有码改名                    -> KILLED [still_exists_in_the_package]
MUT9b 只改一处 raise，别处仍存在该字面量  -> KILLED [every_gateway_error_value_has_a_chinese_sentence]
MUT10 回退采纳失败的中文句                -> KILLED [the_panel_renders_gateway_errors_through_the_mapping]
MUT11 新增一个会话失败码                  -> KILLED [every_gateway_error_value_has_a_chinese_sentence]
MUT12a 保留 retry=True 的收集（去掉跳过）   -> KILLED [scanner_sees_every_shape]
MUT13 收集所有 raise（去掉绑定过滤）       -> KILLED [scanner_sees_every_shape]
MUT14 删一个状态标签                      -> KILLED [every_gateway_state_has_a_chinese_label]
MUT15 状态标签改英文                      -> KILLED [同上]
MUT16 回退状态芯片接线                    -> KILLED [the_panel_renders_the_gateway_state_through_the_mapping]
MUT17 加一个 Core 到不了的状态            -> KILLED [同上]
MUT12b 改一个从不被收集的码              -> SURVIVED（**这是无操作**：那个字面量本来就不进集合）
```

**幸存者一（MUT9a，第一版为绿）**：防腐烂断言是**按文本搜字面量**，而
`heartbeat_timeout` **也出现在 docstring 里**（"On a missed ACK the loop raises
`_SessionFailure("heartbeat_timeout")`"）——改名后仍然"找得到"。**docstring 不是代码。**
改成 AST 字符串常量后转红。**MUT9b（只改一处、别处仍留着该字面量）随后暴露了更深的洞**：
防腐烂检查看不见"新出现的码"，于是补了第五条扫描规则（异常携带的码），
现在**新加一个 `_SessionFailure("brand_new_code")` 会被覆盖测试直接打红**（MUT11）。

**幸存者二（MUT12，第一版为绿）**：我写了"retry=True 的 raise 不得被收集"的断言，
但夹具里**没有任何处理器绑定那个类**，那条例外根本没被走到——**断言在测一个到不了的路径**。
补上 `except RetryFailure as exc` 并接到一个把形参写进 `last_error` 的函数后，
去掉跳过逻辑立刻转红（MUT12a）。MUT12b 的幸存**不解释为缺口**：它改的是一个从不进入集合的字面量。

**变异工具的坑（记一笔）**：第一批里 MUT10 的**还原**用了 `error.value = String(e);`，
而该串在文件里出现两次（refresh 的 catch 与 adopt 的 catch），还原失败并**把变异留在了树上**。
是靠"变异后扫残留标记"发现的；此后每个变异的还原串都改成**唯一**的。

## 8. 遗留与边界

- **`ChannelsPanel.vue` 的适配器行仍以"连接失败：<中文句>（技术原因：<码>）"呈现**——
  与告警行同形但没走同一函数；**未统一**（不是缺陷，是样式决策未做）。
- **`GatewayError` 那一族只被期望表兜住**：第五条扫描规则按"同模块 + 有 `.code` 处理器"取码，
  所以 `service.py` 里新加一个 `GatewayError("新码")` **不会被扫描器发现**。
  `http.py` 的 10 个桥接码因此**故意不进表**（适配器是进程内直调 `submit()`，永不经 HTTP 层）。
- **状态扫描只看 `state` 字段的赋值**：`disabled_status()` 里那个 dict 字面量
  （`"state": "disabled"`）**不在扫描范围内**（`disabled` 由 `service.py:56` 的三元表达式覆盖到）。
  若将来某个状态只从 dict 产生，覆盖测试不会拦。
- **非字符串 `exc.code`**（`qq_bot.py:691` 的 `str()` 兜底）**未被端到端跑过**。
- **`core_process.rs` 那两句英文仍是英文**——本轮只是把中文句放在它前面，没有改 Rust 侧文案。
- **与另一个写入者共享工作树**：本轮期间有第二个切片（`frontend-perf-slice-20261019`）
  在同一棵树上改 `useCompanion.ts` 等文件。它的 `syncActiveRun` 改法让
  `tests/test_active_run_protocol.py` 的一条**源码形状断言**失效（新实现行为等价：
  仍是"最后一条 streaming 消息的 run_id"）。我把那条断言改成**固定语义**（必须来自
  `status === "streaming"`、且不得读 `run_state`），不再固定 `.find(...)` 的写法。
  **这不是我的切片，但它是全量套件唯一的红**，故一并收口。

## 9. 复现

```powershell
cd core
uv run pytest -q -c pytest.ini ../tests/test_gateway_error_text_covers_codes.py
uv run python scripts/shell_build.py      # 改了 shell/ 必须跑
uv run python scripts/e2e_ui.py           # 真渲染（12 步）
```
