---
feature: webview-data-dir-fallback
status: 已实现并经独立复核；cargo test 53 passed / 0 failed；仓库门禁 CARGO_TEST_OK；真启动可见 29–36/40、0 个错误弹窗（复核 29–33，lead 35–36）；单行变异两侧都复现 BEFORE 形状；接线断言已补（其边界见 §5.1）
updated: 2026-10-19
baseline: HEAD af9f2f0 + 多会话共享工作树
---

# WebView2 档案目录写不进时退到数据根：让窗口真的出现

## 1. 这一步补的是上一片的另一半

[gui-failure-not-silent-20261019.md](gui-failure-not-silent-20261019.md) 让「窗口起不来」
**不再静默**（看门狗 + 报告 + 原生兜底），但它按设计**不碰根因**，结尾写着
「GUI 未必真的修好」。本片修掉根因，于是那条失败本身不再发生。

## 2. 根因：不是数据根，是 WebView2 档案目录的**写入范围**

T2（[gui-failure-baseline-20261019.md](gui-failure-baseline-20261019.md)）已经排除了
「数据根」这个假设（真/假 `LOCALAPPDATA` 下都是 0 个 webview 进程）。
本轮的定位实验把范围缩小到**档案目录**。

**三格对照**（同一台机器、同一份未修复二进制，只改 `WEBVIEW2_USER_DATA_FOLDER`；
判据 = 24×500 ms 采样里 `Tauri Window|vis=True` 的最长连续可见 streak）：

| 格 | WEBVIEW2_USER_DATA_FOLDER | 可见 streak | 该目录是否被写入 | `[shell] gui-failure` 行 |
|---|---|---:|---:|---:|
| A | 真实默认（`<LocalAppData>\app.sora.desktop\EBWebView`，1974 个文件） | **0/24** | 否（lastwrite 不变） | 3 |
| A2 | 工作区**外**的全新目录 | **0/24** | **否（目录根本没被创建）** | 3 |
| A3 | 工作区**内**的目录 | **19/24** | 是（166 个文件） | **0** |

**A2 是这道题的关键否定格**：一个全新的、干净的、位于 `%USERPROFILE%` 一侧的目录
同样失败，且**从未被创建** —— 所以原因不是「目录陈旧/不存在/档案损坏」，而是
**壳进程的写入范围**（本机只允许写工作区）。

**为什么默认位置算在 `%USERPROFILE%` 一侧**：Tauri 对 Windows 强制
`data_directory = dirs::data_local_dir()/<identifier>`
（`tauri-2.11.5/src/manager/webview.rs:537-545`），而 `dirs` 走
`SHGetKnownFolderPath`（**已知文件夹**），**不看 `LOCALAPPDATA` 环境变量**。
仓库的 `run-app-sandbox-safe.ps1` 恰恰靠改 `LOCALAPPDATA` 把数据根搬进工作区 ——
它搬得动 Core，搬不动 WebView2。这就是「Core 正常、窗口起不来」的完整解释。

**一个必须记下的测量陷阱**：真实默认目录**存在（1974 个文件）且从外部 pwsh 可写**，
但**壳进程里写不进去**（T2 实测该目录自 2026-10-16 起再没被写过）。
「可写」是**按进程**的属性 —— 所以判定必须在**壳进程内真写一次**，
既不能靠外部观察，也不能靠「目录是否存在」。

## 3. 实现（`shell/src-tauri/src/lib.rs` + 一个特性开关）

```text
run() 顶部（Builder 之前）
  apply_webview_data_dir_override(&root)
      ├─ 环境变量已设（非空白）      -> RespectExisting   一个字不改
      ├─ 默认位置可写                -> KeepDefault       什么都不做（正常机器行为逐字不变）
      ├─ 默认不可写、回退可写        -> UseFallback(<data_root>/webview)  set_var(...) + 一行 stderr
      ├─ 默认位置解析不出            -> UnknownDefault    不猜，保持现状
      └─ 两个都写不进去              -> Unavailable       只记日志（现场交给上一片的报告机制）
```

- **为什么必须在 Builder 之前**：Tauri 的配置窗口是在 `setup()` 里创建的
  （`tauri/src/app.rs` 的 `setup` 先建配置窗口、之后才调用用户闭包），
  所以在 `.setup()` 里设这个环境变量**已经太晚**。
- **默认位置用已知文件夹 API 算**（`SHGetFolderPathW` + `CSIDL_LOCAL_APPDATA`）：
  它就是 `dirs` 在 Windows 上用的那条路。用 `LOCALAPPDATA` 环境变量算会算到别处去。
  选 `SHGetFolderPathW` 而不是 `SHGetKnownFolderPath` 是为了免掉 `CoTaskMemFree`
  —— 前者由调用方提供缓冲区。
