---
feature: webview-data-dir-fallback-verification
status: 独立复核完成（verifier t6）——判据全部复现；其中 lead 文档的 36/40 未复现（我拿到 29–33/40），单行变异在测试层不可见
updated: 2026-10-19
baseline: HEAD af9f2f0d79ae75528e570b444a4aa56cb6e34cfa + 多会话共享工作树
verified_target: shell/src-tauri/src/lib.rs @ SHA-256 88C7174E50C721F509B60F54163146FFD4C671B2E70DD19A1EFC99BB910B9B50
---

# T6 独立验证：WebView2 档案目录回退（不采信 lead 自述，全部为我的原始读数）

- 任务：独立复核 `webview-data-dir-fallback` 这一片；被验对象是 **工作树未提交**的
  `shell/src-tauri/src/lib.rs`（+1442/−15）与 `shell/src-tauri/Cargo.toml`（+1 行特性）。
- 纪律遵守：**产品代码一字未改**（唯一动作是一次经我自己的字节备份完成的单行变异，
  并按原字节还原，见 §4 三证）；**没有** git add/commit/checkout/restore/stash；
  **同一时刻只有一个 sora-shell 在跑**（每次测量前后都断言 `Get-Process sora-shell` 为空，
  另有 3 个来自 lead 早些时候运行、被我进场时发现的孤儿 `python -m sora` 进程，
  已清掉并记录在 §4.0）。
- 仓库外原始读数：`%TEMP%\t6-verify-20261019\`（探针、三次真启动报告、变异/还原备份、
  门禁日志、harness 源码与二进制）。仓库内只写本文件。
- 与 lead 文档的关系：`docs/compose/spec/webview-data-dir-fallback-20261019.md` 是**claim**，
  本文件是**我的复核**；两者不一致处一律以我的读数为准并明写差异（见 §0 与 §3.3）。

## 0. 判定摘要

| # | 待复核项 | 判定 | 我的关键读数 |
|---|---|---|---|
| 1 | lib.rs 哈希与 NUL/CRLF，结束时同值 | **PASS（有一个必须记下的前提）** | 进场 sha256=`88C7174E…`，len=103521，NUL=1（偏移 50054），CR=0，LF=2497；结束时同值同长度同 NUL。**但 mtime 被我改写**：12:16:22 → 12:28:02（变异）→ 12:29:59.598（还原；见 §1 与 §4.3） |
| 2 | cargo test 原文 / 仓库门禁原文 | **PASS** | `test result: ok. 52 passed; 0 failed` / `cargo test: 52 passed, 2 empty target(s)` + `CARGO_TEST_OK`，两次都 exit 0 |
| 3 | 真启动验收（不设 WEBVIEW2_USER_DATA_FOLDER） | **PASS（形状一致，但读数比 claim 低）** | 我跑 3 次：可见 streak **29/40、32/40、33/40**；`#32770` 采样 **0**；回退目录被写入 **166** 文件；真实默认目录 1974 文件、lastwrite **未变** |
| 4 | 机理对照（注释掉那一行） | **PASS，但有一条铅灰** | 变异后：streak **0/40**、`#32770` 出现在 **33/40** 个采样、回退目录**不存在**、3 行 `gui-failure` 回来、真启动读回 BEFORE 形状；**cargo test 仍是 52 passed**（unit 层看不见这个回归，见 §4.4） |
| 4b | 还原零残留 | **PASS** | sha256 + NUL + `git diff --numstat`（1/0 与 1442/15）+ 变异前后 diff 文件字节相同，四证一致 |
| 5 | 保守性分支（默认可写→不动 set_var） | **接受，但今天只能靠单测固定（我的判断与理由见 §5）** | 我用 **rustc 独立 harness** 跑从 lib.rs 字节级抽出的纯函数：默认可写→`KeepDefault`、回退目录**根本不被探测**；但从我的进程看 `%LOCALAPPDATA%`、默认目录、Desktop、Documents 全部可写，装置不出"默认可写但壳写不进"的反向格 |
| 6 | git status 越界核对 | **PASS（有限口径）** | 进场与收尾两次快照逐行 diff：新增的只有 `tests/test_reply_hold.py`（12:29:51，另一会话）；`core/`、`shell/src/` 的改动属于另一会话，不是我这一片 |
| 7 | 诚实边界 | 见 §7 | 正常可写机器未端到端跑过、无沙箱环境未跑、写入范围本身的机制未定位，另加 §7 的三条新边界 |

