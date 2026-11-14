---
feature: gui-failure-not-silent
status: 已实现；cargo test 44 passed / 0 failed；仓库门禁 CARGO_TEST_OK；11 条变异全杀；已被 gui-verifier 独立验证（docs/compose/spec/gui-failure-verification-20261019.md）。根因未确证，只保证「不再静默」
updated: 2026-10-19
baseline: 2ced4c4 + 多会话共享工作树（lib.rs 最后一次被别人改是 9a2b9cf，本片起点为干净工作树）
---

# 桌面窗口起不来时不再静默：看门狗 + 诊断报告 + 原生兜底显示

## 1. 起因

`docs/compose/spec/silent-gui-failure-webview-never-starts-20261019.md` §4 的「未做 #2」
原文就是本片：

> **产品缺陷**：webview/握手失败时应用完全静默。应当有超时兜底 —— 到期就 `show()` 窗口并给出
> 可读错误（并打印 WebView2 创建失败的真实原因），而不是什么都不显示。

本片把它实现掉：**不含根因修复**，只负责让失败「可见、可查、可报」。

## 2. 现场口径（T1 接手时的证据 + T2 复测的修正）

起点证据（上一会话）：`setup` 里唯一让主窗可见的 `Switch(Main)` 失败 → 回滚也失败 →
`primary=Hidden` / body lease revoked → 之后托盘与 `show_main_window` 走同一条坏通道、同样
静默失败。**用户屏幕上什么都没有，唯一线索是终端里一行 eprintln。**

T2 复测（`gui-failure-baseline-20261019.md`）把形状改得更难，本片按修正后的口径实现：

| 读数 | 值 | 对本片的影响 |
| --- | --- | --- |
| 主窗 | **先可见约 0.7–2 s，然后在 T≈2.8 s 被销毁**（`class='Tauri Window'` 从 EnumWindows 里彻底消失，隐藏窗口仍会被列出） | 告警时刻 `get_webview_window("main")` 很可能返回 **None**：兜底显示必须能「无窗口」工作 |
| 本应用 msedgewebview2 子进程 | 稳态 0；EBWebView 目录从未被创建 | 报告要能把用户引到这条判据上 |
| 壳 stderr | 只有那 1 行 body lease revoked；无 panic、无 dump | 结构化行不得把报告路径吞掉 |
| `Get-Process MainWindowHandle` | BEFORE 就已非 0（debug exe 是 console 子系统） | **不是**验收判据；验收用 EnumWindows + `class='#32770'` 对话框 |

## 3. 实现（`shell/src-tauri/src/lib.rs`，未新增任何依赖）

### 3.1 启动可见性看门狗

```text
环境变量：SORA_SHELL_VISIBILITY_WATCHDOG_MS
          默认 20000（毫秒）；0 = 关闭；非法值退回默认（不 panic）
```

`run()` 的 `setup` 里那条 `Switch(Main)` 之后立刻 `spawn_visibility_watchdog(app)`：等 T →
读 `AppState.body` 快照与 `AppState.body_visible_ever` 标志 → 判定 → 若要告警，则**先**用原生
API 拉主窗、**再**写报告 + 弹提示（报告里要写「兜底显示成功没有」，所以先试后写）。

判据是纯函数 `publishes_visible_owner(result)`：只有 **`Ok` 且 `primary != Hidden`** 才算成功
发布过一个可见 owner；`apply_body_action` 每次拿到结果就按它置位 `AppState.body_visible_ever`
（只置位、不清除）。判定本身是纯函数 `watchdog_verdict(granted, state, elapsed, wait)`：

| 条件 | 结论 |
| --- | --- |
| `granted` 或 `primary != Hidden` | `Healthy`（曾经有人拿到过可见 body） |
| `!granted` 且 `primary == Hidden` 且 `elapsed >= wait` | `SilentFailure` |
| `!granted` 且 `primary == Hidden` 且 `elapsed < wait` | `StillWaiting` |

**为什么不用 `epoch > 0` 当「成功发布过」**（Lead 复核揪出的假阴性，本条取代了本片第一版的
`epoch == 0` 判据）：`BodySurfaceState::apply` 结尾只有 `if *self != before { self.epoch += 1 }`
—— 它看的是**字段有没有变**，与 `result` 是 Ok 还是 Err 无关。两条真实可达的反例：

