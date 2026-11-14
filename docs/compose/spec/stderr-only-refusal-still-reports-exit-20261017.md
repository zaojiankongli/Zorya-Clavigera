---
feature: stderr-only-refusal-still-reports-exit
status: verified, no product behaviour change (§3)
updated: 2026-10-17
baseline: 未提交工作树
---

# 我以为找到了一条竞态；实测把它否掉了

## 1. 起因：前面三轮的验证都用了**替身**

这条链已经连着走了三轮（§6.147 Core 拒绝 → §6.148 壳带出遗言 → §6.149 UI 显示），
**每一环的验证里都有一个替身**：

| 环节 | 用的替身 |
|---|---|
| Core 侧（pytest） | 直接调 `open_store`，不是真进程 |
| 壳侧（`cargo test`） | 跑的是 **`cmd /c echo`**，不是真 Core |
| UI 侧（静态门 + 浏览器探针） | 手工构造的字符串 |

这正是 "假件与缺陷合谋" 的形状：**如果真 Core 把日志写到了一个壳不读的流上、
或者退出前什么都没打，上面三个测试会全绿。**

所以本轮先补这一条：**真 Core + 真拒绝 + 真管道**。

## 2. 实测：真 Core 的确把话送到了用户会看到的地方

```text
real Core exit code: 1
stdout lines: 0  stderr lines: 27
lines surviving the shell's noise filter: 2

--- 本机连接面板会显示的内容 ---
  core exited early: 1

  2026-10-17 14:37:19,382 ERROR sora refusing to start: a page key is configured
    but state.db is not an encrypted database. …
  sora.store.db.PlaintextDatabaseWithKeyError: a page key is configured …

  [ok] exit code preserved          [ok] names the condition
  [ok] names what the user set      [ok] states nothing was written
  [ok] gives the remedy
REAL_CORE_REFUSAL_REACHES_THE_UI_FIELD
```

26 行噪声被滤掉、2 行留着——**过滤规则在真实数据上有效**，不是只在构造的样例上有效。
（顺带印证了 §6.149 的必要性：这 2 行里第 1 行是 ERROR、第 2 行是异常类型，
**它们本来是靠换行分开的**。）

## 3. 然后我发现了一个"竞态"——**而它是假的**

上面那行读数里有个细节：**stdout 0 行，stderr 27 行。**
而 `core_process.rs` 的等待循环是**由 stdout 读线程喂的 channel** 驱动的
（stderr 线程只往尾部缓冲写）。于是我想：stdout 一关，最后一个 sender 掉线，
`recv_timeout` 返回 `Disconnected`，**用户会看到"core stdout closed before READY"
而不是退出码**。

我写了一个模型，**300/300 次都走 `Disconnected`**，看起来是条真竞态。
但模型不是证据，所以我又写了一个真的 Rust 测试：让子进程**只往 stderr 写**、
然后 `exit 3`——这正是真 Core 的形状。

**测试通过了。** 真代码没有走 `Disconnected`，退出码好好地在那儿。

## 4. 为什么模型错了（把矛盾查清楚，而不是绕过去）

我第一版的模型在 stdout EOF 时**把 sender 丢掉了**。真代码不是这样：

```rust
let (tx, rx) = mpsc::channel::<String>();   // 566: tx 活在函数作用域
let tx_out = tx.clone();                    // 570: 线程只拿 clone
```

`tx` **在整个循环期间都活着**，所以 channel **永远不会 disconnect**，
`Disconnected` 这一支**实际上到不了**。把生命周期改对之后再跑：

```text
sender dropped at stdout EOF (我第一版模型)          -> stdout closed=200
sender kept alive (matches core_process.rs:566/570) -> exited early=200
```

只有**与真代码一致**的那个模型能复现 Rust 测试观察到的行为。
**所以那条竞态不存在；是我的模型错了。**

## 5. 留下的是**测试**，不是猜测

新增 `a_refusal_written_only_to_stderr_still_reports_the_exit_code`
（Rust，第 29 项），把真 Core 的形状固定住：

- 子进程**只往 stderr 写**（`1>&2`），stdout 一个字节都没有；
- 断言解释**必须到达**（不管走的是哪个流）；
- 断言报的是 **"exited early"**（退出码是诊断信息）；
- **并断言不是 "stdout closed"**——那是**另一种**故障（管道关了但进程还活着），
  报错会把人引到错的方向。

我还核过这条测试**不是空跑**：直接验 `cmd /c "echo ONLY-STDERR 1>&2 & exit 3"`
的输出是 **stdout 0 字节 / stderr 678 字节**。

**变异验证 3 个：**
MUT2（把 stderr 那条喂尾部的线摘掉）**killed**；
MUT3（把子进程死亡报成 timeout）**killed**；
**MUT1（把 `Disconnected` 支的消息改成也声称是退出）幸存。**

**MUT1 的幸存是合理的，不是测试缺口**：那一支**到不了**（§4 已证），
没有输入能走到它，所以没有测试能杀它。这正是第 17 轮记过的
"变异幸存有三种含义"里的**第一种（死代码）**。
处理办法不是给不可达分支硬造一个测试，而是**在源码里写明它为什么到不了**
（已加注释），免得后来者把它当活路径、或者"顺手修好"它。

## 6. 未做与边界

- **没有改任何产品行为**，只加了测试与一段注释。
  这一轮的产出是"**把上一轮的说法验成真的**"，不是新功能。
- **没有跑真实 Tauri 窗口**看提示（§6.149 已记）；本轮只到
  "真 Core 的输出 + 壳的真实过滤规则 → UI 字段里的字符串"。
- **没有测超时那一支**（20 秒无输出）也同样带上尾部——
  要造这个时序得让 Core 挂着不说话，本轮没造。
- 前几轮的三项仍开放：明文库→加密库的**转换流程**、
  `SORA_DB_KEY` 与 vault 的**优先级**、其它组件各自的 `.error` 是否也收多行文本。