**一句话**：那一行的效果是真的——我在**自己重建的二进制**上、用**自己的探针**，
既复现了修复后能看见窗口（29–33/40、0 弹窗、回退目录被写），
也复现了把它注释掉就回到 0/40 + 弹窗 + 目录不存在的 BEFORE 形状；
但 **unit 测试完全检测不到这个回归**（§4.4），而 lead 文档里的 35–36/40 我一次也没跑出来（§3.3）。

## 1. 冻结修订绑定（被验对象）

| 项 | 我进场时的读数 | 我的收尾复测 |
|---|---|---|
| lib.rs SHA-256 | `88C7174E50C721F509B60F54163146FFD4C671B2E70DD19A1EFC99BB910B9B50` | **同值**（变异后与还原后各测一次） |
| lib.rs bytes / NUL / CR / LF | 103521 / 1 / 0 / 2497 | 103521 / 1 / 0 / 2497 |
| NUL 位置 | 偏移 50054，落在**HEAD 里就存在**的字符串字面量 `"SoraVaultWatch\0"` 中（1258 行） | 同位置，且与 HEAD 同处 200 字节窗口**逐字节相同** |
| Cargo.toml SHA-256 / bytes / NUL / CR / LF | `2D257C1CD6C30406E17AF798B5FDFD906F25EC8ADD3DC6B92DED74079F6B1C` / 860 / 0 / 0 / 39 | 同值 |
| `git diff --numstat` | `1 0 Cargo.toml` + `1442 15 lib.rs` | 同值（还原后复测） |
| HEAD blob（对照） | len 38491、sha256 `373CADFB78FF2D492B6B9F39ECA5AA6DA09E2FDF7EA3BAD67196BE2B2B32452E`、**NUL=1**、LF=1070 | — |
| 我重建的 debug exe | `C33D7142D12463B0D444660C665DFD710BEDE133ABE8F83EA1AF9557AAF16A08`（12:16:54，**晚于 lib.rs 的 12:16:22**） | 还原后重建 `BF27E7809702598181867E67A6E0470D18E70470F5EFC89468C122EBDD3D5888`（12:30:49） |

**Cargo.toml 与 exe 的 mtime 顺序（限制）**：Cargo.toml 的 mtime 是 12:09:40，**早于** 12:16:54 的 exe；
若 exe 是按更早的 Cargo.toml 编的，`Win32_UI_Shell` 就可能没生效。
**「exe 晚于 Cargo.toml」不是充分条件**（Tauri/rustc 里特性是依赖图里的东西，改一行特性不会顺带重编 lib.rs）；
可用的证据是 §9 的负对照（缺该特性时同一引用直接 `E0433` 编不过）加 §3.1 三次真启动里回退目录确实写出 166 个文件
（走的就是 `SHGetFolderPathW/CSIDL_LOCAL_APPDATA` 那条路）。**这一格由旁证支持，不是由 mtime 证明**；我没有独立重放 lead 的构建时序。

**NUL 不是本片引入的**：HEAD 版本同样有 1 个 NUL（同一处字符串），所以「NUL=1 不变」
这个说法成立，但它的含义是"本片没动过这个字节"，不是"文件里没有 NUL"。
**CRLF=0（全程 LF）**：我按字节数了 CR（0x0D）与 LF（0x0A），两者都与我进场时一致；
Cargo.toml 也被 git 警告过 "LF will be replaced by CRLF"，所以这里说的 LF 是**磁盘上的字节**。

**必须记下的前提**：lib.rs 的 **mtime 被我在 §4 的变异→还原中改写**：12:16:22 → 12:28:02（变异）→ 12:29:59.598（还原；同一字节又写一遍，见 §4.3）。
字节哈希与 NUL/LF 计数全部回到原值（§4.3 三证），但任何"mtime 早于某时刻"的推理
（比如 T3 文档 §7 用的那种）在本片之后对 lib.rs 不再成立。

## 2. cargo test 与仓库门禁（我的原文）

**一次 exit 被吞掉了，先说明**：我第一次跑 `cargo test | Tee-Object` 时，
管道把 NativeCommandError 也当成终止错误处理，读到的 `EXIT=-1` 其实是 pwsh 的
`$LASTEXITCODE` 被 `Tee-Object` 那一步覆盖的**假读数**；重跑（去掉重定向到文件的写法）
后得到 exit 0 与完整原文。**所以两次读数里只有第二次算数**。