1. 从全新状态调 `AlwaysOnTop(false)`：`always_on_top` 由 true 变 false → `epoch = 1`，而
   `primary` 仍是 `Hidden`、**从来没有人看见过窗口**（这正是 gui-verifier 用仓库外 harness
   复现的 S2 形状：epoch 0→1，旧判据却给 Healthy）；
2. `Switch(Main)` 在 `switch()` 里 `windows.set_click_through(false)?` **成功之后**、`show()`
   之前就会写 `click_through`；于是这次**失败**的 apply 也会把 `epoch + 1`，回滚若也失败，
   `primary` 被撤销回 `Hidden`。

**`epoch` 的语义一个字没改**（它继续是「客户端要重同步」的信号），既有的
`failed_transfer_still_publishes_a_successful_click_through_reset` 里那条
`assert_eq!(state.epoch, epoch + 1)` 也**原样保留**（它断言的正是「失败动作后 epoch 仍 +1」，
与本片一致，没有被放宽或删除）。新判据由三条反证测试固定，变异 M7/M8 证明改回旧写法会转红。

**同一个判据也管报告正文**（Lead 复核后追加）：`FailureContext` 带 `granted` 字段（由
`AppState.body_visible_ever` 填充），`render_failure_report` 的【结论】改读它。第一版的结论写的
还是 `epoch == 0` —— 于是「flag-only 的成功动作 + Switch(Main) 失败」那种形状下，看门狗**正确地
告警**，报告结论却打印「还有 owner」，同一份现场的两个出口互相矛盾。文案里那个会被证伪的
`epoch=0` 括号已删掉。直测见 §4 的 `the_report_conclusion_uses_the_same_criterion_as_the_watchdog`，
变异 M11 证明判据改回去会转红。

### 3.2 诊断报告（写出 + stderr 一行）

```text
候选顺序：<data_root>/logs/gui-failure-<原因>.log  →  <std::env::temp_dir()>/gui-failure-<原因>.log
```

- **真写一次来判定可写**（`can_write_dir`）：`create_dir_all` 成功 ≠ 能写。本机
  `%LOCALAPPDATA%\Sora\logs` 就是「目录在、写文件被拒」（见 §6），只建目录的探针会在这里
  乐观放行，于是报告「落到」一个写不进去的地方、用户拿不到任何文件。
- **真实落地路径必须进 stderr**：`[shell] gui-failure reason=<原因> report=<绝对路径>`；
  两个候选都不可写时这一行说的是 `report=(未写出：候选目录都不可写)`，紧接着把**报告全文**
  打到 stderr —— 降级要说实话，不假装写了。
- 报告内容：【结论】（与看门狗同源，读 `granted` 标志）/ 失败错误原文 / `data_root` / core 目录 /
  `SORA_CORE_CMD` / core 监督状态
  （phase + 监听地址 + 错误）/ body 快照（primary、epoch、两个 flag）/ 每个窗口 label 是否存在
  与 `is_visible()` 读回 / 原生兜底显示的结果 / 建议（看 <路径>、看终端、数 msedgewebview2.exe）。
- 文件名按原因（`gui-failure-startup-watchdog.log`、`gui-failure-body-action-switch-main.log`）：
  同一原因重复失败覆盖同一份文件，磁盘有界。
- 时间戳自己算（`format_utc`，Howard Hinnant civil_from_days）：本仓依赖清单受门禁，不为一个
  报告头引时间库。

### 3.3 原生兜底显示（绕过 webview 通道）

- `force_show_main_window_native`：`get_webview_window("main")` → `hwnd()` →
  `ShowWindow(SW_SHOW)` + `SetForegroundWindow`，全部在已有的 windows-sys 0.59 上做。
  tauri 用的是 windows 0.61 的 `HWND(pub *mut c_void)`，windows-sys 0.59 的 `HWND` 就是同一个
  裸指针类型，`.0 as HWND` 直接互换 —— **没有新增依赖**。
