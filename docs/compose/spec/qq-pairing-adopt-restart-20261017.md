# 采纳 openid 后自动重启 Core（2026-10-17）

- status: `verified-full-suite`
- implementation-state: `verified-full-suite; real-credentials acceptance pending`
- 相关工作: `qq-official-adapter-20261016.md` §6.8 未做第 2 条
- 追加（同日）：§9 修掉本片自己暴露的**跨重启重复气泡**缺陷

## 0. 本片实际交付了什么（一句话）

它不只是"接上一个 `restart` prop"。本片的三件事互为因果：
**① 采纳后自动重启 Core**（原目标是接 prop）→ **② 重启变成常态**，于是暴露出
`_delivered` 是进程本地、重放会重复气泡 → **③ 用持久 claim 挡住重复**（§9）。
另外顺手补齐了 deferred 回复被 fail-soft 吞成 `interrupted` 的三处（§6）。

## 1. 问题

QQ 配对窗口让用户收到自己的第一条消息、从桌面看到自己的 openid、一键采纳为本人身份。
采纳写的是 `SORA_QQ_ALLOWED_SENDERS` + 清空 `SORA_QQ_PAIRING` 两个键——但 `QqBotConfig`
**只在 Core 启动时读一次**（`app.py` 用 `QqBotConfig.from_env(bindings=...)` 构造适配器，
环境变量由 `core_process.rs` 在每次 `start()` 时从 `provider-env.json` 重新注入）。

于是采纳之后：正在运行的适配器仍然持有它启动时那份**空允许名单**，继续拒绝刚刚把自己
采纳进来的人。UI 当时用一句「已采纳并关闭配对窗口；重启 Core 后生效。」把这件事交还给
用户——配对窗口本身的目的是"一键完成"，却以一句"请你自己重启"收尾。

## 2. 为什么测试一直是绿的

`tests/test_qq_adapter.py::test_the_adopted_openid_then_reaches_core` 测的是允许名单语义，
但它在采纳之前**先关掉配对窗口那个适配器，再用 `_attach_config(s, adopted)` 手工建一个
新的**——也就是说，**它自己完成了那次重启**。被绕过的正好是壳这一环：`ChannelsPanel`
从头到尾没有拿到 `restart`。

同一类缺口在 `tests/test_performance_catalog.py` 的注释里已经被写过一次：
"ui.e2e.mjs sat in the tree for weeks asserting on a heading the shell no longer
rendered, and nothing noticed because nothing ran it."

## 3. 改动

复用已经存在且已被验证的重启路径，而不是另造一套配置读取机制。

| 文件 | 改动 |
|---|---|
| `shell/src/App.vue` | `<ChannelsPanel ... :restart="restart" />`（`restart` 早就在 `useCompanion` 里导出，`ProviderConfig` 一直在用同一个 prop） |
| `shell/src/components/ChannelsPanel.vue` | props 增加 `restart`；`adopt()` 在写完配置后 `await props.restart()`，并且**只有它返回之后**才说生效 |
| `shell/src/App.vue` 的 `ProviderConfig` | 未改动——它是这条路径的先例 |

文案由「已采纳并关闭配对窗口；**重启 Core 后生效**。」改为
「已采纳为你的身份，配对窗口已关闭，**Core 已重启生效**。」

Core 侧**没有**新增 `reload()` 或 `reload_native_adapters()`：先写了一版，确认它与
`core_process.rs` 每次 `start()` 重读配置的既有机制重复，已回退。设计决定记录在此：
一条配置读取路径，一个重启入口。

## 4. 新增门禁

`shell/e2e/qq-pairing.e2e.mjs` + `core/scripts/e2e_qq_pairing.py`，注册为
`perf_all.py` 的 `shell-qq-pairing-e2e` 成员（`gates=True`）。

真实 uvicorn Core + 真实 ADR-06 WebSocket + 真实浏览器。桩掉的是
`window.__TAURI_INTERNALS__.invoke` 与 `gateway.state` 这一帧，因为缺陷在壳的接线里、
不在 QQ 传输里——证明它不需要一个真的 QQ 账号。其余帧（`hello.ack`、onboarding、
`core.snapshot`）全部透传到真 Core，所以壳走到的是真实的已鉴权状态、渲染的是真实模板。