```
cd shell/src-tauri ; cargo test            # 我的重建二进制，2026-10-19 12:21 前后
running 52 tests
test result: ok. 52 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.31s
test result: ok. 0 passed; ... (2 empty targets)          <- main.rs 与 doc-tests
EXIT=0
CI 警告（非本片引入）：src\lib.rs:2401 unused import 'Path'（8 项 webview 测试里的 use 未用到 Path）
```

```
uv run --project core --directory core python scripts/shell_cargo_test.py
cargo test: 52 passed, 2 empty target(s)
CARGO_TEST_OK
（job 退出码 0）
```

新增的 8 条（我核对了模块名与断言名）在 `mod webview_data_dir_tests`（lib.rs 2398–2497）内，
与 lead 文档 §4 的 8 条**逐一对应**：`a_writable_default_is_never_replaced_by_the_fallback`、
`the_default_directory_is_probed_before_the_fallback`、`both_unwritable_is_reported_and_never_guessed`、
`an_explicit_environment_value_is_respected`、`an_unknown_default_location_is_not_guessed_at`、
`a_writable_default_short_circuits_the_fallback_probe`、`the_identifier_matches_tauri_conf`、
`the_env_var_name_is_the_one_webview2_reads`。基线 44 + 8 = 52，与读数一致。

## 3. 真启动验收（环境与判据照 lead 口径，探针是我自己写的）

### 3.0 环境与前置断言

- `SORA_DATA_ROOT` = 仓库内可写（每次用新目录 `dist\t6-<tag>-probe`，跑前整目录删除）；
  `LOCALAPPDATA` = `<repo>\output\appdata`；`SORA_CORE_CMD` = `<repo>\core\.venv\Scripts\python.exe -m sora`；
  `SORA_SHELL_VISIBILITY_WATCHDOG_MS=3000`；**`WEBVIEW2_USER_DATA_FOLDER` 确认在启动时为空**（探针里显式读出来）；
- 直接起 `shell\src-tauri\target\debug\sora-shell.exe`，**先 `cargo build`**，
  exe mtime 12:16:54 晚于 lib.rs mtime 12:16:22（编制记录见 §1）；
- 判据：`EnumWindows` 全量顶层窗口快照（我的 `T6Win.List`，Add-Type 现场编译），
  按 class 精确切分 `Tauri Window` 与 `#32770`，40×500 ms 采样，取
  `Tauri Window|vis=True` 的**最长连续 streak**；
- 前置断言：`PRECHECK_SORA_SHELL_COUNT=0` 才继续；收尾 `taskkill /T /F` 后
  `POSTCHECK_SORA_SHELL_COUNT=0`、`POSTKILL_CORE_PY_LEFT=0`。

### 3.1 我跑的三次 AFTER（不设回退变量，让产品自己决定）

| 运行 | `MAX_VIS_VISIBLE_STREAK` | `#32770` 采样 | 回退目录 | 真实默认目录 | 壳 stderr 行 | exe |
|---|---:|---:|---|---:|---|---|
| #1 (12:26) | **29/40** | 0 | 存在，**166** 文件 | 1974 文件 / lastwrite 未变 | 1 行 `webview-data-dir …（已切换）`，0 行 `gui-failure` | `C33D7142…` |
| #2 (12:27) | **32/40** | 0 | 存在，**166** 文件 | 同上，未变 | 同上 | `C33D7142…` |
| #3 (12:31，还原后重建) | **33/40** | 0 | 存在，**166** 文件（kill 后再数 165） | 同上，未变 | 同上 | `BF27E780…` |

三次的窗口时间线同形（以 #2 为例，全部 40 个采样）：
`SAMPLE 1 T=639ms MAIN=ABSENT` → `SAMPLE 7 T=3894ms tauri=1 tauriVis=0`（隐藏）
→ `SAMPLE 9 T=4985ms tauri=2 tauriVis=1`（主窗可见）→ **此后 32/32 采样持续可见**，没有任何一次回落到 ABSENT/HIDDEN。

壳自己的 stderr（`[core]` 行外）**每次只有这一行**：

```
[shell] webview-data-dir default=C:\Users\…\AppData\Local\app.sora.desktop writable=false fallback=<repo>\dist\t6-…-probe\webview（已切换：默认档案目录写不进去会让 WebView2 起不来、窗口永不显示）
```