- 窗口已被销毁（T2 的常态）时拿不到 HWND：**只返回 Err 并记日志**，不 panic、不重建窗口。
- `MessageBoxW`（标题「早空 Sora 启动异常」，中文正文含原因、失败原文、报告路径）：
  它不依赖 Tauri/webview，也不要求主窗还在 —— 这是「窗口已经没了」时唯一还能把话送到用户
  眼前的出口。**它先于窗口存在性判定执行**，绝不做成「只有窗口还在才弹」。

### 3.4 失败路径与节流

- `apply_body_action` 的结构只动了一层：状态机与事件广播原样，把失败**带出锁**（锁在块结束
  就放掉），成功且发布了可见 owner 时置位 `body_visible_ever`，失败时记下 `last_body_error`
  （看门狗在另一个线程上，没有别的途径拿到错误原文）并走报告 + 告警。**托盘/命令的返回错误
  保持原样**（`result` 未改）。
- 两档节流 `AlertThrottle`：报告**同进程同原因**只写一次（不同原因各一份文件、各一条
  结构化 stderr 行）；原生弹窗**整进程只弹一次**（第一条弹窗已经把「窗口没显示 + 报告在哪」
  说清楚了，连弹会被用户当成卡死）。锁中毒时照常工作 —— 一次 panic 不该让「不再静默」失效。
- **整段都不在主线程**：`report_gui_failure` 只做节流判定 + `spawn`；选目录、写文件、
  `MessageBoxW`（它会阻塞到用户关掉）全在报告线程上。这直接满足「绝不阻塞主线程」。

### 3.5 报告文本是纯函数

`FailureContext`（原因 / 错误原文 / data_root / core 目录 / core 命令 / core 状态 / body 快照 /
窗口探测 / 落地路径 / **注入的时间戳** / 兜底结果）→ `render_failure_report`。时钟、文件系统、
Tauri 全部注入或隔离在薄胶水里，所以报告与判定都能在**不建窗口**的前提下测。

## 4. 测试

新增 `#[cfg(test)] mod gui_failure_tests`（15 项）。**既有 8 项 `body_tests` 的断言一行未改、
全绿**（不新增、不放宽、不删除断言）。唯一动过的是 4 处**可见性标注** —— `Operation`、
`FakeWindows`、`FakeWindows::fail`、`start_main` 改成 `pub(crate)`，好让反证测试复用这套假窗口
（Lead 的要求：用既有 FakeWindows 注入，不写第二个假实现），行为与断言零改动。

