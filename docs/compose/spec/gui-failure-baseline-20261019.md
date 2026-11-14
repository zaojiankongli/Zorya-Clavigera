# 壳在无 webview 环境下的启动失败：BEFORE 原始读数（T2 基线）

- 任务：team task-2（独立验证者 gui-verifier 执行）
- 日期：2026-10-19（本机本地时间，Asia/Shanghai）
- 仓库：C:\Users\饶策\Desktop\me\ai计划_new，分支 refactor/arch-alignment，HEAD 887c4dae0b5c17e553e144ca63f2aaae26a71348
- 结论一句话：**修复前，壳在约 2.8–6.3 s 内进入「无任何可见 GUI 主窗、进程仍活着、用户看不到任何可读错误、磁盘上没有任何报告文件」的终态；stderr 上只有一行术语化的 [shell] body action failed … body lease revoked。Core 本身启动成功并对外服务，问题不在 Core。**

> 本文件只记录我（验证者）自己跑出来的原始读数。所有原始日志落在**仓库外**：%TEMP%\gui-verify-20261019\（即 C:\Users\饶策\AppData\Local\Temp\gui-verify-20261019\）。

## 0. 测量时的仓库状态（证明这是「修复前」）

测量期间 T1（实现）尚未动工，我当场复核过：

| 项 | 值 |
|---|---|
| shell/src-tauri/src/lib.rs SHA-256 | 373CADFB78FF2D492B6B9F39ECA5AA6DA09E2FDF7EA3BAD67196BE2B2B32452E |
| lib.rs mtime | 2026-10-11T21:32:00.9893378+08:00 |
| lib.rs 中 T1 标记（watchdog / ShowWindow / MessageBoxW / SetForegroundWindow / failure_report） | 全部 0 命中 |
| shell/src-tauri/target/debug/sora-shell.exe SHA-256 | D9DFBE1F0436E1B43856F6EDB123CE7BA8F7A0CDCF97929321F76227EFEDE7BE |
| 该 exe mtime | 2026-10-19T02:38:23.1105684+08:00 |
| 启动前 sora-shell 进程数 | 0（没有别的实例在跑，读数干净） |
| 测量结束时 lib.rs / exe 哈希 | 与上表完全一致（见 §7） |

命令：

~~~
Select-String -Path <repo>\shell\src-tauri\src\lib.rs -Pattern 'watchdog','ShowWindow','MessageBoxW','SetForegroundWindow','failure_report' -SimpleMatch
Get-FileHash <repo>\shell\src-tauri\src\lib.rs -Algorithm SHA256
Get-FileHash <repo>\shell\src-tauri\target\debug\sora-shell.exe -Algorithm SHA256
~~~

