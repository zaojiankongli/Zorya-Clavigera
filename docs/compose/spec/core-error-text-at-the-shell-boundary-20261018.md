---
feature: core-error-text-at-the-shell-boundary
status: systemic class measured; fixed at the boundary with code->Chinese mapping; 5 tests, mutations 6/6
updated: 2026-10-18
baseline: 未提交工作树
---

# 167 条英文错误消息：上一轮修的是其中一个例子

## 1. 起因：上一轮结尾自己留下的"未做"

§6.182 结尾写着：

> **Core 侧其他英文文案未审查**（本轮只处理转换结果这一条；启动日志的英文面向排查可接受，
> **但它们是否也会出现在某个 UI 面上没查**）。

本轮把它量掉。**结论是：这是系统性的，不是个别现象。**

## 2. 测量：把"有没有英文"变成可数的谓词

写了两个探针（都只看源码，不猜）：

**① Core 侧**：遍历 `ipc/handlers/*.py` 里每一处 `make_error(...)`，
看第二个参数（消息）能不能产出中文。

```text
make_error call sites: 203
  english-literal              159
  expression                    34
  fstring-english-or-mixed       8
  chinese                        2
English-only messages a Chinese user can be shown verbatim: 167
```

**203 处中 167 处（82%）是纯英文，只有 2 处是中文。**

**② shell 侧**：错误消息到底有没有到用户眼前？

```text
sites where an error becomes visible state:  69
templates that PRINT an error binding:       11
两个都有的文件（Core 英文可能原样出现的地方）:  9
```

**9 个用户可见面**（AutonomyPanel / CoPresencePanel / ProjectPanel / SettingsPanel /
VaultPanel / AudioSettings / ProviderConfig / OnboardingPanel / App.vue）
既渲染错误，又从 IPC 的 catch 里赋值。

**关键一行**（`useCompanion.ts`）：

```ts
if (reply.type === "error") reject(new Error(String(reply.payload.message ?? "请求失败")));
```

**Core 的英文诊断被直接包成 Error**，面板 `catch (e) { error.value = String(e) }`
**就把它原样显示给用户**。

## 3. 一个设计意图，改变了修法的方向

`tests/test_goal_status_terminal_guard.py` 里写着：

> **The IPC handler forwards ValueError's message verbatim to the shell.**
> A refusal that says only "error" leaves the shell unable to distinguish … —
> **the message is the entire diagnosis.**

**所以"Core 的消息是诊断"是刻意的设计，不该改。**
真正错的是**另一端**：**shell 把诊断放在了用户读的位置**。

**修法因此在边界上，而不是在 167 条消息里**：
**用机器可读的 `code` 选一句中文**，**诊断仍然原样保留**，只是**标注为"技术原因"**
（与 §6.182 给转换失败用的形状一致）。

新增 `shell/src/lib/coreErrorText.ts`：26 个 code → 中文句子 + `describeCoreError(code, message)`
→ `"操作失败（技术原因：<原始诊断>）"`。接在**两个边界点**上：

- 命令应答：`reject(new Error(describeCoreError(reply.payload.code, reply.payload.message)))`
- **应用级错误横幅**（最显眼的一面）：`error.value = describeCoreError(p.code, p.message)`

**一处改动，9 个面受益**——这是杠杆点。

## 4. 测试：把 Core 的词汇表和 shell 的表对起来

新增 `tests/test_core_error_text_covers_codes.py`（5 项，**不启动任何东西**）——
**用 AST 扫 Core 真实发出的 code，与 shell 的表交叉核对**：

| 测试 | 断言 |
|---|---|
| 每个 code 都有中文句子 | 缺一个就红 |
| 表里没有孤儿条目 | code 改名/删掉后条目还留着会红 |
| 句子是中文**且互不相同** | 英文值会重现本缺陷；两句同义等于没说哪个失败 |
| 句子不得等于 fallback | **等于 fallback 与"没有条目"对用户完全一样** |
| 两个边界点确实用了映射 | 回退到裸 `payload.message` 会红 |

**这个测试第一轮就抓到了真问题**：`not_found` 是 Core 真会发的 code，而我的表里没有
（我的手工 code 清点漏了它，**AST 扫描没漏**）。

## 5. 变异：6/6 杀死，其中一个是"幸存者教我的"