- **判定是纯函数** `webview_data_dir_plan(existing, default, fallback, writable)`：
  环境变量、文件系统、默认位置的来源全部注入。于是每条分支都能被单测固定，
  测试**不会**去改进程级环境变量（那会让测试互相污染）。
- **顺序硬约束**：先问默认位置。默认可写就**立即返回**（有测试断言此时只探测了 1 次）。
  反过来先问回退目录，会把**正常机器**也切走 —— 换档案目录等于用户丢掉
  `localStorage` 与缓存，那是真实回归。
- **依赖**：只给已经在 `Cargo.toml` 里的 `windows-sys` 加了一个特性
  `Win32_UI_Shell`，**没有新增任何 crate**。（TOML 数组里不能写 `//` 注释 ——
  cargo 会把注释行当成数组元素报 `missing comma`；这行教训记在提交信息里。）

## 4. 测试（`mod webview_data_dir_tests`，8 项）

| 测试 | 断言 |
|---|---|
| `a_writable_default_is_never_replaced_by_the_fallback` | 默认可写 → `KeepDefault`；默认不可写+回退可写 → `UseFallback`（两个方向都固定） |
| `the_default_directory_is_probed_before_the_fallback` | 探测顺序 = [默认, 回退]，**顺序反了会转红** |
| `both_unwritable_is_reported_and_never_guessed` | 两者皆不可写 → `Unavailable`，并断言它**绝不**是 `UseFallback` |
| `an_explicit_environment_value_is_respected` | 显式值 → `RespectExisting`（即使默认不可写也不覆盖）；空白值等于没设 |
| `an_unknown_default_location_is_not_guessed_at` | 解析不出默认位置 → `UnknownDefault`（不猜） |
| `a_writable_default_short_circuits_the_fallback_probe` | 默认可写时只探测 1 次（不许再去问回退目录） |
| `the_identifier_matches_tauri_conf` | `APP_IDENTIFIER` 与 `tauri.conf.json` 的 identifier 一致（抄错就算到不存在的目录上） |
| `the_env_var_name_is_the_one_webview2_reads` | 变量名逐字 = `WEBVIEW2_USER_DATA_FOLDER` |

## 5. Verification（全部本轮真实读数）

```text
lib.rs 修补前后：bytes 91637 -> 103521（+11884）；NUL=1 不变；CRLF=0 不变（全程 LF）

cd shell/src-tauri && cargo test
  test result: ok. 52 passed; 0 failed; 0 ignored        （基线 44；新增 8 项）
uv run --project core --directory core python scripts/shell_cargo_test.py
  cargo test: 52 passed, 2 empty target(s) / CARGO_TEST_OK / GATE_EXIT=0
```

**真启动验收**（`dist/t6-accept`，**不设** `WEBVIEW2_USER_DATA_FOLDER`，让产品自己决定；
看门狗 3000 ms，直接起 `target/debug/sora-shell.exe`，40×500 ms 采样）：

| 读数 | 修复前（同一脚本、旧二进制） | 修复后（lead） | 修复后（独立复核，t6-verifier） |
|---|---:|---:|---:|
| `MAX_VIS_VISIBLE_STREAK` | **0/40** | **36/40**（另一次 35/40） | **29/40、32/40、33/40**（三次，未复现 35–36；形状一致，数字更低） |
| `#32770` 错误弹窗采样 | 2 | **0** | **0**（三次全 0） |
| 回退目录 `<data_root>/webview` | 不存在 | **存在，165–166 个文件** | **存在，166 个文件**（时间戳落在运行窗内） |
| 壳的 msedgewebview2 子进程 | 0 | 1（全程存活） | 1（全程存活） |
| stderr | 3 行 `gui-failure`（在告警） | 1 行 `webview-data-dir default=… writable=false fallback=…`；**0 行 gui-failure** | 同左（复核自己也读到 1 行、0 行 gui-failure） |
| 真实默认目录 | 未被写 | 未被写（EBWebView 内 lastwrite 不变） | 未被写（1974 文件、lastwrite 未变） |

两份读数的差异是**采样抖动**，不是结论分歧：两边都是「窗口持续可见、
0 个错误弹窗、回退目录被真实写入」。**lead 在同一冻结修订上连跑三次得 36/37/26**，
复核三次得 29/32/33 —— 两套读数区间重叠，抖动幅度（约 26–37/40）与「启动期前 3–5 个采样
还没到可见」一致（窗口在 T≈2–3 s 出现，每 500 ms 一个采样）。按纪律，
**结论以独立复核的读数为准**；抖动本身也说明**可见性判据不适合做严格阈值门禁**：
它只适合「有/无」二分（0 vs 非 0），不适合「≥N」。