另：测量期间**另一个会话正在跑 pytest**（观测到 pytest.exe pid 23252 / 16548），仓库里 core/src/sora/* 有未提交改动。我没有碰它们，也没有删任何临时目录；本组读数按「共享机器上的一次运行」对待。

## 1. 启动方式（与仓库脚本同一套环境，但直接起 exe）

环境变量完全照 run-app-sandbox-safe.ps1 + run-app-current-core.ps1 的口径，只把 pnpm tauri dev 换成直接起已构建的 debug exe（可控、可重定向 stdout/stderr）：

~~~
$env:SORA_CORE_CMD = "<repo>\core\.venv\Scripts\python.exe -m sora"
$env:LOCALAPPDATA  = "<repo>\output\appdata"     # → data_root = <repo>\output\appdata\Sora
Start-Process -FilePath "<repo>\shell\src-tauri\target\debug\sora-shell.exe" -WorkingDirectory "<repo>\shell" -RedirectStandardOutput "$env:TEMP\gui-verify-20261019\t2-stdout-<stamp>.log" -RedirectStandardError "$env:TEMP\gui-verify-20261019\t2-stderr-<stamp>.log" -PassThru
~~~

三次独立启动（run1 / run2 / run3），读数一致。原始日志（均在仓库外）：

| 文件 | 内容 |
|---|---|
| t2-stdout-20261019-024910.log (19 B) | run1 stdout |
| t2-stderr-20261019-024910.log (1331 B, 11 行) | run1 stderr |
| t2-timeline-20261019-024910.log (25271 B, 108 行) | run1 每 1 s 采样时间线 |
| t2b-stderr-20261019-025038.log / t2b-stdout-… | run2 |
| t2c-stderr-20261019-025153.log / t2c-stdout-… | run3 |

探针脚本（仓库外，可重跑）：%TEMP%\gui-verify-20261019\t2-probe.ps1、t2b-winprobe.ps1、t2c-timeline.ps1。

### 1.1 必须先说清楚的测量陷阱：debug exe 是 CONSOLE 子系统

~~~
PE_magic=0x20B subsystem=3 (2=GUI 3=CONSOLE)
~~~

原因：shell/src-tauri/src/main.rs:1 是 #![cfg_attr(not(debug_assertions), windows_subsystem = "windows")] —— **debug 构建保留控制台子系统**。我用 Start-Process 从无控制台的宿主启动它，Windows 就给它新建了一个可见控制台窗口（class ConsoleWindowClass，标题 = exe 完整路径，rect 76,76,1068,593，IsWindowVisible=True）。

因此：

- Get-Process MainWindowHandle / MainWindowTitle 在本次测量里**大部分时间指的是那个控制台窗口，不是 Tauri 主窗**。run1 里它读到 19136532 / "<exe 路径>" 就是它。
- **T3 若用「MainWindowHandle ≠ 0」当「主窗可见」的判据，会假绿**（BEFORE 就已经非 0）。正确判据是枚举顶层窗口里 class = Tauri Window 的窗口存在且 IsWindowVisible=True。建议 lead 把这条写进 T3 验收口径。
- 用户实际用 pnpm tauri dev 时，控制台由已有终端承载，不会有这个额外窗口；该窗口是我启动方式的产物，不是产品缺陷。下面所有「主窗」结论都以 Tauri Window 类为准，控制台窗口单列。

## 2. 五项要求的原始读数

### 2.1 属于本应用的 msedgewebview2.exe 进程数

| 时刻 | 属于本应用（父进程 = shell pid） | 全机 msedgewebview2 总数 |
|---|---|---|
| 启动前 | 0 | 13（SearchHost/Cortana 的 EBWebView + GameViewer 的 EBWebView，--user-data-dir 都不是本应用） |
| run1 T=2281 ms | **1**（唯一一次命中，1 s 级采样，下一秒已消失） | 15 |
| run1 T=3507 ms 起 | 0 | 13 |
| run2 全部 11 个采样点（1.5 s–20 s） | 0 | 13 |
| run3 全部 60 个 200 ms 采样点（0–12 s）+ 20 s/30 s 锚点 | 0 | 13 |

判定「属于本应用」用的是父进程 pid 相等（Win32_Process.ParentProcessId -eq <shell pid>），不是进程名匹配——全机那 13 个与本应用无关。

**修正上一会话的说法**：「属于本应用的 msedgewebview2 进程 0 个」在**稳态**成立；更准确的说法是「WebView2 宿主进程最多只存在不到 1 秒就消失，200 ms 采样（run3）一个都没抓到」。

本应用的 WebView2 用户数据目录也没有被创建：

~~~
EBWebView_DIR=<repo>\output\appdata\app.sora.desktop\EBWebView  exists=False   (启动前)
EBWebView_AFTER exists=False                                                      (kill 之后)
~~~

### 2.2 MainWindowHandle / MainWindowTitle，以及按窗口类枚举的真相

run1（1 s 采样）：

~~~
T=1050ms hwnd=19136532 title='<exe 路径>'          wv_children=0
T=2281ms hwnd=1577468  title='早空 Sora'           wv_children=1   ← 主窗短暂出现
T=3507ms hwnd=19136532 title='<exe 路径>'          wv_children=0   ← 之后一直如此
…（到 T=53628ms 不变）…
~~~

run3（200 ms 采样，用 EnumWindows 按 class 统计 Tauri Window / tray_icon_app / ConsoleWindowClass 的存在与可见性）：

~~~
SHELL_PID=17060  LAUNCH_T=20
T=546ms  top=1 tauriWin=0/vis0 tray=0/vis0 console=1/vis1 err=0    wv=0
T=1667ms top=1 tauriWin=0/vis0 tray=0/vis0 console=1/vis1 err=313  wv=0
T=2057ms top=4 tauriWin=1/vis1 tray=0/vis0 console=1/vis1 err=915  wv=0   ← 主窗可见
T=2465ms top=9 tauriWin=1/vis1 tray=0/vis0 console=1/vis1 err=1151 wv=0
T=2799ms top=9 tauriWin=0/vis0 tray=1/vis0 console=1/vis1 err=1325 wv=0   ← 主窗消失，错误行写出
T=20014ms anchor1 top=9 tauriWin=0/vis0 tray=1/vis0 console=1/vis1
T=30018ms anchor2 top=9 tauriWin=0/vis0 tray=1/vis0 console=1/vis1
~~~

run2 的全量窗口枚举在 T=4109 ms 抓到：

~~~
HWND=16518476 vis=True  class=Tauri Window           rect=127,127,1242,924 title=[早空 Sora]
HWND=397908   vis=True  class=Tao Thread Event Target rect=0,0,15,15
HWND=3346938  vis=True  class=ConsoleWindowClass      rect=76,76,1068,593  title=[<exe 路径>]
（其余 vis=False：FyPY_Status / MSCTFIME UI / FyPY_Hint / FyPY_UI / Chatterfly_TSF_UI / IME）
~~~

T=4801 ms 起，Tauri Window 类的窗口**从 EnumWindows 结果里彻底消失**（注意：同一次 dump 里 vis=False 的隐藏窗口是会被列出来的，所以这不是「隐藏」，而是窗口被销毁/关闭）；只剩 tray_icon_app（vis=False，rect 203,203,1483,868）和可见的控制台窗口。稳态（run3 的 2.8 s–30 s）与之相同：tauriWin=0。

**修正上一会话的说法**：「主窗 visible=False」在**稳态**成立；但主窗不是「从未可见」，而是**先可见约 0.7–2 s（三次运行分别在约 2.1 s、2.3 s、4.1 s 首次可见，最迟约 2.8 s、4.8 s 消失），然后被关闭/隐藏，再也没回来**。用户「屏幕上什么都没有」的体验，最可能形态是「闪一下就没」，但我的测量无法证明用户是否看到了那一闪（见 §5）。

### 2.3 stderr / stdout 原文（三个 run 的 stderr 文件同形：1331 B / 11 行）

stdout（19 B，全程只有这一行）：

~~~
[shell] core ready
~~~

stderr（原始；中文路径的乱码是控制台代码页导致，与产品无关）：

~~~
[core] 2026-10-19 02:51:54,835 INFO sora reply pacing holds=True peek_busy=0.35 dawdle=0.15
[core] 2026-10-19 02:51:54,867 INFO sora starting core providers={'chat': 'configured', 'asr': 'configured', 'tts': 'disabled', 'embedding': 'configured', 'decision': 'disabled', 'vision': 'disabled', 'omni': 'disabled'}
[core] C:\Users\<乱码>\Desktop\me\ai<乱码>_new\core\.venv\Lib\site-packages\uvicorn\protocols\websockets\websockets_impl.py:41: UvicornDeprecationWarning: The websockets implementation is deprecated, and --ws websockets will point at the websockets-sansio implementation in a future release. Use --ws websockets-sansio or --ws auto to switch now.
[core]   warnings.warn(
[core] INFO:     Started server process [18104]
[core] INFO:     Waiting for application startup.
[core] INFO:     Application startup complete.
[core] INFO:     Uvicorn running on http://127.0.0.1:50232 (Press CTRL+C to quit)
[core] 2026-10-19 02:51:55,356 INFO httpx HTTP Request: POST https://api.bot.qq.com/app/getAppAccessToken "HTTP/1.1 200 OK"
[core] 2026-10-19 02:51:55,568 INFO httpx HTTP Request: GET https://api.sgroup.qq.com/gateway "HTTP/1.1 200 OK"
[shell] body action failed: runtime error: failed to receive message from webview; rollback failed: runtime error: failed to receive message from webview; body lease revoked
~~~

读数要点：

- 属于**壳自己**的只有**最后 1 行**，而且是术语（body lease revoked），没有错误码、没有路径、没有「我该看哪里」。
- 没有弹窗：窗口枚举里没有任何 MessageBox/dialog 类窗口。
- 没有 panic、没有 crash dump：%LOCALAPPDATA%\CrashDumps 里最新的是 QQ.exe.12528.dmp（01:33）等旧文件，**没有任何 sora-shell / msedgewebview2 的 dump**。
- 端口与启动都正常：Core 起在 127.0.0.1:50232（run1 58125、run2 61193，随机端口），stdout 也确认 [shell] core ready。

**Core 没有起不来**：数据根可写、迁移通过、uvicorn 起服务，甚至发起了两次到 api.bot.qq.com / api.sgroup.qq.com 的出站请求。所以这组读数里的「壳读到的状态」就是 **Core 正常 + webview 不可用**，不是数据根/端口/vault 造成的。

### 2.4 有没有壳写出的失败报告文件（期望 0）

| 位置 | 读数 |
|---|---|
| <repo>\output\appdata\Sora\logs\ | 启动前 0 个文件；三次 kill 之后仍然 **0 个文件**（目录存在，mtime 仍是 02:14:04，没被写） |
| %TEMP% 顶层、启动后新增文件（排除我自己的探针） | **0** |
| %TEMP% 递归（深度 2）按名字筛 sora/shell/gui/failure/report | 只有别的东西：e2550083-….tmp、DSH 自己的 dsh-workspace-changes-…、另一会话的 sora-test-scratch\…\m.db。**没有壳的失败报告** |
| <repo>\output\appdata\app.sora.desktop\EBWebView | 始终不存在 |

数据根下三次运行期间**唯一**被改动的文件是 Core 的库：data\state.db（1085440 B）+ state.db-shm / -wal，时间戳 = 每次运行时刻。没有任何日志/报告。

### 2.5 从启动到「什么都没出现」的墙钟时间

| 里程碑 | run1 | run2 | run3 |
|---|---|---|---|
| 进程启动 | 0 | 0 | 0 |
| 第一条 [core] 输出（Core 已在起） | ~2.3 s | ~3.5 s | **1.67 s** |
| Tauri Window 首次可见 | 2.28 s | 4.11 s | **2.06 s** |
| Tauri Window 消失（用户视野里什么都没了） | ≤3.5 s | ≤4.8 s | **≤2.80 s** |
| 最后一行 stderr（终态：不再有任何输出） | ~3.5 s | ~6.25 s | **2.80 s** |
| 之后到观测结束仍无变化 | 到 53.8 s | 到 20.2 s | **到 30.0 s** |
| 壳进程是否退出 | 否（活着） | 否 | 否 |

**取整口径**：从启动到「屏幕上没有本应用主窗且不再有任何新输出」的终态 = **约 2.8 s（run3，最快）/ 3.5–6.3 s（run1/run2）**；此后 24–51 s 内状态零变化，壳进程一直活着。

## 3. 杀进程树（我自己起的，记录命令）

每次运行结束都执行：

~~~
taskkill /PID <shell pid> /T /F
~~~

三次的原始结果：

~~~
run1  KILL_CMD=taskkill /PID 4184 /T /F
      SUCCESS: 24304 (child of 4184) / 12388 (child of 4184, 下有 24092、11124) / 4184 已终止
run2  KILL_CMD=taskkill /PID 23912 /T /F
      SUCCESS: 22332 (child of 23912) / 25104 (child of 23912, 下有 20344、19876) / 23912 已终止
run3  KILL_CMD=taskkill /PID 17060 /T /F
      SUCCESS: 16636 (child of 17060) / 21856 (child of 17060, 下有 468、18104) / 17060 已终止
~~~

事后核对（三次全部）：

~~~
POST_KILL_SHELL_ALIVE=0
POST_KILL_CORE_PY_LEFT=0        # 没有残留的 python -m sora
WEBVIEW_LEFT_OF_PID=0           # 没有残留的本应用 webview2
~~~

T2 结束时的机器状态：sora-shell 0 个、python … -m sora 0 个、msedgewebview2 13 个（全是别人的）。另一个会话的 pytest.exe（pid 16548）我**没有**动。

## 4. 这组读数能证明什么

1. **症状可稳定复现**：在 run-app-sandbox-safe.ps1 那套环境里直接起 debug exe，约 3 s 后本应用没有任何可见的 Tauri Window，壳进程继续活着。
2. **失败对用户是静默的**：没有弹窗、没有报告文件（data_root 与 TEMP 均为 0）、logs/ 零写入；stderr 属于壳的只有 1 行术语化错误，而这行只在「我把它重定向到文件」时才存在——GUI 场景下用户根本看不到。
3. **不是 Core 的锅**：Core 起来并服务（[shell] core ready、uvicorn 端口、DB 被写、出站请求），数据根可写、vault 相关迁移没有报错。
4. **不是「一直没显示」而是「闪一下就没」**：主窗确实短暂可见（Tauri Window + IsWindowVisible=True，rect 127,127→1242,924），随后窗口被销毁/隐藏，再也没回来。
5. **本应用的 WebView2 宿主进程在稳态为 0**，观测到的唯一一次存活 < 1 s（run1 一个 1 s 采样点）；用户数据目录 output\appdata\app.sora.desktop\EBWebView 从未被创建。
6. 终态后 24–51 s 内零变化、进程不退出——「看起来死了但进程还在」本身就是可量化的：**进程存活 + 主窗不存在 + 无输出**。

## 5. 这组读数不能证明什么（诚实边界）

1. **不能证明根因**。我只观测到「webview 通道不可用 → 主窗被关闭」这个**相关**现象，没有证明 WebView2 为什么死（运行时、沙箱、GPU 还是别的）。把 failed to receive message from webview 解释成沙箱导致的失败，是推测，不是读数。
2. **不能证明 T1 修好之后主窗会留得住**。基线只提供对照；AFTER 必须自己量。
3. **不能证明「用户真的什么都没看到」**。IsWindowVisible 是窗口标志位，不是人眼；我没有交互式会话/屏幕采集，也没有录制。用户在真实桌面会话里可能看到过约 1 s 的闪烁白窗。
4. **不能证明「MainWindowHandle=0」是症状**。恰恰相反：BEFORE 的 MainWindowHandle 在 T≥1 s 后基本都非 0（控制台窗口）。见 §1.1，T3 必须换判据。
5. **控制台窗口是我启动方式的产物**（debug 构建 CUI 子系统 + 无控制台宿主 → Windows 新开一个）。它不是产品缺陷，但会让「屏幕上有窗口」的机械读数失真，必须单列。
6. **只在本机沙箱环境 + 本次会话成立**。没有跑无沙箱环境、没有跑安装包/冻结产物（core/dist）、没有跑 pnpm tauri dev 那条真实路径（按任务要求绕开它以便重定向）。测量时另一个会话在跑 pytest，存在负载与 I/O 竞争。
7. **时间数字有运行间方差**（终态 2.8 s vs 6.3 s；首见 2.1 s vs 4.1 s），所以写成区间而不是单值；任何「改善 X%」的说法在这台机器上没有意义。

## 6. Verification（本文件的证据来源，全部可重跑）

~~~
# 1) 证明是修复前
Select-String -Path <repo>\shell\src-tauri\src\lib.rs -Pattern 'watchdog','ShowWindow','MessageBoxW','SetForegroundWindow','failure_report' -SimpleMatch   # 0 命中
Get-FileHash <repo>\shell\src-tauri\src\lib.rs -Algorithm SHA256        # 373CADFB…
Get-FileHash <repo>\shell\src-tauri\target\debug\sora-shell.exe -Algorithm SHA256   # D9DFBE1F…

# 2) 复现（三次）：见 §1；时间线探针
& "$env:TEMP\gui-verify-20261019\t2-probe.ps1"     # 1 s 口径，45 s 窗口
& "$env:TEMP\gui-verify-20261019\t2b-winprobe.ps1" # EnumWindows 全量窗口 + 可见性
& "$env:TEMP\gui-verify-20261019\t2c-timeline.ps1" # 200 ms 口径，class 统计
~~~

- run1 时间线原始文件：%TEMP%\gui-verify-20261019\t2-timeline-20261019-024910.log（108 行，含每 1 s 的 hwnd/title/errBytes/wv 计数）。
- 三个 run 的 stderr 同形（1331 B / 11 行），stdout 同为 19 B。

## 7. 结束时仓库未被污染的证据（我是验证者，不改产品代码）

- 我写过的文件只有仓库内两份文档（本文件与 T3 的验证文档）与仓库外 %TEMP%\gui-verify-20261019\ 下的探针/日志。
- 测量结束时：lib.rs SHA-256 = 373CADFB78FF2D492B6B9F39ECA5AA6DA09E2FDF7EA3BAD67196BE2B2B32452E（与开始时一致，mtime 仍是 2026-10-11T21:32:00）；sora-shell.exe SHA-256 = D9DFBE1F…（mtime 仍是 2026-10-19T02:38:23）。
- 没有 git add/commit/checkout/restore/stash，没有删除任何人的临时目录。

## 8. 给 T3 的口径建议（基于本组读数）

1. 「主窗可见」判据用 **EnumWindows 里 class = Tauri Window 的窗口存在且 IsWindowVisible=True**，不要用 MainWindowHandle（会被 debug 控制台污染，BEFORE 也非 0）。
2. 对照项固定为：稳态（≥20 s）时 Tauri Window 是否存在/可见、stderr 是否出现结构化失败行、报告文件是否真的写入且内容含真实错误与落地路径、EBWebView 是否被创建、本应用 msedgewebview2 子进程数、以及「终态到达时间」。
3. 用 T1 提供的看门狗超时环境变量把等待缩短到可测范围，同时记录默认值下的读数差异——否则 AFTER 的「报告在 20 s 后出现」与 BEFORE 的「3 s 后静默」不可比。