```text
MUT1 删掉一个条目        -> killed [every_core_error_code_has_a_chinese_sentence]
MUT2 加一个孤儿条目      -> killed [shell_map_has_no_entry_for_a_code_core_no_longer_emits]
MUT3 把条目改成英文      -> killed [every_sentence_is_chinese_and_distinct]
MUT4 复制一句现有句子    -> 第一次 SURVIVED
MUT5 回退命令应答接线    -> killed [the_two_boundary_sites_use_the_mapping]
MUT6 回退横幅接线        -> killed [the_two_boundary_sites_use_the_mapping]
```

**MUT4 第一次幸存是真缺口**：我写的"互不相同"只比较**条目之间**，
**没有和 `CORE_ERROR_FALLBACK` 比**——于是把某条写成 "操作失败"（**正是 fallback 原文**）
能通过，而那对用户**与"没有这条映射"毫无区别**。
补上"条目不得等于 fallback"后 **6/6 全杀**。

## 6. 未做与边界（重要）

- **只改了两个边界点**：shell 里还有别的地方自己拼 Core 文本
  （例如 `ChannelsPanel` 的 `连接失败：${adapter.error}`——**适配器**的错误，不是 IPC code，
  **本轮没管、没量它是否英文**）。
- ~~**只覆盖字面量 code**：动态构造的 code（34 处 `expression`）不在核对范围内。~~
  **2026-10-19 更正并收口**：AST 重扫 `core/src/sora` 得 **209 个 `make_error` 调用、
  209 个 code 全是字面量、0 个动态 code**——当初的「34 处 expression」统计的是
  **第二个参数（message/诊断）**，它本来就允许动态，与 code 词表无关。
  真正的缺口是**扫描范围**：只扫 `ipc/handlers` 漏掉了 `ipc/server.py` 的 3 个 code
  （`bad_request` / `unauthorized` / `unsupported_protocol`），它们此前会落到
  「操作失败」兜底。现已：扫描范围扩到整个 `core/src/sora`、补齐 3 条中文、
  新增 `tests/test_core_error_codes_are_closed.py` 断言 code 必须是字面量（带正对照）。
  见 `docs/compose/spec/core-error-code-vocabulary-closed-20261019.md`。
- **没有真渲染验证**：本轮**没有**在浏览器里触发一次 Core 错误、看横幅显示什么。
  改动是纯逻辑 + 静态测试，**渲染未验证**（§6.181/§6.182 的旅程没有错误注入）。
- **诊断仍以英文内联在同一行**（`操作失败（技术原因：goals not initialized）`）：
  比"整句英文"好，但**是否该折叠/是否该默认隐藏，未决策未测量**。
- **Core 消息本身仍是英文**（除 2 条）——**这是刻意的**（诊断面向开发者），
  但**"Core 消息该不该区分面向用户与面向诊断"这件事没有立项**。

## 7. 一次**未能复现**的 `PERF_ALL_FAILED`（必须如实记下）

验收时跑这样一串：

```text
e2e_ui.py            -> passed 11 step(s)
e2e_vault_privacy.py -> passed 11 step(s)
eval_all.py          -> EVAL_ALL_OK
perf_all.py --quick  -> PERF_ALL_FAILED      <-- 只出现这一次
```

**随后三次都没能复现**：单独重跑 → `PERF_ALL_OK`；
`privacy journey → perf` → `PERF_ALL_OK`；
**完整原链（e2e_ui → privacy → eval → perf）** → `PERF_ALL_OK`。

**我不知道原因，所以不说原因。** 最可能的怀疑是两条浏览器旅程留下的资源竞争
（端口/临时目录/进程），**但我没有任何证据**，因此这条按"未解释的偶发"记录。

**工具上的教训**：那一次失败**没有留下任何产物**——`perf_all.py` 只在给了
`--json-out` 时才写报告，所以失败的那次**无法事后定位是哪个成员红的**。
**下次遇到门失败，先带 `--json-out` 重跑**，否则只能在摘要里看到一个 FAILED。
（这条**没有**改成"默认写报告"：`perf_all.py` 紧邻并发写入者的组件表，
本轮不去动它。）
- 核心缺陷仍未修：隐私保险库的转换**依然永远不落**（与文案无关）。