7 步：向导与鉴权 → 配对窗口渲染出候选 → **采纳触发 Core 重启** → 一次写入同时落允许名单
与关窗 → 文案只陈述已发生的事 → 恰好一次配置写入 → 无页面报错。

两个交付路径都必须改写，这一条踩过：`useCompanion.send()` 是用
`addEventListener("message", ...)` 解 promise 的，而广播走 `onmessage` 属性。
**只改属性**时 `gateway.status` 拿到的仍是真 Core 的空 payload，面板渲染成「未绑定身份」、
配对区根本不出现——表现为静默不生效，而不是失败。

## 5. Verification

| # | 检查 | 命令 | 结果 |
|---|---|---|---|
| V1 | 新增旅程通过 | `uv run python scripts/e2e_qq_pairing.py` | `SHELL_E2E_OK`，7 步，`restarts=1` |
| V2 | **门禁有牙**：把 `adopt()` 回退成改动前的形态（去掉 `props.restart()`） | 同上 | **在第 3 步红**（`waitForFunction` 超时），而 122 个 Python 网关/QQ 测试**全绿** |
| V3 | 网关与 QQ 适配器 | `uv run pytest -q ../tests/test_gateway.py ../tests/test_qq_adapter.py` | `122 passed` |
| V4 | 删除重建后的 `test_the_adopted_openid_then_reaches_core` | 同上 | 通过 |
| V5 | 壳能构建 | `uv run python scripts/shell_build.py` | `SHELL_BUILD_OK`，3 个 js bundle |
| V6 | 门禁成员已注册且真的会跑 | `uv run python scripts/perf_all.py --component shell` | 9/9 `ok`，含 `e2e_qq_pairing.py (16.3s)`；`PERF_ALL_OK` |
| V7 | 目录计数与 shell 成员清单 | `uv run pytest -q ../tests/test_performance_catalog.py` | `14 passed`（25 → 26，shell 清单加一项） |
| V8 | 全量套件 | `uv run pytest -q` | `2728 passed, 9 skipped, 3 xfailed, 0 failed` |
| V9 | lint | `uv run ruff check src ../tests scripts ../scripts` | `All checks passed!` |
| V10 | 文档断言没过时 | `uv run python scripts/doc_claims.py` | `DOC_CLAIMS_OK` |
| V11 | 跨重启重放不再重复气泡（§9） | `uv run pytest -q ../tests/test_qq_adapter.py` | `68 passed`（新增 R9 重放用例） |
| V12 | **该测试有牙**：M1 放宽成 `bool(row)` / M2 去掉整道 guard | 同上 | 两次都**只**让这一个用例转红（另 67 个不受影响） |
| V13 | 完整门禁套件（工作区稳定后） | `perf_all.py --quick` | `PERF_ALL_OK`，8 步 19.1s |

V8 取的是**工作区稳定后**的那一次干净读数。本轮中途还拿到过 2715 / 2717 / 2726 三个
互相矛盾的读数，差异**全部来自本会话之外的并发写入者**在改同一个工作区（capability 三
个文件、`store/db.py` 的迁移 0052、以及配套的两个测试），不是本片改动所致——其中
`test_retrieval_scale.py`（纯墙钟中位数比值断言，300 条 0.438 ms 对 6000 条 1.404 ms，
3.21x > 2.8x 阈值；单独跑 `3 passed`，AGENTS.md 已记录这类断言 flaky 过一次）与
`test_architecture_layers.py` 的两次红都是那一类**假红**。详见 §10。

## 6. 本次一并修复的连带缺陷（deferred 回复）

恢复被回退的 `service.py` 时，暴露出 `test_gateway.py::test_parked_message_is_accepted_deferred_not_interrupted`
依赖的三处代码也不在 HEAD 上——它们属于 deferred 回复那一刀，同样只在工作区里。逐条补齐：

