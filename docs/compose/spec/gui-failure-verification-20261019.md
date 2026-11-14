# T3 独立验证：AFTER 读数与回归门（gui-failure-not-silent）

- 任务：team task-3（独立验证者 gui-verifier 执行；不采信实现者自述）
- 日期：2026-10-19（本地 Asia/Shanghai）
- 仓库：C:\Users\饶策\Desktop\me\ai计划_new，分支 refactor/arch-alignment，HEAD 887c4dae0b5c17e553e144ca63f2aaae26a71348
- 被验对象（冻结修订）：shell/src-tauri/src/lib.rs SHA-256 = ED53AD0683624E0AD9D413BF0DAD22B41B5E3FFDD848D7F5CF41732DD9C89CA1
- 对照基线：docs/compose/spec/gui-failure-baseline-20261019.md（T2，BEFORE）
- 原始读数文件全部在仓库外：%TEMP%\gui-verify-20261019\（见 §9）；仓库内只写了本文件与 T2 基线文档。

## 0. 判定摘要

| # | 判据（lead 口径） | 判定 | 关键读数 |
|---|---|---|---|
| 1 | stderr 出现结构化失败行（含真实报告路径 / 或不写磁盘时说实话） | PASS | 5 次启动都出现 [shell] gui-failure reason=... report=<绝对路径>；不可写时 report=(未写出：候选目录都不可写) 且随后打全文 |
| 2 | 报告文件真的写入，内容含真实错误原文与各项读数（非模板占位） | PASS | 4 个场景共 6 份报告写出（1717/1667/1726/1676/1694/1644 B），含错误原文、data_root、core 状态、逐窗口读回、兜底结果 |
| 3 | 告警对话框 class=#32770 存在 | PASS | 5 次运行 5 次抓到可见 #32770（标题「早空 Sora 启动异常」，rect 623,309-1096,664） |
| 4 | cargo test 原文 + core/scripts/shell_cargo_test.py 原文 | PASS | 43 passed / 0 failed；CARGO_TEST_OK（43 passed, 2 empty target(s)） |
| 4b | 同一 harness 重跑 S2，期望 SilentFailure | PASS | 旧修订 S2=Healthy（假阴性复现），冻结修订 S2=SilentFailure（FIX-CONFIRMED，6/6） |
| 5 | 变异自检（改坏→转红→还原→零残留） | PASS | 改回 epoch>0 判据 → 39 passed / 4 failed（exit 101）；还原后 43 passed，sha256/NUL/LF/git-diff 四项与变异前完全一致 |
| 6 | shell/ pnpm build 通过 | PASS | vue-tsc + vite：PNPM_BUILD_EXIT=0，built in 1.12s |
| 7 | git status 越界核对 | PASS（有限口径，见 §7） | T1 自己的改动只在 lib.rs + 它的文档；我自己的改动只在本文件、T2 文档、gitignored 的 dist/ 与仓库外目录 |
| 8 | 诚实边界 | 见 §8 | 弹窗是否被人看见、根因、无沙箱环境、冻结产物均未验证 |

**一句话**：修复把「启动静默失败」变成了「stderr 结构化行 + 写出的报告 + 可见原生对话框」，同时**没有**假装主窗修好（稳态仍是 MAIN=ABSENT，报告如实写「ShowWindow 失败: the underlying handle is not available」）；我在验证过程中用它自己的判据做了变异，4 条测试当场转红。

## 1. 冻结修订绑定（哈希在验证结束时复测）

| 项 | 冻结时 | 验证结束时 |
|---|---|---|
| lib.rs SHA-256 | ED53AD0683624E0AD9D413BF0DAD22B41B5E3FFDD848D7F5CF41732DD9C89CA1 | **同为 ED53AD0683624E0AD9D413BF0DAD22B41B5E3FFDD848D7F5CF41732DD9C89CA1** |
| lib.rs NUL / CRLF / LF / bytes | 1 / 0 / 2166 / 88040 | 1 / 0 / 2166 / 88040 |
| lib.rs git diff SHA-256 | 355B7F3D4AE372B0AFAFECFEA3229007286369685FBF714A6657D78F82CAFFED | 同值（见 §4 还原四证） |
| debug exe SHA-256 | 03B45240A4F366912A32957CE1B5E9CB63D74BA092AF717E4EB1603480003A2A（我本地 cargo build，03:21:22） | 同值 |
| BEFORE 对照 exe | D9DFBE1F0436E1B43856F6EDB123CE7BA8F7A0CDCF97929321F76227EFEDE7BE（T2 用的那个，build 于 02:38:23） | — |

说明两点：

1. lib.rs 的 mtime 从 03:12:09 变成 03:20:42，是**我在 §4 做变异→还原时把同样的字节重写了一遍**，SHA-256 前后一致，所以哈希绑定完好。
2. 5 次 AFTER 启动的运行尾部都打印 LIBRS_SHA256_AT_END=ED53AD06…，即整个测量期间 lib.rs 没有再被任何人改动。
3. 我重建的 debug 产物确实包含新代码（在 exe 里直接搜到字符串）：SORA_SHELL_VISIBILITY_WATCHDOG_MS、gui-failure reason=、早空 Sora 启动异常、候选目录都不可写、原生兜底显示失败、过了等待时限仍然没有任何窗口拿到过可见 owner —— 全部 present=true。

