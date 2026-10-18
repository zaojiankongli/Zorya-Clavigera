---
feature: all-startup-refusals-reach-the-operator
status: bug fix (2 more refusals buried); 7 tests; mutation-verified
updated: 2026-10-18
baseline: 未提交工作树
---

# 修好一个，另外两个还在把句子埋在调用栈下面

## 1. 起因：上一轮自己留下的"未做"

§6.175 结尾写着：

> **只量了这一个失败路径的尾巴**——其他启动失败（如 `SchemaTooNewError`）
> **没有同样量过**，它们可能也有"解释被调用栈埋住"的问题。

本轮把 `open_store` 里**另外两个**拒绝处理器都量了。结论：**两个都有，而且其中一个更糟。**

## 2. 实测（真实启动、取末 `CORE_TAIL_LINES`=12 行）

```text
=== PlaintextDatabaseWithKeyError（明文库 + SORA_DB_KEY）===
  exit=1  总行数=27  窗口内调用栈行=10/12
  最后一行: sora.store.db.PlaintextDatabaseWithKeyError: a page key is configured but …

=== SchemaTooNewError（库来自更晚的世代）===
  exit=1  总行数=29  窗口内调用栈行=9/12
  最后一行: sora.store.db.SchemaTooNewError: database schema is newer than this build: …
```

**`SchemaTooNewError` 最严重**：`9/12` 是调用栈，而且**处理器自己那句
`refusing to open a database from a later schema … Nothing was written.`
完全落在窗口之外**——用户**看不到"什么都没写"**。
而在"某个构建拒绝打开你的数据库"这件事上，
**"你的数据完好无损"恰恰是用户最需要知道的一句**。

（第一个 `PlaintextDatabaseWithKeyError` 的 `10/12` 同样糟；
我上一轮只修了 `EncryptedDatabaseWithoutKeyError`，**把这两个当成了"应该也一样"**——
**这正是"未做"清单存在的意义：它挡住了"假设"**。）

## 3. 修法：同一个理由，同样处理

两个处理器都改成 `logger.error(...)` 之后 **`raise SystemExit(1) from None`**
（不打 traceback）。理由与前一轮一致且现在有数据支撑：
**这两个条件都是完全已知的**，句子就是全部信息，traceback 只增加噪声。

**改后实测**（同一条测量）：

```text
=== PlaintextDatabaseWithKeyError ===
  exit=1  总行数=1  窗口内调用栈行=0/1
  YES  a page key is configured but / YES  Nothing was modified
=== SchemaTooNewError ===
  exit=1  总行数=1  窗口内调用栈行=0/1
  YES  refusing to open a database from a later schema / YES  Nothing was written
```

**输出从 27–29 行降到 1 行**，且那句话就是全部内容。

## 4. 7 项测试，其中一项是**漂移负对照**

新增 `tests/test_startup_refusals_reach_the_operator.py`，**参数化覆盖三个处理器**：

- `test_the_refusal_logs_a_sentence[<每个处理器>]`：每个都必须写日志，
  且句子必须含那句关键话（"Nothing was modified" / "Nothing was written" /
  "no page key is available"）。
- `test_the_refusal_exits_without_a_traceback[<每个>]`：**必须
  `raise SystemExit(1)`**——注意**不是**"某个 `raise`"：
  上一轮那条静态断言接受任意 `raise`，**因此分不清修好的形状和坏掉的形状**。
- `test_the_three_refusals_are_treated_the_same_way`：**负对照，针对漂移**——
  "只修好一个、另外两个留着"正是本轮开头的情形，
  这条断言三者保持一致，**谁也回不去自己的坏形状**。

**变异 2/2 杀死**：

```text
MUT1 把 SchemaTooNewError 改回裸 raise
     -> killed by [exits_without_a_traceback[SchemaTooNewError],
                   the_three_refusals_are_treated_the_same_way]
MUT2 删掉句子里的 "Nothing was written"
     -> killed by [logs_a_sentence[SchemaTooNewError]]
```

**MUT1 被两个测试同时杀死**是关键：逐处理器测试抓住了它，
**漂移负对照也抓住了它**——后者正是为"只改一个"这种情形写的。

## 5. 顺带改掉一个**编码了旧行为**的已有测试

`tests/test_db_key_on_plaintext.py::test_app_logs_the_refusal_with_the_remedy`
原来断言 `pytest.raises(PlaintextDatabaseWithKeyError)`——**它编码的是"再抛出"这个旧行为**。

**它的意图完好且值得保留**（"消息必须到达人，而不只是异常对象"），
改的是**机制**：现在期望 `SystemExit`，并**额外断言退出码非 0/None**
（零退出码会被读成成功）。注释里写明了为什么（尾巴窗口那 10/12 行）。

**没有**把它放宽成 `pytest.raises(Exception)`——那会让"修好的形状"和"坏掉的形状"
都通过，正是上一轮那条静态断言犯过的错。

## 6. 把一次性的测量变成**可重复的脚本**（本轮补的）

