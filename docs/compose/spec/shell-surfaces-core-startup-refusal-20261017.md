---
feature: shell-surfaces-core-startup-refusal
status: fixed and mutation-verified (§4)
updated: 2026-10-17
baseline: 未提交工作树
---

# 壳告诉用户"core exited early: 1"，而**为什么**去了一个他没开的终端

## 1. 起因：上一轮修在 Core，壳里看不见

第 24 轮修了"照文档设 `SORA_DB_KEY` → Core 开不了机"（`db-key-on-plaintext-refusal-20261017.md`），
做法是 `create_engine` 拒绝 + `open_store` 打一句操作者可执行的话。
**但那是 Core 的 stdout/stderr。** 我当时把"壳侧提示"明确记为**未测**，这一轮就查它。

结果比我记的更严重：**那句唯一有用的话，壳根本没有转给用户。**

```rust
// core_process.rs 改动前
thread::spawn(move || {
    let reader = BufReader::new(stderr);
    for line in reader.lines().map_while(Result::ok) {
        eprintln!("[core] {line}");          // 只写进壳自己的 stderr
    }
});
...
self.status.error = Some(format!("core exited early: {code}"));   // UI 只拿到这句
```

`CoreStatus.error` 是**会序列化给 UI 的**，而它只有 `core exited early: 1`。
用户看到的是一个**退出码**；解释去了一个他不会有开着的终端。
**上一轮的修法在用户真正看的地方等于没修。**

## 2. 改了什么：把 Core 的遗言带上

新增一个有界的尾部缓冲（`CORE_TAIL_LINES = 12`），stdout/stderr 两条读线程都往里写，
三条失败路径（超时 / 提前退出 / stdout 提前关闭）都改成 `with_tail(reason, &tail)`。

**两个刻意的设计点：**

1. **只留尾部、且过滤噪声。** 拒绝是**先打日志、再抛异常**的，
   所以真正的原因在 traceback **之前**；而尾部很小，不滤掉
   `File "..."` / `^^^` / 缩进续行这些帧，它们会把那一行挤出去。
   `is_noise()` 因此是必需的，不是装饰。
2. **退出码必须留在开头。** `core exited early: 1` 本身不是没用的信息，
   它说明"没到 READY 就死了"，而不是一句讲解。所以是**拼接**，不是替换。

## 3. 验证

`cargo test`：**改动前 20 项 → 改动后 28 项，全绿**（`cargo check --tests` 也干净）。

**新增 8 项测试**，覆盖两个层次：

| 层次 | 测试 |
|---|---|
| 组合逻辑 | 有输出时解释进 error；无输出时不留下悬空分隔符 |
| 噪声过滤 | traceback 帧不挤掉原因；真实错误行**不被误判**为噪声（负对照） |
| 边界 | 尾部**确实有上限**（60 行只留 12，且留的是最新的） |
| **真实调用路径** | `CoreSupervisor::start()` 跑一个真会失败并打印原因的子进程 |

最后一条是这轮最重要的收获，见 §4。

## 4. 变异验证：第一次跑出**两个幸存者**，其中一个是我自己的测试缺陷

第一版变异结果：

```text
MUT1 stop appending the tail at all (the original defect): SURVIVED  <-- test gap
MUT2 is_noise drops .trim_start() (misses indented frames): SURVIVED  <-- test gap
```

**MUT1 是真缺陷。** 我所有的测试都**直接调用 `with_tail`**，
所以把**真正的调用点**改掉、让那个函数没人调用，测试**全绿**——
正是"假件与缺陷合谋"：我测的是辅助函数，不是接线。
**修法是补一个走真实 `start()` 的测试**（借 `SORA_CORE_CMD` 这个文档化的壳覆盖项，
让它跑一个真会失败的程序），而不是再加一条只调 `with_tail` 的断言。

**MUT2 是我写错的变异，不是测试缺口。** 它把 `let t = line.trim()` 改成 `let t = line`，
但缩进规则用的是**未裁剪的 `line`**、前缀规则用的是**裁剪过的 `t`**——
所以这个变异在行为上是**空操作**，谁都杀不死它。换成一个真正有效的变异
（删掉缩进规则）后即被杀死。

**顺带被负对照抓出一个真 bug。** 我原本写的是
`t.starts_with("    ")`，而 `t` 已经 `trim()` 过——
**被 trim 掉的东西不可能再 starts_with 到**，这条规则**永远不成立**。
新增的负对照断言（缩进续行必须被当作噪声丢掉）当场把它抓了出来，
改成检查**未裁剪**的 `line`。

最终：**5/5 全杀**。

```text
MUT1 停掉尾部拼接（回到原缺陷）            : killed (27/1)
MUT2 删掉缩进规则（帧漏进尾部）            : killed (27/1)
MUT3 上限设 1（挤掉 ERROR 行）             : killed (26/2)
MUT4 噪声规则吞掉一切（全绿但什么都不显示）: killed (22/6)
MUT5 允许空行进尾部                        : killed (27/1)
```

## 5. 环境发现：`shell-cargo-test` 这道门在本机**假失败**

第一次跑 `scripts/shell_cargo_test.py` 得到：

```text
error: linking with `link.exe` failed: exit code: 1104
= note: LINK : fatal error LNK1104: 无法打开文件
        "C:\Users\...\AppData\Local\Temp\lnk{...}.tmp"
CARGO_TEST_FAILED
```

以及两个 DPAPI 测试报 `create config dir failed: 拒绝访问 (os error 5)`。
**都不是代码问题**：本机沙箱不允许 link.exe 与测试进程写 `%LOCALAPPDATA%\Temp`。
把 `TEMP`/`TMP` 指到工作区内后：

```text
改动前 : 20 passed; 0 failed
改动后 : 28 passed; 0 failed
```

**这条要记下来**：在这类受限环境里，`shell-cargo-test` 的 FAIL 读数
**不能当作代码证据**，先确认是不是 Temp 被拒。反过来，这也是本片
`is_noise` 那个 bug 值得庆幸的地方——它是被**测试**抓到的，不是被环境掩盖掉的。

## 6. 未做与边界

- **没有改 Core 的行为**，只在壳侧传递。Core 该拒绝仍然拒绝。
- **没有改 UI 的呈现方式**（`CoreStatus.error` 现在含多行文本，
  各处的展示是否截断/换行**未测**）。
- **没有做 e2e**：本轮只到 `cargo test` 与真实子进程路径，
  没起真实 Tauri 窗口看提示长什么样。
  按仓库纪律（"写了就要跑"），这条要标明：**壳构建与 e2e 未跑**。（2026-11-10 复核：壳构建此后每轮运行均为 SHELL_BUILD_OK；拒绝面由 verify_sealed_boot.py 与 settings-form 旅程的 diag 拒绝包断言覆盖，本条的欠账已由后续门补齐。）
- 另两条错误路径（超时、stdout 提前关闭）现在也带上尾部，
  但**只测了"提前退出"这一条**（另外两条要造出对应的失败时序，本轮没造）。
- 上一轮的两项未做仍开放：明文库→加密库的**转换流程**、
  `SORA_DB_KEY` 与 vault 的**优先级**。