1. `GatewayStore.attach()` 对 `{"deferred": True}` 的 payload 读 `started["run_id"]` → KeyError，
   被 `_execute` 的 fail-soft `except Exception` 吞掉并重标成 `interrupted`。新增 `park()`，
   `attach()` 在 deferred 时转调它：状态写 `deferred`、`run_id` 保持 NULL。
2. `_response()` 的 HTTP 状态表缺 `deferred` → KeyError。补 `202`（**接受**，不是拒绝）。
3. 送给发送方的线上状态映射回 `pending`：`deferred` 是存储层的队列状态，不应作为内部状态名
   泄漏到线上、改变既有 bridge 已经在解析的形状。

这条正是 AGENTS.md 说的"fail-soft catch-all 会把构造期错误伪装成数据形状错误"：
真实症状是"晚十点的消息被告知失败"，而不是"KeyError"。

## 7. 未做 / 未验收

- **真实 QQ 凭据验收未做**：整条链没有跑过真握手 + 真收发；本次证明的是**壳在采纳后会重启
  Core**，以及适配器侧允许名单语义（`test_qq_adapter.py`）。真配对闭环仍需用户配好 QQ 沙箱
  并真发一条消息。
- 配对候选只在内存里（有意为之，不新增表）。
- `QqBotConfig` 的校验只在 `from_env` 里；直接构造 dataclass 可绕过（纵深防御缺口）。
- ~~`_delivered` 是进程本地的，跨重启重放同一个 `message_id` 可能重发一次回复
  （Core 侧的 claim 会阻止第二次 run）。~~
  **已于 2026-10-17 关闭**，见 §9：这个"未做"项本身就是个用户可见缺陷。
- 微信渠道按用户决定搁置；QQ 官方渠道优先。无媒体、无主动推送，群里只在被 @ 时回。

## 9. 跨重启重放会重复同一个气泡（2026-10-17 追加）

§7 曾把这条写成"未做"，措辞（"可能重发一次回复"）把它的严重性说轻了。它就是本片
自己那条修复的**直接后果**：现在采纳 openid 会**自动**重启 Core，而 Core 一重启，
`_delivered`（进程本地）就空了；QQ 在 resume 后重推未确认的事件积压，于是同一个
`message_id` 再走一遍 `_handle_event`。

Core 的 claim 只挡住第二次 **run**（`duplicate=True`，模型只跑一次）——但 claim 同时
**记得已完成的回复文本**，`gateway.submit` 重放时会把这段文本一起还回来，`_answer`
拿到 200 + `reply_text`，`_send_reply` 于是把同一句话**再发一遍**。用户看到她说两遍。

先复现再修（`test_r9_a_replay_after_core_restart_does_not_duplicate_the_bubble`）：

```text
AssertionError: a replayed message duplicated her reply after a restart:
['partial:重启之后', 'partial:重启之后']
assert 2 == 1
```

**修法**：在 `_delivered` 之外再问一次**持久 claim**——新增
`QqBotAdapter._already_replied()`，只认 `status == "completed"` 的行。查询失败一律
返回 `False`（宁可多发一次，不可漏回一条；存储真出问题时 `submit` 自己会如实报错）。

**为什么只认 `completed`**：别的状态都意味着"还没有气泡"。
`deferred` 是**有意接受**并留待 `flush_deferred()` 投递的，`interrupted` / `pending`
从未产出回复——把它们当成"已经回过"会变成静默丢消息，比重复更糟。
这条正是本次两处变异各自验证过的：把过滤条件放宽成 `bool(row)` 会转红
（"a claim that was never completed must not be treated as already replied"），
把整道 guard 去掉也会转红（重复气泡回来），且两次都**只有这一个测试**变红
（另外 67 个 QQ 用例不受影响），说明这道门是精准的、不是碰巧。

**不做的**：没有为"已消费 id 重放"新增 Core 侧重新投递语义。`submit` 对已消费的 id
答 409 并拒绝重跑是**正确**的既有策略，重跑需要一个新的 message id；本片只修
"适配器不该把 Core 已经答过的回复再发一遍"。

**过程中的两个坑**（都已还原，`git diff` 证明零残留）：