| 测试 | 断言 |
| --- | --- |
| `the_watchdog_alerts_only_when_no_visible_owner_was_ever_published` | 未到 T 不告警；到点告警；迟到也告警；`granted=true` 健康（连 T 都不必等）；**负对照**：用户显示后又自己隐藏（`granted=true, primary=hidden`）不得告警 |
| `a_failed_apply_publishes_no_visible_owner_even_though_it_bumps_the_epoch` | **反证**：注入「先改 click_through 再失败 + 回滚也失败」的 Switch(Main) —— (a) 断言失败后 `epoch` 仍 +1、(b) `publishes_visible_owner(&Err)` 为 false、(c) 喂看门狗得 `SilentFailure` |
| `the_confirmed_false_negative_shape_now_alerts` | gui-verifier 确证的 S2 形状：`AlwaysOnTop(false)` 成功（epoch 0→1，无 owner）+ `Switch(Main)` 失败 → 必须告警；并留一条对照证明旧判据（`epoch>0`）会给出 Healthy |
| `the_epoch_moves_without_any_visible_owner_even_from_a_fresh_start` | 从**全新状态**出发，`AlwaysOnTop(false)` 就把 epoch 变成 1，而 primary 仍是 Hidden → 必须告警 |
| `the_report_conclusion_uses_the_same_criterion_as_the_watchdog` | 直测报告【结论】：`granted=false` + `epoch=1` + `primary=Hidden` → 必须走「从来没有」那句；对照断言旧判据（`epoch==0`）在这组输入下会挑错句；反向 `granted=true` 走另一句 |
| `the_wait_can_be_overridden_and_zero_turns_the_watchdog_off` | 默认 20s；覆盖值生效；`"0"` 关闭；`""/"abc/"-1"/"20s"/"1.5"` 退回默认不 panic |
| `the_report_prefers_the_data_root_and_falls_back_to_temp` | 候选顺序被固定；首选可写就写首选；data_root 不可写 → TEMP；**都不可写 → None**（不假装写了） |
| `writability_is_proven_by_a_real_write_not_by_making_the_directory` | 真建目录 + 真写探针 + 不留垃圾；负对照 1：路径被同名**文件**占着；**负对照 2**：目录能建、探针文件名被同名**目录**占着 → 仍须回答 false（杀掉「只建目录」的变异） |
| `both_candidates_being_unwritable_degrades_to_stderr_not_to_a_lie` | 两个候选都写不进时：路径为 None、stderr 行说「未写出」、正文不写「全文就在 <路径>」、错误原文与「窗口不存在」都还在 |
| `report_file_names_are_safe_stable_and_per_reason` | 中文/符号原因 → 合法文件名；空原因兜底；同原因同名；分隔符与空格不进文件名 |
| `the_report_carries_every_fact_a_support_call_needs` | 错误原文一字不改 + data_root、core 目录/命令/状态、body 快照、逐窗口读回、兜底结果、报告路径、建议全在；负对照：无错误原文时结论不同且不得残留错误字符串 |
| `the_stderr_line_names_the_real_report_path` | 结构化前缀 + 路径结尾；未写出时不含 `.log` |
| `the_alert_fires_once_per_process_and_the_report_once_per_reason` | 报告按原因各一次、弹窗**整进程一次**（第三次仍为 false）；**故意毒化锁**后两个判定都照常回答 |
| `the_native_prompt_points_at_the_report_or_says_it_could_not_be_written` | 弹窗正文含中文主句 + 报告路径 + 错误原文；无路径时指向终端且不出现 `.log` |
| `the_timestamp_is_a_readable_utc_stamp` | epoch 0 / 已知值 / 闰日 2024-02-29 / 23:59:59→次日 |

### 4.1 变异：11 杀 / 0 存活

| 变异 | 杀它的测试 |
| --- | --- |
| M1 报告目录候选顺序反过来 | `the_report_prefers_the_data_root_and_falls_back_to_temp` |
| M2 可写判定只看建目录（丢掉真写探针） | `writability_is_proven_by_a_real_write_not_by_making_the_directory` |
| M3 文件名直接用原因原文（不做 slug） | `report_file_names_are_safe_stable_and_per_reason` |
| M4 未写出时假装有路径 | `the_stderr_line_names_the_real_report_path`（+`both_candidates...`） |
| M5 `"0"` 不再关闭看门狗 | `the_wait_can_be_overridden_and_zero_turns_the_watchdog_off` |
| M6 报告吞掉错误原文 | `the_report_carries_every_fact_a_support_call_needs`（+`both_candidates...`） |
| M7 **判据改回 `epoch > 0`**（就是本片要否掉的写法） | `a_failed_apply...`、`the_confirmed_false_negative_shape_now_alerts`、`the_epoch_moves...`、`the_watchdog_alerts...`（4 条同时转红） |
| M8 `publishes_visible_owner` 恒为 true | `a_failed_apply...`、`the_epoch_moves...` |
| M9 弹窗不再整进程一次（每次失败都弹） | `the_alert_fires_once_per_process_and_the_report_once_per_reason` |
| M10 报告不再按原因去重 | `the_alert_fires_once_per_process_and_the_report_once_per_reason` |
| M11 **报告结论改回 `epoch == 0`** | `the_report_conclusion_uses_the_same_criterion_as_the_watchdog` |

**M2 的第一版测试本来会放过它**：那时「目录存在但写不进去」只用「同名文件占位」证，而
`create_dir_all` 在那条路径上本来就会失败 —— 变异会存活。补上「探针文件名被同名**目录**占住」
这条形状后 M2 才被杀死（本机 `%LOCALAPPDATA%\Sora\logs` 就是这个形状）。

**M7 是这条修复的自证**：把判据改回 `state.epoch > 0` 时，4 条测试同时转红。变异工具每次改完
都会把文件逐字节还原（每轮都断言 `restored exactly: true`）。