**真实默认目录没被动过**（这条是独立证据，不是从日志读的）：
`%LOCALAPPDATA%\app.sora.desktop` 在用 `SHGetFolderPathW/CSIDL_LOCALAPPDATA` 读出的
真实已知文件夹下（不是我设置的 `LOCALAPPDATA`）—— 1974 个文件、
lastwrite `2026-09-17T16:34:13` 在三次运行前后**逐次相同**，且 没有文件落在我这次的窗口内。
能读这个目录本身就说明：**"默认目录不可写"是按进程的**，我的 pwsh 能读能写（§5 实测），壳不能。

### 3.2 回退目录确实是被 WebView2 用的（不只是被建了个空目录）

- 目录名 `<data_root>/webview` 由产品自己算出（探针不设任何 `WEBVIEW2_*` 变量）；
- 里面是 WebView2 的档案形状：`EBWebView\Default\Network\Network Persistent State`，
  时间戳 12:26:25 / 12:31:23（就在运行窗口内），166 个文件（kill 后 165 —— 差的一个是运行期临时文件）。

### 3.3 与 lead claim 的差异（以我的读数为准）

| 读数 | lead 文档 §5 | 我的三次 |
|---|---|---|
| `MAX_VIS_VISIBLE_STREAK` | 36/40（另一次 35/40） | **29/40、32/40、33/40** |
| 主窗首次可见时刻 | 文档未给 | 约 5.0–6.6 s |
| 回退目录文件数 | 165–166 | 166（运行中）/ 165（kill 后） |

形状（有窗口、0 弹窗、目录被写）一致，但**最大值我没跑到 35 以上**。
两者定量差异无法排除是运行间方差（T3 文档 §8.10 自己就写了 BEFORE 终态在 2.8–6.3 s 之间抖），
但我只报我量的：**本机未见 ≥35/40**。

## 4. 机理对照：单行变异 → BEFORE 形状 → 我自己的还原

### 4.0 进场时的进程卫生（必须先说）

我进场时 `Get-Process sora-shell` **为空**（符合纪律），但发现有 **2 个孤儿**
`python -m sora` 进程（PID 11424 与其子 15168，创建于 12:11:36，
cmdline 指向 `dist\t6-accept`——lead 早些时候的验收留下的），父进程是别的 pwsh。
我在第一次真启动前把它们 `taskkill /T /F` 掉了（残留数归 0），
否则我的测量里会混进别人的 Core。**这不影响结论方向**，但"同刻只有一个壳"这条
在**进程树层面**并不只是看 `sora-shell` 一个名字。

### 4.1 变异（我的做法）

- 不用 `git stash/checkout`，不用 DSH 的 `edit`（文件含 NUL 字节，工具链对 binary 有拒）；
- 用 Node 读**原始字节**先备份（`lib.rs.baseline.bin`，103521 B），
  再在字节上找唯一锚点 `"    apply_webview_data_dir_override(&root);\n"`（**唯一命中，偏移 59021**），
  替换为把我自己标记写进去的注释行；
- ```
  MUTATED sha256 = 739A102D1556861877A73DB869950BCF5FFAE86B728888486318E292E0739879
  MUTATED bytes  = 103547（+26），NUL = 1（不变）
  ```
- `cd shell/src-tauri ; cargo build`（exit 0，33.93 s，8 个 warning：新增 7 个 unused 警告，
  因为被变异掉的调用让下面的函数与常量失去引用 —— **这本身是"那一行是入口"的编译期侧面证据**）

### 4.2 同口径复跑（数据根换成 `dist\t6-mutant-probe`，其余完全相同）

| 判据 | 变异后（我的读数） | lead 文档 §5 的 BEFORE 口径 |
|---|---|---|
| `MAX_VIS_VISIBLE_STREAK` | **0/40** | 0/40 |
| `#32770` | **33/40 个采样各 1 个**（矩形 623,309–1096,664） | "36 个采样" |
| 回退目录 `<data>\webview` | **不存在**（`FALLBACK_DIR_POST_EXISTS=False`） | 不存在 |
| 真实默认目录 | 1974 文件，仍未被写 | 未被写 |
| 壳 stderr | **3 行 `gui-failure`**（body-action / 原生兜底失败 / startup-watchdog） | 3 行 |
| 收尾 | `POSTCHECK_SORA_SHELL_COUNT=0`、`POSTKILL_CORE_PY_LEFT=0` | — |