## 2. 独立 harness：先把反例固定住，再验修复

仓库外、**不改任何产品代码**的 harness：%TEMP%\gui-verify-20261019\epoch-harness-fixed\main.rs（旧修订版在 epoch-harness\main.rs）。
它从 lib.rs 做**字节级抽取**（不是重打一遍逻辑），再用 rustc 独立编译（无第三方依赖）：

| 抽取物 | 内容 | 哈希 |
|---|---|---|
| sliceA | BodySurface / BodySurfaceState + Default / BodyAction / trait BodyWindows / impl BodySurfaceState（apply + switch） | raw sha256 = FE8CCB72C85882778242AD3D5D6C0859AB95A6C34712C1C60B8854BFDC856524（5417 字符） |
| sliceB | publishes_visible_owner + WatchdogVerdict + watchdog_verdict | sha256 = 42CC9D0EAB36D5D5964CC717A7987F95E4D2A49E5D5FBFF78CBF28089A986F28（零改动） |
| 生成的 main.rs | 上述两片 + 我写的 Fake 与断言 | sha256 = ED723605909E9F9B415A03DC319AD67058AB43ED6B77FE077404A88858BAA671 |

sliceA 唯一改动是去掉 serde 派生/属性（脱离 crate 无法编译），已断言改后不含 serde 字样；sliceB 零改动。

### 2.1 旧修订（321B5CC9）——反例复现

~~~
[S3  T2 shape: show fails AND rollback fails]      primary=Hidden epoch=0 verdict=SilentFailure
[S3b show fails, rollback ok]                      epoch=0 verdict=SilentFailure
[S2  AlwaysOnTop(false) 成功 → Switch(Main) 失败]   epoch=1 successful_shows=0 → verdict=Healthy
    DEFECT-CONFIRMED: watchdog says Healthy with no owner ever published
[S1  float+ct 在用、Switch(Main) 失败]              epoch 7 -> 8（失败动作也推进 epoch）
~~~

结论（当时已发 lead）：判据不成立；但纯启动形状（S3/S3b）仍被抓到，假阴性需要「先有一个成功的 flag-only 动作」这个更窄的前置。

### 2.2 冻结修订（ED53AD06）——同一 harness、同一场景

~~~
[S3  T2 shape: show fails AND rollback fails]
    err=true primary=Hidden epoch=0 granted=false successful_shows=0 verdict=SilentFailure   OK
[S3b startup Switch(Main) fails, rollback ok]
    err=true primary=Hidden epoch=0 granted=false successful_shows=0 verdict=SilentFailure   OK
[S2  AlwaysOnTop(false) 成功 → Switch(Main) 失败]
    step1 err=false primary=Hidden epoch=1 granted=false successful_shows=0
    step2 err=true  primary=Hidden epoch=1 granted=false successful_shows=0 verdict=SilentFailure   OK
[S2b 全新状态 + 只做 AlwaysOnTop(false)]
    err=false epoch=1 granted=false verdict=SilentFailure                                     OK
[S4  正对照：显示主窗成功 → 用户自己隐藏]
    primary after show=Main after hide=Hidden granted=true verdict=Healthy                    OK
[S1  float+ct 在用、Switch(Main) 的 show 失败、回滚把 Float 恢复成 owner]
    err=true primary=Float epoch 7->8 granted=false successful_shows=1 verdict=Healthy         OK
---- harness failures: 0 ----
~~~

读法：granted 现在只由「本次 apply 的结果是 Ok 且 primary != Hidden」累加；flag-only 的成功动作不再算「发布过 owner」（S2/S2b）；而失败动作后如果回滚把原 owner 恢复回来，Healthy 是**正确**的（S1：Float 仍可见），不是漏报。

复现：rustc --edition 2021 -O main.rs -o harness.exe ; .\harness.exe

## 3. cargo test 与仓库门禁（原文）

~~~
cd shell/src-tauri ; cargo test
    Finished [test] profile [unoptimized + debuginfo] target(s) in 0.47s
running 43 tests
test result: ok. 43 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.28s
test result: ok. 0 passed; 0 failed; ... (x2 empty targets)
CARGO_TEST_EXIT=0

uv run --project core --directory core python scripts/shell_cargo_test.py
cargo test: 43 passed, 2 empty target(s)
CARGO_TEST_OK
GATE_EXIT=0
~~~

基线对照：改动前 29 passed（T1 文档口径），T1 第一版 40 passed，本冻结修订 **43 passed**（新增 4 条正是 §4 被变异杀掉的 4 条）。
既有断言未被动过：body_tests 的 failed_transfer_still_publishes_a_successful_click_through_reset 仍在 1698 行，函数体逐行未改（仍断言失败动作后 epoch+1）——修复改的是判据，不是把旧断言删掉。

## 4. 变异自检：改坏 → 转红 → 还原 → 零残留

变异（单处、锚点唯一命中，Node 锚定替换，绕开 DSH 对含 NUL 字节文件的 binary 拒绝）：