## 5. Verification（本轮真实读数）

```powershell
cd shell/src-tauri
cargo test
```

```text
running 44 tests
...
test result: ok. 44 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.34s

running 0 tests
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s

running 0 tests
test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s

CARGO_EXIT=0
```

基线（改动前同一条命令）：`test result: ok. 29 passed; 0 failed; ...`（21 core_process + 8 body_tests）
→ 本轮 **44 passed**（21 + 8 + 15 新测试），既有断言一条没少。演进：第一版 40 passed → 换掉看门狗
判据 + 「弹窗整进程一次」的取舍 → 43 passed → 报告结论同判据 → **44 passed**。

仓库自己的 Rust 门禁（它专门防「target 里 0 个测试也退 0」）：

```powershell
uv run --project core --directory core python scripts/shell_cargo_test.py
```

```text
cargo test: 44 passed, 2 empty target(s)
CARGO_TEST_OK
GATE_EXIT=0
```

格式（`cargo fmt --check`）：**基线本来就不干净**（core_process.rs 35 处、lib.rs 6 处，全是历史
未格式化）。本片两轮共 10 处新增差异都已逐条按 rustfmt 改掉，改完后 lib.rs 只剩那 6 处历史差异，
且行号全部恰好偏移 +666（1050−384 = 1084−418 = 1177−511 = 1207−541 = 1227−561 = 1306−640 = 666）
—— 即「一处不多、一处不少」都是原有的。**没有对本文件跑 `cargo fmt`**（那会把其他人 200+ 行
历史格式一起改掉，在共享工作树上不可接受）。

改动范围（`git diff --stat`）：lib.rs `1184 insertions(+), 15 deletions(-)`，hunk 14 个
（AppState 字段、BodyAction 的 Debug、apply_body_action 的 9 删/14 增、新段落 638 行、run() 两处、
body_tests 的 4 处 `pub(crate)` 可见性标注、测试模块 495 行）。删除的 15 行 = 旧的
`#[derive(Clone, Copy)]` + apply_body_action 函数体 + body_tests 里 4 行被加可见性标注的声明
—— **没有一处越界，也没有一处改到断言**。

### 5.1 独立验证（gui-verifier / task-3，不采信实现者自述）

全量读数在 `docs/compose/spec/gui-failure-verification-20261019.md`（被验对象：本轮冻结修订
lib.rs SHA-256 = `ED53AD06…9C89CA1`，验证结束时复测同值）。它的 AFTER 结论：

| 判据 | T3 读数 |
| --- | --- |
| stderr 结构化行 | 5 次启动全有 `report=<绝对路径>`；不可写时 `report=(未写出：候选目录都不可写)` 且紧跟全文 |
| 报告真写出 | 4 个场景共 **6 份**（data_root / SORA_DATA_ROOT / TEMP 三处各验到），内容是真读数不是占位 |
| 原生对话框 | **5/5 次**抓到可见 `#32770`（标题「早空 Sora 启动异常」，rect 623,309-1096,664） |
| 主窗有没有假绿 | 稳态仍是 `MAIN=ABSENT`，报告如实写 `ShowWindow 失败: the underlying handle is not available` |
| 回退链真的可用 | Run E：data_root 不可写 + TEMP 指向可写目录 → 两份报告落到 TEMP |
| 判据 | 同一 harness 重跑 S2：旧修订 `Healthy`（假阴性复现），冻结修订 `SilentFailure`（6/6 OK） |
| 变异 | 把判据改回 `epoch > 0` → 39 passed / 4 failed；还原后 43 passed，sha256/NUL/LF/git-diff 四项与变异前一致 |

它同时**修正了本文件 §6 的说法**（见下），并记了一条观察：报告里「窗口 main: 存在,
is_visible() 读取失败」来自 Tauri 自己的窗口注册表，与原生 EnumWindows 的 `ABSENT` 可以同时为真，
但用户读到「存在」可能被轻微误导（已记入 §7）。