**与修复后的形状逐项相反**：0 可见 / 有弹窗 / 目录不建。这一条是机理对照的核心，成立。

### 4.3 我的还原（写回我保存的字节）与零残留三证

还原 = 把 §4.1 保存的 103521 字节原样写回，然后：

```
RESTORED sha256 = 88C7174E50C721F509B60F54163146FFD4C671B2E70DD19A1EFC99BB910B9B50   （= 进场值）
RESTORED NUL    = 1      bytes = 103521      byte-identical-to-baseline = True
lib.rs.baseline.diff  sha256 = EF1998D4223359588D5D765DCC5AF187C57829D4CE6072045ED3FBCAE043FE55  (70692 B)
lib.rs.restored.diff  sha256 = EF1998D4223359588D5D765DCC5AF187C57829D4CE6072045ED3FBCAE043FE55  (70692 B)  <- 逐字节相同
cargo.baseline.diff   sha256 = ECD57A7CC7619219DCF99EE7B20D8FEEF50B6FCC3AA9EA805BC91C4BE9404C06  (386 B)
cargo.restored.diff   sha256 = 同值
git diff --numstat -- shell/src-tauri/src/lib.rs shell/src-tauri/Cargo.toml
  1       0       shell/src-tauri/Cargo.toml
  1442    15      shell/src-tauri/src/lib.rs
```

即三证：**哈希 + NUL/长度 + numstat**，加第四次冗余（diff 文件本身逐字节相同）。
还原后 `cargo build` + `cargo test` 再次 exit 0（52 passed），并且我在**还原后重建的二进制**上
又跑了一次真启动（§3.1 #3，33/40）——**证明我最终交付的是修复版的行为，
不是变异版的残留**。全程没有 git 写操作。

### 4.4 铅灰（必须写进结论）：这个回归在 unit 层不可见

变异版（产品功能被整段跳过）**`cargo test` 仍然 52 passed / exit 0**。
原因不是测试坏，而是覆盖边界：

- `mod webview_data_dir_tests` 测的是**纯函数** `webview_data_dir_plan` 与两个**常量**，
  它们不知道"run() 有没有调用"；
- 在 lib.rs 里 `apply_webview_data_dir_override` 只有 `run()` 一个调用点，
  它没有返回类型可断言、也不写磁盘任何可观察物（只有一行 stderr）；
- 所以"那一行被删/被跳过"这一类回归**只有真启动验收能抓**，
  单元测试与仓库门禁（`shell_cargo_test.py`）都抓不到。

lead 文档 §5 把变异说成"与修复前的形状逐项一致"，就**行为**而言是真的；

**我离开时观察到 lead 当场补了洞（截至我的收尾读数）**：12:46:17–12:46:47 之间，lib.rs 被**第三方**
又改了两次（mtime 12:46:17.802 与 12:46:47.101，我在这两个时刻各读到不同哈希），
新增了一个模块 `mod webview_data_dir_wiring_tests`，里面是一条**源码字符串断言**：
`include_str!("../src/lib.rs")` 之后取 `pub fn run() {` 到 `tauri::Builder::default()` 之间的文本，
断言其中含 `apply_webview_data_dir_override(&root)`；注释里写明它来自「变异证明出来的缺口（2026-10-19 复核）」。
**这条我不认可是我的证据，也不为它背书**：它只证明「源码里那行字还在」，不证明运行时会切换
（注释自己也这么写）；而且它用 `include_str!` 让测试**读取自己所在的文件**，
等于把被测对象和测试放进同一份字节 —— 我离场时的 lib.rs 哈希因此已经**不是**我验证的那一版
（我验证的是 `88C7174E…`），任何「现在的 lib.rs 通过了测试」都不能推回我这里。
另外我**同一时刻读到两次不同内容**（12:46:17 与 12:46:47），如果当时有人在跑 `cargo test`，
它测的是哪一版**无法判定** —— 这正是「写后读」的竞态，说明多会话共享工作树时
测量与被测对象之间需要更强的绑定。

但读者不应据此以为"测试能守住这个修复"。**能守住它的是 §3 这套真启动判据**，
而它今天还没有被做进任何自动化门禁。

## 5. 保守性：读源码 + 我自己的抽取 harness

### 5.1 源码读数（我自己读的，不是转述）