- 把 shell/src-tauri/src/lib.rs 里的
  if granted || state.primary != BodySurface::Hidden {
  改回**旧判据**
  if state.epoch > 0 || state.primary != BodySurface::Hidden {

读数：

~~~
MUTATED sha256 = F74C3C43B58039289B37016466FE8B48C5EAA5D2A7BA03595E9DAA62C4DDDCA8
MUTATED 文件 NUL 计数 = 1（与冻结一致）
cargo test  ->  test result: FAILED. 39 passed; 4 failed; 0 ignored; ...  MUTATED_CARGO_EXIT=101
失败的都是这 4 条：
  gui_failure_tests::the_watchdog_alerts_only_when_no_visible_owner_was_ever_published
  gui_failure_tests::a_failed_apply_publishes_no_visible_owner_even_though_it_bumps_the_epoch
  gui_failure_tests::the_confirmed_false_negative_shape_now_alerts
  gui_failure_tests::the_epoch_moves_without_any_visible_owner_even_from_a_fresh_start
~~~

还原与零残留四证（还原 = 用变异前读到的原始字节写回）：

~~~
LIBRS_SHA256          = ED53AD0683624E0AD9D413BF0DAD22B41B5E3FFDD848D7F5CF41732DD9C89CA1  （= 冻结值）
NUL=1 CRLF=0 LF=2166 BYTES=88040                                                      （= 冻结值）
git diff -- shell/src-tauri/src/lib.rs 的 SHA-256 = 355B7F3D4AE372B0AFAFECFEA3229007286369685FBF714A6657D78F82CAFFED
                       （= 变异前记录的同一条 diff 的哈希，逐字节相同）
还原后 cargo test  ->  test result: ok. 43 passed; 0 failed; ...  RESTORED_CARGO_EXIT=0
~~~

没有 git add/commit/checkout/restore/stash。变异只做了 1 条（判据取反），没有重跑 T1 文档里那 8 条 —— 见 §8。

## 5. 真启动 AFTER：与 T2 同口径

方法（与 T2 完全一致，便于逐项对照）：

- 环境：LOCALAPPDATA = <repo>\output\appdata，SORA_CORE_CMD = <repo>\core\.venv\Scripts\python.exe -m sora；直接起 shell/src-tauri/target/debug/sora-shell.exe；stdout/stderr 重定向到仓库外文件。
- 探针：%TEMP%\gui-verify-20261019\t3-probe.ps1，每 500ms 用 EnumWindows 对 shell pid 的全量顶层窗口快照，按 class 计数并区分三态：
  MAIN=VISIBLE（存在 class='Tauri Window' 且 IsWindowVisible=True）/ HIDDEN（该类窗口存在但不可见）/ ABSENT（该类窗口根本不在枚举结果里 —— 同一次快照里 vis=hid 的隐藏窗口仍会被列出，所以 ABSENT ≠ HIDDEN）；
  同时统计 #32770（MessageBox 对话框类）、tray_icon_app、ConsoleWindowClass 的 exists/visible，以及 wv 子进程数、stderr 增量、写出的文件、stderr 里的真实路径。

### 5.1 Run A：默认配置（不设 SORA_DATA_ROOT，看门狗默认 20000），观察 30s

~~~
T=843ms   tauriWin_exists=0 visible=0 dlg32770=0 console=1 errBytes=0    MAIN=ABSENT
T=2199ms  tauriWin_exists=1 visible=0 dlg32770=0 console=1 errBytes=1039 MAIN=HIDDEN
T=2850ms  tauriWin_exists=0 visible=0 dlg32770=1 console=1 errBytes=1483 MAIN=ABSENT
  DLG: #32770|3412362|vis|623,309,1096,664|早空 Sora 启动异常
T=23981ms dlg32770=1 errBytes=1752（第二份报告在 +20.0s 出现）
终态 T=30535ms：STEADY_STATE_MAIN_WINDOW=ABSENT
stderr 里属于壳的行：
  [shell] body action failed: runtime error: failed to receive message from webview; rollback failed: ...; body lease revoked
  [shell] gui-failure reason=body-action:Switch(Main) report=...output\appdata\Sora\logs\gui-failure-body-action-switch-main.log
  [shell] 原生兜底显示失败: the underlying handle is not available
  [shell] gui-failure reason=startup-watchdog report=...output\appdata\Sora\logs\gui-failure-startup-watchdog.log
  [shell] gui-failure 本进程已弹过一次原生提示，本次不再弹（只留报告与上面这行）
写出：output\appdata\Sora\logs\gui-failure-body-action-switch-main.log（1717 B，03:22:52.789）
      output\appdata\Sora\logs\gui-failure-startup-watchdog.log（1667 B，03:23:12.790 = +20.001s）
~~~

### 5.2 Run B：SORA_DATA_ROOT=<repo>\dist\gui-failure-probe + SORA_SHELL_VISIBILITY_WATCHDOG_MS=3000，观察 15s

~~~
SET_WATCHDOG_ENV: SORA_SHELL_VISIBILITY_WATCHDOG_MS=3000
SET_SORA_DATA_ROOT: C:\Users\饶策\Desktop\me\ai计划_new\dist\gui-failure-probe
T=687ms  MAIN=ABSENT ; T=2026ms tauriWin_exists=1 visible=0 wv_children=1 MAIN=HIDDEN
T=2676ms dlg32770=1 MAIN=ABSENT   DLG: #32770|3608970|vis|623,309,1096,664|早空 Sora 启动异常
T=5232ms errBytes=1516（startup-watchdog 报告 = +3.0s）
stderr: ... report=C:\Users\...\dist\gui-failure-probe\logs\gui-failure-body-action-switch-main.log
        ... report=C:\Users\...\dist\gui-failure-probe\logs\gui-failure-startup-watchdog.log
写出：dist\gui-failure-probe\logs\ 下两份（1726 B / 1676 B）
终态：STEADY_STATE_MAIN_WINDOW=ABSENT
~~~

SORA_DATA_ROOT 的优先级高于 LOCALAPPDATA：报告确实落在 SORA_DATA_ROOT\logs 而不是 LOCALAPPDATA\Sora\logs。

### 5.3 Run C / D：降级路径（候选目录都不可写）

- Run C：SORA_DATA_ROOT 指向一个**普通文件**（dist\gf-blocked），TEMP 仍是真实 %TEMP%。
- Run D：在 C 基础上再把 TEMP/TMP 指到 dist\gf-blocked2\sub（dist\gf-blocked2 是文件）。

两次都得到同一形状：

~~~
[shell] gui-failure reason=body-action:Switch(Main) report=(未写出：候选目录都不可写)
   <紧接着是报告全文，含【现场事实】data_root: ...\dist\gf-blocked2 / core 状态 / 逐窗口读回 / 建议>
[shell] gui-failure reason=startup-watchdog report=(未写出：候选目录都不可写)
   <报告全文>
dlg32770=1（对话框仍然弹了，它不依赖报告写出）
STEADY_STATE_MAIN_WINDOW=ABSENT；TEMP 与 data_root 下都没有 gui-failure-*.log
~~~

即：写不进去时它**说写不进去**并把全文打到 stderr，没有假装写了。

### 5.4 Run E：让 TEMP 指到可写目录，验证回退顺序真的会回退

- SORA_DATA_ROOT = dist\gf-blocked（不可写）＋ TEMP/TMP = dist\gf-temp（可写）。

~~~
[shell] gui-failure reason=body-action:Switch(Main) report=...\dist\gf-temp\gui-failure-body-action-switch-main.log
[shell] gui-failure reason=startup-watchdog  report=...\dist\gf-temp\gui-failure-startup-watchdog.log
写出：dist\gf-temp\gui-failure-body-action-switch-main.log（1694 B，03:25:16.389）
      dist\gf-temp\gui-failure-startup-watchdog.log（1644 B，03:25:18.891 = +2.5s）
~~~

所以「data_root 不可写 → 回退 temp_dir」这条路是真的会走通的；§5.3 里 C 没落到真实 %TEMP%，原因是**壳进程对真实 %TEMP% 的写入被拒**（见 §5.6 修正 2）。

### 5.5 报告内容（非占位，逐字段）

以 Run B 的 startup-watchdog 报告原文（节选，全文 1676 B）：

~~~
早空 Sora：桌面窗口没能显示（启动失败，已生成这份报告）
时间: 2026-10-18 19:23:38 UTC            <- 本地 03:23:38 +08:00，UTC 换算正确
触发原因: startup-watchdog
【结论】过了等待时限仍然没有任何窗口拿到过可见 owner（primary=hidden, epoch=0）：前端（WebView2）很可能从未启动成功，或者窗口起来过又立刻被销毁/关闭。
【失败错误原文】runtime error: failed to receive message from webview; rollback failed: runtime error: failed to receive message from webview; body lease revoked
【现场事实】
data_root: C:\Users\饶策\Desktop\me\ai计划_new\dist\gui-failure-probe
core 目录: \\?\C:\Users\饶策\Desktop\me\ai计划_new\core
SORA_CORE_CMD: C:\Users\饶策\Desktop\me\ai计划_new\core\.venv\Scripts\python.exe -m sora
core 状态: phase=Ready 监听=127.0.0.1:62916 错误=无
body 状态: primary=Hidden epoch=0 click_through=false always_on_top=true
窗口 main: 存在, is_visible() 读取失败
窗口 float: 存在, is_visible() 读取失败
原生兜底显示: 尝试 ShowWindow 失败: the underlying handle is not available
【建议】1. 报告全文就在 <路径>（本文件自己）... 2. 终端里 [shell]/[core] ... 3. 若任务管理器里 msedgewebview2.exe 一个都没有 ...
~~~

run A 的 body-action 报告同形，区别是「原生兜底显示: 未尝试（本次失败发生在 body 命令路径；启动看门狗会在等待时限后接管）」。

### 5.6 与 T2（BEFORE）逐项对照，以及对 T1 文档两处说法的修正

| 项 | BEFORE（T2） | AFTER（本文件） |
|---|---|---|
| 稳态主窗（class='Tauri Window'） | ABSENT（先可见 0.7-2s 后被销毁） | **仍然 ABSENT**（没有假绿；Run A/B 均如此） |
| 本应用 msedgewebview2 子进程 | 稳态 0（最多 <1s） | 稳态 0；Run B 在 T=2026ms 曾抓到 1 个 |
| 壳自己的 stderr | 只有 1 行 body lease revoked | 4~5 行：失败原文 + 结构化 gui-failure 行（含真实路径）+ 原生兜底结果 + 节流说明 |
| 报告文件 | 0 个（logs 目录零写入，TEMP 0 个） | **6 份写出**（data_root / SORA_DATA_ROOT / TEMP 三处各验到）；不可写时 stderr 打全文 |
| 对话框 #32770 | 0 个 | **1 个，可见，标题「早空 Sora 启动异常」** |
| 终态到达 | ~2.8-6.3s，之后 24-51s 无变化 | Run A：body 报告 +2.8s、watchdog 报告 +20.0s；Run B/E：+3.0s/+2.5s（缩短后） |

对 T1 文档 §6 的两处**修正（我的读数优先）**：

1. T1 文档说「SORA_DATA_ROOT 不设时两个候选都写不进去 → 报告不会写出」。**在 T2 那套启动环境里不成立**：LOCALAPPDATA 被指向仓库内（run-app-sandbox-safe.ps1 的做法）后，data_root=<repo>\output\appdata\Sora 是可写的，Run A **不设** SORA_DATA_ROOT 也照样写出两份报告。T1 的 §6 结论只对「LOCALAPPDATA 指向真实（被拒的）位置」成立。
2. 真实 %TEMP% 对**壳进程**确实写不进去：Run C 里 data_root 候选不可写、TEMP 指向真实 %TEMP%，结果两份报告都报「未写出」；把 TEMP 换成仓库内可写目录（Run E）就写出了。注意这与「pwsh 自己往 %TEMP% 写文件」不矛盾 —— 我的探针能在 %TEMP% 写重定向日志，壳不能，所以这是**按进程**的写入拒绝（机制我没有独立定位，只报读数）。

## 6. 超时环境变量的读数（默认 vs 缩短）

| 场景 | SORA_SHELL_VISIBILITY_WATCHDOG_MS | startup-watchdog 报告写出时刻（相对） |
|---|---|---|
| Run A 默认 | 未设（默认 20000） | +20.001s（03:22:52.789 → 03:23:12.790） |
| Run B | 3000 | +3.0s |
| Run E | 2500 | +2.5s（03:25:16.389 → 03:25:18.891） |
| Run A/B/C/D/E 的关闭值 | 未测 0 | 未验证（见 §8） |

缩短后**行为形状完全一致**（同样两份报告、同样结构化行、同样一份对话框），差别只有等待时长；默认值下「body 命令路径的失败」会在 2.8s 就先出报告，不必等 20s，这一点 BEFORE/AFTER 都一样。

## 7. 回归：pnpm build 与 git status 越界核对

pnpm build（shell/）：

~~~
dist/assets/... ;  ✓ built in 1.12s
PNPM_BUILD_EXIT=0
~~~

git status 越界核对（**有限口径，如实说明**）：这个工作树是**多会话共享**的，我进场时就已经有别人的改动。两次快照对比：

| 快照 | 被修改的跟踪文件 |
|---|---|
| T2 进场（02:49） | core/src/sora/app.py、application/shared_project.py、ipc/server.py、presence/agenda.py；shell/e2e/appearance.e2e.mjs、float.html、index.html、src/App.vue、src/avatar/cubismRenderer.ts、src/components/{AvatarStage,ChatPane,InitiativesPanel,PresenceScene,ProviderConfig,RecentActivityCard}.vue、src/composables/useCompanion.ts、vite.config.ts；tests/test_sealed_boot_preflight.py |
| T3 结束（03:2x） | 上面那些（test_sealed_boot_preflight.py 已被别人还原）＋ core/src/sora/ipc/handlers/continuity.py(03:04)、tests/test_core_context_contract.py(03:01)、tests/test_life_loop.py(03:19)、**shell/src-tauri/src/lib.rs（T1）** |

可证的部分：

- **T1 的改动只在它声明的两个文件**：lib.rs 的 diff 只有 1 个文件、1111 insertions / 15 deletions，未跟踪文档 docs/compose/spec/gui-failure-not-silent-20261019.md。
- **shell/src/（Vue/TS）全部零改动于 T1 窗口**：所有 shell/src/* 与 shell/*.html 的 mtime 都 ≤ 01:32:35，而 T1 从 02:58 才开始写；T1 也没有碰 core/。
- **我（验证者）写过的仓库内文件**：docs/compose/spec/gui-failure-baseline-20261019.md、本文件；另外在 **gitignored 的 dist/** 下留了测量产物（gf-temp\、gui-failure-probe\、gf-blocked、gf-blocked2 两个占位文件），原始日志与探针在仓库外 %TEMP%\gui-verify-20261019\。
- 我**不能**声称「整棵树只有 T1 那两个文件变了」——core/ 与 tests/ 在 03:00-03:19 之间仍有别的会话在写（同时有 2 个 pytest.exe 进程在跑），这不是我的读数范围。

## 8. 未通过 / 未验证 / 诚实边界

1. **弹窗是否真的被人看见：未验证**。我只证明 #32770 存在且 IsWindowVisible=True（窗口标志位），没有交互式桌面采集、没有截图、没有人去点它。它在报告线程上弹，会一直留着直到有人关掉。
2. **根因未确证**：我只观测到「webview 通道不可用 → Switch(Main) 失败 → 主窗被销毁」，没有证明 WebView2 为什么死（沙箱/权限只是 T1/T2 的推测方向）。
3. **无沙箱环境未跑**，冻结产物（core/dist/sora-core）未跑，pnpm tauri dev 真实路径未跑（T2/T3 都按任务要求绕开它以便重定向 stdout/stderr）。
4. **「两个候选都不可写」的降级只在一个自造形状上验过**（SORA_DATA_ROOT 指向文件 + TEMP 指到不可写路径），我没有独立制造「真实 %TEMP% 被拒」的机制，只能报 Run C 的现象。
5. **报告里「窗口 main: 存在, is_visible() 读取失败」与我的 EnumWindows 读数（Tauri Window 类 ABSENT）不一致**：前者来自 Tauri 自己的窗口注册表，后者是原生顶层窗口。同一时刻两者可以同时为真；但用户读到「存在」可能被轻微误导。这是观察，不是判缺陷。
6. **对话框节流是「每进程一次」，不是 T1 文档写的「最坏两次」**：Run A 在 20s 后第二条原因（startup-watchdog）只写了报告，没有第二只弹窗，stderr 明说「本进程已弹过一次原生提示，本次不再弹」。以读数为准。
7. **变异只做了 1 条**（判据取反）；T1 文档的 8 条变异（M1-M8）我没有逐条重跑。
8. **0 值关闭看门狗（SORA_SHELL_VISIBILITY_WATCHDOG_MS=0）未做真启动验证**，只有单测覆盖。
9. **我没有跑 e2e 与其他 pytest**（仓库里同时有别的会话在跑 pytest，红了分不清是谁的）；pnpm build 是我在共享工作树上跑的，绿了。
10. **时序与数量有运行间方差**（BEFORE 终态 2.8s vs 6.3s；本文件 Run A/B/C/D/E 的 errBytes 与抓取时刻也各不相同），所以 §5 的数字按单次运行读，不要当成稳定常数。

## 9. 复现命令与原始文件清单

~~~
# harness（两个版本）
cd %TEMP%\gui-verify-20261019\epoch-harness-fixed
rustc --edition 2021 -O main.rs -o harness.exe ; .\harness.exe        # 冻结修订，期望 6/6 OK，退出码 0
cd %TEMP%\gui-verify-20261019\epoch-harness
.\harness.exe                                                        # 旧修订，S2 复现假阴性，退出码 1

# 门禁
cd <repo>\shell\src-tauri ; cargo test                               # 43 passed; 0 failed
cd <repo> ; uv run --project core --directory core python scripts/shell_cargo_test.py   # CARGO_TEST_OK

# AFTER 真启动（探针）
& %TEMP%\gui-verify-20261019\t3-probe.ps1 -Tag after-default -ObserveSeconds 30
& %TEMP%\gui-verify-20261019\t3-probe.ps1 -Tag after-dataroot -ObserveSeconds 15 -DataRootPath "<repo>\dist\gui-failure-probe" -WatchdogEnv SORA_SHELL_VISIBILITY_WATCHDOG_MS -WatchdogSeconds 3000
& %TEMP%\gui-verify-20261019\t3-probe.ps1 -Tag after-tempfallback -ObserveSeconds 12 -DataRootPath "<repo>\dist\gf-blocked" -WatchdogEnv SORA_SHELL_VISIBILITY_WATCHDOG_MS -WatchdogSeconds 2500
& %TEMP%\gui-verify-20261019\t3-probe.ps1 -Tag after-noland -ObserveSeconds 12 -DataRootPath "<repo>\dist\gf-blocked2" -TempDir "<repo>\dist\gf-blocked2\sub" -WatchdogEnv SORA_SHELL_VISIBILITY_WATCHDOG_MS -WatchdogSeconds 2500
& %TEMP%\gui-verify-20261019\t3-probe.ps1 -Tag after-temp-writable -ObserveSeconds 12 -DataRootPath "<repo>\dist\gf-blocked" -TempDir "<repo>\dist\gf-temp" -WatchdogEnv SORA_SHELL_VISIBILITY_WATCHDOG_MS -WatchdogSeconds 2500

# pnpm build
cd <repo>\shell ; pnpm build                                          # exit 0, built in 1.12s
~~~

仓库外原始文件（%TEMP%\gui-verify-20261019\）：t2-probe.ps1 / t2b-winprobe.ps1 / t2c-timeline.ps1（T2 用的）、t3-probe.ps1、epoch-harness\、epoch-harness-fixed\、t3-cargo-test-green.log、t3-shell-cargo-gate.log、t3-cargo-test-mutated.log、t3-cargo-test-restored.log、t3-pnpm-build.log、raw-after-*.txt、t3-report-*.log、lib.rs.frozen-ED53AD06.bak（变异前的原始字节备份）。

仓库内证据：<repo>\output\appdata\Sora\logs\gui-failure-*.log（Run A）、<repo>\dist\gui-failure-probe\logs\gui-failure-*.log（Run B）、<repo>\dist\gf-temp\gui-failure-*.log（Run E）；均在 .gitignore 覆盖范围内（output/、dist/）。

---

# T5 追加节：T4 之后的定向复验（2026-10-19，gui-verifier）

背景：T4 修「报告【结论】仍按 epoch 判据，与新看门狗判据不一致」。T4 再次改了 lib.rs，**T3 的哈希绑定按纪律作废**，本节是对新冻结修订的定向复验（范围小于 T3）。T4 的改动本身见 docs/compose/spec/gui-failure-not-silent-20261019.md。

## 10.1 新冻结修订绑定（复验结束时同值）

| 项 | 值 |
|---|---|
| lib.rs SHA-256 | 72F6BA94C8AEC6807E308299926FA75D2238BEFCCA3822527CAE4CABB57F3592 |
| lib.rs NUL / CRLF / LF / bytes | 1 / 0 / 2239 / 91637 |
| lib.rs git diff（vs HEAD）SHA-256 | A7CC7089AF95B1299D306F52CB58C5DEDE217B8C2CE1147FC1061231D8F6C751 |
| 我重建的 debug exe SHA-256 | 600E95BE89152C303705F3158E408A10CF79B8E196A24A40DB9359A2B5B57E9C（03:33:52） |
| 结束复测 | 探针尾部 LIBRS_SHA256_AT_END = 72F6BA94…（同值）；我用 Node 独立复测 lib.rs 也是 72F6BA94… / NUL=1 / LF=2239 |

对照：T3 冻结修订是 ED53AD06…（本机备份 %TEMP%\gui-verify-20261019\lib.rs.frozen-ED53AD06.bak 仍保留，本节新旧对照就用它）。

## 10.2 cargo test 与仓库门禁（原文）

~~~
cd shell/src-tauri ; cargo test
    Finished [test] profile [unoptimized + debuginfo] target(s) in 0.65s
test result: ok. 44 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.31s
test result: ok. 0 passed; 0 failed; ... (x2 empty targets)
CARGO_TEST_EXIT=0

uv run --project core --directory core python scripts/shell_cargo_test.py
cargo test: 44 passed, 2 empty target(s)
CARGO_TEST_OK
GATE_EXIT=0
~~~

比 T3 的 43 多 1 条，正是 T4 新增的直测 render 用例 the_report_conclusion_uses_the_same_criterion_as_the_watchdog。

## 10.3 定向判据检查：新 vs 旧，同一组输入

harness：%TEMP%\gui-verify-20261019\report-conclusion-harness-t5\main.rs（main.rs sha256=C6C8801D63646CB406C4FA92C0C3417EC01D21F5F8C4B987F6D862A26EE228E0；harness.exe sha256=EEFE8E5F90950BB99BB0CCE2260A45FDEC45B5DB7427941F4CA03F504D27DADB）。
同一次 rustc 编译里放两个模块：mod new（从 **T4 冻结修订**字节级抽取）+ mod old（从 **T3 冻结修订的备份**字节级抽取），无第三方依赖、无 tauri。

输入（T1 证伪过的 S2 形状）：granted=false、epoch=1、primary=Hidden、窗口 main/float 都不存在、error = 真实的 failed to receive message from webview… body lease revoked。

~~~
NEW (T4 冻结修订) 结论: 从进程启动至今没有任何窗口成功发布过可见 owner：前端（WebView2）很可能从未启动成功，或者窗口起来过又立刻被销毁/关闭。
  says_never=true says_has_owner=false
OLD (T3 冻结修订) 同一输入的结论: body 状态机还有 owner：这次失败发生在某次切换/命令上，窗口本身应该还在。
  says_has_owner=true          <- 错句（这是 T4 之前的行为，由旧源码字节级抽取后动态跑出来，不是从 diff 里读出来的）
watchdog_verdict(new::) 在同一输入下告警: true
对照 granted=false, epoch=0, primary=Hidden -> 从来没有那句
对照 granted=true,  epoch=1, primary=Hidden -> 另一句（真的发布过）
对照 granted=false, primary=Main             -> 另一句
---- T4-FIX-CONFIRMED: 新结论走「从来没有」，旧判据在同一输入下走错句 ----
~~~

报告与看门狗现在判据同源、不再互相矛盾；新文案里也不再打印会被证伪的 epoch=0（epoch 只作为【现场事实】里的原始读数出现，那是事实不是判据）。

切片哈希（证明「测的就是那一版」，以及 T4 没顺带改别处）：

| 切片 | T3 冻结（ED53AD06） | T4 冻结（72F6BA94） | 是否相同 |
|---|---|---|---|
| sliceA 状态机（BodySurface/State/apply/switch）raw | FE8CCB72C85882778242AD3D5D6C0859AB95A6C34712C1C60B8854BFDC856524 | 同 | **相同** |
| sliceB 看门狗判据（publishes_visible_owner + WatchdogVerdict + watchdog_verdict） | 42CC9D0EAB36D5D5964CC717A7987F95E4D2A49E5D5FBFF78CBF28089A986F28 | 同 | **相同** |
| sliceW 窗口探测（BODY_WINDOW_LABELS + WindowProbe + render） | F372160C5ACEC7A7AB6466DDBAADC35B2619D0918F34CE0687001ADAD2C5EC11 | 同 | **相同** |
| sliceR 报告渲染（FailureContext + render_failure_report） | BF294596B29E6C4AE5BBF9E5C009C0912A1BF4D57EFFA3C19D8C8EB59E822C39 | 84F22445B2279D03EBFBC60506E86C0A79925DB95D86F1DFB7568567A32F105E | 变化（预期） |

## 10.4 git diff 逐 hunk 范围检查（隔离出 T4 自己的改动）

方法：git diff --no-index 比较 **T3 冻结备份**与 **T4 冻结修订**（原始 diff 存 %TEMP%\gui-verify-20261019\t5-t4-only-diff.txt），这样不会被 T1 的累积 diff 掩盖。共 7 个 hunk：

| hunk | 位置 | 内容 |
|---|---|---|
| 1 | @@ -542,6 +542,10 @@ | struct FailureContext 新增 granted 字段（+4 行，含理由注释） |
| 2 | @@ -559,10 +563,14 @@ | render_failure_report 结论判据改为 !ctx.granted && primary==Hidden；两句文案改写（新句不再带 epoch=0 括号） |
| 3 | @@ -768,9 +776,14 @@ | write_failure_report 从 AppState.body_visible_ever 读 granted（SeqCst），无 AppState 时 false |
| 4 | @@ -783,6 +796,7 @@ | FailureContext 字面量补 granted |
| 5 | @@ -1985,6 +1999,7 @@ | gui_failure_tests 既有上下文补 granted: false |
| 6 | @@ -2047,6 +2062,7 @@ | gui_failure_tests 既有上下文补 granted: false |
| 7 | @@ -2085,11 +2101,68 @@ | 一条既有断言由「body 状态机还有 owner」改为「有可见 owner 或曾经发布过」；新增 the_report_conclusion_uses_the_same_criterion_as_the_watchdog（含旧判据对照 + 与 watchdog_verdict 的一致性 + granted=true 反向对照） |

范围结论：T4 只落在 **FailureContext / 结论渲染 / granted 填充点 / 相关测试**；**状态机、看门狗判据、窗口探测三片字节级未变**（上表哈希相同），节流（AlertThrottle）、探针（probe_windows/WindowProbe 渲染）、兜底显示、报告写出/回退逻辑都不在 T4 的 diff 里。hunk 5/6 是既有测试为编译而补字段，断言未被放宽；hunk 7 的那条断言改写是文案变更的必然伴随，其原意（无错误原文 + 未写出）两条断言都还在。

## 10.5 一次真启动 AFTER（SORA_SHELL_VISIBILITY_WATCHDOG_MS=3000 + SORA_DATA_ROOT=仓库内可写）

~~~
SET_WATCHDOG_ENV: SORA_SHELL_VISIBILITY_WATCHDOG_MS=3000
SET_SORA_DATA_ROOT: <repo>\dist\t5-gui-failure-probe
T=974ms  MAIN=ABSENT
T=3125ms dlg32770=1  MAIN=ABSENT   DLG: #32770|6033786|vis|623,309,1096,664|早空 Sora 启动异常
稳态（T=6427ms 起）STEADY_STATE_MAIN_WINDOW=ABSENT（**没有假绿**）
stderr：[shell] gui-failure reason=body-action:Switch(Main) report=<...>\dist\t5-gui-failure-probe\logs\gui-failure-body-action-switch-main.log
       [shell] gui-failure reason=startup-watchdog report=<...>\dist\t5-gui-failure-probe\logs\gui-failure-startup-watchdog.log
写出：1709 B（03:34:27）/ 1659 B（03:34:30，= +3.0s）
报告【结论】：从进程启动至今没有任何窗口成功发布过可见 owner：…（与看门狗一致）
kill 后：POST_KILL_SHELL_ALIVE=0 / python -m sora 残留 0 / webview2 残留 0
~~~

## 10.6 诚实边界（沿用 T3 口径）

1. **弹窗是否真被人看见：仍未验证**（只证明 #32770 存在且 IsWindowVisible=True，无截图、无人点击）。
2. **根因仍未确证**：只观测到「webview 通道不可用 → Switch(Main) 失败 → 主窗被销毁」。
3. 无沙箱环境、冻结产物（core/dist/sora-core）、pnpm tauri dev 真实路径均未跑。
4. SORA_SHELL_VISIBILITY_WATCHDOG_MS=0（显式关闭）未做真启动，仅单测覆盖。
5. T5 **没有重跑 pnpm build**（T4 没碰前端；T3 里 PNPM_BUILD_EXIT=0 仍然有效），也没有重跑 T1 的 8 条变异矩阵——T5 的定向检查是「新旧修订同输入对照 + 单次真启动」。
6. 沿用 T3 的观察项：报告里「窗口 main: 存在, is_visible() 读取失败」与 EnumWindows 的 ABSENT 不一致（Tauri 注册表 vs 原生 HWND），可能轻微误导用户；未判缺陷。
7. 时间/数量有运行间方差（本次 +3.0s 与默认 +20.0s 是同一机制的不同配置）。