**同一份验证文件的末尾还有一节 T5 追加节**：T4 又改了 lib.rs，T3 的哈希绑定随之作废；T5 对**当前
修订**做了定向复验 —— 新冻结 SHA-256 = `72F6BA94…57F3592`（NUL=1 / LF=2239 / 91637 B），
用「新旧修订同输入对照」的动态 harness 证明：同一组输入（`granted=false, epoch=1, primary=Hidden`）
下新结论走「从来没有」，旧修订走错句（T4-FIX-CONFIRMED）；状态机 / 看门狗判据 / 窗口探测三片
**字节级未变**，T4 的 7 个 hunk 只落在 FailureContext、结论渲染、granted 填充点与相关测试；
一次真启动也抓到可见 `#32770` 且报告结论与看门狗一致。所以「当前修订」的绑定看 T5 节，
本节（§5.1）引用的是 T3 的那一版。

## 6. 本机实测：写入拒绝是**按进程**的（会改验收方法）

我自己的探针（rustc 单独编译的 exe，放在 `shell/src-tauri/target/writeprobe/`，未入库，由 pwsh
以**独立子进程**启动）：

| 目标 | 读数 |
| --- | --- |
| `std::env::temp_dir()` = `C:\Users\...\AppData\Local\Temp` | `create_dir_all` → `Os { code: 5, kind: PermissionDenied, "拒绝访问。" }` |
| `%LOCALAPPDATA%\Sora\logs`（**目录已存在**） | 写探针文件 → `Os { code: 5, PermissionDenied }` |
| `%LOCALAPPDATA%\Sora` / `%LOCALAPPDATA%` | 同上 `os error 5` |
| 探针 exe 自己所在的 `target` 目录 | create + write 都 OK |

**但这不能推广成「两个候选永远都不可写」**（gui-verifier 的 T3 实测修正，以它的读数为准）：

1. **`LOCALAPPDATA` 指向仓库内时 data_root 候选是可写的**：Run A 走 `run-app-sandbox-safe.ps1`
   的做法（`LOCALAPPDATA=<repo>\output\appdata`），**不设** `SORA_DATA_ROOT` 也照样写出两份报告。
   所以「不设 SORA_DATA_ROOT 就不写磁盘」只对「`LOCALAPPDATA` 指向真正被拒的位置」成立。
2. **真实 `%TEMP%` 对壳进程写不进去**：Run C 把 data_root 候选设成一个普通文件、TEMP 指向真实
   `%TEMP%`，结果两份报告都报「未写出」；Run E 把 TEMP 换成仓库内可写目录就写出了。而验证者自己的
   pwsh 探针**能**往真实 `%TEMP%` 写重定向日志 —— 所以这是**按进程**的写入拒绝，机制未定位，只报读数。

**对验收的含义**：要稳定拿到「报告文件真写出」，把 `SORA_DATA_ROOT` 指到仓库内可写路径（例如
`<repo>\dist\gui-failure-probe`），或把 `LOCALAPPDATA` 指到仓库内。两处都不可写时按设计降级为
stderr 结构化行（`report=(未写出：候选目录都不可写)`）+ 报告全文 + `MessageBoxW` —— Run C/D 实测
对话框照弹、全文照打。

## 7. 未做 / 限制（如实）

- **根因未确证**：本片一行都没碰根因。T2 与上一片的证据都把矛头指向「WebView2 环境创建失败
  （沙箱/权限）」，但没有在无沙箱上下文复跑成功过作对照。
- **GUI 未必真的修好**：只保证「不再静默」。主窗若已被销毁，`ShowWindow` 拿不到 HWND，本片
  **不重建窗口**（那会改 body 状态机语义，超出范围），报告里如实写
  `尝试 ShowWindow 失败: main window missing（可能已被销毁）`。
- **`MessageBoxW`：本会话我没法点它**。gui-verifier 已在 T3 用 EnumWindows 独立验到 **5/5 次启动
  都出现可见 `#32770`**（标题匹配），所以「会弹」这条已有独立读数；仍未验证的是「有没有人真的看见 /
  关掉它」（没有交互式桌面采集、没有截图）。它在**报告线程**上弹，会一直留着直到有人关掉。