```text
lib.rs:1400-1423  fn webview_data_dir_plan(existing, default_profile_dir, fallback, writable) -> WebviewDataDirPlan
    1406-1410  existing 非空白 -> RespectExisting
    1411-1413  default_profile_dir 为 None -> UnknownDefault
    1416-1418  writable(default_dir) -> KeepDefault      // 先问默认，命中就 return
    1419-1421  writable(fallback) -> UseFallback(fallback)
    1422       -> Unavailable
lib.rs:1427-1464  fn apply_webview_data_dir_override(data_root)
    1428  existing = std::env::var(WEBVIEW2_USER_DATA_FOLDER_ENV).ok()
    1429  default_dir = default_webview_profile_dir(APP_IDENTIFIER)   // SHGetFolderPathW/CSIDL_LOCAL_APPDATA + "app.sora.desktop"
    1430  fallback = data_root.join("webview")
    1431  match webview_data_dir_plan(...)   // writable = can_write_dir（真写真删探针）
    1438  WebviewDataDirPlan::KeepDefault => {}      // 空分支：默认可写时什么都"不执行"
    1443  WebviewDataDirPlan::UseFallback(dir) => std::env::set_var(WEBVIEW2_USER_DATA_FOLDER_ENV, &dir)
lib.rs:1466-1469  pub fn run() { let root = data_root(); apply_webview_data_dir_override(&root); ... tauri::Builder::default() }
```

- `set_var` 在整棵文件里**只有 1443 一处**（grep `set_var|var_os|remove_var` 只此一行命中），
  且只在 `UseFallback` 分支里；`KeepDefault => {}` 是字面上的空分支；
- 单行调用点在 `Builder` 之前（1459 之前的 1469 行），与 lead 文档 §2 的"只有 Builder 之前有效"一致；
- `APP_IDENTIFIER = "app.sora.desktop"`（1342）与 `tauri.conf.json` 第 5 行 **逐字符一致**（我另读了配置文件确认）。

### 5.2 我自己的 harness（暴露的是"这一版源码"，不是重打的逻辑）

`%TEMP%\t6-verify-20261019\plan-harness.rs`：把 `WebviewDataDirPlan` 枚举与
`webview_data_dir_plan` 函数**按行从 lib.rs 字节级抽出**（1383–1423，存 `plan-slice.rs`），
配我写的注入式假文件系统，用系统 rustc 独立编译（无第三方依赖、无 tauri）：

```
T1 plan=KeepDefault probes=["C:/LocalAppData/app.sora.desktop"]      <- 默认可写→不动；回退目录没被探测
T2 plan=UseFallback("C:/data/webview")                              <- 默认不可写、回退可写
T3 plan=Unavailable                                                 <- 两者皆不可写
T4 plan=RespectExisting                                             <- 显式非空环境变量
T4b plan=UseFallback("C:/data/webview")                             <- 全空白环境变量 == 没设
T5 plan=UnknownDefault                                              <- 解析不出默认位置，不猜
T6 order=["default"]                                                <- 反着问会转红
---- T6-HARNESS-OK ----   (RUN_EXIT=0)
```

这 7 条断言是我自己写的、与仓库那 8 条**独立**；结论相同：
**"默认可写 → 不调用 set_var"这条分支的判定部分，我可以独立证实。**

### 5.3 为什么我"接受"它今天只能靠单测固定 / 以及我的保留

**接受的部分（有原文，不是"应该没问题"）**：调用点唯一的 `set_var` 在空分支之外，
"默认可写"路径上**不执行任何语句**；判定顺序是先默认、命中即 return；标识符与配置一致。
所以**在真机默认可写这一格上它最坏是什么都不做**，不会发生"正常机器被切走档案"这类真实回归。

**不接受的部分（今天无法端到端证明）**：我**造不出反向格**。我从自己的 pwsh 里实测：

```
repo_root / repo_dist / TEMP / C:\Users\…\AppData\Local            write=YES
C:\Users\…\AppData\Local\app.sora.desktop（默认档案目录本尊）        write=YES
Desktop / Documents                                                  write=YES
```

也就是**我的进程**能写默认目录；而壳进程写着写着报 `writable=false`（§3.1 日志）。
这一台机器上，**"默认可写"这条分支在生产路径上从来没有被走到过**，
所以它今天只能由 §5.2 那种"注入文件系统"的单测固定 —— 这是**正确的固定法**（判定被抽出成纯函数，
不依赖进程环境、不会互相污染），但它**不等于**在真机上验过那一格。