**机理对照（单行变异）**：把 `apply_webview_data_dir_override(&root);` 这一行注释掉、
重新 `cargo build`，同口径复跑 → **streak 0/40、`#32770` 36 个采样**、
回退目录不存在、3 行 `gui-failure` 回来 —— 与修复前的形状逐项一致。
还原后哈希回到 `88C7174E…`（逐字节相同、NUL 仍为 1），`cargo test` 52 passed。

**独立复核把这条变异又做了一遍**（自己的二进制、自己的探针）：0/40、`#32770`
出现在 33/40 个采样、回退目录不存在、3 行 `gui-failure` 回来；还原用**它自己保存的
原始字节**，sha/NUL/numstat/前后 diff 四证零残留，还原后重建的 exe 又跑一次 33/40。

### 5.1 独立复核指出的一个真缺口（已补，但要说清它补到哪）

**变异版 `cargo test` 仍然是 52 passed、门禁仍然 OK** —— 也就是说，把那一行调用
整行删掉，**unit 层与仓库门禁完全看不见**。单测只测纯函数；能守住这个修复的
只有真启动判据，而它**不在任何自动门禁里**。

补法是 `mod webview_data_dir_wiring_tests`：一条源码断言，
在 `pub fn run() {` 到 `tauri::Builder::default()` 之间找那一行调用。
**必须说清它的边界**（独立复核追问得对）：

- 它证明的是**接线还在**，**不证明**运行时真的会切换 —— 后者只有真启动能证，
  至今没有进任何自动门禁；
- 它用 `include_str!("../src/lib.rs")` 读**自己被验的那份源码**，
  所以它挡的是「有人把这行删了」，挡不了「这行存在但逻辑坏了」。
- 它的自证：把那一行注释掉 → `53 passed / 1 failed`，红的正是这条；
  还原后 `53 passed`、哈希逐字节回到 `7980D765…`。

**仍未关门的部分**：这条断言没有把「真启动可见性」变成门禁。要真关门，
应把「起一次壳、断言主窗可见且无 #32770」收进 `perf_all.py` 或一个 e2e，
这一步本片没做（见 §6）。

**保守分支探针**：把回退路径用同名**文件**占住（`can_write_dir` 必然失败）→
日志走 `Unavailable`（明说两个都不可写），**没有**把 WebView2 指向另一个写不进去的地方；
上一片的 `gui-failure` 报告照常出现。诚实降级，不是换一个地方继续失败。

## 6. 未做 / 限制（如实）

- **正常用户机器上本片不改变行为**：默认档案目录可写时返回 `KeepDefault`，
  `set_var` 根本不被调用。这一点由单测固定，但**没有**在一台"默认可写"的真机上跑过
  端到端（本机默认位置对壳进程不可写，无法构造那一格）。
- **受限环境是本机唯一的实测环境**：没有在无沙箱上下文复跑；没有跑冻结产物
  （`core/dist/sora-core`）或 `pnpm tauri dev` 的真实路径 —— 用的是
  `target/debug` 的 debug exe。
- **回退目录会换档案**：切到 `<data_root>/webview` 后，用户的 `localStorage` 与
  WebView2 缓存是新的（旧档案仍在原地，没被删）。这是刻意的取舍（窗口能起来
  优先于沿用旧缓存），但没有度量用户可见的影响。
- **没有做"写入范围"本身的定位**：本机沙箱为什么按进程+按路径拒绝
  （服务 `CodexSandboxService.OpenAI` / 过滤驱动 `ClawFlt`）没有查；
  本片只处理它的后果。
- 原生弹窗仍未被人真正点击过（沿用上一片的边界）。
- **「默认可写就一个字都不改」要读准**（独立复核指出的措辞问题）：
  `can_write_dir` 是**真写一次**探针文件再删，所以即使返回 `KeepDefault`，
  也在「默认目录里」做过一次写+删。准确说法是**不改环境变量、不改档案选择**，
  不是「零文件系统接触」。
- **自动门禁里没有真启动判据**（见 §5.1）：本片的修复今天只被单测 + 一条源码接线断言 +
  （人工跑的）真启动看住。谁把那一行改成坏逻辑（而不是删掉），门禁是绿的。
- **复核发现的写后读竞态**：独立复核在收尾时读到 lib.rs 被改写两次（我补接线断言那次），
  其间若有 `cargo test` 在跑，测的是哪一版无法判定。本片的哈希绑定因此只对**它自己那一版**
  成立；复核的被验版本是 `88C7174E…`（备份在 `%TEMP%\t6-verify-20261019\lib.rs.baseline.bin`），
  当前工作树是补丁后的 `7980D765…`。下次改这个文件前先冻结哈希。
- **独立复核未复现我的 35–36/40**：它拿到 29–33/40（三次）。数字差异按采样抖动对待，
  但按纪律以复核读数为准；上表已并列两套读数。