上一轮结尾的"未做"里有一条：**"静态测试不重复验证尾巴（真证据是那两次真实启动测量，
脚本已删、未固化成 e2e）"**——也就是说那份证据**已经不存在了**，只能靠信任。

本轮把它做成 `core/scripts/verify_refusals_reach_the_operator.py`：

- **从 Rust 源码读 `CORE_TAIL_LINES`**（不写死），让"壳看多少行"这件事可追踪；
- 覆盖**四个**场景：明文库+key、加密库+无 key、库来自更晚世代、
  **以及上一轮没有量过的"端口被占用"**；
- 每个场景**必须命中一句指定的解释性短语**，且检查
  **窗口内调用栈占比不超过一半**、**退出码非 0**；
- 输出 `REFUSALS_REACH_THE_OPERATOR_OK` / `REFUSALS_NOT_READABLE`。

**脚本自己踩了一个坑**：第一版用阻塞的 `readline()` 读输出，
**当进程活着但不再打印时会永远阻塞**——`deadline` 根本轮不到检查，
**脚本挂死而不是报告超时**。改成**守护线程读 + 主循环轮询 deadline**。
**"探针自己不能有'永不返回'这个失败方式"**（性能约定里早写着，又犯了一次）。

**并且验证脚本自己是"有牙的"**：把 `SchemaTooNewError` 改回裸 `raise` 重跑，
脚本 `rc=1` 并点名两条——

```text
- db from a later schema generation: window is mostly stack frames (9/12)
- db from a later schema generation: explanation missing from the window: ['Nothing was written']
```

**与上一轮手工测出的 9/12 和"窗口外"完全一致**，说明它不是"永远打印 OK"的装饰品。

**顺带修掉我自己检查里的一个真空通过**：端口场景原先**没有指定必需短语**，
于是靠"退出码非 0 + 不是满屏调用栈"就算通过，**对"输出有没有解释"毫无证据**。
实测该场景**确实解释了**（uvicorn 打印
`ERROR: [Errno 10048] error while attempting to bind on address …`，exit=3），
于是把 `"error while attempting to bind"` 加进必需短语——
**这句用的是 uvicorn 的措辞而非我们的**，注释写明了这个权衡。

## 8. 让脚本的"记账"也进门禁（本轮第二步）

上一节留下的缺口是：**脚本按需运行，不在常规门禁里**。
但直接把它塞进 `perf_all.py` 有两个问题：
①那个组件表在 `core/src/sora/performance.py`——**并发写入者的地盘**；
②脚本要**真实启动 Core 七八次**，放进门禁会让常规检查显著变慢。

**所以把两件事分开**：

- **贵的、需要真进程的那一半**（真的启动 Core、真的量尾巴）→ 留在**按需脚本**里；
- **便宜的、纯记账的那一半** → **提成单测，进常规套件**。

`tests/test_refusal_verifier_bookkeeping.py`（5 项，**不启动任何 Core**）：
- **每个场景都必须声明它据以判定的那句短语**——这正是我上一轮那个**真空通过**的形状；
- **`REQUIRED` 里不许有孤儿条目**（场景删了、条目还在，会看起来像还有覆盖）；
- **短语不能为空/空白**（空短语匹配任何窗口，等于无条件通过）；
- **`window()` 取的是尾巴不是头**（负对照：切错方向的辅助函数在短输入上照样"能用"）；
- **`stack_share()` 要能区分调用栈行与普通行**（**双向**：数多了会把健康输出误判成满屏栈，
  数少了会把被埋住的解释当成没事）。

**变异 3/3 杀死**，其中 MUT1 就是**复现我上一轮那个错误**：

```text
MUT1 删掉端口场景的必需短语（原真空通过） -> killed by [every_scenario_declares…]
MUT2 留一个孤儿 REQUIRED 条目              -> killed by [no_required_phrase_is_orphaned…]
MUT3 把某条短语改成空串                    -> killed by [each_required_phrase_is_non_empty]
```

**脚本本身也顺手改了一处**：场景标签原先**由场景函数返回**（跑完才知道），
所以"每个场景都有必需短语"这件事**在跑之前无法检查**——
**这正是漏洞的来源**。改成**标签在 `SCENARIOS` 里静态声明**，
检查才可能在启动任何进程之前完成。

## 9. 未做与边界（重要）

- **脚本仍不在常规门禁里**：贵的那一半（真进程）依旧按需运行；
  门禁只保住了记账逻辑。**若没人运行脚本，真实尾巴就没有被重新验证。**
- **只覆盖启动期的四个场景**：`run_forever` 真正跑起来之后的失败
  （Provider 掉线、IPC 断流、迁移中途失败）**不在脚本范围内**。
- **没有量"日志级别"的影响**：若某处把级别调到 ERROR 以下，句子不会出现在输出里，
  而**静态测试与这个脚本都发现不了**（脚本只看输出，看不到"本该出现却被过滤"）。
- **脚本依赖 uvicorn 的措辞**（端口那句）：uvicorn 改文案会让它红——
  **这是有意的**（宁可红一次让人重新测量，也不要静默失败），但它不是产品自己的保证。
- 结构问题（转换后保险库安装无法启动）仍未修，仍取决于产品决策。