1. **改含中文的源文件不要用 PowerShell 的 `Set-Content`**：用它做变异测试把
   `qq_bot.py` 的 CJK 编码写坏，当场 `SyntaxError: invalid character '\uff1a' (U+FF1A)`。
   含非 ASCII 的文件只能用 `edit` 工具改。
2. **控制组要断言真实存在的语义**：为验证 M1，我先写的第二个控制组断言"重放
   `interrupted` 的 claim 会被重新投递"——但**那是错的**，`submit` 对已消费的 id
   答 409 并拒绝重跑是既有正确策略。改成**直接断言判别式本身**
   （`_already_replied` 对 `pending` 为 False、对 `completed` 为 True）才既真实又有牙。

## 8. 一次需要记下的操作事故

推进这一刀时，为回退一处**试验性**的 `reload_native_adapters()`，对
`core/src/sora/gateway/service.py` 执行了 `git checkout --`。该文件的 QQ 适配器改动
**从未提交**，于是连同试验代码一起把整个 `qq_config` / `adapters` / `native_adapters`
实现从工作区抹掉了——`git fsck` 确认没有可恢复的 blob（从未 `git add` 过）。

是本次新建的 e2e 在第一次运行时当场抓到的：
`TypeError: LocalChannelGateway.__init__() got an unexpected keyword argument 'qq_config'`。

恢复方式是**按测试重建**：`tests/test_gateway.py` 与 `tests/test_qq_adapter.py` 完整地
规定了契约（`gateway.adapters`、`status()["native_adapters"]`、`qq_config=` 关键字、
`mark_unavailable`、`start()` 可重入、适配器不依赖 loopback listener），45 个 error → 0。
这也顺带证明了那两个测试文件确实是这一刀的有效规格。

教训：**回退试验代码不要用 `git checkout --`**，除非确认目标文件已提交；
未提交的工作区改动应只做定点 `edit` 回退。

## 10. 第二次事故：工作区有并发写入者，重叠窗口的读数不算证据

本节记录 V8 那三个矛盾读数的来源，因为**"我跑绿了/跑红了"这件事本身可能是假的**。

本轮排查中先后拿到 2715 / 2717 / 2726 三个全量读数，差异**全部**来自本会话之外的进程
在同一工作区里的写入，而非本片改动：

| 现象 | 真实原因 |
|---|---|
| `test_architecture_layers.py` 报 `IndentationError: expected an indented block after function definition` | `capability/skills.py` 正处于**写入中间态**（02:44），几秒后自行恢复 |
| `perf_baseline.py`、真实 Core 启动、`test_gateway.py` 的 Core 启动用例转红：`SchemaTooNewError: db is at 0052..., this build knows up to 0051` | `store/db.py`（02:51 起）加了 `0052` 的常量 + 顺序注册表 + `_apply_0052_*`，但**尚未**进 `MIGRATION_IDS`；`_refuse_if_db_is_newer` 遂把刚写下的 `0052` 判成 unplaceable，本 build 打不开自己刚建过的库 |
| `test_goal_types.py` / `test_assertion_revision.py` 两个红（03:16 那次全量） | 这两个文件在 03:14 被改写（与 `0052` 配套）；全量正好撞上中间态，单独重跑 24 passed |
| `doc_claims.py` 转红：`quotes migration counts [...] but the plan has 51` | `0052` 落地时漏了第三处（本文件补行）。**这道门按设计生效**，已补 6.126 |

**方法上的结论**：出现"本 build 打不开自己刚建的库"这类形状时，**先确认文件是否正在被
别人写**，再判断是不是自己的改动。判断依据用文件 mtime（`Get-ChildItem ... |
Where-Object LastWriteTime`）而不是猜测；只有在 mtime 停止变化之后取得的读数才算证据。
这与 AGENTS.md 里"并发全量套件会互相干扰"（自删的 `test_zzz_watchdog_probe_*.py`）
以及"临时根必须由每个建库脚本自己固定"是同一类失败方式：**环境在你脚下变，而读数看起来
像是被测代码的性质。**

在这一点上本片的做法是：只把**改动范围内**的读数当作支撑结论的证据（网关 / QQ /
分层 / ruff / doc_claims / e2e 全绿），并在写入停止后**重跑一次全量**才写下 V8。