另一个我读源码读出来的细节，值得写进边界：即"默认可写"也会**留下一处文件系统副作用**——
`can_write_dir` 会 `create_dir_all` 并在默认目录里写一个 `.sora-report-probe` 再删掉。
所以 lead 文档 §3 的"一个字都不改"准确说是**"不改环境变量、不改档案选择"**，不是"不碰文件系统"。

## 6. 越界核对（进场快照 vs 收尾快照，逐行 diff）

- 进场：`git status --porcelain=v1` 共 78 条；收尾：同一命令，**新增的只有
  `M tests/test_reply_hold.py`**（mtime 12:29:51，numstat 13/1），
  而且它是在**我的两次真启动之间**出现的、我没碰过 `tests/`；与我上一片复核文档
  （`gui-failure-verification-20261019.md` §7）说的"多会话共享工作树、core/ 与 tests/ 有别的会话在写"
  一致，**不属于本片**。
- 被验改动**只有两个文件**：`shell/src-tauri/src/lib.rs` 与 `shell/src-tauri/Cargo.toml`
  （numstat 1442/15 与 1/0），加上没被跟踪的文档
  `docs/compose/spec/webview-data-dir-fallback-20261019.md` 与本文件。
- `core/`（app.py、config.py、ipc/、presence/agenda.py、scripts/）、`shell/src/`（Vue/TS）、
  `shell/*.html`、`shell/e2e/`、`tests/*`、其他 docs 的改动**属于另一会话**，
  我这一片**没有**碰它们（我唯一写过的仓库内文件是本文件；另在 gitignored 的
  `dist/` 下留了测量目录 `dist\t6-*-probe`）。
- 我**没有**并且不能声称"整棵树只有这两个文件变了"。
- 我离场前把自己写进仓库的**唯一意外物**清掉了：一次 Node `os.tmpdir()` 在这台机器上返回
  `undefined\temp`，把探针与备份误写到了仓库根的 `undefined\temp\t6-verify-20261019\`；
  发现后移到真实 `%TEMP%` 并 `rm -rf` 了整个 `<repo>\undefined`（已 `Test-Path` 确认为 False）。

## 7. 未做 / 未验证 / 诚实边界

1. **正常可写机器未端到端跑过**（lead 已写，我复述并加一条**为什么**）：
   本机 `%LOCALAPPDATA%\app.sora.desktop` 是 1974 个文件的真实目录且
   **我的进程可写**，但**壳进程**判它不可写；我无法构造"壳能写默认目录"的那一格。
   所以"默认可写 → 什么都不做"只被 §5.2/§5.3 的单测与源码阅读固定，**没有真机端到端**。
2. **没有沙箱环境未跑**：本机架构态是"服务 `CodexSandboxService.OpenAI` / 过滤驱动 `ClawFlt`"
   按进程+路径拒绝写（lead/前片的描述），这台机器上**没有**"无沙箱"上下文可比对；
   我没有在别的机器或别的会话路径上复跑。
3. **"写入范围"本身的机制未定位**：我没有查过滤驱动/服务侧的成因，
   只复现了"我（pwsh）能写、壳不能写"这一**现象**；这是"判定必须在壳进程内真写一次"的动机，不是它的证明。
4. **冻结产物与 `pnpm tauri dev` 真实路径未跑**：三次真启动都是 `target/debug/sora-shell.exe`
   （与任务口径一致）；`core/dist/sora-core` 与 `pnpm tauri dev` 路径未验。
5. **`pnpm build` 未重跑**：本片没碰前端（`shell/src/` 的改动属另一会话），
   我读了前端改动清单但**没有**跑构建，所以"前端绿"在这份报告里不算数。
6. **弹窗是否被人看见未验**：我只证明 `#32770` 在窗口标志位层可见（不在数上）；
   无人点击、无交互式桌面采集（沿用 T3 的边界）。
7. **定量差异只报不改**：lead 的 35–36/40 我没有复现（29–33/40，§3.3）。
   我没有改代码去追这个数字，也没有把 29 平均成 32 之类。
8. **运行间方差**：可见首次出现时刻在 4.3–6.6 s 抖动，回退目录文件数 165/166 抖动，
9. **本文件绑定的那一版在我交回之后即失效**：我验证的是 lib.rs `88C7174E…`
   （mtime 12:16:22；我变异→还原后仍是同哈希，mtime 12:29:59.598）。
   我收尾读数前后又出现两次第三方写入（12:46:17.802 / 12:46:47.101，新增 `mod webview_data_dir_wiring_tests`，
   见 §4.4 末），此后 lib.rs 已不是被验版本。**要复现我的结论，请以 `88C7174E…` 那一版的字节为准，
   不要拿现在的工作树当被验对象。**

   `#32770` 采样数在变异格是 33、lead 记的是 36 —— 都是单次读数，不当稳定常数。