- **看门狗只覆盖「从来没有成功发布过可见 owner」**：窗口可见但白屏/空渲染不告警（不在本片
  定义内）。
- **弹窗与报告是两档节流（取舍）**：原生 `MessageBoxW` **整进程只弹一次** —— 第一条弹窗已经把
  「窗口没显示 + 报告在哪」说清楚了，连弹只会让用户以为程序卡死；报告文件与 stderr 结构化行
  **按原因各留一份**（`body-action:Switch(Main)` 与 `startup-watchdog` 各一份文件、各一行）。
  代价：若第一条弹窗被用户当成无关窗口关掉、之后才出现更要紧的原因，第二个原因只会落在
  stderr 与报告文件里，不会再弹。改这个取舍只需改 `AlertThrottle` 的两个 claim。
  **实测**：T3 的 Run A 里第一条原因是 `body-action:Switch(Main)`（+2.8s 弹窗），20 秒后的
  `startup-watchdog` 只写了第二份报告，stderr 明说「本进程已弹过一次原生提示，本次不再弹」——
  没有第二只弹窗。第一版文档写的「最坏弹两次」是错的，已删。
- **报告与弹窗都在后台线程**：托盘立刻「退出」时可能来不及写出（这是换取「不阻塞主线程」的
  代价；启动失败场景下进程本来会继续活着）。
- **两个候选都不可写时没有第三个出口**（按 task-1 只要求 temp_dir 回退）；此时只剩 stderr 全文 +
  弹窗。§6 说明这条降级是真的会走到（Run C/D），但也别把「两个候选都不可写」当成常态 —— 见 §6 的两处修正。
- **报告里的「窗口 main: 存在, is_visible() 读取失败」可能轻微误导**（T3 的观察，不是判缺陷）：
  它来自 Tauri 自己的窗口注册表，与原生 EnumWindows 的 `MAIN=ABSENT` 可以同时为真。想知道窗口到底在不在，
  读同一份报告的「原生兜底显示」行（那时会写 ShowWindow 失败的具体原因）。
- **没跑 `scripts/shell_build.py` / `pnpm build` / e2e**：它们在另一个会话正在编辑
  `shell/src/`、`shell/index.html` 的工作树上跑，红了也分不清是谁的；task-1 的完成判据是
  `cargo test` + `shell_cargo_test.py`（两者都编译整个 crate，已绿）。**真构建由 T2 的
  GUI 验收覆盖**，若那边红，先怀疑共享工作树里的并发改动。
- 报告只覆盖 body/窗口这一族失败，没扩到 Core 启动失败（那条已经有 `core_process.rs` 的
  tail 机制）。

## 8. 复现

```powershell
cd shell/src-tauri
cargo test                       # 44 passed; 0 failed
cargo fmt --check                # 只剩历史差异（本片新增 0 处）

cd ../..
uv run --project core --directory core python scripts/shell_cargo_test.py   # CARGO_TEST_OK

# 手工看兜底（把等待缩到可测，报告落到仓库内可写路径）：
#   $env:SORA_DATA_ROOT="<repo>\dist\gui-failure-probe"
#   $env:SORA_SHELL_VISIBILITY_WATCHDOG_MS="3000"
#   然后启动壳；预期：
#     stderr: [shell] gui-failure reason=startup-watchdog report=<...>\logs\gui-failure-startup-watchdog.log
#     盘上：  该路径存在，含失败错误原文 / data_root / core 状态 / 逐窗口读回
#     屏幕：  一个 #32770 对话框（标题「早空 Sora 启动异常」）
```

**工具坑（记一笔）**：`shell/src-tauri/src/lib.rs` 里有 **1 个字面 NUL 字节**（偏移 20465，
`spawn_session_watch` 里 `"SoraVaultWatch\0"` 的窗口类名）。DSH 的 `edit`/`write` 工具据此把
整个文件判成 **binary 并拒绝编辑**（`cannot edit ...: binary file`）。本片是在 Node 里做
**锚定替换**改的（每次断言锚点唯一命中、NUL 计数 1→1 不变、行尾保持 LF），改完再用 `read` 与
`git diff` 双向核对。后续会话改这个文件会遇到同一堵墙。