## 8. 复现命令（全部在仓库外目录 `%TEMP%\t6-verify-20261019\`）

```powershell
# 0) 前置断言（必须 0）
Get-Process sora-shell -ErrorAction SilentlyContinue

# 1) 冻结绑定
$b=[System.IO.File]::ReadAllBytes('shell\src-tauri\src\lib.rs')
(New-Object System.Security.Cryptography.SHA256Managed).ComputeHash($b)   # 88C7174E…

# 2) 测试与门禁
cd shell\src-tauri ; cargo test                                            # 52 passed; 0 failed
cd ..\.. ; uv run --project core --directory core python scripts/shell_cargo_test.py  # CARGO_TEST_OK

# 3) 真启动（不设 WEBVIEW2_USER_DATA_FOLDER；看门狗 3000）
& $env:TEMP\t6-verify-20261019\t6-probe.ps1 -Tag t6-after -Samples 40 -IntervalMs 500

# 4) 变异（byte-level，Node；不要用会重编行尾的文本工具）
#    锚点 '    apply_webview_data_dir_override(&root);' 唯一命中 -> 注释掉 -> cargo build
& $env:TEMP\t6-verify-20261019\t6-probe.ps1 -Tag mutant -Samples 40 -IntervalMs 500     # 期望 0/40 + #32770 + 无回退目录

# 5) 还原（把 lib.rs.baseline.bin 原样写回）+ 零残留三证
git diff --numstat -- shell/src-tauri/src/lib.rs shell/src-tauri/Cargo.toml               # 1442/15 与 1/0

# 6) 纯函数 harness（从 lib.rs 字节级抽出的那一版）
cd $env:TEMP\t6-verify-20261019 ; rustc --edition 2021 -O plan-harness.rs -o plan-harness.exe ; .\plan-harness.exe

# 7) 依赖特性是承重的（负对照）
cd $env:TEMP\t6-verify-20261019\feature-probe ; cargo build --offline                    # 缺 Win32_UI_Shell 时 E0433：Win32 下找不到 UI
```

原始文件清单（`%TEMP%\t6-verify-20261019\`）：`t6-probe.ps1`（我的探针）、
`t6-report-t6-after-*.log`、`t6-report-t6-after2-*.log`、`t6-report-mutant-*.log`、
`t6-report-after-restored-*.log`（四次真启动全文）、`t6-stderr-*.log`、
`lib.rs.baseline.bin` / `lib.rs.mutant.bin` / `Cargo.toml.baseline.bin`、
`lib.rs.baseline.diff` / `lib.rs.restored.diff` / `cargo.*.diff`、
`t6_cargo_test.utf8.txt` / `t6_shell_cargo_gate.utf8.txt`、
`plan-slice.rs` / `plan-harness.rs` / `plan-harness.exe` / `feature-probe\`。

## 9. 附：独立读到的两条实现侧事实（供 lead 归档）

- **`Win32_UI_Shell` 是承重的**：我在仓库外建了一个只依赖 `windows-sys = { version="0.59" }`
  （只有默认特性）的对照 crate，引用 `windows_sys::Win32::UI::Shell::{SHGetFolderPathW, CSIDL_LOCAL_APPDATA}`
  编译失败（`E0433: could not find 'UI' in 'Win32'`，提示被 `Win32_UI` 特性关掉）
  → 加上该特性才通过。所以 Cargo.toml 的那一行**不是装饰**。
  另读 crate 源码：`windows-sys-0.59.0` 里 `CSIDL_LOCAL_APPDATA = 28u32`，`Win32_UI_Shell = ["Win32_UI"]`。
- **本片没有 `#![deny(unsafe_code)]`**（grep `deny(|forbid(` 零命中）；`known_local_app_data` 里的
  `unsafe` 块是必需的（我单独用 rustc 1.98.1 编了一个不带 unsafe 块的 `SHGetFolderPathW` 调用，
  报 `E0133: call to unsafe function … requires unsafe block`）。这不构成缺陷，只是说明"unsafe 没被门禁挡住"。
